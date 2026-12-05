import os
import struct
import subprocess
import sys

import numpy as np
import pytest

import geopandas as gpd
import shapely
from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from shapely import (
    GeometryCollection,
    LinearRing,
    LineString,
    MultiPolygon,
    Point,
    Polygon,
)

from geopandas_reproject import _lattice, _worker, api, to_crs
from geopandas_reproject._grids import worker_crs_definition


@pytest.fixture(params=[(1, "threads"), (2, "threads"), (2, "processes")])
def workers(request, exercise_workers):
    jobs, backend = request.param
    return dict(n_jobs=jobs, backend=backend)


def test_dateline_repair_preserves_local_edges(workers):
    src = CRS("+proj=tmerc +lat_0=0 +lon_0=180 +datum=WGS84 +units=m +type=crs")
    polygon = Polygon(
        [
            (6.377179773104521e-6, 10000.000000000016),
            (6.377181592093925e-6, 10000.000000000015),
            (-9.999993622820227, 10000.100000000017),
        ]
    )
    line = LineString([(6.3771e-6, 0), (6.3772e-6, 0)])
    source = gpd.GeoSeries([polygon, line], crs=src)
    raw = source.to_crs(4326)
    assert not raw.is_valid.any()
    out = to_crs(source, 4326, repair_method="iterative", **workers)
    assert out.to_wkb().equals(to_crs(source, 4326, repair_method="iterative").to_wkb())
    assert out.is_valid.all() and to_crs(out, src, **workers).is_valid.all()
    for original, fixed in zip(raw, out):
        a, b = map(shapely.get_coordinates, (original, fixed))
        assert np.ptp(b[:, 0]) < 0.001
        assert np.max(out.crs.get_geod().inv(*a.T, *b.T)[2]) <= 1e-6


def test_independent_multipolygon_member_keeps_wkb(workers):
    bad = Polygon([(0, 0), (1e-10, 0), (0, 1e-10)])
    healthy = Polygon([(1, 0), (2, 0), (2, 2), (1, 2), (1, 1e-9)])
    source = gpd.GeoSeries(
        [MultiPolygon([bad, healthy]), MultiPolygon([healthy, bad])], crs=6677
    )
    raw = source.to_crs(4326)
    out = to_crs(source, 4326, repair_method="iterative", **workers)
    assert out.is_valid.all() and out.to_crs(6677).is_valid.all()
    for row, kept in [(0, 1), (1, 0)]:
        assert raw.iat[row].geoms[kept].is_valid and not raw.iat[row].is_valid
        assert out.iat[row].geoms[kept].wkb == raw.iat[row].geoms[kept].wkb
    assert out.to_wkb().equals(to_crs(source, 4326, repair_method="iterative").to_wkb())


def test_mixed_polygon_ring_dimensions(workers):
    outer = [(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]
    hole = [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]
    p = Polygon(outer, [[(*pt, 4) for pt in hole]])
    q = Polygon([(*pt, 7) for pt in outer], [hole])
    nested = GeometryCollection(
        [Point(5, 6, 7), GeometryCollection([MultiPolygon([p])])]
    )
    source = gpd.GeoSeries([p, q, nested], crs=6677)
    out = to_crs(source, 4326, **workers)
    fwd = Transformer.from_crs(6677, 4326, always_xy=True)
    assert out.is_valid.all()
    assert out.to_wkb().equals(to_crs(source, 4326).to_wkb())
    for original, fixed in [
        (p, out.iat[0]),
        (q, out.iat[1]),
        (p, out.iat[2].geoms[1].geoms[0].geoms[0]),
    ]:
        for before, after in zip(shapely.get_rings(original), shapely.get_rings(fixed)):
            assert before.has_z == after.has_z
            np.testing.assert_array_equal(
                after.coords,
                np.column_stack(fwd.transform(*np.asarray(before.coords).T)),
            )


def test_joint_repair_of_touching_parts_excludes_distant_polygon(workers):
    src = CRS(3857)
    dst = CRS(
        "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +x_0=10000 +y_0=10000 "
        "+units=m +type=crs"
    )
    kept = Polygon([(3, 0), (4, 0), (4, 1), (3, 1), (3, 1e-9)])
    left = shapely.box(0, 0, 1, 1)
    right = shapely.box(1 + 1e-13, 0, 2, 1)
    layer = gpd.GeoSeries([MultiPolygon([left, kept, right])] * 2, crs=src)
    raw = layer.to_crs(dst)
    assert layer.is_valid.all() and not raw.is_valid.any()
    assert all(p.is_valid for p in raw.iat[0].geoms)
    out = to_crs(layer, dst, repair_method="iterative", **workers)
    assert out.is_valid.all() and out.to_crs(src).is_valid.all()
    assert out.iat[0].geoms[1].wkb == raw.iat[0].geoms[1].wkb
    assert out.to_wkb().equals(to_crs(layer, dst, repair_method="iterative").to_wkb())


def test_homogeneous_multipart_batch(workers):
    shapes = [
        shapely.multilinestrings(
            [LineString([(0, 0), (1, 1)]), LineString([(2, 2), (3, 3)])]
        ),
        shapely.multipoints([Point(0, 0, 5), Point(1, 1, 10)]),
    ]
    source = gpd.GeoSeries(shapes * 4, crs=6677)
    assert to_crs(source, 4326, **workers).to_wkb().equals(source.to_crs(4326).to_wkb())


def test_uniform_serial_multipart_uses_bulk_projection(monkeypatch):
    shapes = [
        shapely.multilinestrings([LineString([(0, 0), (1, 1)])]),
        shapely.multipoints([Point(0, 0, 3), Point(1, 1, 4)]),
    ]
    source = gpd.GeoSeries(shapes * 100, crs=6677)
    expected = source.to_crs(4326)

    def unexpected(*args, **kwargs):
        pytest.fail("homogeneous rows were decomposed before ordinary projection")

    monkeypatch.setattr(shapely, "get_parts", unexpected)
    monkeypatch.setattr(_worker, "_project_parts", unexpected)
    assert to_crs(source, 4326).to_wkb().equals(expected.to_wkb())


def test_uniform_multipoint_reuses_coordinates_for_validation(
    monkeypatch, exercise_workers
):
    source = gpd.GeoSeries(
        [shapely.multipoints([Point(1, 2, 9), Point(1, 2, 9)])] * 8, crs=6677
    )
    original = source.to_wkb()
    expected = source.to_crs(4326).to_wkb()

    def unexpected(*args, **kwargs):
        pytest.fail(
            "finite homogeneous points reached separate validation or projection"
        )

    monkeypatch.setattr(api, "check_point_inputs", unexpected)
    monkeypatch.setattr(_worker, "check_point_inputs", unexpected)
    monkeypatch.setattr(_worker, "_project", unexpected)
    for jobs in (1, 2):
        assert to_crs(source, 4326, n_jobs=jobs).to_wkb().equals(expected)
        assert source.to_wkb().equals(original)


@pytest.mark.parametrize(
    ("geom", "target", "source_crs"),
    [
        (shapely.box(-2, -1, 3, 4), 3857, 4326),
        (LineString([(12, 30, 1), (13, 31, 2)]), 4978, 4979),
        (shapely.multipoints([Point(12, 30, 1), Point(13, 31, 2)]), 4978, 4979),
        (Point(12, 30), 3857, 4326),
    ],
)
def test_writeback_preserves_shared_inputs(workers, geom, target, source_crs):
    source = gpd.GeoSeries([geom] * 4, crs=source_crs, index=["dup"] * 4)
    frame = gpd.GeoDataFrame({"original": source}, geometry=source)
    active_input = frame.geometry.array
    before = source.to_wkb()
    expected = source.to_crs(target).to_wkb()
    assert not expected.equals(before)
    for inplace in (False, True):
        out = to_crs(frame, target, inplace=inplace, **workers)
        if inplace:
            assert out is None
            out = frame
        else:
            assert frame.geometry.to_wkb().equals(before) and frame.crs == source.crs
        assert out.geometry.to_wkb().equals(expected)
        assert out.original.to_wkb().equals(before) and out.original.crs == source.crs
        assert source.to_wkb().equals(before) and source.crs.to_epsg() == source_crs
        np.testing.assert_array_equal(shapely.to_wkb(active_input), before.to_numpy())


def test_points_return_extracted_buffer(monkeypatch):
    transform = shapely.transform
    seen = []

    def checked_transform(data, project, **kwargs):
        def check(xy):
            result = project(xy)
            seen.append(result is xy)
            return result

        return transform(data, check, **kwargs)

    original = gpd.GeoSeries([Point(3, 4, 5)] * 3, crs=4326)
    expected = original.to_crs(3857).to_wkb()
    monkeypatch.setattr(shapely, "transform", checked_transform)
    assert to_crs(original, 3857).to_wkb().equals(expected)
    assert seen == [True]


def test_polygon_rebuilds_from_extracted_buffer(monkeypatch):
    captured = []
    reused = []
    extract = shapely.get_coordinates
    rebuild = shapely.from_ragged_array

    def extract_buffer(*args, **kwargs):
        xy = extract(*args, **kwargs)
        captured.append(xy)
        return xy

    def check_buffer(geometry, coordinates, *args, **kwargs):
        reused.append(coordinates is captured.pop())
        return rebuild(geometry, coordinates, *args, **kwargs)

    original = gpd.GeoSeries([shapely.box(-2, -1, 3, 4)] * 3, crs=4326)
    expected = original.to_crs(3857).to_wkb()
    monkeypatch.setattr(shapely, "get_coordinates", extract_buffer)
    monkeypatch.setattr(shapely, "from_ragged_array", check_buffer)
    assert to_crs(original, 3857).to_wkb().equals(expected)
    assert reused == [True] and not captured


def test_uniform_points_error_order(workers):
    outside = shapely.multipoints([Point(0, 0), Point(0, 100)])
    nan = shapely.multipoints([Point(float("nan"), float("nan"))])
    frame = gpd.GeoDataFrame(
        geometry=[shapely.multipoints([Point(1, 1)]), outside, nan],
        index=["x", "x", "x"],
        crs=4326,
    )
    original = frame.geometry.to_wkb()
    with pytest.raises(ValueError) as err:
        to_crs(frame, 3857, inplace=True, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 'x'): part[1]: non-finite projected XY"
    )
    assert frame.crs.to_epsg() == 4326 and not frame.geometry.iat[2].is_valid
    assert frame.geometry.to_wkb().equals(original)


@pytest.mark.filterwarnings("error::DeprecationWarning")
@pytest.mark.parametrize("copies", [1, 2], ids=["four-rows", "eight-rows"])
@pytest.mark.parametrize("src,dst,z", [(4326, 3857, ()), (4979, 4978, (3.0,))])
def test_single_vertex_multipoints_with_strict_warnings(
    workers, monkeypatch, src, dst, z, copies
):
    # Spawn starts a fresh interpreter and does not inherit pytest's filter.
    monkeypatch.setenv("PYTHONWARNINGS", "error::DeprecationWarning")
    # Two workers receive four chunks. Exercise both one and two vertices
    # per chunk with the same coordinate sequence and first failing row.
    parts = [Point(i, i + 1, *z) for i in range(4)] * copies
    frame = gpd.GeoDataFrame(
        geometry=[shapely.multipoints([p]) for p in parts],
        index=["dup"] * len(parts),
        crs=src,
    )
    original = frame.geometry.to_wkb()
    expected = frame.to_crs(dst).geometry.to_wkb()
    out = to_crs(frame, dst, **workers)
    assert out.geometry.to_wkb().equals(expected)
    single = to_crs(frame.iloc[2:3], dst, repair_method="iterative", **workers)
    assert single.geometry.to_wkb().equals(expected.iloc[2:3])
    assert frame.geometry.to_wkb().equals(original)

    frame.iat[2, 0] = shapely.multipoints([Point(1, 100, *z)])
    before_failure = frame.geometry.to_wkb()
    with pytest.raises(ValueError) as err:
        to_crs(frame, dst, inplace=True, **workers)
    assert type(err.value) is ValueError
    assert str(err.value) == (
        "Geometry at position 2 (index 'dup'): part[0]: non-finite projected XY"
    )
    assert frame.crs.to_epsg() == src and frame.geometry.to_wkb().equals(before_failure)


def test_multipoint_height_overflow_projects_finite_sibling_once(workers):
    def multipoints(height, large_height):
        first, second = Point(1, 2, height), Point(20, 30, large_height)
        both = shapely.multipoints([first, second])
        return [shapely.multipoints([first]), shapely.multipoints([second]), both, both]

    origin = "+proj=longlat +datum=WGS84 +vunits=km +type=crs"
    target = "+proj=longlat +datum=WGS84 +vunits=m +type=crs"
    source = gpd.GeoSeries(multipoints(3, 1e308), crs=origin)
    original = source.to_wkb()
    expected = shapely.to_wkb(multipoints(3000, np.inf))
    out = to_crs(source, target, **workers)
    np.testing.assert_array_equal(out.to_wkb().to_numpy(), expected)
    assert source.to_wkb().equals(original)


@pytest.mark.parametrize("method", [None, "iterative"])
def test_missing_grid_and_invalid_multipoint_error_order(workers, method):
    src = CRS("+proj=longlat +ellps=GRS80 +nadgrids=missing-review-grid.gsb +type=crs")
    nan = Point(float("nan"), float("nan"))
    broken = shapely.multipoints([Point(1, 2), nan])
    valid = Point(1, 2)
    with pytest.raises(ProjError) as setup_error:
        Transformer.from_crs(src, 4326, always_xy=True)
    for rows in ([broken, valid, valid], [valid, valid, broken]):
        frame = gpd.GeoDataFrame(geometry=rows, index=["dup"] * 3, crs=src)
        original = frame.geometry.to_wkb()
        if rows[0] is broken:
            error_type = ValueError
            message = (
                "Geometry at position 0 (index 'dup'): part[1]: invalid input Point: "
                + shapely.is_valid_reason(nan)
            )
        else:
            error_type = ProjError
            message = str(setup_error.value)
        with pytest.raises(error_type) as err:
            to_crs(frame, 4326, inplace=True, repair_method=method, **workers)
        assert type(err.value) is error_type and str(err.value) == message
        assert frame.crs == src and frame.geometry.to_wkb().equals(original)


def test_sparse_edge_queries_preserve_tree_order_and_distances(monkeypatch):
    xy = np.array([[0, 0], [1, 1e-10], [2, 0], [3, 5], [4, 5 + 1e-10], [5, 5]])
    edges = np.array([[3, 5], [0, 2]])
    radius = 3e-9
    low = np.nextafter(xy - radius, -np.inf)
    high = np.nextafter(xy + radius, np.inf)
    pairs = _lattice._sparse_edge_pairs(xy, edges, low, high, radius)
    np.testing.assert_array_equal(pairs, [[1, 4], [1, 0]])
    assert _lattice._sparse_edge_pairs(xy, edges[[0, 0]], low, high, radius) is None
    # Closely spaced X or a dense projected edge span goes through the tree.
    assert _lattice._sparse_edge_pairs(xy, edges, xy - 2, xy + 2, 2) is None
    dense = np.tile([[0, 5]], (20, 1))
    assert _lattice._sparse_edge_pairs(xy, dense, low, high, radius) is None
    args = (xy, edges, radius / 3, xy, np.ones(2))
    sparse = _lattice._constraints(*args)
    monkeypatch.setattr(_lattice, "_sparse_edge_pairs", lambda *a: None)
    reference = _lattice._constraints(*args)
    assert len(sparse) == len(reference) == 2
    for a, b in zip(sparse, reference, strict=True):
        for value, expected in zip(a, b, strict=True):
            np.testing.assert_array_equal(value, expected)


def test_sparse_span_overflow_falls_back_before_allocation(monkeypatch):
    # On NumPy 1.x on Windows, the default int32 sum would wrap below zero.
    xy = np.column_stack([np.arange(65_537, dtype=float), np.zeros(65_537)])
    edges = np.tile(np.array([[0, 65_536]], dtype=np.int32), (32_769, 1))
    radius = 0.25
    low, high = xy - radius, xy + radius

    def reject(*args, **kwargs):
        pytest.fail("dense spans must fall back before allocating candidate pairs")

    monkeypatch.setattr(np, "repeat", reject)
    assert _lattice._sparse_edge_pairs(xy, edges, low, high, radius) is None


def test_sparse_edge_queries_at_distance_boundary():
    radius = 0.125
    # Each triangle contributes a vertex just inside, on, or just outside
    # its opposite edge's search distance. Reverse the input edge ordering.
    distances = np.resize(
        [np.nextafter(radius, 0), radius, np.nextafter(radius, np.inf)], 64
    )
    x = np.arange(len(distances) * 3, dtype=float)
    y = np.zeros_like(x)
    y[1::3] = distances
    xy = np.column_stack([x - 96, y])
    edges = np.column_stack([np.arange(0, len(x), 3), np.arange(2, len(x), 3)])[::-1]
    low = np.nextafter(xy - radius, -np.inf)
    high = np.nextafter(xy + radius, np.inf)
    sparse = _lattice._sparse_edge_pairs(xy, edges, low, high, radius)
    assert sparse is not None
    tree = _lattice._nearby_pairs(
        shapely.points(xy),
        shapely.linestrings(xy[edges]),
        shapely.linestrings(np.stack([low, high], axis=1)),
        radius,
        edges,
    )
    assert list(zip(*sparse)) == list(tree)


def test_sparse_ranges_skip_only_incident_endpoints():
    xy = np.array([[0, 0], [1, 0], [2, 0], [5, 5]], dtype=float)
    edges = np.array([[1, 1], [0, 1], [2, 0], [3, 2]])
    low, high = xy - 0.125, xy + 0.125
    result = _lattice._sparse_edge_pairs(xy, edges, low, high, 0.125)
    np.testing.assert_array_equal(result, [[1], [2]])
    low[1, 0] = xy[0, 0]
    assert _lattice._sparse_edge_pairs(xy, edges, low, high, 0.125) is None


def test_one_sided_rounded_x_envelope_keeps_ordered_constraints():
    width = 0.125
    radius = 3 * width
    xy = np.column_stack(
        (
            [-4 * radius, -radius, np.spacing(radius) / 8, 4 * radius, 8 * radius],
            [0, 1 / 16, -1 / 32, 0, 1],
        )
    )
    edges = np.array([[3, 0]])
    low = np.nextafter(xy - radius, -np.inf)
    high = np.nextafter(xy + radius, np.inf)
    assert (high[:-1, 0] < xy[1:, 0]).all() and low[2, 0] <= xy[1, 0]
    assert _lattice._sparse_edge_pairs(xy, edges, low, high, radius) is None

    # Vertices 1 and 2 face opposite sides of the horizontal edge from 3 to 0.
    rows = _lattice._constraints(xy, edges, width, xy, np.ones(2))
    expected = [(1, 3, 0, 0.625, [0, 1], 1 / 16), (2, 3, 0, 0.5, [0, -1], 1 / 32)]
    for row, reference in zip(rows, expected, strict=True):
        for actual, value in zip(row, reference, strict=True):
            np.testing.assert_array_equal(actual, value)


def test_simple_shell_projection_with_variable_ring_lengths(workers):
    triangle = Polygon([(0, 0), (1, 1), (2, 0)])
    repeated = Polygon([(0, 0), (2, 0), (2, 1), (2, 1), (0, 1)])
    square = shapely.set_srid(shapely.box(0, 0, 2, 2), 6677)
    holes = Polygon(square.exterior, [shapely.box(0.2, 0.2, 0.6, 0.6).exterior])
    for parts in ([triangle, repeated, square, Polygon(), None], [holes, triangle]):
        source = gpd.GeoSeries(parts * 2, crs=6677)
        original = shapely.to_wkb(source.array, include_srid=True)
        expected = shapely.to_wkb(source.to_crs(4326).array, include_srid=True)
        for method in (None, "iterative"):
            result = to_crs(source, 4326, repair_method=method, **workers)
            np.testing.assert_array_equal(
                shapely.to_wkb(result.array, include_srid=True), expected
            )
            np.testing.assert_array_equal(
                shapely.to_wkb(source.array, include_srid=True), original
            )


def test_three_coordinate_shell_preserves_vertices_and_validation(workers):
    short = shapely.from_wkt("POLYGON ((0 0, 1 0, 0 0))")
    shell = shapely.box(0, 0, 3, 3)
    hole = Polygon(shell.exterior, [shapely.box(1, 1, 2, 2).exterior])
    for sibling in (shell, hole):
        source = gpd.GeoSeries([short, sibling], index=["dup", "dup"], crs=4326)
        expected = source.to_crs(3857)
        vertices = list(expected.iat[0].exterior.coords)
        assert len(vertices) == 3 and vertices[0] == vertices[-1]
        actual = to_crs(source, 3857, **workers)
        assert list(actual.iat[0].exterior.coords) == vertices
        assert actual.to_wkb().equals(expected.to_wkb())
        with pytest.raises(ValueError) as err:
            to_crs(source, 3857, repair_method="iterative", **workers)
        assert str(err.value) == (
            "Geometry at position 0 (index 'dup'): invalid input Polygon: "
            + shapely.is_valid_reason(short)
        )


def test_short_mixed_dimension_boundaries(workers):
    short = shapely.from_wkt("POLYGON ((0 0, 1 0, 0 0))").exterior
    short_z = shapely.from_wkt("POLYGON Z ((0 0 3, 1 0 4, 0 0 3))").exterior
    outer = shapely.box(-2, -2, 2, 2).exterior
    outer_z = shapely.force_3d(outer, 5)
    polygons = [
        shapely.polygons(shell, holes=[hole])
        for shell, hole in (
            (short, outer_z),
            (short_z, outer),
            (outer, short_z),
            (outer_z, short),
        )
    ]
    nested = [GeometryCollection([MultiPolygon([p])]) for p in polygons]
    source = gpd.GeoSeries(polygons + nested, crs=4326)
    transform = Transformer.from_crs(4326, 3857, always_xy=True)
    result = to_crs(source, 3857, **workers)
    for i, geom in enumerate(result):
        if i >= len(polygons):
            geom = geom.geoms[0].geoms[0]
        before = shapely.get_rings(polygons[i % len(polygons)])
        for ring, projected in zip(before, shapely.get_rings(geom), strict=True):
            expected = np.column_stack(transform.transform(*np.asarray(ring.coords).T))
            np.testing.assert_array_equal(projected.coords, expected)


def test_relative_grid_after_directory_change(tmp_path, monkeypatch, workers):
    # CTABLE V2 with a constant shift at all four nodes of a 2-by-2 grid.
    available = tmp_path / "with grid"
    available.mkdir()
    grid = available / "shift.ct2"
    header = struct.pack("<96s4d2i24x", b"CTABLE V2", 0, 0, 1, 1, 2, 2)
    grid.write_bytes(header + struct.pack("<2f", 1e-5, 2e-5) * 4)
    other = tmp_path / "without grid"
    other.mkdir()
    monkeypatch.chdir(available)
    src = CRS("+proj=longlat +ellps=bessel +nadgrids=./shift.ct2 +type=crs")
    point = Point(10, 51)
    valid = gpd.GeoSeries([point] * 3, crs=src)
    expected = Transformer.from_crs(src, 4326, always_xy=True).transform(10, 51)
    assert expected != (10, 51)
    for mode in ({}, workers):
        projected = to_crs(valid, 4326, **mode)
        np.testing.assert_array_equal(
            shapely.get_coordinates(projected), [expected] * 3
        )
    monkeypatch.chdir(other)
    definition = src.to_json_dict()
    definition["transformation"]["parameters"][0]["value"] = (
        other / grid.name
    ).as_posix()
    missing = CRS.from_json_dict(definition)
    with pytest.raises(ProjError) as setup:
        Transformer.from_crs(missing, 4326, always_xy=True)
    nan = Point(np.nan, np.nan)
    bad = shapely.multipoints([point, nan])
    for rows in ([bad, point, point], [point, point, bad]):
        frame = gpd.GeoDataFrame(geometry=rows, index=["dup"] * 3, crs=src)
        original = frame.geometry.to_wkb()
        for method in (None, "iterative"):
            kind = ValueError if rows[0] is bad else ProjError
            with pytest.raises(kind) as err:
                to_crs(frame, 4326, inplace=True, repair_method=method, **workers)
            assert type(err.value) is kind
            assert str(err.value) == (
                "Geometry at position 0 (index 'dup'): part[1]: invalid input Point: "
                + shapely.is_valid_reason(nan)
                if rows[0] is bad
                else str(setup.value)
            )
            assert frame.crs == src and frame.geometry.to_wkb().equals(original)


def test_geos_projection_failure_keeps_first_row_and_member(workers):
    point = Point(0, 0, 0)
    bad = shapely.multipoints([point, Point(2, 100, 0)])
    short = shapely.from_wkt("POLYGON Z ((0 0 5, 1 1 1, 0 0 6))")
    mixed = GeometryCollection([short, Point(0, 0)])
    fwd = Transformer.from_crs(4979, 4978, always_xy=True)
    projected = np.column_stack(fwd.transform(*np.asarray(short.exterior.coords).T))
    with pytest.raises(shapely.errors.GEOSException) as native:
        shapely.set_coordinates(short, projected)
    for rows, detail in [
        ([bad, mixed], "part[1]: non-finite projected XY"),
        ([mixed, bad], f"part[0]: {native.value}"),
        (
            [GeometryCollection([bad, mixed]), point],
            "part[0]: part[1]: non-finite projected XY",
        ),
    ]:
        frame = gpd.GeoDataFrame(geometry=[point, *rows], index=["x"] * 3, crs=4979)
        original = frame.geometry.to_wkb()
        with pytest.raises(ValueError) as err:
            to_crs(frame, 4978, inplace=True, **workers)
        assert type(err.value) is ValueError
        assert str(err.value) == f"Geometry at position 1 (index 'x'): {detail}"
        assert frame.crs.to_epsg() == 4979 and original.equals(frame.geometry.to_wkb())


def test_relative_grid_list_preserves_search_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    crs = CRS(
        "+proj=longlat +ellps=bessel +nadgrids=@./grid.ct2,@other.gsb,null +type=crs"
    )
    for definition in (crs, CRS(crs.to_wkt()), CRS(crs.to_json())):
        bound = CRS(worker_crs_definition(definition)).to_json_dict()
        value = bound["transformation"]["parameters"][0]["value"]
        assert value == f"@{(tmp_path / 'grid.ct2').as_posix()},@other.gsb,null"


@pytest.mark.parametrize("path", ["part[x]", "part[-1]", "part[10]"])
def test_unavailable_diagnostic_part_preserves_error(monkeypatch, path):
    def fail(*args):
        raise _worker.FeatureError(0, f"{path}: source error")

    monkeypatch.setattr(api, "transform_chunk", fail)
    layer = gpd.GeoSeries([GeometryCollection([Point(1, 2)])], crs=4326)
    with pytest.raises(ValueError) as err:
        to_crs(layer, 3857)
    assert type(err.value) is ValueError
    assert str(err.value) == f"Geometry at position 0 (index 0): {path}: source error"


def test_ring_validation_diagnostic_uses_original_type(workers):
    ring = LinearRing([(0, 0, 3), (0, 1, 3), (1, 1, 3), (0, 0, 3)])
    for bad, detail in [
        (ring, "LinearRing at position 1 (index 1): "),
        (
            GeometryCollection([ring]),
            "Geometry at position 1 (index 1): part[0]: LinearRing: ",
        ),
    ]:
        layer = gpd.GeoSeries([Point(0, 0), bad], crs=4326)
        with pytest.raises(ValueError) as err:
            to_crs(layer, 3857, repair_method="iterative", **workers)
        assert type(err.value) is ValueError
        assert (
            str(err.value) == detail + "expected a 2D input LinearRing: Z/M coordinates"
        )


def test_grid_settings_checked_on_cache_hit(monkeypatch, exercise_workers):
    config = _worker.grid_config()
    _worker._transformers("EPSG:4326", "EPSG:3857", config, None)
    changed = (config[0], config[1] + "-changed", config[2])
    monkeypatch.setattr(_worker, "grid_config", lambda: changed)
    with pytest.raises(_worker.UserGridMismatch):
        _worker._transformers("EPSG:4326", "EPSG:3857", config, None)
    with pytest.raises(ValueError) as err:
        to_crs(gpd.GeoSeries([Point(1, 2)], crs=4326), 3857)
    assert type(err.value) is ValueError
    assert str(err.value) == "PROJ user grid directory changed during the call"
    frame = gpd.GeoDataFrame(geometry=[Point(1, 2)] * 3, crs=4326)
    original = frame.geometry.to_wkb()
    with pytest.warns(RuntimeWarning, match="Attempting") as caught:
        with pytest.raises(ValueError) as retry:
            to_crs(frame, 3857, n_jobs=2, inplace=True)
    assert len(caught) == 1
    assert type(retry.value) is ValueError and str(retry.value) == str(err.value)
    assert frame.crs.to_epsg() == 4326 and frame.geometry.to_wkb().equals(original)


def test_polar_source_scale(workers):
    dst = CRS(
        "+proj=stere +lat_0=90 +lat_ts=90 +lon_0=0 +x_0=1000000 +y_0=1000000 "
        "+datum=WGS84 +units=m +type=crs"
    )
    line = LineString([(0, 89.999999), (1e-10, 89.999999)])
    source = gpd.GeoSeries([line, line], crs=4326)
    normal = source.to_crs(dst)
    assert not normal.is_valid.any()
    out = to_crs(source, dst, repair_method="iterative", **workers)
    assert out.is_valid.all() and out.to_crs(4326).is_valid.all()
    assert out.to_wkb().equals(to_crs(source, dst, repair_method="iterative").to_wkb())
    shift = shapely.get_coordinates(out) - shapely.get_coordinates(normal)
    assert 0 < np.linalg.norm(shift, axis=1).max() <= 1e-6


def test_projection_path_precedes_later_nan_point(workers):
    bad = GeometryCollection([Point(0, 0), GeometryCollection([Point(0, 100)])])
    for last in [Point(), Point(float("nan"), float("nan"))]:
        frame = gpd.GeoDataFrame(
            geometry=[Point(1, 1), bad, last], index=["a", "b", "c"], crs=4326
        )
        with pytest.raises(ValueError) as err:
            to_crs(frame, 3857, repair_method="iterative", inplace=True, **workers)
        assert str(err.value) == (
            "Geometry at position 1 (index 'b'): part[1]: part[0]: "
            "non-finite projected XY"
        )
        assert (
            frame.crs.to_epsg() == 4326
            and frame.geometry.iat[2].is_empty == last.is_empty
        )


def test_nested_ring_error_names_original_type(workers):
    ring = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
    row = GeometryCollection([Point(0, 0), shapely.multilinestrings([ring])])
    source = gpd.GeoSeries([Point(), row], index=["a", "b"], crs=6677)
    with pytest.raises(ValueError) as err:
        to_crs(source, 4326, repair_method="iterative", max_shift_m=0, **workers)
    assert str(err.value) == (
        "Geometry at position 1 (index 'b'): part[1]: part[0]: LinearRing: "
        "repair requires a positive max_shift_m"
    )


def test_large_sparse_and_dense_tree_queries(monkeypatch):
    real_tree = shapely.STRtree
    query_sizes = []

    class RecordingTree:
        def __init__(self, objects):
            self.tree = real_tree(objects)

        def query(self, queries):
            result = self.tree.query(queries)
            query_sizes.append(result.shape[-1])
            return result

    monkeypatch.setattr(shapely, "STRtree", RecordingTree)
    points = shapely.points(np.arange(20000), np.zeros(20000))
    assert not list(_lattice._nearby_pairs(points, points, points, 0))
    assert len(query_sizes) < 100
    query_sizes.clear()
    # Dense envelopes, disjoint points. Exact filtering should discard every pair.
    points = points[:1100]
    windows = np.full(len(points), shapely.box(-1, -1, 2000, 1))
    assert not list(_lattice._nearby_pairs(points, points, windows, 0))
    assert max(query_sizes) <= 500_000


def test_spawn_user_grid_directory(tmp_path):
    # pyproj caches the effective writable directory at import time.
    code = """
import os, warnings
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import geopandas as gpd
from shapely import Point
from pyproj import datadir
from geopandas_reproject import api, to_crs
from geopandas_reproject._worker import grid_config
api._SERIAL_COORDINATE_LIMIT = -1  # Exercise a real child with a different user grid.
source = gpd.GeoSeries([Point(1, 2), Point(2, 3)], crs=4326)
expected = to_crs(source, 3857)
parent = grid_config()[1]
for changed in (False, True):
    if changed:
        os.environ["PROJ_USER_WRITABLE_DIRECTORY"] = os.environ["TEST_CHILD_DIR"]
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
        child = pool.submit(grid_config).result()[1]
    assert (child != parent) == changed
    with warnings.catch_warnings(record=True) as messages:
        warnings.simplefilter("always")
        got = to_crs(source, 3857, n_jobs=2, backend="processes")
    assert got.to_wkb().equals(expected.to_wkb())
    assert any("user grid directory" in str(m.message) for m in messages) == (
        child != parent and not hasattr(datadir, "set_user_data_dir")
    )
"""
    env = {
        **os.environ,
        "PROJ_USER_WRITABLE_DIRECTORY": str(tmp_path / "parent"),
        "TEST_CHILD_DIR": str(tmp_path / "child"),
    }
    for name in ("parent", "child"):
        (tmp_path / name).mkdir()
    subprocess.run([sys.executable, "-c", code], env=env, check=True, timeout=90)
