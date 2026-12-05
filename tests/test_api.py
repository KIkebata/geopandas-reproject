import numpy as np
import pandas as pd
import pytest

import geopandas as gpd
import shapely
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiPolygon,
    Point,
    Polygon,
    box,
)

from geopandas_reproject import to_crs


def narrow():
    # Synthetic notch around a nominal point in Japanese plane CRS IX.
    xy = np.array([[0, 0], [0.04, 0], [0.05, 0.03], [0.02, 1e-9], [0.058, 0.055]])
    theta = np.deg2rad(241)
    c, s = np.cos(theta), np.sin(theta)
    return Polygon(xy @ [[c, s], [-s, c]] + [-10000.0, -35000.0])


def geopandas_reference(obj, target):
    """Run official GeoPandas with at least two vertices per nonempty XY/XYZ batch."""
    # GeoPandas groups XY and XYZ separately. Duplicating the rows keeps
    # pyproj 3.7.1 on its array path even for a single vertex in either group.
    return pd.concat([obj, obj]).to_crs(target).iloc[: len(obj)]


@pytest.mark.filterwarnings("error::DeprecationWarning")
@pytest.mark.parametrize(
    "backend,jobs", [("threads", 1), ("threads", 2), ("processes", 2)]
)
def test_repair_and_metadata(backend, jobs, exercise_workers):
    crown = narrow()
    square = box(-10007, -35007, -10006, -35006)
    part = MultiPolygon([square, crown])
    geoms = [
        part,
        square,
        crown,
        None,
        Polygon(),
        LineString([(0, 0), (2, 2)]),
        GeometryCollection([Point(0, 0)]),
        Point(0, 1, 2),
    ]
    series = gpd.GeoSeries(
        geoms, crs=6677, index=[0, 0, 2, 3, 1, 1, 4, 2], name="outline"
    )
    frame = series.to_frame()
    frame["id"] = range(len(series))
    frame["other"] = gpd.GeoSeries(
        [Point(0, 0)] * len(series), crs=4326, index=series.index
    )
    raw = geopandas_reference(frame, 4326)
    result = to_crs(
        frame, epsg=4326, n_jobs=jobs, backend=backend, repair_method="iterative"
    )
    assert result.index.equals(series.index)
    assert result.geometry.name == "outline"
    assert result.id.equals(frame.id)
    assert result.other.equals(frame.other)
    assert result.crs.to_epsg() == 4326
    assert frame.crs.to_epsg() == 6677
    assert all(result.geometry.iloc[i].is_valid for i in [0, 1, 2])
    assert result.geometry.iloc[0].geom_type == "MultiPolygon"
    np.testing.assert_array_equal(
        shapely.get_num_coordinates(result.geometry),
        shapely.get_num_coordinates(series),
    )
    ordinary = to_crs(series, 4326, n_jobs=jobs, backend=backend)
    assert ordinary.to_wkb().equals(raw.geometry.to_wkb())
    assert (
        result.geometry[raw.geometry.is_valid]
        .to_wkb()
        .equals(raw.geometry[raw.geometry.is_valid].to_wkb())
    )
    assert result.geometry.to_wkb().equals(
        to_crs(series, 4326, repair_method="iterative").to_wkb()
    )


@pytest.mark.parametrize("backend", ["threads", "processes"])
def test_atomic_failure_and_grid_settings(backend, tmp_path, exercise_workers):
    from pyproj import datadir, network

    before = datadir.get_data_dir()
    network_before = network.is_network_enabled()
    try:
        datadir.append_data_dir(str(tmp_path))
        network.set_network_enabled(False)
        clean = gpd.GeoDataFrame(geometry=[box(0, 0, 1, 1)] * 3, crs=4326)
        assert to_crs(clean, 3857, backend=backend, n_jobs=2, inplace=True) is None
        assert clean.crs.to_epsg() == 3857
        invalid = Polygon([(0, 0), (2, 2), (0, 2), (2, 0)])
        frame = gpd.GeoDataFrame(
            geometry=[box(1, 1, 2, 2)] * 3 + [invalid],
            index=["z", "z", "q", "q"],
            crs=6677,
        )
        original = frame.geometry.to_wkb()
        for target in (6677, 4326):
            with pytest.raises(ValueError, match="position 3 .*'q'"):
                to_crs(
                    frame,
                    target,
                    inplace=True,
                    n_jobs=2,
                    backend=backend,
                    repair_method="iterative",
                )
        assert original.equals(frame.geometry.to_wkb()) and frame.crs.to_epsg() == 6677
    finally:
        datadir.set_data_dir(before)
        network.set_network_enabled(network_before)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"n_jobs": 0},
        {"n_jobs": -2},
        {"n_jobs": True},
        {"n_jobs": 1.2},
        {"backend": "fork"},
        {"repair_method": "buffer"},
        {"repair_method": "iterative", "max_shift_m": float("nan")},
        {"repair_method": "iterative", "max_shift_m": np.float32(np.inf)},
        {"repair_method": "iterative", "max_shift_m": np.float16(-1)},
        {"repair_method": "iterative", "max_shift_m": 10**400},
        {"repair_method": "iterative", "max_shift_m": "1e-6"},
    ],
)
def test_invalid_options(kwargs):
    with pytest.raises(ValueError):
        to_crs(gpd.GeoSeries([], crs=4326), 3857, **kwargs)


def test_empty_same_crs_and_bound():
    empty = gpd.GeoSeries([], crs=4326, name="shape")
    for target in (4326, 3857):
        out = to_crs(empty, target, n_jobs=-1, repair_method="iterative")
        assert out.empty and out.crs.to_epsg() == target and out.name == "shape"
    series = gpd.GeoSeries([narrow()], crs=6677, index=["crown"])
    assert (
        to_crs(series, 6677, n_jobs=-1, repair_method="iterative")
        .to_wkb()
        .equals(series.to_wkb())
    )
    if not series.to_crs(4326).iloc[0].is_valid:
        with pytest.raises(ValueError, match="position 0 .*crown"):
            to_crs(series, 4326, repair_method="iterative", max_shift_m=0)


def test_nonfinite_projection_and_3d_repair():
    out_of_domain = gpd.GeoSeries(
        [Point(0, 0), Point(5, 100)], index=["ok", "bad"], crs=4326
    )
    with pytest.raises(ValueError, match="position 1 .*bad.*non-finite"):
        to_crs(out_of_domain, 3857, n_jobs=2)
    z = shapely.from_wkt("POLYGON Z ((0 0 1, 0 1 1, 1 1 1, 0 0 1))")
    with pytest.raises(ValueError, match="position 0"):
        to_crs(gpd.GeoSeries([z], crs=4326), 3857, repair_method="iterative")
