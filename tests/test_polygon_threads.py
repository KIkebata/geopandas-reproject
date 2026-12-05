"""Check the four-thread polygon path and its fallback boundaries."""

import threading

import numpy as np
import pytest
from test_api import narrow
from test_grid_reprojection import bound, grid

import geopandas as gpd
import shapely
from pyproj import Transformer, datadir
from pyproj.exceptions import ProjError
from shapely import MultiPolygon, Polygon, box

from geopandas_reproject import _worker, api, to_crs


def layer(size=832):
    disk = shapely.buffer(shapely.Point(-10000, -35000), 1, quad_segs=32)
    return gpd.GeoDataFrame(
        {"id": np.arange(size)}, geometry=[disk] * size, crs=6677, index=["x"] * size
    )


def reject(*args, **kwargs):
    pytest.fail("unexpected polygon scheduler")


def test_polygon_offsets_use_native_index_width(monkeypatch):
    # NumPy 1.x arange defaults to int32 on 64-bit Windows.
    frame = layer(4)
    original = shapely.from_ragged_array
    checked = []

    def record(kind, coordinates, offsets):
        rings, polygons = offsets
        assert rings.dtype == polygons.dtype == np.dtype(np.intp)
        assert rings[-1] == len(coordinates)
        np.testing.assert_array_equal(polygons, np.arange(len(frame) + 1))
        checked.append(True)
        return original(kind, coordinates, offsets)

    expected = frame.to_crs(4326).geometry.to_wkb()
    monkeypatch.setattr(shapely, "from_ragged_array", record)
    assert to_crs(frame, 4326).geometry.to_wkb().equals(expected)
    assert checked == [True]


@pytest.mark.parametrize("kind", ["null", "empty", "unresolved", "axis", "identity"])
def test_unsupported_or_noop_stays_on_original_path(monkeypatch, kind):
    frame = layer()
    dst = 4326
    if kind == "null":
        frame.iloc[1, 1] = None
    elif kind == "empty":
        frame.iloc[1, 1] = Polygon()
    elif kind == "unresolved":
        monkeypatch.setattr(_worker, "_static_xy", lambda definition: False)
    elif kind == "axis":
        dst = 4979
    else:
        dst = 6677
    monkeypatch.setattr(api, "transform_polygons", reject)
    expected = to_crs(frame, dst)
    out = to_crs(frame, dst, n_jobs=4)
    assert out.crs == expected.crs
    assert out.geometry.to_wkb().equals(expected.geometry.to_wkb())


def test_repaired_multipolygon_preserves_holes_and_input(monkeypatch):
    frame = layer()
    square = box(-10100, -35100, -10090, -35090)
    polygon = Polygon(square.exterior, [box(-10098, -35098, -10095, -35095).exterior])
    frame.iloc[42, 1] = MultiPolygon([polygon, narrow()])
    frame["untouched"] = frame.geometry.copy()
    source = frame.copy()
    expected = to_crs(frame, 4326, repair_method="iterative")
    # Do not allow serial replay or the general scheduler to mask an error.
    monkeypatch.setattr(_worker, "transform_chunk", reject)
    monkeypatch.setattr(api, "transform_chunk", reject)
    assert (
        to_crs(frame, 4326, n_jobs=4, repair_method="iterative", inplace=True) is None
    )
    assert frame.geometry.to_wkb().equals(expected.geometry.to_wkb())
    assert frame["untouched"].to_wkb().equals(source.geometry.to_wkb())
    assert frame["untouched"].crs == source.crs
    assert frame["id"].equals(source["id"])
    assert len(frame.geometry.iat[42].geoms[0].interiors) == 1
    assert frame.geometry.is_valid.all()
    assert to_crs(frame, 6677, n_jobs=4).geometry.is_valid.all()


@pytest.mark.parametrize("size, partitions", [(832, 16), (10_000, 32)])
def test_worker_budget_lazy_reverse_and_cache(monkeypatch, size, partitions):
    frame = layer(size)
    before = frame.geometry.to_wkb()
    ordinary = frame.to_crs(4326).geometry.to_wkb()
    parent = threading.get_ident()
    selected, repaired, pools, sharing = [], [], [], []
    original = Transformer.from_crs
    pipeline = Transformer.from_pipeline
    executor = _worker.ThreadPoolExecutor
    repair = _worker.repair_geometry
    slices = api._slices

    def select(src, dst, **kwargs):
        assert threading.get_ident() == parent
        selected.append((src.to_epsg(), dst.to_epsg()))
        return original(src, dst, **kwargs)

    def build(definition):
        ident = threading.get_ident()
        assert ident != parent
        sharing.append(ident)
        return pipeline(definition)

    def pool(n):
        pools.append(n)
        return executor(n)

    def partition(counts, chunks):
        assert chunks == partitions
        return slices(counts, chunks)

    def fix(*args):
        assert threading.get_ident() == parent
        repaired.append(args[0])
        return repair(*args)

    monkeypatch.setattr(_worker, "_local", threading.local())
    monkeypatch.setattr(Transformer, "from_crs", select)
    monkeypatch.setattr(Transformer, "from_pipeline", build)
    monkeypatch.setattr(_worker, "ThreadPoolExecutor", pool)
    monkeypatch.setattr(_worker, "repair_geometry", fix)
    monkeypatch.setattr(api, "_slices", partition)
    for method in (None, "iterative"):
        sharing.clear()
        out = to_crs(frame, 4326, n_jobs=4, repair_method=method)
        assert out.geometry.to_wkb().equals(ordinary)
        assert sharing and len(set(sharing)) == len(sharing)
        assert selected == [(6677, 4326)] and not repaired
    assert frame.geometry.to_wkb().equals(before)
    frame.iloc[1, 1] = narrow()
    frame.iloc[-1, 1] = MultiPolygon([narrow(), box(-10100, -35100, -10099, -35099)])
    before = frame.geometry.to_wkb()
    for _ in range(2):
        repaired.clear()
        out = to_crs(frame, 4326, n_jobs=4, repair_method="iterative")
        assert out.is_valid.all() and frame.geometry.to_wkb().equals(before)
        assert [p.geom_type for p in repaired] == ["Polygon", "MultiPolygon"]
        assert selected == [(6677, 4326), (4326, 6677)]
    assert pools == [4, 3, 3, 3]


@pytest.mark.parametrize("second", [2, 70])
@pytest.mark.parametrize("kind", ["repair", "project", "validate"])
def test_earliest_failure_is_atomic(kind, second, monkeypatch, exercise_workers):
    # Same slice and later slice. A later invalid input can be detected first.
    invalid = Polygon([(0, 0), (2, 2), (2, 0), (0, 2)])
    outside = MultiPolygon([box(4, 5, 5, 6), box(2, 99, 3, 100)])
    rows = [box(0, 0, 1, 1)] * 256
    rows[1], rows[second] = {
        "repair": (narrow(), invalid),
        "project": (outside, invalid),
        "validate": (invalid, outside),
    }[kind]
    source, target = (6677, 4326) if kind == "repair" else (4326, 3857)
    obj = gpd.GeoDataFrame(geometry=rows, crs=source, index=["dup"] * len(rows))
    before = obj.geometry.to_wkb()
    fast = api.transform_polygons
    seen = []

    def record(*args):
        seen.append(True)
        return fast(*args)

    monkeypatch.setattr(api, "transform_polygons", record)
    errors = []
    for jobs, backend in [(1, "threads"), (4, "threads"), (4, "processes")]:
        with pytest.raises(ValueError) as exc:
            to_crs(
                obj,
                target,
                n_jobs=jobs,
                backend=backend,
                repair_method="iterative",
                max_shift_m=0,
                inplace=True,
            )
        errors.append((type(exc.value), str(exc.value)))
        assert obj.crs.to_epsg() == source and obj.geometry.to_wkb().equals(before)
    assert seen == [True]
    assert errors[0] == errors[1] == errors[2]
    assert errors[0][0] is ValueError
    assert errors[0][1].startswith("Geometry at position 1 (index 'dup'): ")
    assert {
        "repair": "positive max_shift_m",
        "project": "part[1]: non-finite projected XY",
        "validate": "invalid input Polygon",
    }[kind] in errors[0][1]


def test_xyz_and_mixed_rings_keep_general_path(monkeypatch, exercise_workers):
    outer = [(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]
    hole = [(1, 1), (2, 1), (2, 2), (1, 2), (1, 1)]
    values = [
        box(1, 1, 2, 2),
        Polygon(outer, [[(*p, 7) for p in hole]]),
        Polygon([(*p, 3) for p in outer], [hole]),
        MultiPolygon([Polygon([(*p, 9) for p in outer])]),
    ]
    frame = gpd.GeoSeries(values, crs=6677)
    monkeypatch.setattr(api, "transform_polygons", reject)
    before = frame.to_wkb()
    expected = to_crs(frame, 4326)
    errors = []
    for jobs, backend in [(1, "threads"), (4, "threads"), (4, "processes")]:
        out = to_crs(frame, 4326, n_jobs=jobs, backend=backend)
        assert out.to_wkb().equals(expected.to_wkb())
        for orig, projected in zip(frame.iloc[1:3], out.iloc[1:3]):
            np.testing.assert_array_equal(
                shapely.has_z(shapely.get_rings(orig)),
                shapely.has_z(shapely.get_rings(projected)),
            )
        with pytest.raises(ValueError) as exc:
            to_crs(frame, 4326, n_jobs=jobs, backend=backend, repair_method="iterative")
        errors.append((type(exc.value), str(exc.value)))
    assert errors[0] == errors[1] == errors[2]
    assert "position 1" in errors[0][1] and frame.to_wkb().equals(before)


@pytest.mark.parametrize("change", ["user", "network", "directory"])
def test_worker_rechecks_settings_on_pipeline_reuse(monkeypatch, change):
    frame = layer()
    expected = to_crs(frame, 4326).geometry.to_wkb()
    before = frame.geometry.to_wkb()
    parent = threading.get_ident()
    original = _worker.grid_config
    calls = threading.local()

    def config():
        directory, user, network = original()
        if threading.get_ident() != parent:
            calls.n = getattr(calls, "n", 0) + 1
            if calls.n > 1:
                return (
                    directory + "-other" if change == "directory" else directory,
                    user + "-other" if change == "user" else user,
                    not network if change == "network" else network,
                )
        return directory, user, network

    monkeypatch.setattr(_worker, "grid_config", config)
    if change == "user":
        with pytest.warns(RuntimeWarning, match="Attempting"):
            out = to_crs(frame, 4326, n_jobs=4)
        assert out.geometry.to_wkb().equals(expected)
    else:
        with pytest.raises(RuntimeError, match="differ from parent"):
            to_crs(frame, 4326, n_jobs=4, inplace=True)
    assert frame.geometry.to_wkb().equals(before) and frame.crs.to_epsg() == 6677


def test_changed_parent_settings_prevent_commit(monkeypatch):
    frame = layer()
    before = frame.geometry.to_wkb()
    parent = threading.get_ident()
    event = threading.Event()
    original = _worker.grid_config

    def config():
        directory, user, network = original()
        if threading.get_ident() != parent:
            event.set()
        elif event.is_set():
            user += "-changed"
        return directory, user, network

    monkeypatch.setattr(_worker, "grid_config", config)
    monkeypatch.setattr(api, "grid_config", config)
    with pytest.raises(ValueError, match="user grid directory changed"):
        to_crs(frame, 4326, n_jobs=4, inplace=True)
    assert frame.geometry.to_wkb().equals(before) and frame.crs.to_epsg() == 6677


def test_grid_change_between_calls_and_bound_crs(
    tmp_path, monkeypatch, exercise_workers
):
    original = datadir.get_data_dir()
    frame = layer(64)
    real = Transformer.from_crs
    selected = []

    def record(*args, **kwargs):
        selected.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(_worker, "_local", threading.local())
    monkeypatch.setattr(Transformer, "from_crs", record)
    try:
        one = to_crs(frame, 4326, n_jobs=4)
        datadir.append_data_dir(str(tmp_path))
        two = to_crs(frame, 4326, n_jobs=4)
        assert one.geometry.to_wkb().equals(two.geometry.to_wkb())
        assert selected == [threading.get_ident()] * 2
    finally:
        datadir.set_data_dir(original)
    monkeypatch.setattr(api, "transform_polygons", reject)
    path = grid(tmp_path / "shift.ct2", 1)
    obj = gpd.GeoSeries([box(9, 48, 10, 50)] * 12, crs=bound(path.as_posix()))
    assert to_crs(obj, 4326, n_jobs=4).to_wkb().equals(to_crs(obj, 4326).to_wkb())


def test_pipeline_creation_failure_replays_serial(monkeypatch):
    frame = layer()
    frame.iloc[52, 1] = narrow()
    expected = to_crs(frame, 4326, repair_method="iterative")
    seen = []

    def failed(*args):
        seen.append(True)
        raise ProjError("pipeline unavailable")

    monkeypatch.setattr(Transformer, "from_pipeline", failed)
    actual = to_crs(frame, 4326, n_jobs=4, repair_method="iterative")
    assert seen and actual.geometry.to_wkb().equals(expected.geometry.to_wkb())
