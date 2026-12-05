"""Calibrate the serial cutoff and compare two wheels on fixed synthetic inputs."""

import argparse
import json
import platform
import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from crowns import crowns
from paired_releases import from_wheel, measure, multipoint_layer

import geopandas as gpd
import pyproj
import shapely

PAIRS = [(4326, 3857), (4326, 32654), (6677, 4326)]
TYPES = ("LineString", "Polygon", "MultiPolygon", "MultiPoint", "Point")


def fixture(kind, size, src):
    """Generate exactly size coordinates including the closing vertex of each ring."""
    rng = np.random.default_rng(20261204)
    width = dict(Point=1, MultiPoint=10, LineString=25, Polygon=25, MultiPolygon=50)
    rows, remainder = divmod(size, width[kind])
    assert remainder == 0
    centre, scale = ((139.8, 35.7), 1e-5) if src == 4326 else ((-10000, -35000), 1)
    xy = centre + scale * rng.uniform(-3000, 3000, (rows, 2))
    if kind == "Point":
        data = shapely.points(xy)
    elif kind == "MultiPoint":
        data = shapely.multipoints(
            shapely.points(xy[:, None] + scale * rng.random((rows, 10, 2)))
        )
    elif kind == "LineString":
        data = shapely.linestrings(xy[:, None] + scale * rng.random((rows, 25, 2)))
    else:
        if kind == "MultiPolygon":
            xy = (xy[:, None] + scale * np.array([[0, 0], [3, 0]])).reshape(-1, 2)
        data = shapely.buffer(shapely.points(xy), scale, quad_segs=6)
        if kind == "MultiPolygon":
            data = shapely.multipolygons(data.reshape(-1, 2))
    assert shapely.get_num_coordinates(data).sum() == size
    return gpd.GeoSeries(data, crs=src)


def calibration():
    for src, dst in PAIRS:
        for kind in TYPES:
            for size in (20_000, 50_000, 100_000, 200_000):
                yield kind, fixture(kind, size, src), dst, None, (1, 4)


def comparison():
    for src, dst in PAIRS:
        for kind in TYPES:
            for size in (20_000, 50_000, 100_000):
                yield kind, fixture(kind, size, src), dst, None, (4,)
    for size in (1000, 10_000):
        obj = crowns(size)
        for method in (None, "iterative"):
            yield "crowns", obj, 4326, method, (1, 4)
    yield "MultiPointXYZ", multipoint_layer(6677), 4326, None, (1, 4)


def run(args, packages):
    report = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "geopandas": gpd.__version__,
        "numpy": np.__version__,
        "shapely": shapely.__version__,
        "pyproj": pyproj.__version__,
        "proj": pyproj.proj_version_str,
        "warmups": 1,
        "repeats": args.repeats,
        "cases": [],
    }
    baseline = next(iter(packages.values()))
    cases = calibration() if len(packages) == 1 else comparison()
    for kind, obj, dst, repair, jobs in cases:
        coords = int(shapely.get_num_coordinates(obj.geometry.array).sum())
        before = obj.geometry.to_wkb()
        ref = baseline.to_crs(obj, dst, repair_method=repair)
        expected = ref.geometry.to_wkb()
        if repair is None:
            assert expected.equals(obj.to_crs(dst).geometry.to_wkb())
        else:
            assert ref.is_valid.all()

        def verify(out):
            assert out.crs == ref.crs and out.geometry.to_wkb().equals(expected)

        calls = {
            f"{v}/{n}": partial(pkg.to_crs, obj, dst, n_jobs=n, repair_method=repair)
            for v, pkg in packages.items()
            for n in jobs
        }
        times = measure(calls, args.repeats, verify)
        assert obj.geometry.to_wkb().equals(before)
        report["cases"].append(
            dict(
                kind=kind,
                rows=len(obj),
                coordinates=coords,
                src=obj.crs.to_epsg(),
                dst=dst,
                repair=repair,
                times=times,
            )
        )
        if coords == 200_000 or len(packages) > 1:
            print(
                kind,
                obj.crs.to_epsg(),
                dst,
                coords,
                [round(t["quartiles_ms"][1], 2) for t in times.values()],
                flush=True,
            )
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", type=Path, nargs="+", required=True)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        sys.path.insert(0, temp)
        run(args, dict(from_wheel(Path(temp), w) for w in args.wheels))
