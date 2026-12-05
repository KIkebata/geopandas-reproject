from threading import Lock, get_ident
from types import SimpleNamespace

import numpy as np
import pytest
from test_api import geopandas_reference, narrow

import geopandas as gpd
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Point

from geopandas_reproject import _lattice, api, to_crs
from geopandas_reproject._operation import _static_xy, operation_pair


def test_size_and_worker_gate():
    assert api._large_thread_call(4, "threads", 10_000, 1_000_000)
    for jobs, backend, rows, coords in [
        (2, "threads", 10_000, 1_000_000),
        (8, "threads", 10_000, 1_000_000),
        (4, "processes", 10_000, 1_000_000),
        (4, "threads", 9_999, 1_000_000),
        (4, "threads", 10_000, 999_999),
    ]:
        assert not api._large_thread_call(jobs, backend, rows, coords)


@pytest.mark.parametrize(
    "definition",
    [
        "unavailable until proj_trans is called",
        "proj=pipeline step proj=hgridshift grids=local.tif",
        "proj=tmerc ellps=GRS80 nadgrids=@regional.gsb",
        "proj=unitconvert xy_in=m xy_out=m t_in=gps_week t_out=decimalyear",
        "proj=axisswap order=2,1,3",
        "proj=pipeline step proj=helmert x=1",
        "proj=unrecognized",
    ],
)
def test_unsafe_operations(definition):
    assert not _static_xy(definition)


def test_both_directions_and_static_crs_required(monkeypatch):
    src, dst = CRS(6677), CRS(4326)
    assert operation_pair(CRS(4979), dst) is None  # geographic 3D
    assert operation_pair(CRS(9755), dst) is None  # dynamic 2D realization
    calls = []

    def choose(source, target, *, always_xy):
        calls.append((source, target, always_xy))
        definition = (
            "proj=noop" if source == src else "unavailable until proj_trans is called"
        )
        return SimpleNamespace(definition=definition)

    monkeypatch.setattr(Transformer, "from_crs", choose)
    assert operation_pair(src, dst) is None
    assert calls == [(src, dst, True), (dst, src, True)]


def test_custom_transverse_mercator_precision():
    src = CRS(
        "+proj=tmerc +lat_0=36.123456789012345 +lon_0=139.83333333333337 "
        "+k=.99991234567890123 +x_0=173291.12345678907 +ellps=GRS80 +units=m +type=crs"
    )
    dst = CRS(4326)
    definitions = operation_pair(src, dst)
    xy = np.random.default_rng(341).uniform(-30_000, 30_000, (2, 256))
    for definition, source, target in zip(definitions, (src, dst), (dst, src)):
        expected = Transformer.from_crs(source, target, always_xy=True).transform(*xy)
        actual = Transformer.from_pipeline(definition).transform(*xy)
        np.testing.assert_array_equal(actual, expected)
        xy = expected


def test_large_mixed_calls_select_once_and_use_separate_repair_locks(monkeypatch):
    circle = shapely.buffer(Point(-10000, -35000), 1, quad_segs=32)
    geoms = np.full(10_000, circle, dtype=object)
    geoms[::311] = narrow()
    geoms[1] = Point(-10000, -35000)  # General path still uses a per-call lock.
    frame = gpd.GeoDataFrame(geometry=geoms, crs=6677, index=["tree"] * len(geoms))
    expected = to_crs(frame, 4326, repair_method="iterative").geometry.to_wkb()
    ordinary = frame.to_crs(4326).geometry.to_wkb()
    main_thread = get_ident()
    selected = []
    original_select = Transformer.from_crs

    def select(*args, **kwargs):
        selected.append(get_ident())
        return original_select(*args, **kwargs)

    monkeypatch.setattr(Transformer, "from_crs", select)
    original_chunk = api.transform_chunk
    locks = []
    entered = []
    active = Lock()
    original_repair = _lattice.repair_invalid_polygon

    def repair(*args, **kwargs):
        assert locks[0].locked()
        assert active.acquire(blocking=False), "concurrent iterative solves in one call"
        try:
            entered.append(get_ident())
            return original_repair(*args, **kwargs)
        finally:
            active.release()

    def record(*args):
        locks.append(args[-1])
        return original_chunk(*args)

    monkeypatch.setattr(api, "transform_chunk", record)
    monkeypatch.setattr(_lattice, "repair_invalid_polygon", repair)
    held = []
    invalid = int((~frame.to_crs(4326).is_valid).sum())
    for method, reference in [
        (None, ordinary),
        ("iterative", expected),
        ("iterative", expected),
    ]:
        out = to_crs(frame, 4326, n_jobs=4, repair_method=method)
        assert out.geometry.to_wkb().equals(reference)
        assert selected == [main_thread] * 2
        assert len(locks) == 32 and all(lock is locks[0] for lock in locks)
        if method:
            assert locks[0] is not None and locks[0] not in held
            held.append(locks[0])
            assert len(entered) == invalid
            entered.clear()
        else:
            assert locks[0] is None
        locks.clear()
        selected.clear()


@pytest.mark.filterwarnings("error::DeprecationWarning")
def test_mixed_dimensions_skip_shared_operations(monkeypatch, exercise_workers):
    monkeypatch.setattr(api, "_large_thread_call", lambda *args: True)

    def reject(*args):
        pytest.fail("XYZ input reached operation sharing")

    monkeypatch.setattr(api, "operation_pair", reject)
    frame = gpd.GeoSeries([Point(0, 1, 2), Point(0, 1), None, Point()], crs=4326)
    expected = geopandas_reference(frame, 3857).to_wkb()
    assert to_crs(frame, 3857, n_jobs=4).to_wkb().equals(expected)


@pytest.mark.parametrize("backend", ["threads", "processes"])
def test_five_workers_match_serial_repairs(backend):
    circle = shapely.buffer(Point(-10000, -35000), 1, quad_segs=32)
    shapes = np.full(10_000, circle, dtype=object)
    shapes[::311] = narrow()
    source = gpd.GeoSeries(shapes, crs=6677)
    expected = to_crs(source, 4326, repair_method="iterative")
    actual = to_crs(source, 4326, repair_method="iterative", n_jobs=5, backend=backend)
    assert actual.is_valid.all() and actual.to_wkb().equals(expected.to_wkb())
