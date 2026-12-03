# Contributing

For a reproducible issue, include the Python, GeoPandas, Shapely, pyproj and
PROJ versions, operating system, source and target CRS, worker options and
expected result. Describe any required grids and whether network access was
enabled. Use a small synthetic geometry that you can share publicly. Remove
private coordinates, local filesystem paths and account details from logs.

Run the [API checks](README.md#check-the-public-api) on the official
GeoPandas version for your Python interpreter before submitting a change.
For geometry changes, include a regression test comparing serial, threaded
and spawned execution. Check vertex order and geometry types as well as
validity. For performance changes, report the input size, repair count,
hardware and repeated measurements with the same options.

The method patches target specific upstream releases. Keep their signatures
and examples consistent with the standalone function. Contributions to this
project are distributed under its [BSD 3-Clause license](LICENSE).
