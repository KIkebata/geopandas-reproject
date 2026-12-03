"""Compare single-call sparse-crown reprojection against the local 0.1.0 wheel."""

import argparse
import importlib
import json
import platform
import random
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import numpy as np
from crowns import crowns

import pyproj
import shapely

from geopandas_reproject import to_crs


def baseline(wheel, directory):
    # Load the reference under a separate package name, in the same interpreter.
    package = Path(directory) / "baseline_reproject"
    package.mkdir()
    with ZipFile(wheel) as archive:
        for name in ("__init__.py", "api.py", "_worker.py", "_lattice.py"):
            (package / name).write_bytes(archive.read("geopandas_reproject/" + name))
    sys.path.insert(0, directory)
    try:
        return importlib.import_module("baseline_reproject").to_crs
    finally:
        sys.path.pop(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline", type=Path, required=True, help="Local 0.1.0 wheel"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--ordinary",
        action="store_true",
        help="Measure ordinary conversion without repair",
    )
    args = parser.parse_args()
    frame = crowns(10_000, "sparse")
    ordinary = frame.to_crs(4326)
    valid = ordinary.is_valid.to_numpy()
    with TemporaryDirectory() as directory:
        old = baseline(args.baseline, directory)
        method = None if args.ordinary else "iterative"
        reference = ordinary.geometry.to_wkb()
        if method:
            fixed = old(frame, 4326, repair_method=method).geometry.to_wkb()
            assert reference[valid].equals(fixed[valid])
            reference = fixed
        del ordinary
        methods = {
            "serial": (to_crs, 1),
            "previous_four": (old, 4),
            "four": (to_crs, 4),
        }
        samples = {name: [] for name in methods}
        for trial in range(7):
            order = list(methods)
            random.Random(781 + trial).shuffle(order)
            for name in order:
                run, workers = methods[name]
                start = perf_counter()
                out = run(frame, epsg=4326, n_jobs=workers, repair_method=method)
                samples[name].append((perf_counter() - start) * 1000)
                assert out.geometry.to_wkb().equals(reference)
                if method:
                    assert out.is_valid.all()
                del out
    summary = {
        name: dict(zip(("q1", "median", "q3"), np.percentile(times, [25, 50, 75])))
        for name, times in samples.items()
    }
    info = dict(
        proj=pyproj.proj_version_str,
        python=platform.python_version(),
        packages={
            p: version(p)
            for p in ("geopandas-reproject", "pyproj", "geopandas", "shapely", "numpy")
        },
        features=len(frame),
        coordinates=int(shapely.get_num_coordinates(frame.geometry).sum()),
        invalid_after_projection=int((~valid).sum()),
        repaired=int((~valid).sum()) if method else 0,
        milliseconds=samples,
        quartiles_ms=summary,
        speedup=summary["serial"]["median"] / summary["four"]["median"],
    )
    args.output.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(info["proj"], summary, "speedup", info["speedup"])


if __name__ == "__main__":
    main()
