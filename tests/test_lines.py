"""Exercise collapsed line repair through the public reprojection interface."""

import numpy as np
import pytest
from test_api import geopandas_reference, narrow

import geopandas as gpd
import shapely
from pyproj import Geod, Transformer
from shapely.geometry import (
    GeometryCollection,
    LinearRing,
    LineString,
    MultiLineString,
    Point,
    Polygon,
)

from geopandas_reproject import to_crs

pytestmark = pytest.mark.usefixtures("exercise_workers")


def tiny_line():
    """Return distinct source XYs which round to one longitude at the origin."""
    return LineString([(0, 0), (1e-10, 0)])


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (4, "threads"), (2, "processes")]
)
def test_recursive_line_repair(jobs, backend):
    short = tiny_line()
    repeated = LineString([(0, 0), (1e-10, 0), (1e-10, 0), (0, 0)])
    good = LineString([(20, 20), (30, 30)])
    multi = shapely.multilinestrings([good, LineString(), short])
    collection = GeometryCollection(
        [GeometryCollection([multi, narrow()]), Point(2, 3)]
    )
    series = gpd.GeoSeries([short, repeated, multi, collection, good, None], crs=6677)
    ordinary = series.to_crs(4326)
    assert series.dropna().is_valid.all() and not ordinary.iloc[:4].is_valid.any()
    out = to_crs(series, 4326, n_jobs=jobs, backend=backend, repair_method="iterative")
    assert out.dropna().is_valid.all() and out.to_crs(6677).dropna().is_valid.all()
    assert out.to_wkb().equals(to_crs(series, 4326, repair_method="iterative").to_wkb())
    separate = out.iloc[0]
    xy = shapely.get_coordinates(separate)
    assert xy[0, 0] < xy[1, 0]
    delta = Geod(ellps="WGS84").inv(
        *shapely.get_coordinates(ordinary.iloc[0]).T, *xy.T
    )[2]
    assert 0 < np.max(delta) <= 1e-6
    seq = shapely.get_coordinates(out.iloc[1])
    assert len(seq) == 4 and not np.array_equal(seq[0], seq[1])
    np.testing.assert_array_equal(seq[[0, 1]], seq[[3, 2]])
    assert out.iloc[2].geoms[0].wkb == ordinary.iloc[4].wkb
    assert out.iloc[2].geoms[1].is_empty and out.iloc[2].geoms[2].wkb == separate.wkb
    inner, point = out.iloc[3].geoms
    assert inner.geoms[0].wkb == out.iloc[2].wkb and inner.geoms[1].is_valid
    assert point.wkb == ordinary.iloc[3].geoms[1].wkb
    assert out.iloc[4:].to_wkb().equals(ordinary.iloc[4:].to_wkb())


def test_valid_crossing_and_partially_collapsed_line():
    crossing = LineString([(0, 0), (1, 1), (0, 1), (1, 0)])
    partial = LineString([(0, 0), (1e-10, 0), (4, 0)])
    series = gpd.GeoSeries(
        [crossing, partial, MultiLineString([crossing, partial])], crs=6677
    )
    ordinary = series.to_crs(4326)
    assert ordinary.is_valid.all() and not ordinary.iloc[0].is_simple
    assert ordinary.iloc[1].coords[0] == ordinary.iloc[1].coords[1]
    assert (
        to_crs(series, 4326, repair_method="iterative")
        .to_wkb()
        .equals(ordinary.to_wkb())
    )


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_ring_endpoints_after_repair_and_inverse(jobs, backend):
    triangle = LineString([(0, 0), (1e-10, 0), (0, 1e-10), (0, 0)])
    polygon = Polygon([(-1, -1), (1, -1), (1, 1), (-1, 1)], holes=[triangle.coords])
    source = gpd.GeoSeries([triangle, polygon], crs=6677)
    assert triangle.is_ring and source.is_valid.all()
    assert not source.to_crs(4326).is_valid.any()

    repaired = to_crs(
        source, 4326, repair_method="iterative", n_jobs=jobs, backend=backend
    )
    for result in (repaired, repaired.to_crs(source.crs)):
        assert result.is_valid.all()
        line, area = result
        (hole,) = area.interiors
        for ring in (line, area.exterior, hole):
            assert ring.coords[0] == ring.coords[-1]
            assert ring.is_ring


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_standalone_linearring_round_trip(jobs, backend):
    # One ring collapses to a point; the other's nonadjacent edges intersect.
    tiny = LinearRing([(0, 0), (1e-10, 0), (1e-10, 0), (0, 1e-10), (0, 0)])
    notch = narrow().exterior
    ordinary_ring = LinearRing([(0, 0), (3, 0), (0, 2), (0, 0)])
    source = gpd.GeoSeries(
        [
            tiny,
            notch,
            ordinary_ring,
            LineString(ordinary_ring),
            Polygon(ordinary_ring),
            LinearRing(),
            None,
        ],
        index=[0, 0, 1, 1, 1, 2, 2],
        crs=6677,
    )
    options = dict(n_jobs=jobs, backend=backend)
    ordinary = source.to_crs(4326)
    assert source.dropna().is_valid.all() and not ordinary.iloc[:2].is_valid.any()
    raw = to_crs(source, 4326, **options)
    assert raw.geom_type.equals(ordinary.geom_type)
    assert raw.to_wkb().equals(ordinary.to_wkb())

    fixed = to_crs(source, 4326, repair_method="iterative", **options)
    inverse = to_crs(fixed, source.crs, **options)
    for result in (fixed, inverse):
        assert result.geom_type.equals(source.geom_type)
        assert result.dropna().is_valid.all()
        for ring, original in zip(result.iloc[:3], source.iloc[:3]):
            assert isinstance(ring, LinearRing) and ring.is_valid and ring.is_ring
            assert ring.coords[0] == ring.coords[-1]
            assert len(ring.coords) == len(original.coords)
            assert ring.is_ccw == original.is_ccw
        assert result.iloc[0].coords[1] == result.iloc[0].coords[2]
        assert result.iloc[5].is_empty and result.iloc[6] is None
    assert fixed.iloc[2:].to_wkb().equals(ordinary.iloc[2:].to_wkb())
    assert fixed.to_wkb().equals(
        to_crs(source, 4326, repair_method="iterative").to_wkb()
    )
    assert inverse.to_wkb().equals(fixed.to_crs(source.crs).to_wkb())
    assert isinstance(source.iloc[0], LinearRing) and source.iloc[0].wkb == tiny.wkb


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_standalone_linearring_bound_is_atomic(jobs, backend):
    ring = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
    frame = gpd.GeoDataFrame(geometry=[Point(1, 2), ring], crs=6677, index=["r", "r"])
    before = frame.geometry.copy()
    with pytest.raises(ValueError, match=r"position 1 .*'r'.*max_shift_m"):
        to_crs(
            frame,
            4326,
            n_jobs=jobs,
            backend=backend,
            repair_method="iterative",
            max_shift_m=0,
            inplace=True,
        )
    assert frame.crs == before.crs and frame.geom_type.equals(before.geom_type)
    assert frame.geometry.to_wkb().equals(before.to_wkb())
    identity = to_crs(
        frame, frame.crs, n_jobs=jobs, backend=backend, repair_method="iterative"
    )
    assert identity.geom_type.equals(
        before.geom_type
    ) and identity.geometry.to_wkb().equals(before.to_wkb())


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_multilinestring_ring_round_trip(jobs, backend):
    tiny = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
    notch = narrow().exterior
    closed_line = LineString(notch.coords)
    # The vectorized constructor keeps each member's Shapely type.
    source = gpd.GeoSeries(
        [
            shapely.multilinestrings([tiny, closed_line]),
            shapely.multilinestrings([closed_line, notch]),
        ],
        crs=6677,
    )
    ordinary = source.to_crs(4326)
    assert source.is_valid.all()
    for i, multi in enumerate(source):
        assert isinstance(multi.geoms[i], LinearRing) and multi.geoms[i].is_ring
        assert not ordinary.iloc[i].geoms[i].is_valid

    options = dict(n_jobs=jobs, backend=backend)
    repaired = to_crs(source, 4326, repair_method="iterative", **options)
    inverse = to_crs(repaired, source.crs, **options)
    reference = to_crs(
        gpd.GeoSeries([tiny, notch, closed_line], crs=source.crs),
        4326,
        repair_method="iterative",
    )
    for result, expected in (
        (repaired, reference),
        (inverse, reference.to_crs(source.crs)),
    ):
        assert result.crs == expected.crs and len(result) == len(source)
        for i, multi in enumerate(result):
            assert isinstance(multi, MultiLineString) and multi.is_valid
            assert len(multi.geoms) == 2
            ring, line = multi.geoms[i], multi.geoms[1 - i]
            assert isinstance(ring, LinearRing) and ring.is_valid and ring.is_ring
            assert ring.coords[0] == ring.coords[-1]
            assert ring.wkb == expected.iloc[i].wkb
            assert line.geom_type == "LineString" and line.wkb == expected.iloc[2].wkb


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_nested_linearring_round_trip(jobs, backend):
    tiny = LinearRing([(0, 0), (1e-10, 0), (1e-10, 0), (0, 1e-10), (0, 0)])
    notch = narrow().exterior
    good = LinearRing([(2, 2), (2, 3), (3, 3)])
    # Identical coordinates on different types exercise restoration by position.
    inner = GeometryCollection([LineString(good), notch, Polygon(good), LinearRing()])
    multi = shapely.multilinestrings([tiny, LineString(good)])
    outer = GeometryCollection(
        [tiny, GeometryCollection([Point(0, 1), inner, multi]), good]
    )
    empty = GeometryCollection([GeometryCollection([LinearRing(), Point()])])
    source = gpd.GeoSeries([empty, None, outer], index=["a", "b", "a"], crs=6677)
    original = source.to_wkb()
    ordinary = source.to_crs(4326)
    assert source.iloc[2].is_valid and not ordinary.iloc[2].is_valid
    assert not ordinary.iloc[2].geoms[0].is_valid
    assert not ordinary.iloc[2].geoms[1].geoms[1].geoms[1].is_valid
    options = dict(n_jobs=jobs, backend=backend)
    raw = to_crs(source, 4326, **options)
    assert raw.to_wkb().equals(ordinary.to_wkb())
    assert isinstance(raw.iloc[2].geoms[0], LinearRing)
    assert isinstance(raw.iloc[2].geoms[1].geoms[1].geoms[1], LinearRing)

    repaired = to_crs(source, 4326, repair_method="iterative", **options)
    inverse = to_crs(repaired, source.crs, **options)
    # Standalone rings provide a reference for both vertices and iteration order.
    reference = to_crs(
        gpd.GeoSeries([tiny, notch, good], crs=6677), 4326, repair_method="iterative"
    )
    for result, expected in (
        (repaired, reference),
        (inverse, reference.to_crs(source.crs)),
    ):
        assert result.index.equals(source.index) and result.iloc[1] is None
        assert result.iloc[2].is_valid
        empty_ring, empty_point = result.iloc[0].geoms[0].geoms
        assert isinstance(empty_ring, LinearRing) and empty_ring.is_empty
        assert isinstance(empty_point, Point) and empty_point.is_empty
        first, middle, last = result.iloc[2].geoms
        point, deepest, multi = middle.geoms
        closed_line, second, polygon, empty_ring = deepest.geoms
        assert point.geom_type == "Point" and closed_line.geom_type == "LineString"
        assert polygon.geom_type == "Polygon"
        assert isinstance(empty_ring, LinearRing) and empty_ring.is_empty
        assert closed_line.wkb == last.wkb == polygon.exterior.wkb
        assert isinstance(multi, MultiLineString)
        multi_ring, multi_line = multi.geoms
        assert isinstance(multi_ring, LinearRing) and multi_ring.wkb == first.wkb
        assert multi_ring.is_valid and multi_ring.is_ring
        assert multi_ring.coords[0] == multi_ring.coords[-1]
        assert (
            multi_line.geom_type == "LineString" and multi_line.wkb == closed_line.wkb
        )
        for ring, ref in zip((first, second, last), expected, strict=True):
            assert isinstance(ring, LinearRing) and ring.is_valid and ring.is_ring
            assert ring.coords[0] == ring.coords[-1]
            assert ring.wkb == ref.wkb
    assert source.to_wkb().equals(original) and source.iloc[2].geoms[0].is_ring


@pytest.mark.parametrize(
    "jobs,backend", [(1, "threads"), (2, "threads"), (2, "processes")]
)
def test_nested_linearring_with_xyz_sibling(jobs, backend):
    ring = LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])
    point = Point(2, 3, 4)
    collection = GeometryCollection([point, GeometryCollection([ring])])
    frame = gpd.GeoDataFrame(geometry=[Point(), collection], crs=6677, index=["r", "r"])
    options = dict(n_jobs=jobs, backend=backend)
    with pytest.raises(
        ValueError, match=r"position 1 .*'r'.*part\[1\].*part\[0\].*max_shift_m"
    ):
        to_crs(
            frame,
            4326,
            repair_method="iterative",
            max_shift_m=0,
            inplace=True,
            **options,
        )
    assert frame.crs.to_epsg() == 6677 and frame.geometry.iloc[1].wkb == collection.wkb
    fixed = to_crs(frame, 4326, repair_method="iterative", **options)
    for result in (fixed, to_crs(fixed, frame.crs, **options)):
        kept, nested = result.geometry.iloc[1].geoms
        boundary = nested.geoms[0]
        assert isinstance(kept, Point) and kept.z == point.z
        assert isinstance(boundary, LinearRing) and not boundary.has_z
        assert (
            boundary.is_ring
            and boundary.is_valid
            and boundary.coords[0] == boundary.coords[-1]
        )


def test_geographic_source_and_projected_feet():
    line = LineString([(0, 0), (1e-15, 0)])
    series = gpd.GeoSeries([line], crs=4326)
    dst = "+proj=merc +x_0=10000000 +datum=WGS84 +units=us-ft +type=crs"
    raw = series.to_crs(dst)
    assert not raw.iloc[0].is_valid
    fixed = to_crs(series, dst, repair_method="iterative", max_shift_m=1e-8)
    assert fixed.is_valid.all() and fixed.to_crs(4326).is_valid.all()
    delta = shapely.get_coordinates(fixed.array) - shapely.get_coordinates(raw.array)
    assert 0 < np.linalg.norm(delta, axis=1).max() * (1200 / 3937) <= 1e-8


@pytest.mark.filterwarnings("error::DeprecationWarning")
def test_mixed_dimension_collection():
    point = Point(2, 3, 4)
    series = gpd.GeoSeries(
        [GeometryCollection([GeometryCollection([tiny_line(), point])])], crs=6677
    )
    out = to_crs(series, 4326, repair_method="iterative").iloc[0]
    repaired, kept = out.geoms[0].geoms
    assert repaired.is_valid and not repaired.has_z
    expected = geopandas_reference(gpd.GeoSeries([point], crs=6677), 4326)
    assert kept.wkb == expected.iat[0].wkb
    line_z = LineString([(0, 0, 1), (2, 1, 3)])
    with pytest.raises(ValueError, match=r"part\[0\].*Z/M"):
        to_crs(
            gpd.GeoSeries([GeometryCollection([line_z])], crs=6677),
            4326,
            repair_method="iterative",
        )


@pytest.mark.parametrize("limit", [0.0, 1e-15])
def test_bound_failure_is_atomic(limit):
    multi = MultiLineString([tiny_line()])
    frame = gpd.GeoDataFrame(
        geometry=[Point(), GeometryCollection([Point(), multi])],
        crs=6677,
        index=["dup", "dup"],
    )
    before = frame.geometry.to_wkb()
    with pytest.raises(
        ValueError, match=r"position 1 .*'dup'.*part\[1\].*part\[0\].*max_shift_m"
    ):
        to_crs(
            frame,
            4326,
            repair_method="iterative",
            max_shift_m=limit,
            n_jobs=2,
            inplace=True,
        )
    assert frame.crs.to_epsg() == 6677 and frame.geometry.to_wkb().equals(before)


@pytest.mark.parametrize("target", [6677, 4326])
def test_originally_invalid_line(target):
    invalid = LineString([(2, 3), (2, 3)])
    series = gpd.GeoSeries([GeometryCollection([MultiLineString([invalid])])], crs=6677)
    with pytest.raises(
        ValueError, match=r"position 0 .*part\[0\].*part\[0\].*invalid input LineString"
    ):
        to_crs(series, target, repair_method="iterative")


def test_source_and_target_displacement_bounds():
    from pyproj import CRS

    from geopandas_reproject._repair import _repair_line

    src, dst = CRS(6677), CRS(4326)
    fwd = Transformer.from_crs(src, dst, always_xy=True)
    rev = Transformer.from_crs(dst, src, always_xy=True)
    trials = []

    class RecordingForward:
        def transform(self, x, y, **kwargs):
            trials.append(np.column_stack([x, y]))
            return fwd.transform(x, y, **kwargs)

    line = tiny_line()
    raw = gpd.GeoSeries([line], crs=src).to_crs(dst).iloc[0]
    bound = 1e-8
    fixed = _repair_line(line, raw, src, dst, RecordingForward(), rev, bound)
    delta = trials[-1] - shapely.get_coordinates(line)
    assert 0 < np.linalg.norm(delta, axis=1).max() <= bound
    dist = dst.get_geod().inv(
        *shapely.get_coordinates(raw).T, *shapely.get_coordinates(fixed).T
    )[2]
    assert 0 < np.max(dist) <= bound
