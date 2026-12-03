# Evidence for upstream discussion

## Parallel transformation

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
