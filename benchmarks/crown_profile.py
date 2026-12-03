"""Measure active stages and repair-lock waits within a four-thread crown call."""

import argparse
import importlib
import json
import random
import sys
from collections import defaultdict
from contextlib import ExitStack
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, local
from time import perf_counter_ns
from unittest.mock import patch

import numpy as np
from crowns import crowns
from paired_releases import from_wheel, paired_differences, summarize_differences

import shapely
from pyproj import Transformer


def compare(baseline, candidate, frame):
    reference = baseline.to_crs(
        frame, 4326, repair_method="iterative"
    ).geometry.to_wkb()
    ordinary = frame.to_crs(4326)
    bad = ~ordinary.is_valid
    cases = list(zip(frame.geometry[bad], ordinary.geometry[bad], strict=True))
    assert len(cases) == 156
    src, dst = frame.crs, ordinary.crs
    forward, reverse = (
        Transformer.from_crs(a, b, always_xy=True) for a, b in ((src, dst), (dst, src))
    )
    rng = random.Random(714)

    def verify(out):
        assert out.geometry.to_wkb().equals(reference)

    def solves(repair):
        return [repair(a, b, src, dst, forward, reverse, 1e-6) for a, b in cases]

    methods = [baseline, candidate]
    kernels = [
        importlib.import_module(p.__name__ + "._repair").repair_geometry
        for p in methods
    ]
    expected = reference[bad].to_numpy()
    samples = {
        "whole_call_us": paired_differences(
            [
                lambda p=p: p.to_crs(frame, 4326, n_jobs=4, repair_method="iterative")
                for p in methods
            ],
            verify,
            32,
            1,
            rng,
        ),
        "isolated_repairs_us": paired_differences(
            [lambda f=f: solves(f) for f in kernels],
            lambda out: np.testing.assert_array_equal(shapely.to_wkb(out), expected),
            32,
            1,
            rng,
        ),
    }
    return {
        "summary": summarize_differences([samples]),
        "paired_differences_us": samples,
    }


def profile(pkg, frame):
    api = importlib.import_module(pkg.__name__ + ".api")
    worker = importlib.import_module(pkg.__name__ + "._worker")
    ref = pkg.to_crs(frame, 4326, repair_method="iterative").geometry.to_wkb()
    inside = local()
    events = defaultdict(list)

    def instrument(obj, name, label):
        original = getattr(obj, name)

        @wraps(original)
        def wrapped(*args, **kwargs):
            if getattr(inside, "repair", False):
                return original(*args, **kwargs)
            start = perf_counter_ns()
            try:
                return original(*args, **kwargs)
            finally:
                events[label].append(perf_counter_ns() - start)

        return patch.object(obj, name, wrapped)

    class RepairLock:
        def __init__(self):
            self.lock = Lock()

        def __enter__(self):
            start = perf_counter_ns()
            self.lock.acquire()
            self.entered = perf_counter_ns()
            events["repair_lock_wait"].append(self.entered - start)
            inside.repair = True

        def __exit__(self, *exc):
            events["repair_lock_held"].append(perf_counter_ns() - self.entered)
            inside.repair = False
            self.lock.release()

    records = []
    with ExitStack() as patches:
        patches.enter_context(patch.object(api, "Lock", RepairLock))
        for obj, name, label in [
            (api, "operation_pair", "parent_operation_selection"),
            (worker, "_transformers", "worker_transformer_setup"),
            (Transformer, "transform", "proj_transform"),
            (
                worker,
                "_transform_coordinates_inplace",
                "projection_including_writeback",
            ),
            (shapely, "get_coordinates", "extract_coordinates"),
            (shapely, "from_ragged_array", "rebuild_polygons"),
            (shapely, "is_valid", "validation_outside_repair"),
        ]:
            patches.enter_context(instrument(obj, name, label))
        for repeat in range(8):
            events.clear()
            start = perf_counter_ns()
            out = pkg.to_crs(frame, 4326, n_jobs=4, repair_method="iterative")
            elapsed = (perf_counter_ns() - start) / 1e6
            assert out.geometry.to_wkb().equals(ref)
            assert len(events["repair_lock_held"]) == 156
            if repeat:
                records.append(
                    {
                        "wall": elapsed,
                        **{
                            label: sum(durations) / 1e6
                            for label, durations in events.items()
                        },
                    }
                )
    return records


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wheel", type=Path, required=True)
    cli.add_argument(
        "--baseline",
        type=Path,
        help="Measure paired uninstrumented deltas instead of profiling stages",
    )
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    with TemporaryDirectory() as tmp:
        sys.path.insert(0, tmp)
        try:
            _, pkg = from_wheel(Path(tmp), args.wheel)
            if args.baseline:
                _, baseline = from_wheel(Path(tmp), args.baseline)
                records = compare(baseline, pkg, crowns())
            else:
                records = profile(pkg, crowns())
        finally:
            sys.path.remove(tmp)
    if args.baseline:
        print(records["summary"])
    else:
        print(
            {k: round(float(np.median([r[k] for r in records])), 2) for k in records[0]}
        )
    args.output.write_text(json.dumps(records, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
