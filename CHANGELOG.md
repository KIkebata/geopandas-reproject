# Release notes

## 0.1.21

- Add `on_repair_failure` for iterative repair. Choose `"raise"` (the default),
  `"null"`, `"keep"` or `"drop"`. Invalid inputs in repair mode and projection
  errors remain fatal. Dropping rows is incompatible with in-place updates.
- Summarize continued failures in one `RepairWarning` before updating the
  GeoDataFrame. Preserve source row order across threads and processes.
- Update the GeoPandas 1.1.1, 1.1.3 and 1.2.0 method patches.

## 0.1.20

- Support GeoPandas 1.1.1 in the standalone function and add an optional
  method patch for the upstream v1.1.1 tag. The NumPy and pandas minimum
  versions and the reprojection algorithm are unchanged.

## 0.1.19

- Require pandas 2.2.2 or later to avoid incompatible NumPy 2 wheels.
- Normalize the repair limit once per call so a NumPy float32 limit is
  enforced at double precision on both NumPy 1.x and 2.x.
- Format numeric index labels consistently in errors, including MultiIndex
  levels. Add a regression check for overflowing edge candidate counts.

## 0.1.18 (local baseline)

- Support NumPy 1.24–1.26 on Python 3.10 and 3.11, and NumPy 1.26 on
  Python 3.12 with GeoPandas 1.1.3. Install with `"numpy<2"` to keep NumPy 1.x.
  GeoPandas 1.2 continues to require NumPy 2.
- Use 64-bit cumulative weights and native-width indices for coordinate
  offsets and polygon repair on Windows with NumPy 1.x.

## 0.1.17 (local baseline)

- Select a fixed XY projection once for eligible four-thread Polygon and
  MultiPolygon layers. Each worker owns its forward transformer. Iterative
  repair reserves one slot for the caller and creates the inverse on demand.
- Keep the 100,000-coordinate cutoff. Use up to 16 slices, or 32 for layers
  with at least 10,000 rows and one million coordinates to limit peak memory.
- Recheck PROJ settings on reuse and before returning. Resolve competing
  validation and projection errors in input order using the serial path.

## 0.1.16 (local baseline)

- Treat `n_jobs` as a maximum. Ordinary conversion and iterative repair run
  without a pool at or below 100,000 coordinates on both backends. Larger
  inputs reuse the same counts for partitioning. Missing and empty rows
  contribute zero to the cutoff and retain their place in the result.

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
