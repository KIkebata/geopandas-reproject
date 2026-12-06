"""Measure the cost of continuing after bounded iterative repairs fail."""

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import warnings
from functools import partial
from pathlib import Path

import numpy as np
from coordinate_buffers import sample_rss
from crowns import crowns
from paired_releases import measure

import geopandas
import pyproj
import shapely

from geopandas_reproject import RepairWarning, to_crs


def layer(scenario):
    return crowns(10000 if scenario == "sparse" else 1000, scenario)


def call(frame, action, bound):
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter("always", RepairWarning)
        result = to_crs(
            frame,
            4326,
            n_jobs=4,
            repair_method="iterative",
            max_shift_m=bound,
            on_repair_failure=action,
        )
    return result, [str(w.message) for w in notices if w.category is RepairWarning]


def digest(output):
    frame, notices = output
    key = hashlib.sha256(repr(notices).encode())
    key.update(frame.crown_id.to_numpy().tobytes())
    for wkb in frame.geometry.to_wkb():
        key.update(wkb or b"missing")
    return key.hexdigest()


def memory_worker(pipe, transform, case):
    scenario, action, bound = case
    with pipe:
        frame = layer(scenario)
        transform(frame.iloc[:4], "raise", 1e-6)
        gc.collect()
        pipe.send(os.getpid())
        pipe.recv()
        result = transform(frame, action, bound)
        pipe.send("done")
        pipe.recv()
        pipe.send(digest(result))


def run(repeats, memory_repeats):
    results = {}
    jobs = []
    for scenario in ("sparse", "concentrated"):
        frame = layer(scenario)
        original = frame.geometry.to_wkb()
        raw = frame.to_crs(4326)
        bad = ~raw.is_valid.to_numpy()
        count = int(bad.sum())
        assert count
        repaired = to_crs(frame, 4326, repair_method="iterative")
        assert repaired.is_valid.all()
        methods = {}
        references = {}
        for action, bound in [
            ("raise", 1e-6),
            ("null", 1e-6),
            ("keep", 0),
            ("null", 0),
            ("drop", 0),
        ]:
            name = f"{action}_{bound:g}"
            methods[name] = partial(call, frame, action, bound)
            expected = repaired
            if not bound:
                expected = raw.copy()
                if action == "null":
                    expected.loc[bad, "geometry"] = None
                elif action == "drop":
                    expected = raw.iloc[~bad]
            out, notices = methods[name]()
            assert out.crs == expected.crs
            assert out.crown_id.equals(expected.crown_id)
            assert out.geometry.to_wkb().equals(expected.geometry.to_wkb())
            assert len(notices) == int(not bound)
            if notices:
                assert f"{action}={count}." in notices[0]
            references[name] = digest((out, notices))
            jobs.append(((scenario, action, bound), name, references[name]))

        # Use an explicit case name to also catch wrong results shared by two
        # different actions. WKB construction stays outside the timing window.
        def timed(name):
            return name, methods[name]()

        def verify_case(item):
            name, output = item
            assert digest(output) == references[name]

        samples = measure(
            {name: partial(timed, name) for name in methods}, repeats, verify_case
        )
        for name, stats in samples.items():
            stats["rss"] = []
            print(scenario, name, stats["quartiles_ms"], flush=True)
        results[scenario] = dict(
            rows=len(frame), ordinary_invalid=count, results=samples
        )
        assert frame.geometry.to_wkb().equals(original)
    rng = random.Random(782)
    for _ in range(memory_repeats):
        rng.shuffle(jobs)
        for case, name, reference in jobs:
            rss = sample_rss(call, case, reference, worker_fn=memory_worker)
            results[case[0]]["results"][name]["rss"].append(rss)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", default=11, type=int)
    parser.add_argument("--memory-repeats", default=3, type=int)
    args = parser.parse_args()
    report = dict(
        python=platform.python_version(),
        os=platform.system(),
        numpy=np.__version__,
        geopandas=geopandas.__version__,
        shapely=shapely.__version__,
        pyproj=pyproj.__version__,
        proj=pyproj.proj_version_str,
        results=run(args.repeats, args.memory_repeats),
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
