import struct
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

import geopandas as gpd
import shapely
from pyproj import CRS, Transformer, datadir, network
from pyproj.exceptions import ProjError
from shapely import GeometryCollection, Point

from geopandas_reproject import to_crs


@pytest.fixture(params=[(1, "threads"), (2, "threads"), (2, "processes")])
def mode(request, exercise_workers):
    jobs, backend = request.param
    return {"n_jobs": jobs, "backend": backend}


def grid(path, shift):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<96s4d2i24x", b"CTABLE V2", 0, 0, 1, 1, 2, 2)
    path.write_bytes(header + struct.pack("<2f", shift * 1e-5, shift * 2e-5) * 4)
    return path


def bound(name, pipeline=False):
    definition = CRS(
        "+proj=longlat +ellps=bessel +nadgrids=x.ct2 +type=crs"
    ).to_json_dict()
    op = definition["transformation"]
    if pipeline:
        op["parameters"] = []
        op["method"] = {
            "name": (
                "PROJ-based operation method: +proj=pipeline "
                "+step +proj=unitconvert +xy_in=deg +xy_out=rad "
                f'+step +proj=hgridshift +grids="{name}" '
                "+step +proj=unitconvert +xy_in=rad +xy_out=deg "
                "+step +proj=axisswap +order=2,1"
            )
        }
    else:
        op["parameters"][0]["value"] = name
    return CRS.from_json_dict(definition)


def points(crs):
    return gpd.GeoSeries([Point(10, 51)] * 3, crs=crs, index=["dup"] * 3)


def check_xy(series, expected):
    np.testing.assert_allclose(
        shapely.get_coordinates(series), [expected] * 3, rtol=0, atol=1e-12
    )


@pytest.mark.parametrize("kind", ["search", "explicit", "pipeline"])
def test_moved_grid_and_persisted_destination(tmp_path, monkeypatch, mode, kind):
    # The identical relative names select different shifts in these directories.
    a, b = tmp_path / "first dir", tmp_path / "second dir"
    first, second = (
        grid(directory / "grids" / "shift.ct2", k)
        for k, directory in enumerate((a, b), 1)
    )
    previous = datadir.get_data_dir()
    monkeypatch.chdir(a)
    try:
        if kind == "search":
            datadir.append_data_dir("./grids")
        src = bound(
            "shift.ct2" if kind == "search" else "./grids/shift.ct2", kind == "pipeline"
        )
        data = points(src)
        one = Transformer.from_crs(
            bound(first.as_posix()), 4326, always_xy=True
        ).transform(10, 51)
        two = Transformer.from_crs(
            bound(second.as_posix()), 4326, always_xy=True
        ).transform(10, 51)
        assert one != two
        check_xy(to_crs(data, 4326), one)
        result = to_crs(points(4326), src, **mode)
        assert result.to_wkb().equals(to_crs(points(4326), src).to_wkb())
        saved = CRS.from_wkt(result.crs.to_wkt())
        monkeypatch.chdir(b)
        forward = to_crs(data, 4326, **mode)
        check_xy(forward, two)
        assert forward.to_wkb().equals(to_crs(data, 4326).to_wkb())
        restored = gpd.GeoSeries.from_wkb(result.to_wkb(), crs=saved)
        inverse = to_crs(restored, 4326, **mode)
        check_xy(inverse, (10, 51))
        assert inverse.to_wkb().equals(to_crs(restored, 4326).to_wkb())
        assert (
            to_crs(restored, src, **mode)
            .to_wkb()
            .equals(to_crs(points(4326), src, **mode).to_wkb())
        )
    finally:
        datadir.set_data_dir(previous)


@pytest.mark.parametrize("optional", [False, True])
def test_comma_directory(tmp_path, monkeypatch, mode, optional):
    # Generate the reference in an ordinary directory with the same grid bytes.
    ref = grid(tmp_path / "reference.ct2", 1)
    path = grid(tmp_path / "a,b" / "shift.ct2", 1)
    monkeypatch.setenv("GEOPANDAS_REPROJECT_GRID_CACHE", str(tmp_path / "grid cache"))
    monkeypatch.chdir(path.parent)
    src = bound(("@" if optional else "") + "./shift.ct2")
    expected = Transformer.from_crs(
        bound(ref.as_posix()), 4326, always_xy=True
    ).transform(10, 51)
    assert expected != (10, 51)
    check_xy(to_crs(points(src), 4326, **mode), expected)
    projected = to_crs(points(4326), src, **mode)
    monkeypatch.chdir(tmp_path)
    check_xy(to_crs(projected, 4326, **mode), (10, 51))


def test_absent_optional_search_grid_after_chdir(tmp_path, monkeypatch, mode):
    first, second = tmp_path / "first", tmp_path / "second"
    (first / "grids").mkdir(parents=True)
    grid(second / "grids" / "optional.ct2", 9)
    previous, enabled = datadir.get_data_dir(), network.is_network_enabled()
    monkeypatch.chdir(first)
    try:
        network.set_network_enabled(False)
        datadir.append_data_dir("./grids")
        dst = bound("@optional.ct2,null")
        normal = points(4326)
        result = to_crs(normal, dst, **mode)
        assert result.to_wkb().equals(normal.to_wkb())
        monkeypatch.chdir(second)
        assert not to_crs(normal, dst, **mode).to_wkb().equals(result.to_wkb())
        saved = gpd.GeoSeries.from_wkb(result.to_wkb(), crs=result.crs.to_json())
        assert to_crs(saved, 4326, **mode).to_wkb().equals(normal.to_wkb())
    finally:
        datadir.set_data_dir(previous)
        network.set_network_enabled(enabled)


def test_concurrent_grid_copies_survive_source_replacement(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    path = grid(tmp_path / "a,b" / "shift.ct2", 1)
    monkeypatch.setenv("GEOPANDAS_REPROJECT_GRID_CACHE", str(cache))
    monkeypatch.chdir(path.parent)
    dst = bound("./shift.ct2")
    source = points(4326)
    with ThreadPoolExecutor(4) as pool:
        outputs = list(pool.map(lambda _: to_crs(source, dst), range(8)))
    assert len(list(cache.iterdir())) == 1
    for out in outputs:
        assert out.crs.is_exact_same(outputs[0].crs)
        assert out.to_wkb().equals(outputs[0].to_wkb())
    grid(path, 2)
    changed = to_crs(source, dst)
    assert not changed.to_wkb().equals(outputs[0].to_wkb())
    assert len(list(cache.iterdir())) == 2
    path.unlink()
    for out in (outputs[0], changed):
        check_xy(to_crs(out, 4326), (10, 51))


def test_pipeline_missing_grid_priority(tmp_path, monkeypatch, mode):
    path = grid(tmp_path / "present" / "shift.ct2", 1)
    monkeypatch.chdir(path.parent)
    src = bound("./shift.ct2", True)
    to_crs(points(src), 4326)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ProjError) as expected:
        Transformer.from_crs(
            bound((tmp_path / "shift.ct2").as_posix(), True), 4326, always_xy=True
        )
    point = Point(10, 51)
    nan = Point(np.nan, np.nan)
    bad = shapely.multipoints([point, nan])
    for rows in ([bad, point, point], [point, point, bad]):
        frame = gpd.GeoDataFrame(geometry=rows, crs=src, index=["dup"] * 3)
        original = frame.geometry.to_wkb()
        typ = ValueError if rows[0] is bad else ProjError
        with pytest.raises(typ) as err:
            to_crs(frame, 4326, inplace=True, **mode)
        assert type(err.value) is typ
        assert str(err.value) == (
            "Geometry at position 0 (index 'dup'): part[1]: invalid input Point: "
            + shapely.is_valid_reason(nan)
            if rows[0] is bad
            else str(expected.value)
        )
        assert frame.crs == src and frame.geometry.to_wkb().equals(original)


def test_first_failing_nested_part(mode):
    first = shapely.from_wkt("POLYGON Z ((0 0 5, 1 1 1, 0 0 6))")
    bad_point = shapely.multipoints([Point(0, 0, 0), Point(0, 100, 0)])
    prefix = Point(0, 0, 0)
    transformer = Transformer.from_crs(4979, 4978, always_xy=True)
    raw = np.column_stack(transformer.transform(*np.asarray(first.exterior.coords).T))
    with pytest.raises(shapely.errors.GEOSException) as native:
        shapely.set_coordinates(first, raw)
    for extra in ([], [Point(0, 0)]):
        for parts, detail in [
            ([first, bad_point], str(native.value)),
            ([bad_point, first], "part[1]: non-finite projected XY"),
        ]:
            row = GeometryCollection([prefix, GeometryCollection([*parts, *extra])])
            frame = gpd.GeoDataFrame(
                geometry=[prefix, row, bad_point], crs=4979, index=["dup"] * 3
            )
            orig = frame.geometry.to_wkb()
            with pytest.raises(ValueError) as err:
                to_crs(frame, 4978, inplace=True, **mode)
            assert type(err.value) is ValueError
            assert (
                str(err.value)
                == f"Geometry at position 1 (index 'dup'): part[1]: part[0]: {detail}"
            )
            assert frame.crs.to_epsg() == 4979 and frame.geometry.to_wkb().equals(orig)
