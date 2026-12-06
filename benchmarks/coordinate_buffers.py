"""Compare end-to-end time, traced allocations, and resident memory of two wheels."""

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import sys
import tracemalloc
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import psutil
from crowns import crowns
from paired_releases import from_wheel, measure, multipoint_layer

import geopandas as gpd
import pyproj
import shapely

CASES = {
    "crowns_serial": {"repair_method": "iterative"},
    "crowns_threads": {"repair_method": "iterative", "n_jobs": 4},
    "multipoint_serial": {},
    "crowns_plain": {},
    "crowns_plain_threads": {"n_jobs": 4},
    "small_plain": {},
    "small_plain_threads": {"n_jobs": 4},
    "small_serial": {"repair_method": "iterative"},
    "small_threads": {"repair_method": "iterative", "n_jobs": 4},
}
MIB = 1024**2


def wkb_digest(frame):
    return hashlib.sha256(b"".join(frame.geometry.to_wkb())).hexdigest()


def rss_worker(pipe, transform, case):
    with pipe:
        frame = (
            multipoint_layer(6677)
            if case == "multipoint_serial"
            else crowns(1000 if case.startswith("small") else 10000)
        )
        transform(frame.iloc[:4], epsg=4326, **CASES[case])
        gc.collect()
        pipe.send(os.getpid())
        pipe.recv()
        out = transform(frame, epsg=4326, **CASES[case])
        pipe.send("done")
        pipe.recv()  # Exclude the WKB check from the sampled peak.
        pipe.send(wkb_digest(out))


def sample_rss(transform, case, expected, *, worker_fn=rss_worker):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=worker_fn, args=(child, transform, case))
    process.start()
    child.close()
    try:
        with parent:
            worker = psutil.Process(parent.recv())
            before = worker.memory_info()
            sampled_peak = before.rss
            parent.send("start")
            while not parent.poll(0.001):
                sampled_peak = max(sampled_peak, worker.memory_info().rss)
            finished = parent.recv()
            assert finished == "done"
            after = worker.memory_info()
            sampled_peak = max(sampled_peak, after.rss)
            parent.send("verify")
            digest = parent.recv()
            assert digest == expected
    finally:
        process.join()
        process.close()
    # A new Windows high-water mark occurred inside the measurement window.
    # An older lifetime maximum could instead belong to dataset construction.
    peak = sampled_peak
    record = {"sampled_peak_mib": sampled_peak / MIB}
    if hasattr(after, "peak_wset"):
        record["windows_high_water_before_mib"] = before.peak_wset / MIB
        record["windows_high_water_after_mib"] = after.peak_wset / MIB
        if after.peak_wset > before.peak_wset:
            peak = max(peak, after.peak_wset)
    return {**record, "peak_mib": peak / MIB, "increase_mib": (peak - before.rss) / MIB}


def run(packages):
    canopy = crowns()
    small = crowns(1000)
    points = multipoint_layer(canopy.crs)
    assert (~canopy.to_crs(4326).is_valid).sum() == 156
    reference = next(iter(packages.values()))

    results = {}
    rss_jobs = []
    for case, options in CASES.items():
        is_points = case == "multipoint_serial"
        frame = points if is_points else small if case.startswith("small") else canopy
        expected = wkb_digest(
            reference.to_crs(frame, 4326, repair_method="iterative")
            if "repair_method" in options
            else frame.to_crs(4326)
        )
        before = wkb_digest(frame)

        def verify(out):
            assert wkb_digest(out) == expected

        calls = {
            release: partial(pkg.to_crs, frame, epsg=4326, **options)
            for release, pkg in packages.items()
        }
        samples = measure(calls, 31 if is_points else 11, verify)
        for release, call in calls.items():
            row = samples[release]
            row["traced_peak_mib"] = []
            row["rss"] = []
            for _ in range(3):
                gc.collect()
                tracemalloc.start()
                try:
                    out = call()
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                verify(out)
                del out
                row["traced_peak_mib"].append(peak / MIB)
            rss_jobs.append((case, release, expected))
        assert wkb_digest(frame) == before
        results[case] = samples
        print(case, {v: s["quartiles_ms"][1] for v, s in samples.items()}, flush=True)
    rng = random.Random(782)
    for _ in range(3):
        rng.shuffle(rss_jobs)
        for case, release, expected in rss_jobs:
            sample = sample_rss(packages[release].to_crs, case, expected)
            results[case][release]["rss"].append(sample)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", nargs=2, required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        sys.path.insert(0, tmp)
        try:
            packages = dict(from_wheel(Path(tmp), wheel) for wheel in args.wheels)
            results = run(packages)
        finally:
            sys.path.remove(tmp)
    report = dict(
        python=platform.python_version(),
        os=platform.system(),
        numpy=np.__version__,
        geopandas=gpd.__version__,
        shapely=shapely.__version__,
        pyproj=pyproj.__version__,
        proj=pyproj.proj_version_str,
        results=results,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
