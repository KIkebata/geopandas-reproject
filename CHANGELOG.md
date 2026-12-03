# Release notes

## 0.1.15

First public release. Earlier version numbers in the
[performance report](docs/performance.md) refer to development builds.
The reprojection code is unchanged from 0.1.14.

- Reproject GeoSeries and GeoDataFrames with threads or spawned processes.
  The default uses a single worker and leaves repair disabled.
- Opt into bounded iterative repair for lines, rings and polygons that become
  invalid during reprojection. The solver checks the inverse geometry and
  preserves vertex order, part order, holes and ring closure.
- Transform single-coordinate batches with the scalar pyproj API to avoid a
  NumPy deprecation warning with pyproj 3.7.1.
- Use the standalone function or apply the optional method patch for
  GeoPandas 1.1.3 or 1.2.0.

The repair step may change coordinates. Retain the original layer for exact
recovery and check shared boundaries separately for polygon coverages.
