"""Exercise the public methods on a patched copy of the official wheel."""

import os
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import geopandas as gpd


def test_patch_on_official_tag(tmp_path):
    version = gpd.__version__
    assert version in {"1.1.1", "1.1.3", "1.2.0"}, (
        "Run this test against an official patch target"
    )
    patch = Path(__file__).resolve().parents[1] / f"patches/geopandas-{version}.patch"
    shutil.copytree(Path(gpd.__file__).parent, tmp_path / "geopandas")
    # A --basetemp inside a checkout makes git apply skip paths outside its
    # subdirectory. Give the copied package its own patch root in either case.
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    for flags in (["--check"], []):
        subprocess.run(
            ["git", "apply", "--include=geopandas/*", *flags, str(patch)],
            cwd=tmp_path,
            check=True,
        )
    # Without the PEP 561 marker type checkers can prefer upstream stubs,
    # which do not include the extra keywords on the patched methods.
    assert (tmp_path / "geopandas" / "py.typed").is_file()
    code = """
import geopandas as gpd
import doctest
import inspect
from shapely.geometry import GeometryCollection, LinearRing, LineString, Point, box
from geopandas_reproject import to_crs
f = gpd.GeoDataFrame(geometry=[box(1, 2, 3, 4)] * 3, crs=4326)
for cls in (gpd.GeoDataFrame, gpd.GeoSeries):
    method = cls.to_crs
    options = (
        "n_jobs", "backend", "repair_method", "max_shift_m", "on_repair_failure",
    )
    for option in options:
        default = inspect.signature(to_crs).parameters[option].default
        assert inspect.signature(method).parameters[option].default == default
    parser = doctest.DocTestParser()
    examples = parser.get_examples(inspect.getdoc(method))
    start = next(i for i, ex in enumerate(examples) if ex.source.startswith("result ="))
    test = doctest.DocTest(
        examples[start:], {"gdf": f, "s": f.geometry}, cls.__name__, "", 0, ""
    )
    assert doctest.DocTestRunner().run(test) == (0, 2)
# The upstream frame copy changed between 1.1.1 and 1.1.3.
source = f.rename_geometry("crown")
source["original"] = source.geometry.copy()
source["value"] = [1, 2, 3]
before = source.geometry.to_wkb()
projected = source.to_crs(epsg=3857)
assert projected.geometry.name == "crown"
assert projected.geometry.to_wkb().equals(to_crs(source.geometry, 3857).to_wkb())
assert projected["original"].to_wkb().equals(before)
assert projected["original"].crs.to_epsg() == 4326
projected.loc[0, "value"] = 99
assert source.loc[0, "value"] == 1
assert source.geometry.to_wkb().equals(before) and source.crs.to_epsg() == 4326
f = gpd.GeoDataFrame(geometry=[box(1, 2, 3, 4)] * 20_001, crs=4326)
for backend in ('threads', 'processes'):
    opts = dict(epsg=3857, n_jobs=2, backend=backend, repair_method='iterative')
    expected = to_crs(f, **opts).geometry.to_wkb()
    assert f.to_crs(**opts).geometry.to_wkb().equals(expected)
    assert f.geometry.to_crs(**opts).to_wkb().equals(f.to_crs(3857).geometry.to_wkb())
    copy = f.copy()
    assert copy.to_crs(inplace=True, **opts) is None and copy.crs.to_epsg() == 3857
    assert f.to_crs(3857).geometry.to_wkb().equals(f.geometry.to_crs(3857).to_wkb())
line = LineString([(0, 0), (1e-10, 0)])
ring = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
nested = GeometryCollection([line, GeometryCollection([ring])])
lines = gpd.GeoDataFrame(geometry=[nested, line, ring], crs=6677)
assert not lines.to_crs(4326).is_valid.any()
opts = dict(epsg=4326, n_jobs=2, backend='processes', repair_method='iterative')
from geopandas_reproject import RepairWarning
import warnings
with warnings.catch_warnings(record=True) as seen:
    warnings.simplefilter("always", RepairWarning)
    for obj in (lines, lines.geometry):
        assert "callback_n_jobs" not in inspect.signature(obj.to_crs).parameters
        assert "keep_geom_type" not in inspect.signature(obj.to_crs).parameters
        try:
            obj.to_crs(4326, repair_method="make_valid")
        except ValueError as exc:
            assert "repair_method" in str(exc)
        else:
            raise AssertionError("unexpected repair method")
        empty = obj.to_crs(
            4326, repair_method="iterative", max_shift_m=0, on_repair_failure="drop"
        )
        assert empty.empty and empty.crs.to_epsg() == 4326
    assert len([w for w in seen if w.category is RepairWarning]) == 2
fixed = lines.to_crs(**opts)
assert fixed.is_valid.all()
for result in (fixed, fixed.to_crs(6677, backend="processes", n_jobs=2)):
    nested = result.geometry.iloc[0].geoms[1].geoms[0]
    for boundary in (result.geometry.iloc[-1], nested):
        assert isinstance(boundary, LinearRing)
        assert boundary.is_valid and boundary.is_ring
        assert boundary.coords[0] == boundary.coords[-1]
assert lines.geometry.to_crs(**opts).to_wkb().equals(
    to_crs(lines, **opts).geometry.to_wkb()
)
mixed = GeometryCollection([Point(1, 1), Point(2, 2, 3)])
frame = gpd.GeoDataFrame(geometry=[mixed, mixed], crs=6677)
for result in (frame.to_crs(4326).geometry, frame.geometry.to_crs(4326)):
    assert result.is_valid.all()
    assert result.to_wkb().equals(frame.geometry.to_crs(4326, n_jobs=2).to_wkb())
"""
    env = os.environ.copy()
    paths = [str(tmp_path), env.get("PYTHONPATH", "")]
    env["PYTHONPATH"] = os.pathsep.join(filter(None, paths))
    subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=tmp_path, check=True, timeout=90
    )
    if find_spec("basedpyright") is not None:
        fixtures = Path(__file__).parent / "typing"
        shutil.copy(fixtures / "methods.py", tmp_path / "consumer.py")
        shutil.copy(fixtures / "pyrightconfig.json", tmp_path / "pyrightconfig.json")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "basedpyright",
                "-p",
                ".",
                "--pythonpath",
                sys.executable,
            ],
            cwd=tmp_path,
            check=True,
            timeout=90,
        )
