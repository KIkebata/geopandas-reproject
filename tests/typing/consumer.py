"""Static checks against the installed package and the installed GeoPandas."""

from typing_extensions import assert_type

from geopandas import GeoDataFrame, GeoSeries

from geopandas_reproject import to_crs


def check(frame: GeoDataFrame, series: GeoSeries, flag: bool) -> None:
    assert_type(to_crs(series, 4326, n_jobs=4, repair_method="iterative"), GeoSeries)
    assert_type(to_crs(frame, epsg=4326), GeoDataFrame)
    assert_type(to_crs(frame, 4326, inplace=False), GeoDataFrame)
    assert_type(to_crs(frame, 4326, inplace=True), None)
    assert_type(to_crs(frame, 4326, inplace=flag), GeoDataFrame | None)
    to_crs(series, 4326, inplace=True)  # pyright: ignore[reportCallIssue, reportArgumentType]
    to_crs(frame, 4326, backend="fork")  # pyright: ignore[reportCallIssue, reportArgumentType]

    assert_type(
        to_crs(
            series,
            4326,
            repair_method="iterative",
            on_repair_failure="keep",
        ),
        GeoSeries,
    )
    to_crs(series, 4326, repair_method="make_valid")  # pyright: ignore[reportArgumentType, reportCallIssue]
    to_crs(series, 4326, on_repair_failure="ignore")  # pyright: ignore[reportArgumentType, reportCallIssue]
