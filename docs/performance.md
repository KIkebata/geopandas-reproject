# Time and memory on synthetic crowns

The first public source snapshot is 0.1.14. The tables include measurements
from earlier development builds. Commands comparing multiple versions require
local copies of those wheels, which are excluded from this repository.
To benchmark the installed version alone, use the
[single-version runner](../README.md#reproduce-the-measurements).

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
