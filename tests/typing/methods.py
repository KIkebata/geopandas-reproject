"""Static checks for the optional methods in each patched GeoPandas release."""

from typing_extensions import assert_type

from geopandas import GeoDataFrame, GeoSeries


def check(frame: GeoDataFrame, series: GeoSeries, inplace: bool) -> None:
    assert_type(series.to_crs(4326, n_jobs=4), GeoSeries)
    assert_type(frame.to_crs(4326, repair_method="iterative"), GeoDataFrame)
    assert_type(frame.to_crs(4326, inplace=True, n_jobs=2), None)
    assert_type(frame.to_crs(4326, None, True, n_jobs=2), None)
    assert_type(frame.to_crs(4326, inplace=inplace, n_jobs=2), GeoDataFrame | None)
    series.to_crs(4326, inplace=True)  # pyright: ignore[reportCallIssue]
    series.to_crs(4326, backend="fork")  # pyright: ignore[reportArgumentType]

    assert_type(
        series.to_crs(
            4326,
            repair_method="iterative",
            on_repair_failure="keep",
        ),
        GeoSeries,
    )
    series.to_crs(4326, repair_method="make_valid")  # pyright: ignore[reportArgumentType]
    series.to_crs(4326, on_repair_failure="ignore")  # pyright: ignore[reportArgumentType]
