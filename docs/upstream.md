# Evidence for upstream discussion

## Parallel transformation

For an opt-in thread count, keep the default serial path and treat the
requested count as a maximum. A [coordinate cutoff](performance.md#version-0116--automatic-scheduling)
avoids starting a pool for many small features. Ring closures count, while
empty and missing rows have weight zero when deciding whether to start workers.

We tested a separate scheduler around the original array transform in
[GeoPandas 8619b6820b](https://github.com/geopandas/geopandas/blob/8619b6820b5352503ae1a4e0a308d18277661c7b/geopandas/array.py).
On the upstream 20,000-point fixture with integer EPSG codes, four threads
took 18.54 and 22.21 ms across two Windows builds. The 100,000-coordinate
guard brought those medians to 11.90 and 12.33 ms, close to the original
11.58 and 11.95 ms. For 10,000 synthetic crowns the guarded prototype took
96.56 and 144.38 ms against 207.45 and 213.07 ms upstream. For 1,000 crowns
(123,000 coordinates) it still lost to serial in both builds. Additional
measurements on other machines would help select an upstream cutoff.
These original seven-run comparisons isolate scheduling and omit all extension-specific
validation, transformer selection and geometry repair.

### Follow-up on operation selection

In a second experiment we reused the forward definition for fixed, grid-free
2D polygon transforms. Each worker called the original GeoPandas array function
using its own transformer. The experiment combined this change with 16 slices
for medium layers and 32 for layers with at least 10,000 rows and one million
coordinates. All timings are median milliseconds from seven shuffled calls.

| PROJ | Crowns | Upstream serial | Cutoff alone | Cutoff and fixed operation |
|---|---:|---:|---:|---:|
| 9.8.1 | 1,000 | 20.93 | 33.17 | 12.06 |
| 9.8.1 | 10,000 | 210.72 | 113.26 | 83.93 |
| 9.9.0 | 1,000 | 21.54 | 96.81 | 12.03 |
| 9.9.0 | 10,000 | 216.52 | 162.78 | 78.77 |

The 20,000-point fixtures stayed serial. The NYBB operation used the general
threaded path. All 74 upstream CRS tests passed on each stack with the hook.
Keep the upstream discussion focused on optional threads, the serial default,
operation eligibility and portability. The independent extension also supports
[ordered iterative repair](performance.md#version-0117--polygon-scheduling).
That functionality is outside this upstream experiment.

Dask-GeoPandas already offers partitioned `to_crs` and can run iterative repair inside each partition. Both alternatives are benchmarked. The extension addresses applications that already own an in-memory GeoDataFrame and need a synchronous result. [Dask-GeoPandas API](https://dask-geopandas.readthedocs.io/en/stable/docs/reference/api/dask_geopandas.GeoDataFrame.html)

On 10,000 sparse synthetic crowns, version 0.1.1 with four threads ran ordinary conversion 2.71–2.88 times as fast as serial GeoPandas on two Windows PROJ builds. Bounded repair on the same workload ran 2.30–2.45 times as fast as serial repair. [End-to-end trials and operation eligibility](performance.md)

Modern pyproj uses thread-local internals for ordinary Transformer instances. Issue #1499 records intermittent non-finite values with threaded joblib during a compound-CRS transformation. Issue #1509 records a Windows Qt thread-pool crash with an earlier pyproj/PROJ combination. These reports describe particular versions, operations and hosts. The package tests standard Python threads and explicit spawn, checks grid settings, compares coordinates, and exercises a real Jupyter kernel. [pyproj Transformer](https://pyproj4.github.io/pyproj/stable/api/transformer.html) · [Joblib report](https://github.com/pyproj4/pyproj/issues/1499) · [Qt report](https://github.com/pyproj4/pyproj/issues/1509)

## Bounded repair

From a checkout with test dependencies installed, this synthetic centimetre-scale notch reproduces the conversion issue:

```python
import runpy
import geopandas as gpd
from geopandas_reproject import to_crs

polygon = runpy.run_path("tests/test_api.py")["narrow"]()
source = gpd.GeoSeries([polygon], crs=6677)
ordinary = source.to_crs(4326)
fixed = to_crs(source, 4326, repair_method="iterative")
print(source.is_valid.tolist(), ordinary.is_valid_reason().tolist(), fixed.is_valid.tolist())
```

Record the runtime and CRS database. Slightly moving a source vertex or changing the transformation can alter the outcome near binary64 resolution. The repair uses source-side near-contact constraints and checks forward validity, winding, distinct vertices, displacement and reverse-projected validity. GeoPandas also provides make_valid for workflows that can accept changes in ring structure or geometry type. [GeoSeries.make_valid](https://geopandas.org/en/stable/docs/reference/api/geopandas.GeoSeries.make_valid.html)

## Contribution path

Use the synthetic reproducer and correctness results to discuss bounded repair and the timing matrix to discuss parallel execution separately. GeoPandas asks for human-led communication, consensus on a tracked issue before an AI-assisted PR, contributor ownership of the changes and disclosure of AI assistance. The prototype, tests and documentation were developed with AI assistance. [Contribution guidelines](https://geopandas.org/en/stable/community/contributing.html#ai-assisted-contributions)
