"""Reproject GeoPandas objects with optional parallelism and bounded geometry repair."""

from __future__ import annotations

import ctypes
import math
import os
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from numbers import Integral, Real
from threading import Lock
from typing import Any, Literal, overload

import numpy as np
from numpy.typing import NDArray

import geopandas as gpd
import shapely
from pyproj import CRS

from ._errors import RepairWarning
from ._grids import worker_crs_definition
from ._operation import operation_pair
from ._repair import GeometryTypeError
from ._rings import RingLayout
from ._typing import Backend, FailureAction, RepairMethod, WorkerMode
from ._worker import (
    FeatureError,
    UserGridMismatch,
    check_point_inputs,
    configure_process,
    grid_config,
    pack_wkb,
    polygon_plan,
    transform_chunk,
    transform_polygons,
)

# Count real coordinates before creating a pool. Empty rows only carry weight
# later, when balancing the slices of a layer that warrants parallel execution.
_SERIAL_COORDINATE_LIMIT = 100_000


def _shift_limit(value: float) -> float:
    """Compare displacements in double precision, even for NumPy scalars."""
    message = "max_shift_m must be finite and nonnegative"
    if not isinstance(value, Real) or value < 0:
        raise ValueError(message)
    try:
        limit = float(value)
    except OverflowError as exc:
        raise ValueError(message) from exc
    if not math.isfinite(limit):
        raise ValueError(message)
    return limit


def _index_label(label: object) -> object:
    """Keep numeric index labels stable in diagnostics across NumPy versions."""
    if isinstance(label, np.generic) and label.dtype.kind in "biufc":
        return label.item()
    if isinstance(label, tuple):
        return tuple(_index_label(part) for part in label)
    return label


def _available_cpus() -> int:
    """Count logical CPUs available to the current process."""
    if sys.version_info >= (3, 13):
        return os.process_cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    if os.name == "nt":
        count = _windows_process_cpus(ctypes.WinDLL("kernel32"))
        if count:
            return count
    return os.cpu_count() or 1


def _windows_process_cpus(kernel: Any) -> int:
    """Count active CPUs in the process groups, respecting single-group affinity."""
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    handle = kernel.GetCurrentProcess()
    kernel.GetActiveProcessorGroupCount.restype = ctypes.c_ushort
    capacity = kernel.GetActiveProcessorGroupCount()
    group_count = ctypes.c_ushort(capacity)
    groups = (ctypes.c_ushort * group_count.value)()
    group_affinity = kernel.GetProcessGroupAffinity
    ushort_ptr = ctypes.POINTER(ctypes.c_ushort)
    group_affinity.argtypes = [ctypes.c_void_p, ushort_ptr, ushort_ptr]
    if (
        capacity > 1
        and group_affinity(handle, ctypes.byref(group_count), groups)
        and group_count.value > 1
    ):
        active = kernel.GetActiveProcessorCount
        active.argtypes = [ctypes.c_ushort]
        active.restype = ctypes.c_uint32
        return sum(active(group) for group in groups[: group_count.value])
    assigned, system = ctypes.c_size_t(), ctypes.c_size_t()
    mask = kernel.GetProcessAffinityMask
    pointer = ctypes.POINTER(ctypes.c_size_t)
    mask.argtypes = [ctypes.c_void_p, pointer, pointer]
    if mask(handle, ctypes.byref(assigned), ctypes.byref(system)):
        return assigned.value.bit_count()
    return 0


def _large_thread_call(
    workers: int, backend: Backend, rows: int, coordinates: int
) -> bool:
    """Select the scheduling policy measured on million-coordinate crown layers."""
    return (
        workers == 4
        and backend == "threads"
        and rows >= 10_000
        and coordinates >= 1_000_000
    )


def _slices(
    counts: NDArray[np.signedinteger[Any]], chunks: int
) -> list[tuple[np.intp, np.intp]]:
    """Partition contiguous rows by coordinate count, keeping features whole.

    Parameters
    ----------
    counts : ndarray of int
        Number of coordinates per input row, in row order. Each row has a
        minimum weight of one, including empty and missing geometries.
    chunks : int
        Requested number of partitions. If several boundaries fall in one
        feature, fewer partitions are returned.

    Returns
    -------
    list of tuple of int
        Half-open row ranges ``(start, stop)`` suitable for slicing the input.
    """
    # NumPy 1.x on 64-bit Windows accumulates int32 counts in 32 bits.
    weights = np.maximum(counts, 1).cumsum(dtype=np.int64)
    chunks = min(len(counts), chunks)
    boundaries = np.unique(
        np.r_[
            0,
            weights.searchsorted(
                np.linspace(0, weights[-1], chunks + 1)[1:-1], side="right"
            ),
            len(counts),
        ]
    )
    return list(zip(boundaries[:-1], boundaries[1:]))


@overload
def to_crs(
    obj: gpd.GeoSeries,
    crs: Any | None = ...,
    epsg: int | None = ...,
    *,
    n_jobs: int = ...,
    backend: Backend = ...,
    repair_method: RepairMethod = ...,
    max_shift_m: float = ...,
    on_repair_failure: FailureAction = ...,
    inplace: Literal[False] = ...,
) -> gpd.GeoSeries: ...


@overload
def to_crs(
    obj: gpd.GeoDataFrame,
    crs: Any | None = ...,
    epsg: int | None = ...,
    *,
    n_jobs: int = ...,
    backend: Backend = ...,
    repair_method: RepairMethod = ...,
    max_shift_m: float = ...,
    on_repair_failure: FailureAction = ...,
    inplace: Literal[False] = ...,
) -> gpd.GeoDataFrame: ...


@overload
def to_crs(
    obj: gpd.GeoDataFrame,
    crs: Any | None = ...,
    epsg: int | None = ...,
    *,
    n_jobs: int = ...,
    backend: Backend = ...,
    repair_method: RepairMethod = ...,
    max_shift_m: float = ...,
    on_repair_failure: FailureAction = ...,
    inplace: Literal[True],
) -> None: ...


@overload
def to_crs(
    obj: gpd.GeoDataFrame,
    crs: Any | None = ...,
    epsg: int | None = ...,
    *,
    n_jobs: int = ...,
    backend: Backend = ...,
    repair_method: RepairMethod = ...,
    max_shift_m: float = ...,
    on_repair_failure: FailureAction = ...,
    inplace: bool,
) -> gpd.GeoDataFrame | None: ...


def to_crs(
    obj: gpd.GeoSeries | gpd.GeoDataFrame,
    crs: Any | None = None,
    epsg: int | None = None,
    *,
    n_jobs: int = 1,
    backend: Backend = "threads",
    repair_method: RepairMethod = None,
    max_shift_m: float = 1e-6,
    on_repair_failure: FailureAction = "raise",
    inplace: bool = False,
) -> gpd.GeoSeries | gpd.GeoDataFrame | None:
    """Reproject the active geometry, retaining feature order and attributes.

    Parameters
    ----------
    obj : GeoSeries or GeoDataFrame
        Input with a defined CRS. For a frame, transform its active geometry.
    crs : object, optional
        Target accepted by ``pyproj.CRS.from_user_input``, including authority
        strings and WKT. Takes precedence over ``epsg``.
    epsg : int, optional
        Target EPSG code. Required when ``crs`` is omitted.
    n_jobs : int, default 1
        Maximum worker count, or -1 for the CPUs available to the process.
        Both backends run in the calling thread for at most 100,000 coordinates
        or fewer than two rows. Ring closures count. Empty and missing geometries
        contribute zero coordinates.
    backend : {"threads", "processes"}, default "threads"
        Use threads or spawn-based processes to transform complete features.
        With four threads and eligible XY polygons, iterative repair runs
        on the caller while up to three workers project subsequent rows.
    repair_method : {None, "iterative"}, default None
        By default only project the input. With "iterative", validate the
        source and repair valid 2D lines and surfaces that become invalid
        in a horizontal CRS. Preserve vertex order and check inverse validity.
    max_shift_m : float, default 1e-6
        Iterative upper bound in local metres on the source vertex adjustment and
        the displacement from the ordinary projected vertex in the target CRS.
    on_repair_failure : {"raise", "null", "keep", "drop"}, default "raise"
        If iterative repair fails, raise, set the active geometry to None,
        retain the ordinary (possibly invalid) projection, or drop the row
        by position. Only "raise" is accepted without repair. "drop" cannot
        be combined with inplace=True. Invalid inputs in repair mode and
        coordinate transformation errors always stop the call.
    inplace : bool, default False
        Update the input GeoDataFrame after processing all rows and warnings.

    Returns
    -------
    GeoSeries, GeoDataFrame or None
        The reprojected object with surviving index labels, or None for an
        in-place GeoDataFrame update.

    Raises
    ------
    TypeError
        If the input is not a GeoSeries or GeoDataFrame.
    ValueError
        If options are invalid, a required CRS is missing, an input geometry
        fails validation, or the requested repairs fail in raise mode. Errors
        include the original row position and index label.

    Warns
    -----
    RepairWarning
        Once if processing continues after failed repairs. Reports the action,
        affected row count and up to three original positions, labels and reasons.

    Notes
    -----
    The following vertex and inverse guarantees apply to iterative repair.
    Collapsed lines are expanded in their source direction. Vertex order, repeats,
    rings and collection membership are preserved. Repaired features must remain
    valid after inverse transformation. Valid self-crossing lines keep their
    ordinary projection. XY and XYZ points use their own coordinate dimensions.
    Measured points retain M. Reprojection of nonempty measured lines and
    polygons raises ValueError. Displacement is measured per vertex in projected
    axis units converted to metres, or on the geographic CRS ellipsoid.
    Repairs preserve the longitude branch of each edge. If a worker cannot
    use the parent's PROJ user grid directory, a warning precedes a retry in
    the calling thread with the original grid settings.

    Examples
    --------
    >>> import geopandas as gpd
    >>> from shapely.geometry import box
    >>> from geopandas_reproject import to_crs
    >>> crowns = gpd.GeoSeries([box(0, 0, 1, 1)], crs=6677)
    >>> result = to_crs(crowns, epsg=4326, n_jobs=4, repair_method="iterative")
    >>> result.crs.to_epsg(), result.is_valid.all().item()
    (4326, True)
    """
    if not isinstance(obj, (gpd.GeoDataFrame, gpd.GeoSeries)):
        raise TypeError("Expected a GeoDataFrame or GeoSeries")
    frame = isinstance(obj, gpd.GeoDataFrame)
    if inplace and not frame:
        raise ValueError("inplace requires a GeoDataFrame")
    if (
        isinstance(n_jobs, bool)
        or not isinstance(n_jobs, Integral)
        or (n_jobs < 1 and n_jobs != -1)
    ):
        raise ValueError("n_jobs must be a positive integer or -1")
    if backend not in ("threads", "processes"):
        raise ValueError("backend must be 'threads' or 'processes'")
    if repair_method is not None and (
        not isinstance(repair_method, str) or repair_method != "iterative"
    ):
        raise ValueError("repair_method must be None or 'iterative'")
    if not isinstance(on_repair_failure, str) or on_repair_failure not in (
        "raise",
        "null",
        "keep",
        "drop",
    ):
        raise ValueError("on_repair_failure must be 'raise', 'null', 'keep' or 'drop'")
    if inplace and on_repair_failure == "drop":
        raise ValueError("on_repair_failure='drop' cannot be used with inplace=True")
    mode: WorkerMode = repair_method
    if on_repair_failure != "raise":
        if repair_method is None:
            raise ValueError("on_repair_failure requires repair_method='iterative'")
        mode = "try_iterative"
    if repair_method is not None:
        max_shift_m = _shift_limit(max_shift_m)

    series = obj.geometry if frame else obj
    src = series.crs
    if src is None:
        raise ValueError("Cannot transform naive geometries. Set their CRS first.")
    if crs is not None:
        dst = CRS.from_user_input(crs)
    elif epsg is not None:
        dst = CRS.from_epsg(epsg)
    else:
        raise ValueError("Must pass either crs or epsg.")
    workers = min(_available_cpus() if n_jobs == -1 else int(n_jobs), len(series))
    data = np.asarray(series.array)
    layout = None
    settings = grid_config()
    source_definition = worker_crs_definition(src, settings)
    target_definition = worker_crs_definition(dst, settings)
    if source_definition != src.srs:
        src = CRS(source_definition)
    if target_definition != dst.srs:
        dst = CRS(target_definition)
    same = src.is_exact_same(dst)
    coordinates = None
    total = 0
    if workers > 1 and (not same or mode):
        # Decide before process-only validation, ring wrapping and WKB transport.
        coordinates = shapely.get_num_coordinates(data)
        total = int(coordinates.sum(dtype=np.int64))
        if total <= _SERIAL_COORDINATE_LIMIT:
            workers = 1
    args = (
        source_definition,
        target_definition,
        settings,
        mode,
        max_shift_m,
    )
    definitions = None
    pending: list[tuple[int, str]] = []
    try:
        point_failure = None
        try:
            if same or (backend == "processes" and workers > 1):
                check_point_inputs(data)
        except FeatureError as exc:
            stop = exc.args[0]
            if stop == 0:
                raise
            point_failure = exc
            data = data[:stop]
            workers = min(workers, stop)
            if coordinates is not None:
                coordinates = coordinates[:stop]
                total = int(coordinates.sum(dtype=np.int64))
                if total <= _SERIAL_COORDINATE_LIMIT:
                    workers = 1
        if not same or mode:
            layout = RingLayout.find(
                data,
                split_polygons=mode is None,
                wrap_rings=bool(mode) or (backend == "processes" and workers > 1),
            )
        plan = None
        if workers == 4 and backend == "threads" and not same and layout is None:
            plan = polygon_plan(data, src, dst, settings)
        if layout is not None:
            data = layout.replace(data, restore=False)
        if same and mode is None:
            result = data
        elif workers <= 1:
            result, pending = transform_chunk(data, 0, *args, False)
        elif plan is not None:
            assert coordinates is not None
            # Keep million-coordinate layers at the previous buffer size.
            chunks = (
                32 if _large_thread_call(workers, backend, len(data), total) else 16
            )
            result, pending = transform_polygons(
                data,
                _slices(coordinates, chunks),
                plan,
                settings,
                mode,
                max_shift_m,
            )
        else:
            result = np.empty_like(data)
            packed = backend == "processes"
            if packed and os.name == "nt":
                workers = min(61, workers)
            assert coordinates is not None
            large = _large_thread_call(workers, backend, len(data), total)
            slices = _slices(coordinates, workers * (8 if large else 2))
            if (
                large
                and not same
                and not np.any(shapely.get_coordinate_dimension(data) > 2)
            ):
                definitions = operation_pair(src, dst)
            repair_lock = Lock() if large and mode else None
            count = min(workers, len(slices))
            executor = (
                ProcessPoolExecutor(
                    count,
                    mp_context=get_context("spawn"),
                    initializer=configure_process,
                    initargs=(settings,),
                )
                if packed
                else ThreadPoolExecutor(count)
            )
            with executor as pool:
                tasks = []
                for start, stop in slices:
                    part = data[start:stop]
                    payload = pack_wkb(part) if packed else part
                    tasks.append(
                        pool.submit(
                            transform_chunk,
                            payload,
                            int(start),
                            *args,
                            packed,
                            definitions,
                            repair_lock,
                        )
                    )
                for (start, stop), task in zip(slices, tasks):
                    value, rows = task.result()
                    pending.extend(rows)
                    result[start:stop] = shapely.from_wkb(value) if packed else value
        if point_failure is not None:
            raise point_failure
    except UserGridMismatch as exc:
        if workers <= 1 or grid_config() != settings:
            message = "PROJ user grid directory changed during the call"
            raise ValueError(message) from exc
        warnings.warn(
            "Worker PROJ user grid directory differs from the parent. "
            "Attempting the transformation again in the calling thread.",
            RuntimeWarning,
            stacklevel=2,
        )
        # All results are still local. Commit an inplace update only after retry.
        if isinstance(obj, gpd.GeoDataFrame):
            return to_crs(
                obj,
                dst,
                n_jobs=1,
                repair_method=repair_method,
                on_repair_failure=on_repair_failure,
                max_shift_m=max_shift_m,
                inplace=inplace,
            )
        return to_crs(
            obj,
            dst,
            n_jobs=1,
            repair_method=repair_method,
            max_shift_m=max_shift_m,
            on_repair_failure=on_repair_failure,
        )
    except FeatureError as exc:
        position, diagnostic = exc.args
        label = _index_label(series.index[position])
        original = series.iloc[position]
        feature = (
            "LinearRing" if isinstance(original, shapely.LinearRing) else "Geometry"
        )
        segments = str(diagnostic).split(": ")
        ring_depth = 0
        for i, segment in enumerate(segments[:-1]):
            if (
                not segment.startswith("part[")
                or not segment.endswith("]")
                or not segment[5:-1].isdecimal()
            ) or not isinstance(
                original,
                (
                    shapely.GeometryCollection,
                    shapely.MultiLineString,
                    shapely.MultiPoint,
                    shapely.MultiPolygon,
                ),
            ):
                break
            try:
                original = original.geoms[int(segment[5:-1])]
            except (ValueError, IndexError, OverflowError):
                break
            if isinstance(original, shapely.LinearRing):
                ring_depth = i + 1
                break
        if isinstance(original, shapely.LinearRing) and isinstance(
            diagnostic, GeometryTypeError
        ):
            segments = diagnostic.describe("LinearRing").split(": ")
        if ring_depth:
            segments.insert(ring_depth, "LinearRing")
        reason = ": ".join(segments)
        raise ValueError(
            f"{feature} at position {position} (index {label!r}): {reason}"
        ) from exc
    if same:
        result = np.asarray(series.array)
    elif layout is not None:
        result = layout.replace(result, restore=True)
    index = series.index
    message = None
    if pending:
        # Workers return failures in source order. Keep uses the untouched
        # ordinary projections, including the restored types of nested rings.
        examples = " | ".join(
            f"position {pos} (index {_index_label(index[pos])!r}): {reason}"
            for pos, reason in pending[:3]
        )
        message = (
            f"Iterative repair failed for {len(pending)} of {len(result)} rows. "
            f"{on_repair_failure}={len(pending)}. {examples}"
        )
        if on_repair_failure != "keep":
            positions = [pos for pos, _ in pending]
            if on_repair_failure == "null":
                result[positions] = None
            else:
                keep = np.ones(len(result), dtype=bool)
                keep[positions] = False
                result = result[keep]
                obj = obj.iloc[keep]
                index = obj.index
    transformed = gpd.GeoSeries(result, index=index, name=series.name, crs=dst)
    if message:
        warnings.warn(message, RepairWarning, stacklevel=2)
    if not frame:
        return transformed
    out = obj if inplace else obj.copy()
    out.set_geometry(transformed, inplace=True)
    return None if inplace else out
