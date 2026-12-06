# Reprojection benchmarks

The first public release is 0.1.15. The tables include measurements
from earlier development builds. Commands comparing multiple versions require
local copies of those wheels, which are excluded from this repository.
To benchmark the installed version alone, use the
[single-version runner](../README.md#reproduce-the-measurements).

## Version 0.1.21 · Continuing after iterative repair failures

On Windows we compared wheels in the same Python process within each PROJ
environment. The runs used Python 3.12, GeoPandas 1.2.0, NumPy 2.5.5,
Shapely 2.2.0 and pyproj 3.8.0. The inputs were EPSG:6677 to 4326, seed
20261128. Ordinary transformation invalidated 13 of 1,000 and 156 of
10,000 synthetic crowns. The XYZ MultiPoint workload has 5,000 rows of
two points each. Each timed call includes worker startup and assembly.
WKB checks and input generation ran outside timing.

Times are median milliseconds [Q1, Q3] after warm-up, with randomized
order over 11 repetitions for crowns and 31 for MultiPoint. Change is
relative to 0.1.20. Memory columns give the median of three measurements
in MiB, in release order (0.1.20 / candidate). Peak RSS and the increase
from the warmed baseline used fresh child processes. The two PROJ environments
sampled memory concurrently in separate processes. Timing ran separately
from memory sampling and allocation tracing, one environment at a time.
Small differences may be noise.

### PROJ 9.8.1

| Input | Workers | Method | 0.1.20 | 0.1.21 | Change | Peak RSS | RSS increase | Traced peak |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 crowns | 1 | ordinary | 19.12 [18.98, 19.36] | 19.14 [19.05, 19.19] | +0.1% | 116.42 / 116.90 | 4.43 / 4.54 | 3.80 / 3.80 |
| 1,000 crowns | 4 | ordinary | 9.06 [8.88, 9.87] | 9.23 [9.16, 9.37] | +2.0% | 115.94 / 115.82 | 3.80 / 4.01 | 1.05 / 1.05 |
| 1,000 crowns | 1 | iterative | 39.59 [38.86, 39.68] | 39.71 [39.34, 39.81] | +0.3% | 116.70 / 117.02 | 4.14 / 4.32 | 3.81 / 3.81 |
| 1,000 crowns | 4 | iterative | 19.58 [19.22, 19.86] | 19.39 [18.87, 19.64] | -1.0% | 116.66 / 116.81 | 3.91 / 3.55 | 0.80 / 0.84 |
| 10,000 crowns | 1 | ordinary | 192.05 [190.89, 192.23] | 192.23 [191.61, 193.58] | +0.1% | 190.61 / 190.12 | 48.30 / 48.23 | 37.90 / 37.90 |
| 10,000 crowns | 4 | ordinary | 55.04 [54.22, 57.30] | 55.10 [54.35, 57.39] | +0.1% | 173.56 / 174.21 | 31.37 / 31.51 | 5.36 / 5.38 |
| 10,000 crowns | 1 | iterative | 398.54 [395.71, 400.65] | 398.34 [398.03, 403.83] | -0.1% | 190.93 / 190.34 | 48.42 / 48.40 | 38.06 / 38.06 |
| 10,000 crowns | 4 | iterative | 131.24 [130.02, 132.84] | 127.76 [125.84, 128.17] | -2.6% | 174.97 / 174.73 | 32.45 / 32.29 | 4.09 / 4.24 |
| MultiPoint | 1 | ordinary | 6.17 [6.11, 6.34] | 6.27 [6.11, 6.38] | +1.6% | 111.07 / 111.15 | 2.00 / 1.91 | 0.58 / 0.58 |

Four-thread iterative speedup was 2.02 / 2.05 times for 1,000 crowns and 3.04 / 3.12 times for 10,000 crowns.

### PROJ 9.9.0

| Input | Workers | Method | 0.1.20 | 0.1.21 | Change | Peak RSS | RSS increase | Traced peak |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 crowns | 1 | ordinary | 18.76 [18.65, 19.12] | 18.74 [18.67, 18.97] | -0.1% | 107.38 / 107.59 | 4.11 / 4.43 | 3.80 / 3.80 |
| 1,000 crowns | 4 | ordinary | 8.99 [8.82, 9.32] | 9.21 [8.98, 9.64] | +2.4% | 107.44 / 106.96 | 4.00 / 3.69 | 1.05 / 1.05 |
| 1,000 crowns | 1 | iterative | 38.58 [38.20, 38.91] | 39.14 [38.42, 39.24] | +1.4% | 107.97 / 108.21 | 4.57 / 4.59 | 3.81 / 3.81 |
| 1,000 crowns | 4 | iterative | 19.46 [19.18, 20.26] | 19.22 [18.99, 19.43] | -1.2% | 107.13 / 107.51 | 3.46 / 3.96 | 0.83 / 0.83 |
| 10,000 crowns | 1 | ordinary | 189.40 [188.04, 189.67] | 189.48 [188.68, 190.18] | +0.0% | 181.32 / 181.43 | 48.18 / 48.40 | 37.90 / 37.90 |
| 10,000 crowns | 4 | ordinary | 57.34 [55.63, 58.41] | 57.07 [56.36, 58.67] | -0.5% | 164.70 / 164.90 | 31.14 / 31.56 | 5.38 / 5.38 |
| 10,000 crowns | 1 | iterative | 404.51 [395.60, 406.64] | 406.19 [401.65, 409.30] | +0.4% | 181.52 / 181.55 | 48.14 / 48.35 | 38.06 / 38.06 |
| 10,000 crowns | 4 | iterative | 134.26 [132.89, 135.12] | 128.30 [126.97, 129.43] | -4.4% | 165.66 / 165.26 | 32.06 / 31.75 | 4.13 / 4.13 |
| MultiPoint | 1 | ordinary | 6.25 [6.22, 6.34] | 6.25 [6.22, 6.33] | -0.1% | 101.61 / 102.08 | 1.58 / 1.57 | 0.58 / 0.58 |

Four-thread iterative speedup was 1.98 / 2.04 times for 1,000 crowns and 3.01 / 3.17 times for 10,000 crowns.

### Failure handling

On PROJ 9.8.1 we also compared actions with four threads. The scattered
case uses 10,000 crowns. The concentrated case has 1,000 crowns with a
narrow gap in every outline. With the default limit all repairs succeeded.
With a zero limit, every newly invalid feature immediately exhausts the
allowed displacement. This skips the iterative search, so those times
measure how long it takes to handle rows that fail immediately.
Each call includes capturing the warning. Outside the timer we checked
the geometry bytes, original row IDs, index, CRS and warning counts.
The default action with a zero limit would stop on the first failure.

| Scenario | Action | Bound (m) | Failed rows | Output rows | Median ms [Q1, Q3] | Peak RSS (MiB) | RSS increase (MiB) |
|---|---|---:|---:|---:|---:|---:|---:|
| sparse | raise | 1e-06 | 0 | 10,000 | 126.69 [126.61, 128.47] | 174.33 | 32.48 |
| sparse | null | 1e-06 | 0 | 10,000 | 126.86 [126.58, 127.61] | 174.51 | 32.80 |
| sparse | keep | 0 | 156 | 10,000 | 116.93 [116.06, 117.71] | 174.14 | 32.27 |
| sparse | null | 0 | 156 | 10,000 | 117.58 [116.75, 119.33] | 173.96 | 32.33 |
| sparse | drop | 0 | 156 | 9,844 | 117.36 [116.60, 119.56] | 174.40 | 32.39 |
| concentrated | raise | 1e-06 | 0 | 1,000 | 131.66 [128.53, 132.67] | 115.91 | 3.81 |
| concentrated | null | 1e-06 | 0 | 1,000 | 129.92 [128.54, 133.78] | 115.15 | 3.56 |
| concentrated | keep | 0 | 265 | 1,000 | 16.31 [15.73, 16.54] | 115.68 | 3.47 |
| concentrated | null | 0 | 265 | 1,000 | 16.35 [16.00, 16.67] | 115.91 | 3.62 |
| concentrated | drop | 0 | 265 | 735 | 16.84 [16.60, 17.63] | 115.43 | 3.67 |

### Regression checks

On each PROJ version, all 1,844 private cases (461 features in six layers
and four targets per layer) matched GeoPandas for ordinary projection and
the 0.1.20 wheel for iterative repair, byte for byte. The 929 newly invalid
features were repaired. The remaining 915 retained the ordinary projection.
The comparison included serial, thread and spawn settings. Small calls use
the serial cutoff, so we also embedded the 1,546 non-identity cases in
larger inputs above the cutoff and checked the original rows on real pools.

At a zero displacement limit the 929 invalid projections were kept, marked
missing or dropped as requested. We checked the warning counts per call.
Tests also check exact types for rings, nested member order, input
preservation, duplicate labels, and exception order across backends.

### Reproduction

Install the candidate wheel and the benchmark dependencies. Supply the
two wheels in release order. The first command compares releases and the
second runs the continuation cases on the installed candidate.

```console
python benchmarks/coordinate_buffers.py --wheels OLD.whl NEW.whl --output wheels.json
python benchmarks/repair_failures.py --output failures.json
```

## Version 0.1.19 · NumPy scalar compatibility

We compared the 0.1.18 wheel with the API changes included in 0.1.19 on
Windows, Python 3.10.20, GeoPandas 1.1.3, pandas 2.3.3, Shapely 2.1.2,
pyproj 3.7.1 and PROJ 9.5.1. The repair limit is converted once per call
when repair is enabled. Index formatting runs only on failure.

The table shows median milliseconds per call, **0.1.18 → 0.1.19**. Each
pair ran in alternating order after a warm-up. We used 12 pairs for crowns
and 24 pairs of two calls each for MultiPoint. All projections used
EPSG:6677 to 4326. The synthetic crowns used seed 20261128, with 13 and
156 repairs respectively. We checked WKB outside the timed interval.

| Input | Workers | Repair | NumPy 1.24.0 | NumPy 2.2.6 |
|---|---:|---|---:|---:|
| 1,000 crowns | 4 | Off | 11.28 → 10.93 | 12.12 → 11.94 |
| 1,000 crowns | 4 | Iterative | 25.66 → 25.09 | 25.76 → 25.55 |
| 10,000 crowns | 4 | Off | 67.89 → 67.29 | 66.93 → 66.09 |
| 10,000 crowns | 4 | Iterative | 179.91 → 177.85 | 174.81 → 176.79 |
| 10,000 crowns | 1 | Iterative | 419.63 → 421.46 | 417.60 → 416.91 |
| 5,000 MultiPoints | 1 | Off | 6.71 → 6.67 | 6.94 → 7.10 |

With separately loaded worker modules, a follow-up comparison of MultiPoint
showed about 0.08 ms extra per call on both stacks. To isolate the API change,
we then shared the worker module and transformer cache within each pair,
reversed the API loading order and tested both worker modules. Across 160
balanced four-batch blocks per stack, the median paired difference was
−0.007 ms and −0.011 ms respectively. The isolated API comparison showed
no consistent slowdown. Small changes in the full-call medians remain
within the variation observed on this machine.

## Version 0.1.17 · Polygon scheduling

With four available thread slots and more than 100,000 coordinates, the
caller selects a fixed horizontal operation for eligible 2D polygons. Each
worker builds a private forward transformer from that definition. For iterative
repair, three workers project disjoint ranges into a preallocated object array.
The caller processes invalid positions in row order as each range becomes
available. It creates the inverse only for the first repair. Projection and
validation failures can replay serially to preserve the earliest diagnostic.

Both local wheels ran in one Python process per stack on the Windows machine
described below. Seed 20261128, EPSG:6677 to 4326, 123 coordinates per crown.
There were 13 invalid projections per 1,000-row fixture and 156 per 10,000-row
fixture. Each method had one warm-up and seven shuffled timed calls. The
timings include pool creation, transformer setup, assembly and shutdown.
The per-thread CRS cache on the caller is warm. Input generation, verification
and tracing were outside those intervals. Each result matched 0.1.16 serial WKB.

| PROJ | Rows | Repair | Serial ms, old → new | Four slots ms, old → new | Four slots peak MiB, old → new |
|---|---:|---|---:|---:|---:|
| 9.8.1 | 1,000 | Off | 19.50 → 19.40 | 29.01 → 9.48 | 2.004 → 1.054 |
| 9.8.1 | 1,000 | Iterative | 39.31 → 38.90 | 53.28 → 23.76 | 1.511 → 0.837 |
| 9.8.1 | 10,000 | Off | 193.99 → 192.81 | 85.13 → 72.20 | 5.487 → 5.380 |
| 9.8.1 | 10,000 | Iterative | 399.13 → 404.76 | 186.71 → 177.50 | 5.000 → 4.226 |
| 9.9.0 | 1,000 | Off | 19.70 → 19.58 | 83.60 → 9.84 | 1.051 → 1.052 |
| 9.9.0 | 1,000 | Iterative | 40.43 → 39.51 | 162.48 → 24.35 | 1.096 → 0.826 |
| 9.9.0 | 10,000 | Off | 195.80 → 193.22 | 90.56 → 71.80 | 5.506 → 5.364 |
| 9.9.0 | 10,000 | Iterative | 408.73 → 406.62 | 199.46 → 181.50 | 4.999 → 4.220 |

All values are medians. Peak memory uses five additional tracemalloc calls
per method and excludes native-only allocations. The 1,000-row ordinary
peak on 9.9.0 was essentially unchanged. In a separate 16-slice experiment,
10,000 crowns peaked near 10.04 MiB without repair and 7.71 MiB with repair.
Keeping 32 slices for at least 10,000 rows and one million coordinates
reduced both peaks. Smaller eligible layers use up to 16 slices.

### Correctness and limits

On both stacks we compared the two wheels on six private layers, 461 features
and four destinations. Serial, four requested threads and four requested
processes matched for all 1,844 ordinary and 1,844 repaired outputs, including
CRS, attributes and index order. All 929 invalid projections became valid.
The other 915 retained their ordinary WKB. Only one layer exceeded the default
cutoff. A second comparison disabled the cutoff in the candidate so smaller
eligible layers exercised the polygon path as well. Across ordinary and
iterative calls combined, the polygon path processed 1,440 rows under the
default policy and 3,046 with the cutoff disabled. Both comparisons had zero
WKB differences. No private coordinates are included.

The new schedule only applies with four available thread slots. It retains
the existing projection and repair kernels. Tests cover input-order failures
within and across slices, mixed XY/XYZ rings, late grid changes, cached
transformers, process parity and failure before in-place commit. A failed
batch can incur the cost of a serial replay. These timings describe successful
calls on one Windows host. Results for other hardware and dense repairs may
differ.

The [full table](../benchmarks/polygon_threads.csv) includes quartiles and
serial peaks. Run the following with actual wheel paths and PROJ_NETWORK=OFF.
The benchmark loads the trusted wheel sources under distinct package names.

```console
python benchmarks/polygon_threads.py --wheels BASELINE.whl CANDIDATE.whl --out paired.json
```

## Version 0.1.16 · Automatic scheduling

For a call requesting multiple workers, the extension runs serially through
100,000 coordinates inclusive. It counts coordinate tuples in the active
geometry array before starting a pool. It reuses the counts to divide larger
inputs. This applies to threads and spawned processes, with or without repair.

### Choosing the cutoff

We compared 0.1.15 with one and four threads on Windows 11, Ryzen 7 5700X,
GeoPandas [8619b6820b](https://github.com/geopandas/geopandas/commit/8619b6820b5352503ae1a4e0a308d18277661c7b),
pyproj 3.8.0, Shapely 2.2.0 and NumPy 2.5.5. Two builds used Python 3.12.10
with PROJ 9.8.1 and Python 3.12.16 with PROJ 9.9.0. The builds also differ in
packaging. Each build covered three EPSG pairs (4326 to 3857, 4326 to 32654,
6677 to 4326), five geometry types (Point, MultiPoint, LineString, Polygon,
MultiPolygon) and four coordinate counts (20k, 50k, 100k, 200k).

For each cutoff, select the serial median at or below the limit and the
four-thread median above it. Count each of the 120 cases once if that choice
took over 110% of the faster median. These estimates use five timed calls per
method after warm-up, with repair off. They exclude the new counting cost on
the serial route. The separate wheel comparison below includes it.

| Serial through | PROJ 9.8.1 | PROJ 9.9.0 | Total over 110% |
|---:|---:|---:|---:|
| Always four threads | 36 | 46 | 82 |
| 20,000 | 21 | 31 | 52 |
| 50,000 | 8 | 16 | 24 |
| **100,000** | **6** | **5** | **11** |
| 200,000 | 15 | 4 | 19 |

The cutoff balances these particular cases. It can give up a speedup for UTM
polygons at 100k and still start an expensive pool for JGD2011 at 200k.
Other CPUs, thread counts, spawn costs and repair densities may call for
different limits. In 0.1.16, serial execution won for the 1,000 crowns below.

### Release comparison

Both wheels ran on the same inputs in shuffled order. Values are median
milliseconds for `n_jobs=4` over seven calls per wheel after one warm-up.
Timing includes scheduling, pool startup, output assembly and teardown.
Every call was checked against 0.1.15 serial WKB, and ordinary output against
the unmodified GeoPandas checkout. Input WKB was checked after each workload.

| Workload | Coordinates | PROJ 9.8.1, 0.1.15 → 0.1.16 | PROJ 9.9.0, 0.1.15 → 0.1.16 |
|---|---:|---:|---:|
| Points, 4326 → 3857 | 20,000 | 18.42 → 9.57 | 22.67 → 10.05 |
| Points, 4326 → 32654 | 20,000 | 20.64 → 11.15 | 22.45 → 11.23 |
| Points, 6677 → 4326 | 20,000 | 35.07 → 10.98 | 96.20 → 12.51 |
| 5,000 XYZ MultiPoints, 6677 → 4326 | 10,000 | 29.33 → 6.18 | 90.49 → 6.82 |
| 1,000 crowns, 6677 → 4326 | 123,000 | 32.50 → 32.91 | 94.91 → 94.36 |
| 10,000 crowns, 6677 → 4326 | 1,230,000 | 83.11 → 86.26 | 86.59 → 88.02 |
| Same, with iterative repair | 1,230,000 | 185.02 → 187.51 | 200.64 → 196.85 |

All 60 comparisons at 20k and 50k improved. At 100k, 27 of 30 improved.
Above the cutoff the 10,000-crown workload still uses the previous scheduling
strategy. Its new serial repair medians were 400.53 and 394.88 ms.

We also replayed the upstream ASV 20,000-point fixture with the two wheels
and integer EPSG codes (4326 → 32610). At four requested workers, median
time fell from 20.20 to 12.10 ms and from 27.11 to 13.02 ms, respectively.
The same points with legacy `+init` syntax took 85.66 → 12.46 ms and
104.16 → 12.80 ms. The separate upstream scheduling prototype is described
in the [discussion notes](upstream.md).

On six private layers (461 features and four targets each), both builds
matched the baseline for all 1,844 ordinary outputs and all 1,844 iterative
outputs. We requested serial execution, four threads and four processes.
One layer exceeded the cutoff. All 929 invalid projections became valid,
and the other 915 retained their ordinary WKB. Only totals are reported.

The [synthetic measurements](../benchmarks/scheduling.csv) include quartiles and sample
counts. To reproduce, use the same GeoPandas environment for both wheels,
set PROJ_NETWORK=OFF and substitute the paths to the two built wheels.
Run each command separately, without other benchmarks running.

```console
python benchmarks/scheduling.py --wheels OLD.whl --repeats 5 --out calibrate.json
python benchmarks/scheduling.py --wheels OLD.whl NEW.whl --repeats 7 --out compare.json
```

Use the original wheel filenames, which carry the version numbers.

## Version 0.1.14 · Single-coordinate batches

On Python 3.10, pyproj 3.7.1 and NumPy 2.2.6, passing a length-one NumPy
array for each axis triggers a scalar-conversion deprecation warning. Splitting
four single-member MultiPoints across two workers exposes this warning even
when the serial call succeeds. Version 0.1.14 passes one scalar per axis when
a batch contains just one coordinate and writes the result into the same row.
The regression tests promote deprecation warnings to exceptions in the parent
and spawned workers. They check XY and XYZ output and the exact diagnostic
for a member outside the projection domain.

Both release wheels ran in shuffled order in the same Windows interpreter for
each PROJ installation. The 10,000 crowns include 156 repairs. The MultiPoint
timing uses 5,000 two-member XYZ geometries with repair disabled. These
workloads measure the impact on the usual bulk path. Timing uses 11 crown or
31 MultiPoint calls per version after warm-up. Three separate calls measured
peak traced allocations and three fresh processes measured peak RSS. Each RSS
trial set a new Windows working-set maximum during conversion.

| PROJ | Workload | Median time (ms), 0.1.13 → 0.1.14 | Peak traced (MiB) | Process peak RSS (MiB) |
|---|---|---:|---:|---:|
| 9.8.1 | Crowns, serial | 401.47 → 404.82 | 38.06 → 38.06 | 188.24 → 188.07 |
| 9.8.1 | Crowns, 4 threads | 142.64 → 142.30 | 5.00 → 5.00 | 173.90 → 174.66 |
| 9.8.1 | MultiPoint, serial | 6.117 → 6.145 | 0.576 → 0.576 | 108.70 → 108.57 |
| 9.9.0 | Crowns, serial | 400.58 → 401.05 | 38.06 → 38.06 | 178.59 → 178.64 |
| 9.9.0 | Crowns, 4 threads | 151.81 → 154.58 | 5.00 → 5.00 | 163.32 → 163.19 |
| 9.9.0 | MultiPoint, serial | 6.176 → 6.231 | 0.576 → 0.576 | 98.76 → 99.00 |

Four threads achieved 2.84× and 2.59× the serial repair speed in 0.1.14.
The timing interquartile ranges overlapped between releases for each workload
on each installation. The largest change in process peak RSS was +0.75 MiB.
[Benchmark script](../benchmarks/coordinate_buffers.py) ·
[PROJ 9.8.1 samples](../benchmarks/buffers-0114-proj981.json) ·
[PROJ 9.9.0 samples](../benchmarks/buffers-0114-proj990.json)

On both installations, the six supplied layers produced the same iterative
WKB as 0.1.13 for all 1,844 projections in serial, with four threads and with
four spawned processes. The 929 repaired cases passed validity checks, the
other 915 retained their ordinary projected coordinates, and each input kept
its original WKB and CRS. A separate Python 3.10 / PROJ 9.5.1 run also
matched 0.1.13 on all 1,844 cases with the same repair counts. On Python 3.10
the 13 added test cases pass with deprecation warnings promoted to errors.
The reference calls in five older test cases triggered the same warning in
official GeoPandas 1.1.3. In the revised tests GeoPandas projects two copies
of the input together and the first half supplies the expected rows. Each
nonempty XY or XYZ batch then contains at least two vertices. Across the three
installations these reference rows matched the original WKB, index and CRS.
The singleton regression also exercises one and two vertices per worker chunk,
including a failing vertex at the same row and member position. A separate
review compared 8,658 XY and XYZ vertices per installation across 13 CRS pairs.
The single-coordinate results matched the bulk pyproj output bit for bit,
including at the tested domain boundaries and for nonfinite ordinates.

## Version 0.1.13 · MultiPoint writeback and four-thread crown repair

### Did writeback slow down MultiPoint in 0.1.12?

On the same 5,000 two-member XYZ MultiPoints, copying the three transformed
axes into an existing interleaved array cost 7–10 µs more than stacking the
axes. This did not yield a reproducible increase in the roughly 6 ms public
call. Reconstructing the points from the resulting contiguous rows recovered
some of that time, particularly on the PROJ 9.8.1 installation.

| Paired difference, µs (0.1.12 minus 0.1.11) | PROJ 9.8.1 | PROJ 9.9.0 |
|---|---:|---:|
| Entire public call | −28.8 [−82.1, +10.5] | −29.3 [−75.1, +32.7] |
| Only swap the point kernel, rest of 0.1.12 held fixed | −97.7 [−172.0, −9.6] | −7.1 [−51.1, +65.4] |
| Assemble transformed axes only | +10.24 [+10.04, +10.44] | +6.79 [+6.64, +7.01] |
| Rebuild from the same values, contiguous rows versus contiguous columns | −35.8 [−52.3, −12.1] | −9.5 [−29.7, +9.2] |
| Control, identical 0.1.12 calls | +37.6 [−81.9, +93.6] | −6.8 [−60.2, +39.0] |

Each of three fresh interpreters ran one warm-up block and 32 measured blocks.
Each block ran both alternatives twice in randomized ABBA or BAAB order.
The table reports the median paired difference and a 95% bootstrap interval
resampling groups of four adjacent blocks within each interpreter. Verification
of WKB or coordinate values ran outside the timer. The earlier increases of
45.5 and 11.8 µs are compatible with the variation in the identical-call control.
The isolated medians come from separate experiments and cannot be added.
[Attribution script](../benchmarks/point_writeback.py) ·
[PROJ 9.8.1 samples](../benchmarks/multipoint-attribution-proj981.json) ·
[PROJ 9.9.0 samples](../benchmarks/multipoint-attribution-proj990.json)

### Where the four crown threads spend time

The same 10,000 crowns contain 1.23 million coordinates and require 156 repairs.
In seven instrumented 0.1.12 calls after warm-up, projection and validation
accounted for the largest sums across workers. The single concurrent repair
occupied the lock for 94–123 ms. Waiting workers can overlap another worker's
repair, and repairs can overlap projection and validation in other threads.
Only the first row measures elapsed time for the entire call.

| Median, ms | PROJ 9.8.1 | PROJ 9.9.0 |
|---|---:|---:|
| Whole call, elapsed | 154.7 | 204.3 |
| Coordinate transformation including writeback, summed across workers | 184.4 | 230.3 |
| Of the preceding row, time inside pyproj | 178.9 | 223.3 |
| Geometry validity outside repair, summed across workers | 152.9 | 218.3 |
| Polygon reconstruction outside repair, summed across workers | 12.5 | 17.6 |
| Time holding the repair lock | 94.3 | 122.6 |
| Time waiting for the repair lock, summed across workers | 31.0 | 41.6 |

Version 0.1.13 removes incident endpoints before constructing sparse vertex–edge
candidates and reuses the unit scale and ellipsoid during displacement checks.
The same exact distance filter, displacement bound and reverse-validity checks
still apply. The worker-local ellipsoid cache holds only the last CRS. Point
batches return Shapely's own transformed coordinate buffer, avoiding another
coordinate copy during reconstruction.
[Profiling script](../benchmarks/crown_profile.py) ·
[0.1.12 stages, PROJ 9.8.1](../benchmarks/profile-012-proj981.json) ·
[0.1.12 stages, PROJ 9.9.0](../benchmarks/profile-012-proj990.json)

Without instrumentation, 32 balanced blocks on each installation measured the
following time saved by 0.1.13. The full call includes thread pool setup and
result assembly. An additional measurement projects the crowns once, then times
just the same 156 repairs in sequence. Intervals use the block bootstrap above.

| Median time saved, ms [95% interval] | PROJ 9.8.1 | PROJ 9.9.0 |
|---|---:|---:|
| Four-thread public call | 2.54 [0.84, 3.54] | 5.35 [4.86, 5.40] |
| 156 repairs in isolation | 6.80 [6.49, 7.03] | 7.33 [7.29, 7.48] |

The calls and isolated repairs produced the same WKB as 0.1.12.
[PROJ 9.8.1 paired samples](../benchmarks/crown-pairs-013-proj981.json) ·
[PROJ 9.9.0 paired samples](../benchmarks/crown-pairs-013-proj990.json)

### End-to-end time and peak memory versus 0.1.12

The previous release's benchmark also ran unchanged on both wheels. Values are
medians for 0.1.12 → 0.1.13, using 11 shuffled calls per crown configuration
and 31 per MultiPoint configuration. Memory was measured separately, with three
traced-allocation and three fresh-process RSS trials per configuration. In all
RSS trials the measured call set a new Windows maximum working set.

| PROJ | Workload | Time (ms) | Peak traced (MiB) | Process peak RSS (MiB) |
|---|---|---:|---:|---:|
| 9.8.1 | Crowns, serial | 418.38 → 416.08 | 38.06 → 38.06 | 188.39 → 188.39 |
| 9.8.1 | Crowns, 4 threads | 191.39 → 186.84 | 5.00 → 5.00 | 173.22 → 173.54 |
| 9.8.1 | MultiPoint, serial | 6.452 → 6.259 | 0.805 → 0.576 | 108.62 → 108.46 |
| 9.9.0 | Crowns, serial | 424.93 → 416.21 | 38.06 → 38.06 | 178.34 → 178.44 |
| 9.9.0 | Crowns, 4 threads | 201.95 → 201.69 | 5.00 → 5.00 | 163.74 → 164.55 |
| 9.9.0 | MultiPoint, serial | 6.483 → 6.327 | 0.805 → 0.576 | 99.16 → 98.77 |

Four-thread speedups over 0.1.13 serial repair were 2.23× and 2.06×. Serial
crowns retain the 18.77 MiB traced saving over 0.1.11. The four-thread traced
peak remained about 5 MiB, while the median process peak rose by 0.32 and
0.81 MiB. MultiPoint reduced peak traced allocation by a further 28%.
In both environments, all 1,844 supplied crown cases matched 0.1.12 WKB
in serial, with four threads and with four spawned processes. These included
929 repairs and 915 unchanged ordinary projections. Input WKB and CRS were
preserved.
[Benchmark script](../benchmarks/coordinate_buffers.py) ·
[PROJ 9.8.1 timing and memory samples](../benchmarks/buffers-0113-proj981.json) ·
[PROJ 9.9.0 timing and memory samples](../benchmarks/buffers-0113-proj990.json)

## Version 0.1.12 · Coordinate buffer reuse

The projection workers copy each transformed axis into the coordinate array
that Shapely extracted for that batch. In the serial crown workload this saves
one 1,230,000-by-2 float64 array, or 18.77 MiB of peak traced allocations.
Four-thread calls work on smaller batches and save less peak memory.

Each cell shows the median for 0.1.11 → 0.1.12 on the same Windows installation.

| PROJ | Workload | Time (ms) | Peak traced (MiB) | Process peak RSS (MiB) | RSS increase during call (MiB) |
|---|---|---:|---:|---:|---:|
| 9.8.1 | Crowns, serial | 409.23 → 407.38 | 56.83 → 38.06 | 207.04 → 188.48 | 67.23 → 48.40 |
| 9.8.1 | Crowns, 4 threads | 143.28 → 142.75 | 5.60 → 5.00 | 174.75 → 173.85 | 34.34 → 32.86 |
| 9.8.1 | MultiPoint, serial | 6.168 → 6.214 | 1.034 → 0.805 | 108.98 → 108.75 | 2.54 → 2.14 |
| 9.9.0 | Crowns, serial | 404.36 → 401.72 | 56.83 → 38.06 | 196.93 → 178.21 | 67.20 → 48.57 |
| 9.9.0 | Crowns, 4 threads | 151.76 → 149.98 | 5.22 → 4.43 | 163.64 → 163.01 | 32.82 → 31.73 |
| 9.9.0 | MultiPoint, serial | 6.173 → 6.185 | 1.034 → 0.805 | 99.27 → 98.94 | 2.20 → 1.96 |

Both wheels ran in shuffled order using EPSG:6677 to EPSG:4326. Each crown
configuration projected 10,000 polygons and repaired 156. Each MultiPoint call
projected 5,000 two-member XYZ geometries with repair disabled. Timing covered
the full call, excluded one warm-up, and used 11 crown or 31 MultiPoint calls.
The two releases' timing interquartile ranges overlapped for every workload.
The four-thread crown medians were 2.85× and 2.68× faster than serial repair
in 0.1.12 on PROJ 9.8.1 and 9.9.0, respectively.

Memory was measured separately from timing. Three calls recorded Python and
NumPy allocations using tracemalloc. Three fresh processes per configuration
measured resident memory after preparing the input and warming up on four rows.
The Windows maximum working set increased during every measured call, so the
reported RSS includes short-lived peaks between samples. WKB verification
ran after measuring each call.
[PROJ 9.8.1 samples](../benchmarks/buffers-0112-proj981.json) ·
[PROJ 9.9.0 samples](../benchmarks/buffers-0112-proj990.json) ·
[Benchmark script](../benchmarks/coordinate_buffers.py)

On both PROJ installations, all 1,844 projections of the six supplied layers
matched the 0.1.11 iterative WKB in serial, with four threads and with four
spawned processes. The inputs retained their original WKB and CRS. The 929
repairs and 915 ordinary projections matched their references.

## Version 0.1.11 · Comparison with 0.1.10

The two release wheels ran in the same Windows interpreter on each PROJ
installation. The benchmark shuffled the call order, excluded one warm-up per
configuration and checked the WKB after each call. Times include pool startup
and result assembly. The crowns workload reprojected 10,000 features, including
156 iterative repairs, from EPSG:6677 to EPSG:4326. The MultiPoint workload
projected 5,000 two-member XYZ features in serial with repair disabled.

| PROJ | Release | Crowns serial, ms | Crowns 4 threads, ms | Serial / 4 threads | MultiPoint serial, ms |
|---|---|---:|---:|---:|---:|
| 9.8.1 | 0.1.10 | 417.3 | 189.9 | 2.198× | 6.291 |
| 9.8.1 | 0.1.11 | 418.2 | 193.0 | 2.166× | 6.329 |
| 9.9.0 | 0.1.10 | 409.4 | 200.6 | 2.041× | 6.299 |
| 9.9.0 | 0.1.11 | 408.1 | 203.8 | 2.002× | 6.354 |

Four-thread crown medians over 11 calls increased by 1.66% on PROJ 9.8.1
and 1.60% on 9.9.0. MultiPoint medians over 31 calls increased by 0.61% and
0.87%. Both workloads' interquartile ranges overlapped between releases on
each installation. On 9.9.0 the observed speedup was just above 2×.
[PROJ 9.8.1 samples and quartiles](../benchmarks/paired-0111-proj981.json) ·
[PROJ 9.9.0 samples and quartiles](../benchmarks/paired-0111-proj990.json)

On the six supplied layers, all 1,844 iterative outputs matched the 0.1.10
WKB on both PROJ installations in serial, with four threads and with four
spawned processes. Repair restored validity in 929 projections. The other
915 retained the ordinary projected coordinates.

## Version 0.1.10 · Comparison with 0.1.9

On each Windows installation, both wheels projected the same 10,000 crowns
from EPSG:6677 to EPSG:4326, including iterative repair of 156 polygons.
The point workload projected 5,000 two-member XYZ MultiPoints in serial
with repair disabled. The benchmark shuffled call order, discarded one
warm-up per configuration, and checked projected WKB outside the timer.
The table reports end-to-end medians of 11 crown calls and 31 point calls.

| PROJ | Release | Crowns serial (ms) | Crowns, 4 threads (ms) | Serial / 4 threads | MultiPoint serial (ms) |
|---|---|---:|---:|---:|---:|
| 9.8.1 | 0.1.9 | 409.9 | 190.7 | 2.15× | 6.321 |
| 9.8.1 | 0.1.10 | 414.3 | 189.7 | 2.18× | 6.486 |
| 9.9.0 | 0.1.9 | 419.9 | 202.5 | 2.07× | 6.581 |
| 9.9.0 | 0.1.10 | 419.9 | 207.0 | 2.03× | 6.444 |

Relative to 0.1.9 measured in the same run, four-thread median times
changed by −0.50% and +2.21% on PROJ 9.8.1 and 9.9.0, respectively.
MultiPoint medians changed by +2.60% and −2.09%. The two releases'
interquartile ranges overlap for both workloads on each installation.
[PROJ 9.8.1 samples and quartiles](../benchmarks/paired-0110-proj981.json) ·
[PROJ 9.9.0 samples and quartiles](../benchmarks/paired-0110-proj990.json)

On the six supplied layers, all 1,844 iterative results from 0.1.10
matched the 0.1.9 WKB on both PROJ versions in serial, with four threads
and with four spawned processes. Repair restored validity in 929 cases.
The other 915 retained the ordinary projected vertices.

## Version 0.1.9 · Vertex and error preservation

The 0.1.8 and 0.1.9 wheels were timed in the same Python process on each
Windows installation. For the crown timings, each call projects 10,000
features (1,230,000 coordinates) from EPSG:6677 to EPSG:4326 and repairs
156 invalid projections. The MultiPoint timings cover serial projection of
5,000 two-member XYZ features with repair disabled. The benchmark shuffles
call order, excludes one warm-up per configuration and checks every result
against reference WKB outside the timer.

| PROJ | Version | Crowns serial (ms) | Crowns, 4 threads (ms) | Serial / 4 threads | MultiPoint serial (ms) |
|---|---|---:|---:|---:|---:|
| 9.8.1 | 0.1.8 | 398.0 | 139.3 | 2.86× | 6.257 |
| 9.8.1 | 0.1.9 | 398.0 | 141.1 | 2.82× | 6.212 |
| 9.9.0 | 0.1.8 | 401.8 | 151.2 | 2.66× | 6.141 |
| 9.9.0 | 0.1.9 | 403.6 | 151.8 | 2.66× | 6.153 |

The four-thread crown medians (11 calls) increased by 1.24% on PROJ 9.8.1
and 0.37% on 9.9.0. The MultiPoint medians (31 calls) changed by −0.71%
and +0.19%, respectively. The interquartile ranges of the two releases
overlap for each workload on both installations.
[PROJ 9.8.1 samples and quartiles](../benchmarks/paired-019-proj981.json) ·
[PROJ 9.9.0 samples and quartiles](../benchmarks/paired-019-proj990.json)

In the separate check on six supplied crown layers (461 features, four
target CRSs), all 1,844 iterative results matched the 0.1.8 WKB in serial,
with four threads and with four spawned processes on both PROJ versions.
Ordinary projection produced 929 invalid polygons. The other 915 results
retained their ordinary projected vertices.

## Version 0.1.8 · Paired release comparison

On each Windows installation the benchmark imports the release wheels into
one Python process. It reuses the same 10,000 crowns, rotates method order
with a fixed random seed, and creates a fresh thread pool on each parallel
call. The crown timings include validation, projection, bounded repair of
156 features and assembly. Each configuration has one warm-up and 11 measured
calls. The point workload uses the same 5,000 two-member XYZ MultiPoints as
the 0.1.7 benchmark, with 31 measured serial calls per release. Each timed
result is compared in WKB outside the timer.

| PROJ | Release | Crowns serial (ms) | Crowns, 4 threads (ms) | Speedup |
|---|---|---:|---:|---:|
| 9.8.1 | 0.1.6 | 458.5 | 190.0 | 2.41× |
| 9.8.1 | 0.1.7 | 458.3 | 185.3 | 2.47× |
| 9.8.1 | 0.1.8 | 405.2 | 141.6 | **2.86×** |
| 9.9.0 | 0.1.6 | 466.2 | 194.3 | 2.40× |
| 9.9.0 | 0.1.7 | 466.5 | 198.5 | 2.35× |
| 9.9.0 | 0.1.8 | 413.4 | 152.8 | **2.71×** |

| PROJ | XYZ MultiPoint 0.1.5 (ms) | 0.1.7 (ms) | 0.1.8 (ms) |
|---|---:|---:|---:|
| 9.8.1 | 6.133 | 6.551 | 6.177 |
| 9.9.0 | 6.086 | 6.528 | 6.135 |

The earlier runs used the unchanged 0.1.0 four-thread implementation as a
control. Between the 0.1.6 and 0.1.7 measurement sessions its median rose from
227 to 295 ms on PROJ 9.8.1 and from 282 to 376 ms on PROJ 9.9.0. This
limits what can be attributed to the release by comparing those sessions.
Repeating the original seven-call benchmark in fresh interpreters gave
2.52× and 2.38× for 0.1.6, 2.50× and 2.36× for 0.1.7, and 2.83× and
2.68× for 0.1.8, in PROJ version order. The 0.1.0 control now stayed
within 2 ms across all three releases on each installation.
In another controlled 0.1.7 run, retaining two extra output-sized layers
during the timed call changed the four-thread median from 185.0 to 184.7 ms
on 9.8.1 and from 195.6 to 199.1 ms on 9.9.0. The measured effect was too
small to explain the historical gap. The earlier machine load and CPU state
were not recorded.
[Original and repeated seven-call samples](../benchmarks/paired-018-historical.json)

On the paired fixture, omitting the 0.1.7 longitude-branch checks in an
isolated experiment saved 3.7–3.9 ms across the 156 repairs. Substituting
the 0.1.6 spatial-index search changed the median by less than 0.2 ms.

The repair solver uses sorted vertex X coordinates to exclude vertex pairs
and narrow the search for nonincident edges. It still evaluates candidate
distances with GEOS. Dense or ambiguous searches use the original spatial
index and preserve constraint order. A batch of finite XY polygons with one
shell each can be rebuilt directly from a coordinate buffer and per-ring
offsets. Finite homogeneous Point and MultiPoint batches use their extracted
coordinates for validation and projection. Spawned processes continue to
check the original points before WKB serialization.

Compared with 0.1.7, the isolated repairs dropped from 110 to 71 ms on
PROJ 9.8.1 and from 117 to 76 ms on 9.9.0. Across the four workers,
cumulative repair lock wait fell from 118 to 27 ms and from 141 to 31 ms,
respectively. Rebuilding a 313-shell chunk from prepared coordinates fell
from 0.63–0.64 ms to 0.19–0.20 ms. On the MultiPoint fixture, omitting
0.1.7's separate point precheck saved 0.28–0.31 ms. The final 0.1.8
MultiPoint medians were 0.7–0.8% above 0.1.5 with overlapping interquartile
ranges on both installations.

The raw samples include quartiles, lock instrumentation in a separate run,
and isolated timings of the 156 repairs. Lock wait is summed across workers
and can overlap work on other threads. Diagnostic variants temporarily
disable individual checks only in the benchmark on the known-valid fixture.
The distributed package retains the longitude-branch and displacement checks.
[Benchmark script](../benchmarks/paired_releases.py) ·
[PROJ 9.8.1 measurements](../benchmarks/paired-018-proj981.json) ·
[PROJ 9.9.0 measurements](../benchmarks/paired-018-proj990.json)

These PowerShell commands run the comparison from the repository root with
the four release wheels in `dist`.

```powershell
$wheels = (Get-Item dist/geopandas_reproject-0.1.[5-8]-*.whl).FullName
python benchmarks/paired_releases.py --wheels $wheels --output timings.json
```

## Version 0.1.2 · Compatibility regression

On Windows, the typed release repaired the same 156 projections among 10,000
synthetic crowns. With PROJ 9.8.1, median time was 446.8 ms serial and
187.7 ms with four threads (2.38×). With PROJ 9.9.0, it was 454.5 ms serial
and 192.8 ms with four threads (2.36×). Each median covers seven full calls
whose outputs matched the serial reference in WKB.
[PROJ 9.8.1 trials](../benchmarks/v012-four-threads-proj981.json) ·
[PROJ 9.9.0 trials](../benchmarks/v012-four-threads-proj990.json)

The Python 3.10 compatibility run used CPython 3.10.20, GeoPandas 1.1.3,
NumPy 2.2.6, Shapely 2.1.2 and pyproj 3.7.1 with PROJ 9.5.1. The six
private layers yielded 1,844 feature/destination pairs. Ordinary output
matched the installed GeoPandas and iterative output matched the serial
reference, including all 929 repaired projections.

## Version 0.1.1 · Four threads on a large layer

For 10,000 crowns with 1,230,000 coordinates and 156 invalid projections, four threads exceeded the 2× serial-repair target on both Windows installations. All seven outputs of every method matched the 0.1.0 serial repair in WKB for every row. Times below are end-to-end milliseconds, shown as median (first–third quartile).

| PROJ | 0.1.1 serial repair | 0.1.0 four threads | 0.1.1 four threads | Speedup over serial | Time saved over 0.1.0 four threads |
|---|---:|---:|---:|---:|---:|
| 9.8.1 | 448.0 (446.3–452.9) | 223.1 (216.4–235.4) | 183.1 (178.4–187.1) | 2.45× | 18% |
| 9.9.0 | 459.3 (458.6–462.8) | 280.3 (278.5–291.2) | 199.8 (191.6–204.4) | 2.30× | 29% |

With repair disabled, median times for official serial GeoPandas, 0.1.0 four threads, and 0.1.1 four threads were 207.3 / 97.1 / **71.9 ms** on PROJ 9.8.1 and 214.7 / 143.2 / **79.1 ms** on 9.9.0. The ordinary four-thread results matched official GeoPandas WKB, including its 156 invalid projections. Add `--ordinary` to the command below to repeat these trials. [Ordinary trials on 9.8.1](../benchmarks/four-threads-ordinary-proj981.json) · [Ordinary trials on 9.9.0](../benchmarks/four-threads-ordinary-proj990.json)

The same four-thread call handles batches of complete geometries in up to 32 coordinate-balanced chunks. Coordinate transformation and validity checks can run on all four threads. A lock local to the call admits one feature at a time to the iterative solver. Earlier isolated measurements on this workload found 3.88× scaling for array projection, 3.84× for validity checks, almost no speedup in polygon reconstruction, and a slowdown from 89 to 105 ms when four threads ran the solver concurrently.

The package uses this scheduling at exactly four effective threads, at least 10,000 rows and at least 1,000,000 coordinates including ring closures. Each qualifying 2D call asks PROJ for both XY operations up front. For recognized static steps (transverse Mercator, UTM, Web Mercator, XY units, XY axis order and identity), each worker builds its own transformers from the definitions. The worker selects operations directly from the CRSs for grid, time, higher-dimensional, unresolved and unrecognized operations. Exact identity keeps its existing shortcut. Processes retain their existing scheduling. [pyproj Transformer API](https://pyproj4.github.io/pyproj/stable/api/transformer.html) · [PROJ pipeline semantics](https://proj.org/en/stable/operations/pipeline.html)

The benchmark alternates methods in a seeded shuffle, builds a fresh thread pool on each parallel call and times operation selection, repair, validation and result assembly. It excludes fixture creation, WKB comparison and file I/O. The serial worker can reuse its transformers between calls. Both installations used the same Ryzen 7 5700X and pyproj 3.8.0. The new timing run did not sample memory. [PROJ 9.8.1 trials](../benchmarks/four-threads-proj981.json) · [PROJ 9.9.0 trials](../benchmarks/four-threads-proj990.json)

```console
python benchmarks/four_threads.py --baseline dist/geopandas_reproject-0.1.0-py3-none-any.whl --output trials.json
```

For a separate regression, the original features from each of six private layers were spread across a 10,000-row layer in their own CRS, with smooth filler polygons added to reach the coordinate threshold. Only the original rows count towards the totals. On each PROJ build, all 1,844 feature/destination pairs matched official GeoPandas without repair and the earlier serial algorithm with repair. Of these, 929 needed repair and 915 retained their ordinary output. The operation definitions were shared for 1,533 pairs, 298 were exact identity, and 13 used worker-side CRS operation selection.

## Version 0.1.0 · Worker count, processes and Dask

On a 10,000-crown layer with 156 invalid projections, eight Python threads reduced bounded-repair time from **458 ms to 276 ms (1.66×)**. Four threads took 286 ms. A four-process pool took 1,018 ms including startup, transfer and shutdown. For 1,000 crowns the serial call was faster; for 30,000 crowns eight threads nearly halved the elapsed time.

### Main workload

The input has 1,230,000 coordinates including ring closures. Ordinary transformation leaves 156 invalid features. All repair configurations return 10,000 valid polygons, with the same WKB for every feature as the serial repair. Times are milliseconds, medians of seven end-to-end calls. Memory is the median sampled peak RSS in MiB for the parent and its live child processes.

| Method | Workers | Ordinary time | Repair time | Repair speedup | Repair peak RSS |
|---|---:|---:|---:|---:|---:|
| Official GeoPandas / serial repair | 1 | 210 | 458 | 1.00× | 345 |
| Threads | 2 | 145 | 382 | 1.20× | 316 |
| Threads | 4 | 115 | 286 | 1.60× | 311 |
| Threads | 8 | 108 | 276 | 1.66× | 303 |
| Spawned processes | 2 | 1,012 | 1,150 | 0.40× | 461 |
| Spawned processes | 4 | 943 | 1,018 | 0.45× | 569 |
| Spawned processes | 8 | 1,050 | 1,093 | 0.42× | 786 |
| Dask-GeoPandas with thread scheduler | 4 | 110 | 296 | 1.55× | 317 |

For bounded repair, the interquartile interval was 457–464 ms serially and 271–285 ms with eight threads. The ordinary column compares transformations without repair. Dask uses its own partitioned `to_crs` for ordinary conversion and our serial repair per partition for the repair column. Its graph construction, conversion from the in-memory frame and compute call are included.

### Size and repair incidence

| Crowns | Input distribution | Invalid after ordinary conversion | Serial repair | 4 threads | 8 threads |
|---:|---|---:|---:|---:|---:|
| 1,000 | Sparse | 13 | 44 ms | 56 ms | 90 ms |
| 10,000 | Sparse | 156 | 458 ms | 286 ms | 276 ms |
| 30,000 | Sparse | 421 | 1,355 ms | 804 ms | 692 ms |
| 1,000 | Clear | 0 | 35 ms | 41 ms | — |
| 1,000 | Concentrated near-contacts | 265 | 218 ms | 294 ms | — |
| 1,000 | Uneven vertex counts | 10 | 37 ms | 52 ms | — |

The sparse fixture places sub-nanometre near-contacts in a random 5% of crowns; the table counts actual invalid transformations. The skewed case puts dense crowns in consecutive rows to exercise coordinate-weighted chunking. The Python-level work to solve individual invalid geometries and the fixed cost of pool creation limit speedup. These thresholds describe this machine and these shapes.

### Method and reproducibility

Windows 11, AMD Ryzen 7 5700X (8 cores, 16 logical CPUs), 128 GiB RAM, Python 3.12.10, GeoPandas 1.2.0, pyproj 3.8.0 / PROJ 9.8.1, Shapely 2.2.0 / GEOS 3.14.1, NumPy 2.5.5, pandas 3.1.1, Dask 2026.11.0 and Dask-GeoPandas 0.5.0. The generator uses seed 20261128 and EPSG:6677 to EPSG:4326. Source data and serial references are created before timing. Each workload rotates method order by a deterministic shuffle. Every timed output is checked outside the timer. Parallel calls create a new pool. Imports, fixture creation, verification and file I/O are excluded.

Memory sampling uses psutil every 20 ms and at call return. Summed RSS includes shared pages counted in multiple processes and allocations retained by earlier calls. Peaks are sampled estimates. The skewed distribution was measured in a fresh run after adjusting its dense-arc join to keep all source polygons valid. Each CSV group has seven trials; separate columns report absolute peak and increase over pre-call RSS.

[All 504 measurements](../benchmarks/windows-samples.csv) · [72 configurations with quartiles and memory](../benchmarks/windows-summary.csv) · [Benchmark runner](../benchmarks/run.py)

### Ordinary multipart projection in 0.1.7

Each run transforms 5,000 different features from EPSG:6677 to EPSG:4326 in
one thread, with repair disabled. Both releases use the same input and Python
runtime. After one warm-up, five calls per release alternate order. Every
output matches the official GeoPandas WKB. Times are medians in milliseconds.

| PROJ | Geometry | 0.1.5 | 0.1.7 |
|---|---|---:|---:|
| 9.8.1 | XY MultiLineString | 10.13 | 9.82 |
| 9.8.1 | XYZ MultiPoint | 8.64 | 9.02 |
| 9.9.0 | XY MultiLineString | 9.86 | 9.82 |
| 9.9.0 | XYZ MultiPoint | 7.50 | 7.81 |

[Benchmark script](../benchmarks/multipart.py) · [PROJ 9.8.1 samples](../benchmarks/multipart-017-proj981.json) · [PROJ 9.9.0 samples](../benchmarks/multipart-017-proj990.json)

The 0.1.7 sparse-crown check used 10,000 features and repaired 156. In two
separate runs of seven calls per configuration, four-thread speedups over
serial repair were 1.997× and 1.962× with PROJ 9.8.1, and 1.917× and 1.900×
with PROJ 9.9.0. All timed calls matched the serial reference WKB. The earlier
2× performance target was not reached in these runs.

### Private-data regression

Six supplied Shapefile layers contained 461 valid input features. Across four destinations there were **1,844 feature/target pairs**. Serial, four-thread and four-process paths ran with and without repair on **both PROJ 9.8.1 and 9.9.0**. Outputs without repair matched official GeoPandas 1.2.0 byte-for-byte. All 929 invalid projections were repaired to the same WKB as the earlier serial iterative implementation. The 915 originally valid projections retained their original output WKB. All coordinates were finite and indexes, attributes and destination CRS were preserved. The original geometry and coordinates are retained only in the private workspace.
