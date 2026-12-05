import ctypes
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

import geopandas as gpd
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import (
    GeometryCollection,
    LinearRing,
    LineString,
    MultiPolygon,
    Point,
    Polygon,
)

from geopandas_reproject import api, to_crs
from geopandas_reproject._lattice import _max_shift


@pytest.fixture(params=[(1, "threads"), (2, "threads"), (2, "processes")])
def workers(request, exercise_workers):
    jobs, backend = request.param
    return {"n_jobs": jobs, "backend": backend}


@pytest.mark.parametrize(
    "index,expected",
    [
        (pd.Index([0, 1], dtype="int64"), "1"),
        (pd.Index([1.25, 3.5]), "3.5"),
        (pd.MultiIndex.from_tuples([("a", 42), ("b", 34)]), "('b', 34)"),
    ],
)
def test_numeric_index_in_error(workers, index, expected):
    layer = gpd.GeoSeries([Point(0, 0), Point(5, 100)], crs=4326, index=index)
    with pytest.raises(ValueError) as err:
        to_crs(layer, 3857, **workers)
    assert str(err.value) == (
        f"Geometry at position 1 (index {expected}): non-finite projected XY"
    )


def test_numpy_scalar_repair_boundary(workers):
    line = LineString([(0, 0), (1e-10, 0)])
    layer = gpd.GeoSeries([Point(), line], crs=6677, index=[10, 20])
    raw = to_crs(layer, 4326)
    assert not raw.iat[1].is_valid
    # The first valid displacement is between adjacent float32 limits.
    lower = np.float32(2.56260612729875e-9)
    upper = np.nextafter(lower, np.float32(np.inf))
    options = {"repair_method": "iterative"}
    for limit in (float(lower), lower):
        with pytest.raises(ValueError) as err:
            to_crs(layer, 4326, max_shift_m=limit, **options, **workers)
        assert str(err.value) == (
            "Geometry at position 1 (index 20): "
            "a valid LineString could not be reached within max_shift_m"
        )
    result = to_crs(layer, 4326, max_shift_m=upper, **options, **workers)
    reference = to_crs(layer, 4326, max_shift_m=float(upper), **options)
    assert result.to_wkb().equals(reference.to_wkb())
    assert result.iat[1].is_valid
    before, after = (shapely.get_coordinates(s.iat[1]) for s in (raw, result))
    shift = float(max(result.crs.get_geod().inv(*before.T, *after.T)[2]))
    assert float(lower) < shift <= float(upper)


@pytest.mark.parametrize("method", [None, "iterative"])
def test_nan_point_is_rejected_before_transport(workers, method):
    ring = LinearRing([(0, 0), (3, 0), (0, 3)])
    bad = Point(float("nan"), float("nan"))
    parts = shapely.multipoints([Point(), bad])
    original = GeometryCollection([ring, GeometryCollection([parts])])
    frame = gpd.GeoDataFrame(geometry=[Point(), original], index=["a", "a"], crs=6677)
    assert not bad.is_empty and not bad.is_valid
    with pytest.raises(ValueError) as err:
        to_crs(frame, 4326, repair_method=method, inplace=True, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 'a'): part[1]: part[0]: part[1]: "
        f"invalid input Point: {shapely.is_valid_reason(bad)}"
    )
    assert frame.crs.to_epsg() == 6677
    empty, invalid = frame.geometry.iat[1].geoms[1].geoms[0].geoms
    assert empty.is_empty and not invalid.is_empty and not invalid.is_valid


@pytest.mark.parametrize("method", [None, "iterative"])
def test_mixed_points_project_in_their_own_dimension(workers, method):
    points = [Point(1, 1), Point(2, 2, 3)]
    multi = shapely.multipoints(points)
    ring = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
    layer = gpd.GeoSeries(
        [GeometryCollection(points), GeometryCollection([ring, multi]), multi], crs=6677
    )
    out = to_crs(layer, 4326, repair_method=method, **workers)
    transform = Transformer.from_crs(6677, 4326, always_xy=True).transform
    expected = [Point(transform(*p.coords[0])).wkb for p in points]
    for result in [out.iat[0], out.iat[1].geoms[1], out.iat[2]]:
        assert [p.wkb for p in result.geoms] == expected
    assert isinstance(out.iat[1].geoms[0], LinearRing)
    assert out.iat[1].geoms[0].is_valid == (method == "iterative")


@pytest.mark.skipif(shapely.geos_version < (3, 12), reason="GEOS lacks M ordinates")
@pytest.mark.parametrize("method", [None, "iterative"])
def test_measures_survive_projection_and_inverse(workers, method):
    points = [
        shapely.from_wkt(wkt)
        for wkt in ("POINT M (1 2 50)", "POINT ZM (1 2 20 51)", "POINT M EMPTY")
    ]
    multi = shapely.multipoints([Point(1, 1), *points[:2]])
    layer = gpd.GeoSeries([*points, GeometryCollection([multi])], crs=6677)
    result = to_crs(layer, 4326, repair_method=method, **workers)
    transform = Transformer.from_crs(6677, 4326, always_xy=True).transform
    for before, after in zip(points[:2], result.iloc[:2]):
        assert after.coords[0] == (*transform(*before.coords[0][:-1]), before.m)
        assert after.has_m and after.has_z == before.has_z
    assert result.iat[2].is_empty and result.iat[2].has_m
    siblings = result.iat[3].geoms[0].geoms
    assert [p.wkb for p in list(siblings)[1:]] == [p.wkb for p in result.iloc[:2]]
    inverse = to_crs(result, 6677, **workers)
    assert [p.m for p in inverse.iloc[:2]] == [50, 51]
    assert inverse.iat[1].z == 20


@pytest.mark.skipif(shapely.geos_version < (3, 12), reason="GEOS lacks M ordinates")
def test_measured_line_error_is_atomic(workers):
    line = shapely.from_wkt("LINESTRING M (0 0 5, 1 1 6)")
    frame = gpd.GeoDataFrame(geometry=[Point(), GeometryCollection([line])], crs=6677)
    with pytest.raises(ValueError) as err:
        to_crs(frame, 4326, inplace=True, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 1): part[0]: M is supported only on points"
    )
    assert (
        frame.crs.to_epsg() == 6677 and frame.geometry.iat[1].geoms[0].wkb == line.wkb
    )


def test_first_failure_matches_across_validation_and_projection(workers):
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    frame = gpd.GeoDataFrame(
        geometry=[Point(1, 2), Point(0, 100), bowtie],
        index=["ok", "invalid latitude", "invalid polygon"],
        crs=4326,
    )
    original = frame.geometry.to_wkb()
    with pytest.raises(ValueError) as err:
        to_crs(frame, 3857, repair_method="iterative", inplace=True, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 'invalid latitude'): non-finite projected XY"
    )
    assert frame.geometry.to_wkb().equals(original) and frame.crs.to_epsg() == 4326


def test_multipart_bound_at_each_latitude(workers):
    crs = CRS("+proj=eqc +lat_ts=89.99 +lon_0=140 +datum=WGS84 +units=m +type=crs")
    x, y = Transformer.from_crs(4326, crs, always_xy=True).transform(140, 89.99)
    polar = shapely.box(x + 10, y, x + 11, y + 1)
    equatorial = Polygon([(0, 0), (1e-14, 0), (0, 0.05)])
    layer = gpd.GeoSeries(
        [MultiPolygon([polar, equatorial]), MultiPolygon([equatorial, polar])], crs=crs
    )
    normal = layer.to_crs(4326)
    assert not normal.is_valid.any()
    out = to_crs(layer, 4326, repair_method="iterative", **workers)
    assert out.is_valid.all() and out.to_crs(crs).is_valid.all()
    assert [p.wkb for p in out.iat[0].geoms] == [
        p.wkb for p in reversed(out.iat[1].geoms)
    ]
    for before, after in zip(normal, out):
        a, b = shapely.get_coordinates(before), shapely.get_coordinates(after)
        assert 0 < np.max(out.crs.get_geod().inv(*a.T, *b.T)[2]) <= 1e-6
    assert out.to_wkb().equals(to_crs(layer, 4326, repair_method="iterative").to_wkb())


def test_geographic_vertex_distance_uses_each_latitude_and_wraps_longitude():
    crs = CRS(4326)
    before = np.array([[140.0, 89.99], [180.0, 0.0]])
    after = np.array([[140.0 + 1e-9, 89.99], [-180.0 + 1e-9, 0.0]])
    geod = crs.get_geod()
    expected = max(geod.inv(*a, *b)[2] for a, b in zip(before, after))
    assert 1e-4 < expected < 2e-4
    assert _max_shift(crs, before, after) == expected
    assert _max_shift(crs, before[::-1], after[::-1]) == expected


def test_geographic_distance_cache_uses_the_current_ellipsoid():
    source = np.array([[0.0, 0.0], [15.0, 80.0]])
    target = source + 0.001
    wgs, sphere = CRS(4326), CRS("+proj=longlat +R=6300000 +type=crs")
    wgs_dist, sphere_dist = (
        max(c.get_geod().inv(*source.T, *target.T)[2]) for c in (wgs, sphere)
    )
    assert wgs_dist != sphere_dist
    for crs, expected in ((wgs, wgs_dist), (wgs, wgs_dist), (sphere, sphere_dist)):
        assert _max_shift(crs, source, target) == expected
    with pytest.raises(ValueError, match="Geographic coordinates must use degrees"):
        _max_shift(CRS(4807), source, target)
    assert _max_shift(wgs, source, target) == wgs_dist


@pytest.mark.parametrize("offset,side,limit", [(1e4, 1e-13, 1e-9), (1e10, 1e-8, 1e-5)])
def test_trial_widths_follow_bound(workers, offset, side, limit):
    dst = CRS(
        f"+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +x_0={offset} "
        f"+y_0={offset} +units=m +type=crs"
    )
    polygon = Polygon([(0, 0), (side, 0), (0, side)])
    layer = gpd.GeoSeries([Point(), polygon], crs=3857)
    normal = layer.to_crs(dst).iat[1]
    assert not normal.is_valid
    options = {"repair_method": "iterative", "max_shift_m": limit}
    out = to_crs(layer, dst, **options, **workers)
    assert out.iat[1].is_valid and out.to_crs(3857).iat[1].is_valid
    delta = shapely.get_coordinates(out.iat[1]) - shapely.get_coordinates(normal)
    assert 0 < np.max(np.linalg.norm(delta, axis=1)) <= limit
    assert out.to_wkb().equals(to_crs(layer, dst, **options).to_wkb())
    with pytest.raises(ValueError) as err:
        to_crs(layer, dst, repair_method="iterative", max_shift_m=1e-15, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 1): "
        "A valid result could not be reached within the displacement bound"
    )


def test_polygon_bound_in_source_survey_feet(workers):
    src = CRS(
        "+proj=tmerc +lat_0=36 +lon_0=139.833333333333 +k=.9999 "
        "+ellps=GRS80 +units=us-ft +type=crs"
    )
    side_ft = 1e-10 * (3937 / 1200)
    triangle = Polygon([(0, 0), (side_ft, 0), (0, side_ft)])
    layer = gpd.GeoSeries(
        [Point(1, 2), triangle, triangle, triangle], index=["dup"] * 4, crs=src
    )
    original = layer.to_wkb()
    ordinary = layer.to_crs(4326)
    assert not ordinary.iloc[1:].is_valid.any()
    # This limit admits a repair in metres. Treating the source feet as
    # metres would reject the same trial.
    options = {"repair_method": "iterative", "max_shift_m": 4e-9}
    out = to_crs(layer, 4326, **options, **workers)
    assert out.is_valid.all() and out.to_crs(src).is_valid.all()
    assert out.to_wkb().equals(to_crs(layer, 4326, **options).to_wkb())
    shift = out.crs.get_geod().inv(
        *shapely.get_coordinates(ordinary.iat[1]).T,
        *shapely.get_coordinates(out.iat[1]).T,
    )[2]
    assert 0 < shift.max() <= options["max_shift_m"]
    with pytest.raises(ValueError) as err:
        to_crs(layer, 4326, repair_method="iterative", max_shift_m=1e-13, **workers)
    assert type(err.value) is ValueError
    assert str(err.value) == (
        "Geometry at position 1 (index 'dup'): "
        "A valid result could not be reached within the displacement bound"
    )
    assert layer.to_wkb().equals(original)


@pytest.mark.parametrize(
    "group_ids,mask,expected", [([1, 2], 0, 96), ([2], 0b10101, 3)]
)
def test_windows_affinity_groups(group_ids, mask, expected):
    kernel = Mock()
    kernel.GetActiveProcessorGroupCount.return_value = 3

    def groups(handle, count, result):
        ctypes.cast(count, ctypes.POINTER(ctypes.c_ushort))[0] = len(group_ids)
        result[: len(group_ids)] = group_ids
        return True

    def affinity(handle, assigned, system):
        ctypes.cast(assigned, ctypes.POINTER(ctypes.c_size_t))[0] = mask
        return True

    kernel.GetProcessGroupAffinity.side_effect = groups
    kernel.GetActiveProcessorCount.side_effect = {1: 64, 2: 32}.__getitem__
    kernel.GetProcessAffinityMask.side_effect = affinity
    assert api._windows_process_cpus(kernel) == expected


@pytest.mark.parametrize("backend,expected", [("threads", 96), ("processes", 61)])
def test_windows_worker_selection(monkeypatch, backend, expected, exercise_workers):
    sizes = []

    def pool(count, **kwargs):
        sizes.append(count)
        return ThreadPoolExecutor(2)

    monkeypatch.setattr(api, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(api, "_available_cpus", lambda: 96)
    monkeypatch.setattr(api, "ThreadPoolExecutor", pool)
    monkeypatch.setattr(api, "ProcessPoolExecutor", pool)
    source = gpd.GeoSeries([Point(1, 2)] * 100, crs=4326)
    assert (
        to_crs(source, 3857, n_jobs=-1, backend=backend)
        .to_wkb()
        .equals(source.to_crs(3857).to_wkb())
    )
    assert sizes == [expected]
