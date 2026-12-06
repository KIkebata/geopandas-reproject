"""Regression tests for bounded repair and row-level continuation."""

import warnings

import numpy as np
import pytest
from test_api import narrow

import geopandas as gpd
import shapely as sh
from shapely import GeometryCollection, LinearRing, LineString, Point, Polygon, box

from geopandas_reproject import RepairWarning, to_crs


@pytest.fixture(params=[(1, "threads"), (4, "threads"), (2, "processes")])
def execution(request, exercise_workers):
    jobs, backend = request.param
    return {"n_jobs": jobs, "backend": backend}


def collapsed():
    return LineString([(0, 0), (1e-10, 0)])


def ring():
    return LinearRing([(0, 0), (1e-10, 0), (0, 1e-10)])


@pytest.mark.parametrize("action", ["null", "keep", "drop"])
def test_actions_preserve_positions_and_metadata(action, execution):
    frame = gpd.GeoDataFrame(
        {"id": [11, 12, 13, 14]},
        geometry=[collapsed(), None, box(1, 1, 2, 2), collapsed()],
        index=["dup", "dup", "dup", "last"],
        crs=6677,
    ).rename_geometry("active")
    frame["source"] = frame.geometry.copy()
    before = frame.copy()
    raw = to_crs(frame, 4326)
    with pytest.warns(RepairWarning, match=f"{action}=2") as info:
        out = to_crs(
            frame,
            4326,
            repair_method="iterative",
            max_shift_m=0,
            on_repair_failure=action,
            **execution,
        )
    assert len(info) == 1
    assert "position 3 (index 'last')" in str(info[0].message)
    assert out.geometry.name == "active" and out.crs.to_epsg() == 4326
    assert out.source.crs.to_epsg() == 6677 and frame.equals(before)
    if action == "drop":
        assert out.id.tolist() == [12, 13] and out.index.tolist() == ["dup", "dup"]
        assert out.geometry.to_wkb().equals(raw.geometry.iloc[[1, 2]].to_wkb())
    else:
        assert out.source.to_wkb().equals(before.source.to_wkb())
        if action == "null":
            assert out.geometry.isna().tolist() == [True, True, False, True]
        else:
            assert out.geometry.to_wkb().equals(raw.geometry.to_wkb())


def test_worker_filters_unchanged_and_warning_before_commit():
    # Actual four-thread XY polygon path, above the coordinate cutoff.
    frame = gpd.GeoDataFrame(
        {"id": range(20001)}, geometry=[box(0, 0, 1, 1)] * 20001, crs=6677
    )
    frame.at[19000, "geometry"] = narrow()
    before = frame.copy()
    with warnings.catch_warnings():
        warnings.simplefilter("error", RepairWarning)
        filters = warnings.filters.copy()
        for _ in range(3):
            with pytest.raises(RepairWarning, match="position 19000"):
                to_crs(
                    frame,
                    4326,
                    n_jobs=4,
                    repair_method="iterative",
                    max_shift_m=0,
                    on_repair_failure="null",
                    inplace=True,
                )
            assert filters == warnings.filters
            assert frame.equals(before) and frame.crs == before.crs


def test_earlier_exhaustion_does_not_mask_fatal_point(execution):
    bad = Point(np.inf, 0)
    rows = gpd.GeoSeries([collapsed(), bad, collapsed()], crs=6677)
    with pytest.raises(ValueError, match="position 0 .*positive max_shift_m"):
        to_crs(rows, 4326, repair_method="iterative", max_shift_m=0, **execution)
    with pytest.raises(ValueError, match="position 1 .*invalid input Point"):
        to_crs(
            rows,
            4326,
            repair_method="iterative",
            max_shift_m=0,
            on_repair_failure="null",
            **execution,
        )


def test_missing_grid_prevents_continuation(execution):
    from pyproj import CRS, Transformer
    from pyproj.exceptions import ProjError

    src = CRS("+proj=longlat +ellps=GRS80 +nadgrids=missing-review-grid.gsb +type=crs")
    rows = gpd.GeoSeries([Point(0, 0), Point(np.inf, 0)], crs=src)
    with pytest.raises(ProjError) as expected:
        Transformer.from_crs(src, 4326, always_xy=True)
    with pytest.raises(ProjError) as err:
        to_crs(
            rows,
            4326,
            repair_method="iterative",
            on_repair_failure="drop",
            **execution,
        )
    assert str(err.value) == str(expected.value)


def test_actual_cutoff_in_mixed_layers():
    # A single extra coordinate selects the general parallel scheduler.
    frame = gpd.GeoSeries(
        [collapsed()] + [box(0, 0, 1, 1)] * 19999 + [Point(1, 2)] * 4, crs=6677
    )
    assert sh.get_num_coordinates(frame.array).sum() == 100001
    for rows in [frame.iloc[:-1], frame]:
        with pytest.warns(RepairWarning, match="keep=1") as info:
            out = to_crs(
                rows,
                4326,
                n_jobs=4,
                repair_method="iterative",
                max_shift_m=0,
                on_repair_failure="keep",
            )
        assert len(info) == 1 and out.to_wkb().equals(to_crs(rows, 4326).to_wkb())


@pytest.mark.parametrize(
    "method", ["make_valid", sh.make_valid, ("iterative",), (), [], False]
)
def test_methods_rejected_before_projection(method):
    for rows in (gpd.GeoSeries([], crs=6677), gpd.GeoSeries([narrow()], crs=6677)):
        with pytest.raises(ValueError, match="repair_method"):
            to_crs(rows, 6677, repair_method=method)


def test_invalid_options():
    frame = gpd.GeoDataFrame(geometry=[collapsed()], crs=6677)
    for obj in (frame, frame.iloc[:0]):
        with pytest.raises(ValueError, match="inplace"):
            to_crs(
                obj,
                6677,
                repair_method="iterative",
                inplace=True,
                on_repair_failure="drop",
            )
        for action in ("keep", "drop", "null", "ignore", None, ["null"]):
            with pytest.raises(ValueError, match="on_repair_failure"):
                to_crs(obj, 6677, on_repair_failure=action)
        for name in ("callback_n_jobs", "keep_geom_type"):
            with pytest.raises(TypeError, match=name):
                to_crs(obj, 6677, **{name: None})


def test_default_raises_like_explicit():
    rows = gpd.GeoSeries([collapsed()], crs=6677)
    messages = []
    for kwargs in [{}, {"on_repair_failure": "raise"}]:
        with pytest.raises(ValueError) as err:
            to_crs(rows, 4326, repair_method="iterative", max_shift_m=0, **kwargs)
        messages.append(str(err.value))
    assert messages[0] == messages[1] and "position 0" in messages[0]


def test_nested_ring_warning_order_and_whole_row(execution):
    nested = GeometryCollection(
        [Point(0, 0), GeometryCollection([sh.multilinestrings([ring(), collapsed()])])]
    )
    rows = gpd.GeoSeries(
        [None, nested, narrow(), collapsed(), ring()],
        crs=6677,
        index=[0, 9, 9, 4, 5],
        name="shapes",
    )
    before = rows.to_wkb()
    raw = to_crs(rows, 4326)
    opts = dict(repair_method="iterative", max_shift_m=0)
    with pytest.raises(ValueError) as err:
        to_crs(rows, 4326, **opts, **execution)
    reason = "part[1]: part[0]: part[0]: "
    assert str(err.value) == (
        f"Geometry at position 1 (index 9): {reason}LinearRing: "
        "repair requires a positive max_shift_m"
    )
    with pytest.warns(RepairWarning) as notices:
        out = to_crs(rows, 4326, **opts, **execution, on_repair_failure="keep")
    assert len(notices) == 1
    message = str(notices[0].message)
    assert "keep=4" in message and message.count("position ") == 3
    assert f"position 1 (index 9): {reason}" in message
    assert (
        message.index("position 1")
        < message.index("position 2")
        < message.index("position 3")
    )
    assert out.name == rows.name and out.to_wkb().equals(raw.to_wkb())
    assert isinstance(out.iloc[1].geoms[1].geoms[0].geoms[0], LinearRing)
    assert isinstance(out.iloc[4], LinearRing)
    assert rows.to_wkb().equals(before)


def test_positive_bound_exhaustion_and_all_dropped(execution):
    rows = gpd.GeoSeries([collapsed(), collapsed()], crs=6677, name="line")
    with pytest.warns(RepairWarning, match="drop=2.*within max_shift_m"):
        out = to_crs(
            rows,
            4326,
            **execution,
            repair_method="iterative",
            max_shift_m=1e-18,
            on_repair_failure="drop",
        )
    assert out.empty and out.crs.to_epsg() == 4326 and out.name == "line"


def test_no_failure_no_warning(execution):
    rows = gpd.GeoSeries([narrow(), None, Polygon(), collapsed()], crs=6677)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RepairWarning)
        expected = to_crs(rows, 4326, repair_method="iterative")
        for target, frame in [(4326, expected), (6677, rows), (4326, rows.iloc[:0])]:
            obj = rows if len(frame) else rows.iloc[:0]
            out = to_crs(
                obj,
                target,
                **execution,
                repair_method="iterative",
                on_repair_failure="drop",
            )
            assert out.to_wkb().equals(frame.to_wkb())


def test_continue_keeps_input_atomic_on_fatal_error(execution):
    invalid = Polygon([(0, 0), (2, 2), (0, 2), (2, 0)])
    frame = gpd.GeoDataFrame(
        geometry=[narrow(), GeometryCollection([invalid]), collapsed()],
        crs=6677,
        index=["x", "bad", "bad"],
    )
    before = frame.geometry.to_wkb()
    with warnings.catch_warnings():
        warnings.simplefilter("error", RepairWarning)
        with pytest.raises(ValueError, match=r"position 1 .*'bad'.*part\[0\].*invalid"):
            to_crs(
                frame,
                4326,
                **execution,
                repair_method="iterative",
                max_shift_m=0,
                on_repair_failure="null",
                inplace=True,
            )
    assert frame.crs.to_epsg() == 6677 and frame.geometry.to_wkb().equals(before)


def test_successful_inplace_null():
    frame = gpd.GeoDataFrame(
        geometry=[collapsed(), box(1, 1, 2, 2)], crs=6677, index=[1, 1]
    ).rename_geometry("active")
    frame["other"] = frame.geometry.copy()
    expected = frame.to_crs(4326)
    before = frame.other.to_wkb()
    with pytest.warns(RepairWarning, match="null=1"):
        assert (
            to_crs(
                frame,
                4326,
                repair_method="iterative",
                max_shift_m=0,
                on_repair_failure="null",
                inplace=True,
            )
            is None
        )
    assert frame.geometry.iloc[0] is None
    assert frame.geometry.iloc[1].wkb == expected.geometry.iloc[1].wkb
    assert frame.crs.to_epsg() == 4326 and frame.geometry.name == "active"
    assert frame.other.crs.to_epsg() == 6677 and frame.other.to_wkb().equals(before)


def test_projection_errors_cannot_be_suppressed(execution):
    rows = gpd.GeoSeries([Point(0, 0), Point(0, 100)], index=["a", "b"], crs=4326)
    with pytest.raises(ValueError, match="position 1 .*'b'.*non-finite"):
        to_crs(
            rows,
            3857,
            repair_method="iterative",
            on_repair_failure="keep",
            **execution,
        )


@pytest.mark.parametrize("geom", [collapsed(), narrow()])
@pytest.mark.parametrize("nonfinite", [False, True])
def test_inverse_errors_are_fatal_during_repair(geom, nonfinite, monkeypatch):
    """An unavailable inverse must not be reported as a displacement failure."""
    from threading import local

    from pyproj import Transformer
    from pyproj.exceptions import ProjError

    from geopandas_reproject import _worker

    original = Transformer.from_crs

    class BrokenInverse:
        def transform(self, x, y, **kwargs):
            if nonfinite:
                return np.full_like(x, np.inf), y
            raise ProjError("unavailable inverse")

    def build(source, target, **kwargs):
        if source.to_epsg() == 4326:
            return BrokenInverse()
        return original(source, target, **kwargs)

    monkeypatch.setattr(_worker, "_local", local())
    monkeypatch.setattr(Transformer, "from_crs", build)
    frame = gpd.GeoDataFrame(geometry=[geom], index=["bad"], crs=6677)
    before = frame.geometry.to_wkb()
    with warnings.catch_warnings():
        warnings.simplefilter("error", RepairWarning)
        with pytest.raises(ValueError, match="position 0 .*'bad'.*projection"):
            to_crs(
                frame,
                4326,
                repair_method="iterative",
                inplace=True,
                on_repair_failure="null",
            )
    assert frame.geometry.to_wkb().equals(before) and frame.crs.to_epsg() == 6677


def test_partial_success_preserves_repaired_vertices(execution):
    # At this location the latitude spacing is finer than the longitude spacing.
    # Both tiny lines collapse, but only the vertical one fits the trial bound.
    vertical = LineString([(0, 0), (0, 1e-10)])
    rows = gpd.GeoSeries(
        [box(1, 1, 2, 2), vertical, collapsed(), vertical], crs=6677, index=[7] * 4
    )
    raw = to_crs(rows, 4326)
    assert raw.is_valid.tolist() == [True, False, False, False]
    options = dict(repair_method="iterative", max_shift_m=1.5e-9)
    expected = to_crs(rows.iloc[[0, 1, 3]], 4326, **options)
    assert expected.is_valid.all()
    with pytest.warns(RepairWarning, match=r"keep=1.*position 2") as seen:
        out = to_crs(rows, 4326, **options, **execution, on_repair_failure="keep")
    assert len(seen) == 1
    assert out.iloc[[0, 1, 3]].to_wkb().equals(expected.to_wkb())
    assert out.iloc[2].wkb == raw.iloc[2].wkb
    assert out.iloc[0].wkb == raw.iloc[0].wkb
