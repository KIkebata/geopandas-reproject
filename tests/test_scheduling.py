"""Exercise the production cutoff with real executors and no scheduling overrides."""

import numpy as np
import pytest
from test_api import narrow

import geopandas as gpd
import shapely
from shapely import LineString, Point, box

from geopandas_reproject import api, to_crs


def reject(*args, **kwargs):
    pytest.fail("unexpected parallel setup")


def test_large_coordinate_totals_do_not_wrap_on_windows():
    # Only the per-row counts are needed to simulate a layer over 2**31.
    counts = np.full(4, 1_200_000_000, dtype=np.int32)
    assert api._slices(counts, 2) == [(0, 2), (2, 4)]
    assert api._slices(counts, 4) == [(0, 1), (1, 2), (2, 3), (3, 4)]


def lines(total):
    # Two complete features with an exact number of coordinate tuples.
    xy = np.column_stack((np.linspace(0, 1, total), np.zeros(total)))
    mid = total // 2
    return gpd.GeoSeries(
        [LineString(xy[:mid]), LineString(xy[mid:])],
        index=["dup", "dup"],
        crs=4326,
        name="paths",
    )


@pytest.mark.parametrize("backend", ["threads", "processes"])
@pytest.mark.parametrize("total", [99_999, 100_000, 100_001])
def test_executor_boundary(monkeypatch, backend, total):
    source = lines(total)
    before = source.to_wkb()
    expected = to_crs(source, 3857, repair_method="iterative")
    pool = "ThreadPoolExecutor" if backend == "threads" else "ProcessPoolExecutor"
    original = getattr(api, pool)
    created = []

    def record(count, **kwargs):
        created.append(count)
        return original(count, **kwargs)

    monkeypatch.setattr(api, pool, record)
    monkeypatch.setattr(api, "_available_cpus", lambda: 8)
    result = to_crs(source, 3857, n_jobs=-1, backend=backend, repair_method="iterative")
    assert created == ([2] if total > 100_000 else [])
    assert result.to_wkb().equals(expected.to_wkb())
    assert result.name == source.name and result.crs == expected.crs
    assert source.to_wkb().equals(before)


@pytest.mark.parametrize("backend", ["threads", "processes"])
def test_small_layers_use_serial_path(monkeypatch, backend):
    for attr in ("ThreadPoolExecutor", "ProcessPoolExecutor", "_slices", "pack_wkb"):
        monkeypatch.setattr(api, attr, reject)
    opts = dict(backend=backend, n_jobs=8)
    source = gpd.GeoSeries([None, Point()] * 50_001 + [Point(1, 2)], crs=4326)
    assert to_crs(source, 3857, **opts).to_wkb().equals(to_crs(source, 3857).to_wkb())
    single = gpd.GeoSeries([shapely.buffer(Point(0, 0), 1, quad_segs=25_001)], crs=4326)
    assert to_crs(single, 3857, **opts).to_wkb().equals(single.to_crs(3857).to_wkb())
    for rows in ([], [narrow(), box(1, 1, 2, 2)]):
        frame = gpd.GeoDataFrame(geometry=rows, crs=6677)
        expected = to_crs(frame, 4326, repair_method="iterative")
        assert (
            to_crs(frame, 4326, inplace=True, repair_method="iterative", **opts) is None
        )
        assert frame.crs == expected.crs and frame.is_valid.all()
        assert frame.geometry.to_wkb().equals(expected.geometry.to_wkb())


def test_nested_parts_holes_and_closures_count(monkeypatch):
    # 10 coordinates per polygon, including two ring closures.
    poly = shapely.Polygon(box(0, 0, 3, 3).exterior, [box(1, 1, 2, 2).exterior])
    part = shapely.GeometryCollection([shapely.MultiPolygon([poly])])
    s = gpd.GeoSeries([part] * 10_000 + [Point(0, 0)], crs=4326)
    calls = []
    original = api.ThreadPoolExecutor

    def record(n):
        calls.append(n)
        return original(n)

    monkeypatch.setattr(api, "ThreadPoolExecutor", record)
    for obj in (s.iloc[:-1], s):
        out = to_crs(obj, 3857, n_jobs=4)
        assert out.to_wkb().equals(to_crs(obj, 3857).to_wkb())
    assert calls == [4]


def test_serial_and_identity_skip_coordinate_count(monkeypatch):
    source = lines(100_001)
    monkeypatch.setattr(shapely, "get_num_coordinates", reject)
    monkeypatch.setattr(api, "ThreadPoolExecutor", reject)
    assert to_crs(source, 3857, n_jobs=1).crs.to_epsg() == 3857
    assert to_crs(source, 4326, n_jobs=4).to_wkb().equals(source.to_wkb())


@pytest.mark.parametrize("backend", ["threads", "processes"])
def test_first_invalid_row_shortens_work(monkeypatch, backend):
    bad = shapely.multipoints([Point(1, 2), Point(np.nan, np.nan)])
    values = [Point(1, 2), Point(1, 100), bad, *lines(100_001)]
    frame = gpd.GeoDataFrame(geometry=values, index=["a"] * len(values), crs=4326)
    before = frame.geometry.to_wkb()
    if backend == "processes":
        # Validation stops at the bad MultiPoint. The remaining prefix is small.
        monkeypatch.setattr(api, "ProcessPoolExecutor", reject)
    with pytest.raises(ValueError) as exc:
        to_crs(frame, 3857, n_jobs=2, backend=backend, inplace=True)
    assert (
        str(exc.value) == "Geometry at position 1 (index 'a'): non-finite projected XY"
    )
    assert frame.crs.to_epsg() == 4326 and frame.geometry.to_wkb().equals(before)
