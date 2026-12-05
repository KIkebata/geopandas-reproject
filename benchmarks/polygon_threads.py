"""Compare polygon projection, repair and traced peaks for two release wheels."""

import argparse
import gc
import json
import platform
import random
import sys
import tracemalloc
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from crowns import crowns
from paired_releases import from_wheel, measure

import geopandas as gpd
import pyproj
import shapely


def memory(calls, check):
    peaks = {key: [] for key in calls}
    for trial in range(5):
        order = list(calls)
        random.Random(781 + trial).shuffle(order)
        for key in order:
            gc.collect()
            tracemalloc.start()
            try:
                value = calls[key]()
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            check(value)
            del value
            peaks[key].append(peak / 2**20)
    return peaks


def compare(frame, repair, packages):
    before = frame.geometry.to_wkb()
    ordinary = frame.to_crs(4326)
    old = next(iter(packages.values()))
    ref = old.to_crs(frame, 4326, repair_method=repair)
    expected = ref.geometry.to_wkb()
    if repair:
        assert ref.is_valid.all()
    else:
        assert expected.equals(ordinary.geometry.to_wkb())

    def check(result):
        assert result.crs == ref.crs and result.geometry.to_wkb().equals(expected)
        assert result["crown_id"].equals(frame["crown_id"])

    calls = {
        f"{v}/{n}": partial(pkg.to_crs, frame, 4326, n_jobs=n, repair_method=repair)
        for v, pkg in packages.items()
        for n in (1, 4)
    }
    times = measure(calls, 7, check)
    peaks = memory(calls, check)
    assert frame.geometry.to_wkb().equals(before)
    print(
        len(frame),
        repair,
        {
            k: (round(t["quartiles_ms"][1], 3), round(float(np.median(peaks[k])), 3))
            for k, t in times.items()
        },
        flush=True,
    )
    return {
        "rows": len(frame),
        "coordinates": int(shapely.get_num_coordinates(frame.geometry).sum()),
        "invalid": int((~ordinary.is_valid).sum()),
        "repair": repair,
        "times": times,
        "traced_peaks_mib": peaks,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", type=Path, nargs=2, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "python": platform.python_version(),
        "os": platform.platform(),
        "geopandas": gpd.__version__,
        "numpy": np.__version__,
        "shapely": shapely.__version__,
        "pyproj": pyproj.__version__,
        "proj": pyproj.proj_version_str,
        "network": pyproj.network.is_network_enabled(),
        "warmups": 1,
        "repeats": 7,
        "memory_repeats": 5,
        "cases": [],
    }
    with TemporaryDirectory() as temp:
        sys.path.insert(0, temp)
        packages = dict(from_wheel(Path(temp), p) for p in args.wheels)
        if len(packages) != 2:
            raise ValueError("Expected two different wheel versions")
        for size in (1000, 10_000):
            frame = crowns(size)
            for repair in (None, "iterative"):
                report["cases"].append(compare(frame, repair, packages))
                args.out.write_text(
                    json.dumps(report, indent=2) + "\n", encoding="utf8"
                )


if __name__ == "__main__":
    main()
