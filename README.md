# geopandas-reproject

Parallel reprojection for GeoDataFrames and GeoSeries. Iterative repair preserves the vertex sequence and collection structure when a valid 2D line or polygon becomes invalid after transformation.

This is an independent extension maintained by KIkebata. The standalone function works with an unmodified GeoPandas installation. The optional method patches are maintained here.

**Keep the original geometry if you need an exact round trip.** A repaired feature must remain valid after inverse projection, but its coordinates may differ from the input. The default displacement limit is one micrometre per vertex. Repair is opt-in and does not fix invalid input polygons.

## Install and use

Run the following from a checkout or an extracted source distribution.

```console
python -m pip install .
```

Alternatively, install the [v0.1.15 release](https://github.com/KIkebata/geopandas-reproject/releases/tag/v0.1.15) directly.

```console
python -m pip install https://github.com/KIkebata/geopandas-reproject/releases/download/v0.1.15/geopandas_reproject-0.1.15-py3-none-any.whl
```

On Python 3.10, pip selects GeoPandas 1.1.3 or later in the 1.1 series. On Python 3.11 and later it selects GeoPandas 1.2.x. The wheel includes inline type annotations and a `py.typed` marker.

```python
import geopandas as gpd
from shapely.geometry import box
from geopandas_reproject import to_crs

crowns = gpd.GeoDataFrame(
    {"tree": [1, 2]},
    geometry=[box(-10003, -35003, -10002, -35002), box(-10001, -35001, -10000, -35000)],
    crs="EPSG:6677",
)
wgs84 = to_crs(crowns, epsg=4326, n_jobs=4, repair_method="iterative")
assert wgs84.crs.to_epsg() == 4326 and wgs84.is_valid.all()
```

| Keyword | Default | Behavior |
|---|---|---|
| `crs` or `epsg` | required | Same target CRS conventions as GeoPandas. |
| `n_jobs` | `1` | Positive worker count or `-1` for available CPUs. |
| `backend` | `"threads"` | Standard Python threads or `"processes"` with spawn. |
| `repair_method` | `None` | `"iterative"` checks line and polygon inputs and repairs invalid projections. |
| `max_shift_m` | `1e-6` | Bound on source adjustments and displacement relative to the ordinary output, in local metres. |
| `inplace` | `False` | GeoDataFrame only. Updates its active geometry after all chunks succeed and returns None. |

With `n_jobs` alone the package parallelizes ordinary conversion. Chunks contain consecutive complete features, balanced by coordinate count. Results are assembled by position, including duplicate index labels. Parallel workers report a row-specific error if finite source XY becomes non-finite in the output.

On 10,000 synthetic crowns with 156 iterative repairs, version 0.1.14 took **142–155 ms with four threads** on two Windows installations, **2.59–2.84× faster than serial repair**. Reusing the coordinate buffer keeps peak traced allocations near 38 MiB in serial and 5 MiB with four threads. The tuned schedule requires exactly four thread workers, at least 10,000 features and at least 1,000,000 coordinates. It limits concurrent iterative repairs to one to reduce contention. Other worker counts and spawned processes use independent solvers and worker-local transformers. For smaller layers with many repairs, use `n_jobs=1`. [Timing, memory and workload](docs/performance.md)

Iterative repair accepts valid 2D lines and polygons in horizontal 2D CRSs, including MultiLineString, MultiPolygon and nested GeometryCollection members. When projection collapses an entire LineString to one XY, the solver expands the original vertices about the centre of their bounding box in local metres. It checks both displacement limits and inverse validity. Vertex order, repeated vertices and closure are preserved. A valid line that crosses itself keeps its ordinary coordinates. A short segment that collapses inside an otherwise valid line also keeps its ordinary projection.

Shapely `LinearRing` objects retain their type in serial, threaded and process-based transformations, both as standalone rows and as members of nested `GeometryCollection` objects. Each ring retains its position among sibling points, lines and polygons. When a ring collapses or crosses itself during projection, iterative repair treats it as a polygon boundary. The repaired ring closes at exactly the same XY and remains a valid ring when projected back to the source CRS. For collections mixing XY rings and XYZ points, use this package's `to_crs` function for the inverse as well so each member is projected in its own coordinate dimension.

Independent valid polygon parts retain their ordinary coordinates. Members that overlap after projection can require a joint repair. Geographic repairs keep each edge on the same longitude branch as its ordinary projection. XY and XYZ members are transformed in their own coordinate dimensions. Measured points retain their M ordinate, including in nested collections. Nonempty measured lines and polygons raise an error on reprojection. Invalid point coordinates are diagnosed before process serialization. Empty members, part order and nesting are preserved. An error reports the original row position and index, and the part path for a failing member. Each source and target vertex displacement is checked in metres using the CRS axis units for projected coordinates and the distance on the CRS ellipsoid for geographic coordinates. Adjoining features with shared edges need a separate coverage check. Exporting with reduced coordinate precision can introduce new intersections.

### Python, Jupyter and Dask

Use threads directly in a script or notebook. In a script using processes, guard the entry point:

```python
def main():
    import geopandas as gpd
    from geopandas_reproject import to_crs

    trees = gpd.read_file("crowns.gpkg")
    result = to_crs(trees, 4326, n_jobs=4, backend="processes", repair_method="iterative")
    result.to_file("crowns-wgs84.gpkg")

if __name__ == "__main__":
    main()
```

Each call includes pool startup and teardown. Spawned workers also incur geometry transfer and separate runtimes. Workers inherit the parent's PROJ search paths and network setting. If a worker has a different PROJ user grid directory, the call warns and attempts the transformation again in the calling thread. [Time and memory measurements](docs/performance.md)

Relative grid paths such as `./shift.gsb` resolve against the working directory at the time of the call. Bare names use the configured PROJ search paths. For local grids, the output CRS records the resolved paths, including grids in embedded PROJ pipelines. Saving that CRS alongside the geometry lets an inverse transformation use the same files after a directory change. Keep the referenced files available. If a resolved path contains a comma, the package copies the grid into a content-addressed cache because PROJ uses commas to separate grid names. The default cache is `geopandas-reproject` inside the PROJ user data directory. Set `GEOPANDAS_REPROJECT_GRID_CACHE` to choose a writable, comma-free cache directory. Keep those copies for as long as saved CRSs refer to them.

Dask-GeoPandas already supports partitioned reprojection. To enable iterative repair in a Dask graph, let Dask schedule the partitions:

```python
import dask_geopandas as dg
from geopandas_reproject import to_crs

ddf = dg.from_geopandas(crowns, npartitions=4, sort=False)
wgs84 = ddf.map_partitions(
    to_crs, epsg=4326, n_jobs=1, repair_method="iterative",
    meta=crowns.iloc[:0].to_crs(epsg=4326),
).compute(scheduler="threads", num_workers=4)
```

### Optional GeoPandas method patch

The patches forward extension arguments from GeoDataFrame and GeoSeries to this package. Install the independent package first. From the package repository in PowerShell, select the patch matching the official release for your Python:

```powershell
$tag = python -c "import sys; print('1.1.3' if sys.version_info[:2] == (3, 10) else '1.2.0')"
$patchFile = (Resolve-Path "patches/geopandas-$tag.patch").Path
git clone --depth 1 --branch "v$tag" https://github.com/geopandas/geopandas.git "geopandas-v$tag"
git -C "geopandas-v$tag" apply --check $patchFile
git -C "geopandas-v$tag" apply $patchFile
if ($tag -eq "1.2.0") { $env:SETUPTOOLS_SCM_PRETEND_VERSION = "$tag+reproject.4" }
python -m pip install --force-reinstall --no-deps "./geopandas-v$tag"
```

Then use `crowns.to_crs(epsg=4326, n_jobs=4, repair_method="iterative")`. Both patched methods delegate to the package, including calls with the default options.

## Check the public API

Install the test and quality extras in an environment with the official patch
target for that Python version. Run these commands from the repository root.

```console
python -m pip install -e ".[test,quality]" "geopandas==1.1.3; python_version < '3.11'" "geopandas==1.2.0; python_version >= '3.11'"
python -m pytest -q
ruff check src tests benchmarks
ruff format --check src tests benchmarks
python -m basedpyright -p pyproject.toml
python -m basedpyright -p tests/typing
```

The typing checks cover the GeoSeries and GeoDataFrame return types, literal
and variable `inplace` flags, and invalid keyword values. The patch tests run
both methods and their parallel examples against a copy of the installed
official GeoPandas.

## Reproduce the measurements

```console
python -m pip install ".[test,benchmark]"
python -m pytest -q
python benchmarks/run.py --output measurements.csv
python benchmarks/summarize.py measurements.csv summary.csv
```

The generator creates fixed-seed synthetic crowns. Public examples and benchmark files can be shared independently of the original Shapefiles. GitHub Actions builds the distributions and tests the installed wheel on Windows and Linux. [Evidence for upstream discussion](docs/upstream.md)

## Project information

See the [release notes](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md). Distributed under the [BSD 3-Clause license](LICENSE), including the GeoPandas notice for coordinate-batch handling and the optional patches.
