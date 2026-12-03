"""Compare ordinary serial projection against a 0.1.5 wheel in the same runtime."""

import argparse
import importlib
import json
import platform
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import numpy as np

import geopandas as gpd
import pyproj
import shapely

from geopandas_reproject import to_crs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = np.arange(5000, dtype=float)
    xy = np.column_stack([rows, rows * 0.2])
    xyz = np.column_stack([xy, np.full(len(rows), 9)])
    segments = np.array([[[0, 0], [0.5, 0.5]], [[1, 1], [1.5, 1.5]]])
    layers = {
        "MultiLineString XY": shapely.multilinestrings(
            shapely.linestrings(xy[:, None, None, :] + segments)
        ),
        "MultiPoint XYZ": shapely.multipoints(
            shapely.points(xyz[:, None, :] + [[0, 0, 0], [1, 1, 1]])
        ),
    }
    report = {
        "python": platform.python_version(),
        "proj": pyproj.proj_version_str,
        "geopandas": gpd.__version__,
        "shapely": shapely.__version__,
        "rows": len(rows),
        "baseline": args.baseline.name,
        "layers": {},
    }
    with TemporaryDirectory() as tmp:
        package = Path(tmp) / "baseline015"
        package.mkdir()
        with ZipFile(args.baseline) as archive:
            for member in archive.namelist():
                if member.startswith("geopandas_reproject/") and member.endswith(".py"):
                    (package / Path(member).name).write_bytes(archive.read(member))
        sys.path.insert(0, tmp)
        try:
            old = importlib.import_module("baseline015.api").to_crs
            for name, geometries in layers.items():
                source = gpd.GeoSeries(geometries, crs=6677)
                expected = source.to_crs(4326).to_wkb()
                methods = [("0.1.5", old), ("current", to_crs)]
                samples = {label: [] for label, _ in methods}
                for repeat in range(6):
                    for label, method in reversed(methods) if repeat % 2 else methods:
                        start = perf_counter()
                        output = method(source, epsg=4326)
                        elapsed = (perf_counter() - start) * 1000
                        assert output.to_wkb().equals(expected)
                        if repeat:
                            samples[label].append(elapsed)
                report["layers"][name] = {
                    "milliseconds": samples,
                    "median_ms": {
                        label: median(times) for label, times in samples.items()
                    },
                }
        finally:
            sys.path.remove(tmp)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({layer: values["median_ms"] for layer, values in report["layers"].items()})


if __name__ == "__main__":
    main()
