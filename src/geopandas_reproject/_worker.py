"""Chunk transformation. Workers own their PROJ transformers and output arrays."""

import os
import struct
import threading
from _thread import LockType
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import NamedTuple, cast

import numpy as np

import shapely
from pyproj import CRS, Transformer, datadir, network
from pyproj.exceptions import ProjError

from ._errors import RepairFailed
from ._operation import _static_xy, static_horizontal
from ._repair import repair_geometry, validate_input
from ._typing import (
    FloatArray,
    GridConfig,
    IndexArray,
    ObjectArray,
    OperationPair,
    WorkerMode,
)
from ._validity import is_valid


class Chunk(NamedTuple):
    """Rows in transport order and unresolved (global position, reason) pairs."""

    rows: ObjectArray
    pending: list[tuple[int, str]]


class FeatureError(ValueError):
    """Arguments are the original integer row position and a human-readable cause."""


class UserGridMismatch(RuntimeError):
    """A spawned pyproj context cannot use the parent's user grid directory."""


class _NonFinitePointBuffer(Exception):
    """Select the general point path for row-specific nonfinite diagnostics."""


_local = threading.local()


def check_point_inputs(
    data: ObjectArray, start: int = 0, types: np.ndarray | None = None
) -> None:
    """Reject invalid points in the original rows before WKB can make them empty."""
    if types is None:
        types = shapely.get_type_id(data)
    candidates = np.flatnonzero(np.isin(types, [0, 4, 7]))
    for i in candidates[~is_valid(data[candidates])]:
        try:
            _check_point_members(data.item(int(i)))
        except ValueError as exc:
            raise FeatureError(start + int(i), str(exc)) from exc


def _check_point_members(geom: shapely.Geometry) -> None:
    """Identify a nested invalid point without changing the original geometry."""
    if isinstance(geom, shapely.Point):
        if not is_valid(geom):
            raise ValueError(f"invalid input Point: {shapely.is_valid_reason(geom)}")
    elif isinstance(geom, (shapely.GeometryCollection, shapely.MultiPoint)):
        for i, part in enumerate(geom.geoms):
            try:
                _check_point_members(part)
            except ValueError as exc:
                raise ValueError(f"part[{i}]: {exc}") from exc


def pack_wkb(geometries: ObjectArray) -> ObjectArray:
    """Serialize for spawn in an object array containing WKB bytes or None."""
    return cast(ObjectArray, shapely.to_wkb(geometries, include_srid=True))


def grid_config() -> GridConfig:
    """Return the PROJ data directories and network flag used by the parent."""
    directory = datadir.get_data_dir()
    if os.pathsep in directory or not os.path.isabs(directory):
        directory = os.pathsep.join(
            str(Path(p).absolute()) for p in directory.split(os.pathsep)
        )
    return (
        directory,
        datadir.get_user_data_dir(),  # pyright: ignore[reportPrivateImportUsage]
        network.is_network_enabled(),  # pyright: ignore[reportPrivateImportUsage]
    )


def configure_process(config: GridConfig) -> None:
    """Configure the spawned process before its tasks verify the grid settings."""
    directory, user_directory, enabled = config
    datadir.set_data_dir(directory)
    network.set_network_enabled(enabled)  # pyright: ignore[reportPrivateImportUsage]
    current = grid_config()
    if current[1] != user_directory:
        # Some pyproj versions expose only a getter. Spawn normally inherits
        # the environment, but PROJ may have cached an older path in the parent.
        setter = getattr(datadir, "set_user_data_dir", None)
        if setter is not None:
            setter(user_directory)


def _check_config(config: GridConfig) -> None:
    """Verify live grid settings even when reusing a cached transformer."""
    current = grid_config()
    if current[1] != config[1]:
        raise UserGridMismatch("worker PROJ user grid directory differs from parent")
    if current != config:
        raise RuntimeError(
            "Worker PROJ grid directories or network setting differ from parent"
        )


def _transformers(
    source: str, target: str, config: GridConfig, definitions: OperationPair | None
) -> tuple[CRS, CRS, Transformer | None]:
    """Look up the CRS pair and forward transformer in the worker's cache.

    Parameters
    ----------
    source : str
        Source CRS definition accepted by pyproj.
    target : str
        Target CRS definition accepted by pyproj.
    config : tuple of (str, str, bool)
        Parent PROJ data directory, user data directory and network flag.
    definitions : tuple of str or None
        Forward and reverse PROJ definitions in XY order. With ``None``,
        the worker selects the operation from the CRS pair.

    Returns
    -------
    src : pyproj.CRS
        Parsed source CRS.
    dst : pyproj.CRS
        Parsed target CRS.
    forward : pyproj.Transformer or None
        Worker-local source-to-target XY transformer. With CRS-based
        selection, identical CRSs yield ``None`` for the identity transform.

    Raises
    ------
    RuntimeError
        If the worker's PROJ settings differ from ``config``.
    """
    key = (source, target, config, definitions)
    _check_config(config)
    if getattr(_local, "key", None) != key:
        src, dst = CRS(source), CRS(target)
        forward = None
        if definitions is not None:
            forward = Transformer.from_pipeline(definitions[0])
        elif not src.is_exact_same(dst):
            forward = Transformer.from_crs(src, dst, always_xy=True)
        _local.state = (src, dst, forward)
        _local.reverse = None
        _local.key = key
    return _local.state


def _project_parts(
    geom: shapely.MultiPoint
    | shapely.MultiLineString
    | shapely.MultiPolygon
    | shapely.GeometryCollection,
    transformer: Transformer,
    row: int,
) -> shapely.Geometry:
    """Project members with different coordinate dimensions, retaining their order."""
    parts = np.asarray(geom.geoms, dtype=object)
    try:
        projected = _project(parts, transformer, 0)
    except FeatureError as exc:
        raise FeatureError(row, f"part[{exc.args[0]}]: {exc.args[1]}") from exc
    constructors = {
        4: shapely.multipoints,
        5: shapely.multilinestrings,
        6: shapely.multipolygons,
        7: shapely.geometrycollections,
    }
    return constructors[int(shapely.get_type_id(geom))](projected)


def _project(data: ObjectArray, transformer: Transformer, start: int) -> ObjectArray:
    """Project an array of geometries in separate XY and XYZ batches.

    Parameters
    ----------
    data : ndarray of object
        One-dimensional array of source Shapely geometries or ``None``.
    transformer : pyproj.Transformer
        Forward transformer taking source coordinates in XY order, with Z
        passed as a third ordinate for geometries that have Z.
    start : int
        Zero-based input row position of the first geometry in the chunk.

    Returns
    -------
    ndarray of object
        Geometries in target coordinates, in input order, with missing
        entries preserved.

    Raises
    ------
    FeatureError
        If a finite source XY projects to a non-finite XY or projected
        coordinates cannot rebuild a geometry. The error identifies the
        first failing row and, for split collections, the member.
    """
    try:
        return _project_batch(data, transformer, start)
    except FeatureError as exc:
        # XY/XYZ grouping can project a later member before an earlier one.
        stop = exc.args[0] - start
        if stop:
            _project(data[:stop], transformer, start)
        raise
    except shapely.errors.GEOSException as exc:
        if len(data) > 1:
            # A native bulk error has no row position. Replay halves in order.
            middle = len(data) // 2
            first = _project(data[:middle], transformer, start)
            last = _project(data[middle:], transformer, start + middle)
            return np.concatenate([first, last])
        geom = data.item(0)
        if isinstance(
            geom,
            (
                shapely.GeometryCollection,
                shapely.MultiPolygon,
                shapely.MultiLineString,
                shapely.MultiPoint,
            ),
        ):
            try:
                return np.asarray(
                    [_project_parts(geom, transformer, start)], dtype=object
                )
            except shapely.errors.GEOSException as member_error:
                raise FeatureError(start, str(member_error)) from member_error
        raise FeatureError(start, str(exc)) from exc


def _transform_coordinates_inplace(xy: FloatArray, transformer: Transformer) -> None:
    """Write target coordinates into a worker-owned Shapely coordinate buffer.

    Parameters
    ----------
    xy : ndarray of shape (n, 2) or (n, 3)
        Writable coordinates from get_coordinates, in source CRS units and XY
        or XYZ order. On return the same array contains target coordinates.
    transformer : pyproj.Transformer
        Forward transformation in XY order. All output axes are computed
        before any source column is overwritten.
    """
    if len(xy) == 1:
        # pyproj 3.7.1 tries to coerce one-element arrays to scalars.
        xy[0] = transformer.transform(*xy[0])
        return
    for column, values in zip(xy.T, transformer.transform(*xy.T), strict=True):
        np.copyto(column, values)


def _project_batch(
    data: ObjectArray, transformer: Transformer, start: int
) -> ObjectArray:
    """Project homogeneous coordinate buffers and rebuild each geometry."""
    # GeoPandas 1.2 transforms XY and XYZ batches separately (BSD-3-Clause).
    has_z = shapely.has_z(data)
    has_m = (
        shapely.has_m(data)
        if shapely.geos_version >= (3, 12, 0)
        else np.zeros(len(data), dtype=bool)
    )
    result = data.copy()
    types = shapely.get_type_id(data)
    multipart = (types >= 4) & has_m
    empty = shapely.is_empty(data)
    for pos in np.flatnonzero(multipart & ~empty):
        result[pos] = _project_parts(data.item(int(pos)), transformer, int(start + pos))
    active = ~multipart & ~empty & (types >= 0)
    unsupported = np.flatnonzero(active & has_m & (types != 0))
    if unsupported.size:
        raise FeatureError(int(start + unsupported[0]), "M is supported only on points")
    for three_d in (False, True):
        positions = np.flatnonzero(active & (has_z == three_d))
        if not positions.size:
            continue
        geoms = data[positions]
        xy = shapely.get_coordinates(geoms, include_z=three_d)
        if three_d and np.isnan(xy[:, 2]).any():
            ends = np.cumsum(shapely.get_num_coordinates(geoms), dtype=np.intp)
            owners = np.unique(
                ends.searchsorted(np.flatnonzero(np.isnan(xy[:, 2])), side="right")
            )
            mixed = owners[types[positions[owners]] >= 4]
            if mixed.size:
                for pos in positions[mixed]:
                    result[pos] = _project_parts(
                        data.item(int(pos)), transformer, int(start + pos)
                    )
                positions = np.delete(positions, mixed)
                if not positions.size:
                    continue
                geoms = data[positions]
                xy = shapely.get_coordinates(geoms, include_z=True)
        _transform_coordinates_inplace(xy, transformer)
        finite_xy = np.isfinite(xy[:, :2]).all()
        if not finite_xy:
            coordinates, feature = shapely.get_coordinates(geoms, return_index=True)
            bad = np.flatnonzero(
                np.isfinite(coordinates).all(axis=1)
                & ~np.isfinite(xy[:, :2]).all(axis=1)
            )
            if bad.size:
                k = bad[0]
                owner = feature[k]
                offset = int(k - feature.searchsorted(owner))
                geom = geoms.item(int(owner))
                path = ""
                while hasattr(geom, "geoms"):
                    members = np.asarray(geom.geoms, dtype=object)
                    counts = np.cumsum(
                        shapely.get_num_coordinates(members), dtype=np.intp
                    )
                    part = int(counts.searchsorted(offset, side="right"))
                    if part:
                        # A finite prefix may still fail when GEOS builds a ring.
                        try:
                            _project(members[:part], transformer, 0)
                        except FeatureError as earlier:
                            index, reason = earlier.args
                            raise FeatureError(
                                int(start + positions[owner]),
                                f"{path}part[{index}]: {reason}",
                            ) from earlier
                    offset -= int(counts[part - 1]) if part else 0
                    path += f"part[{part}]: "
                    geom = members.item(part)
                raise FeatureError(
                    int(start + positions[owner]), path + "non-finite projected XY"
                )
        measured = has_m[positions]
        if (
            not three_d
            and finite_xy
            and np.all(types[positions] == shapely.GeometryType.POLYGON)
            and not shapely.get_num_interior_rings(geoms).any()
        ):
            counts = shapely.get_num_coordinates(geoms)
            # Ragged reconstruction appends the first vertex to a 3-coordinate
            # shell, even if already closed. Preserve such rings with set_coordinates.
            if counts.min() >= 4:
                offsets = np.empty(len(geoms) + 1, dtype=np.intp)
                offsets[0] = 0
                np.cumsum(counts, dtype=np.intp, out=offsets[1:])
                result[positions] = shapely.from_ragged_array(
                    shapely.GeometryType.POLYGON,
                    xy,
                    (offsets, np.arange(len(geoms) + 1, dtype=np.intp)),
                )
                continue
        if not measured.any():
            result[positions] = shapely.set_coordinates(geoms, xy)
        else:
            # set_coordinates accepts only XY/XYZ. ISO WKB represents XYM and
            # XYZM unambiguously and copies each measured ordinate as a double.
            rows = np.repeat(
                np.arange(len(geoms), dtype=np.intp), shapely.get_num_coordinates(geoms)
            )
            result[positions[~measured]] = shapely.set_coordinates(
                geoms[~measured], xy[~measured[rows]]
            )
            point_wkb = struct.Struct("<BI4d" if three_d else "<BI3d")
            for pos, coords in zip(positions[measured], xy[measured[rows]]):
                value = point_wkb.pack(
                    1, 3001 if three_d else 2001, *coords, data.item(int(pos)).m
                )
                result[pos] = shapely.from_wkb(value)
    return result


def _project_uniform_points(
    data: ObjectArray, forward: Transformer
) -> ObjectArray | None:
    """Project nonempty point geometries with a common finite XY or XYZ layout.

    Parameters
    ----------
    data : ndarray of object
        Nonempty array containing only Point and MultiPoint rows in source units.
    forward : pyproj.Transformer
        Source-to-target transformation in XY order.

    Returns
    -------
    ndarray of object or None
        Newly projected geometries in target units. Finite XY suffices for
        point validity, so the coordinates also serve for input validation.
        Return None for layouts or values requiring the general projection or
        its row-specific error handling.
    """
    dimensions = shapely.get_coordinate_dimension(data)
    dimension = dimensions[0]
    if (
        dimension not in (2, 3)
        or not (dimensions == dimension).all()
        or shapely.is_empty(data).any()
        or (
            dimension == 3
            and shapely.geos_version >= (3, 12, 0)
            and shapely.has_m(data).any()
        )
    ):
        return None

    def project(xy: FloatArray) -> FloatArray:
        if not np.isfinite(xy).all():
            raise _NonFinitePointBuffer
        _transform_coordinates_inplace(xy, forward)
        if not np.isfinite(xy).all():
            raise _NonFinitePointBuffer
        return xy

    # transform supplies its own coordinate buffer and copies the geometry
    # array. Returning this buffer also avoids set_coordinates' extra copy.
    try:
        return shapely.transform(data, project, include_z=bool(dimension == 3))
    except _NonFinitePointBuffer:
        return None


def transform_chunk(
    payload: ObjectArray,
    start: int,
    source: str,
    target: str,
    config: GridConfig,
    repair: WorkerMode,
    limit: float,
    packed: bool,
    definitions: OperationPair | None = None,
    repair_lock: LockType | None = None,
) -> Chunk:
    """Reproject consecutive rows and optionally repair invalid projections.

    Parameters
    ----------
    payload : ndarray of object
        One-dimensional array of geometries in the source CRS. Threads pass
        Shapely objects and spawned processes pass WKB bytes. Both allow ``None``.
    start : int
        Zero-based position of the first chunk row in the original input.
    source : str
        CRS definition for the input coordinates.
    target : str
        CRS definition for the output coordinates.
    config : tuple of (str, str, bool)
        Parent PROJ data directory, user data directory and network flag.
    repair : {None, "iterative", "try_iterative"}
        Use ``"iterative"`` to validate the input and repair lines or polygons
        that become invalid, including members of nested collections.
        "try_iterative" records bounded repair failures for the caller.
    limit : float
        Per-vertex bound in local metres for both the source adjustment and
        the shift from the ordinary target projection during repair.
    packed : bool
        Whether the input and output arrays contain WKB bytes.
    definitions : tuple of str or None, default None
        Forward and reverse XY operation definitions from the parent. With
        ``None``, the worker selects the transformations from the CRS pair.
    repair_lock : lock, optional
        Shared thread lock held during each feature's iterative repair.

    Returns
    -------
    Chunk
        Projected rows and any recoverable failures in input order.

    Raises
    ------
    FeatureError
        If input validation or bounded repair fails, or a finite source XY
        projects to a non-finite XY. The error carries the original row position.
    RuntimeError
        If worker and parent PROJ settings disagree.
    """
    data = shapely.from_wkb(payload) if packed else payload
    try:
        src, dst, forward = _transformers(source, target, config, definitions)
    except ProjError:
        # Spawn validates points before serialization. Match its error for an
        # invalid first row, while a valid first row keeps the PROJ setup error.
        if start == 0 and not packed:
            check_point_inputs(data[:1])
        raise
    failure = None
    while True:
        try:
            pending: list[tuple[int, str]] = []
            result = _transform_rows(
                data,
                start,
                src,
                dst,
                forward,
                repair,
                limit,
                definitions,
                repair_lock,
                packed,
                pending,
            )
        except FeatureError as exc:
            # Validation, XY/XYZ projection and repair use separate batches.
            # On failure an earlier row may still fail in a later phase.
            stop = exc.args[0] - start
            if stop == 0:
                raise
            failure = exc
            data = data[:stop]
        else:
            if failure is not None:
                raise failure
            return Chunk(pack_wkb(result) if packed else result, pending)


def _transform_rows(
    data: ObjectArray,
    start: int,
    src: CRS,
    dst: CRS,
    forward: Transformer | None,
    repair: WorkerMode,
    limit: float,
    definitions: OperationPair | None,
    repair_lock: LockType | None,
    packed: bool,
    pending: list[tuple[int, str]],
) -> ObjectArray:
    """Validate and project one batch of unpacked geometries in source row order."""
    positions = None
    types = shapely.get_type_id(data)
    if len(data) and forward is not None and ((types == 0) | (types == 4)).all():
        points = _project_uniform_points(data, forward)
        if points is not None:
            return points
    if not packed:
        check_point_inputs(data, start, types)
    if repair:
        # LineString, Polygon, MultiLineString, MultiPolygon, GeometryCollection.
        positions = np.flatnonzero(
            np.isin(types, [1, 3, 5, 6, 7]) & ~shapely.is_empty(data)
        )
        if positions.size:
            candidates = data[positions]
            horizontal = all(
                len(crs.axis_info) == 2 and (crs.is_projected or crs.is_geographic)
                for crs in (src, dst)
            )
            inspect = (
                ~is_valid(candidates)
                | (shapely.get_coordinate_dimension(candidates) != 2)
                | (not horizontal)
            )
            for pos in positions[inspect]:
                try:
                    validate_input(data.item(int(pos)), horizontal)
                except ValueError as exc:
                    raise FeatureError(int(start + pos), exc) from exc
    if forward is None:
        return data
    result = _project(data, forward, start)
    if positions is not None:
        candidates = result[positions]
        bad = positions[~is_valid(candidates) | shapely.is_empty(candidates)]
        if bad.size:
            _repair_rows(
                data,
                result,
                bad,
                start,
                src,
                dst,
                forward,
                limit,
                repair,
                pending,
                definitions,
                repair_lock,
            )
    return result


def _repair_rows(
    data: ObjectArray,
    result: ObjectArray,
    bad: IndexArray,
    start: int,
    src: CRS,
    dst: CRS,
    forward: Transformer,
    limit: float,
    mode: WorkerMode,
    pending: list[tuple[int, str]],
    definitions: OperationPair | None = None,
    repair_lock: LockType | None = None,
) -> None:
    """Repair selected rows in place using this thread's matched transformer pair.

    Parameters
    ----------
    data, result : ndarray of object
        Source and projected geometries in the same row order.
    bad : ndarray of int
        Nonempty ordered positions relative to these arrays.
    start : int
        Global row offset of the arrays, used for diagnostics.
    src, dst : pyproj.CRS
        Source and target horizontal coordinate systems.
    forward : pyproj.Transformer
        Forward XY transformer from the active thread-local cache entry.
    limit : float
        Per-vertex displacement bound in metres.
    mode : str or None
        Record failed repairs in "try_iterative" mode, otherwise raise.
    pending : list of tuple
        Append unresolved global row positions and diagnostic strings here.
    definitions : tuple of str or None
        Optional fixed operations for workers using the general chunk path.
    repair_lock : lock or None
        Optional serialization of repairs on the general chunk path.
    """
    if _local.reverse is None:
        _local.reverse = (
            Transformer.from_pipeline(definitions[1])
            if definitions
            else Transformer.from_crs(dst, src, always_xy=True)
        )
    for pos in bad:
        try:
            with repair_lock if repair_lock is not None else nullcontext():
                result[pos] = repair_geometry(
                    data.item(int(pos)),
                    result.item(int(pos)),
                    src,
                    dst,
                    forward,
                    _local.reverse,
                    limit,
                )
        except ValueError as exc:
            if mode == "try_iterative" and isinstance(exc, RepairFailed):
                pending.append((start + int(pos), str(exc)))
            else:
                raise FeatureError(int(start + pos), exc) from exc


def polygon_plan(
    data: ObjectArray, src: CRS, dst: CRS, config: GridConfig
) -> tuple[CRS, CRS, Transformer] | None:
    """Select a fixed forward operation for a homogeneous XY polygon layer.

    Parameters
    ----------
    data : ndarray of object
        Original geometry rows before any ring substitutions.
    src, dst : pyproj.CRS
        Resolved source and target definitions.
    config : tuple of (str, str, bool)
        Expected PROJ data directories and network setting.

    Returns
    -------
    tuple or None
        The caller's cached CRSs and forward transformer, or None to use
        the general scheduler. No coordinates are sampled to choose an operation.
    """
    types = shapely.get_type_id(data)
    if (
        not ((types == 3) | (types == 6)).all()
        or shapely.is_empty(data).any()
        or (shapely.get_coordinate_dimension(data) != 2).any()
        or not static_horizontal(src, dst)
    ):
        return None
    a, b, forward = _transformers(src.srs, dst.srs, config, None)
    if forward is None or not _static_xy(forward.definition):
        return None
    return a, b, forward


class _ReplayPolygons(Exception):
    """Resolve overlapping validation and projection errors in serial order."""


def transform_polygons(
    data: ObjectArray,
    slices: list[tuple[np.intp, np.intp]],
    plan: tuple[CRS, CRS, Transformer],
    config: GridConfig,
    repair: WorkerMode,
    limit: float,
) -> Chunk:
    """Project disjoint XY polygon slices and repair in input order on the caller.

    Parameters
    ----------
    data : ndarray of object
        Nonempty 2D polygons or multipolygons in source coordinates.
    slices : list of tuple
        Disjoint half-open ranges covering the array in row order.
    plan : tuple
        Source and target CRSs and the caller's forward XY transformer.
        Only the forward definition is passed to worker-local transformers.
    config : tuple of (str, str, bool)
        PROJ directories and network flag captured by the caller.
    repair : {None, "iterative", "try_iterative"}
        Reserve one of four slots for ordered repairs when requested.
    limit : float
        Maximum displacement in metres for each repaired vertex.

    Returns
    -------
    Chunk
        Rows and failed repairs in input order. Replay failed batches serially
        so an earlier repair failure takes precedence over a later bad input.
    """
    src, dst, forward = plan
    definition = forward.definition
    state = threading.local()
    result = np.empty_like(data)

    def project(bounds: tuple[np.intp, np.intp]) -> IndexArray | None:
        lo, hi = bounds
        block = data[lo:hi]
        _check_config(config)
        try:
            if not hasattr(state, "forward"):
                state.forward = Transformer.from_pipeline(definition)
            if repair and not is_valid(block).all():
                raise _ReplayPolygons
            projected = _project(block, state.forward, int(lo))
        except (FeatureError, ProjError, shapely.errors.GEOSException) as exc:
            raise _ReplayPolygons from exc
        result[lo:hi] = projected
        if repair:
            bad = ~is_valid(projected) | shapely.is_empty(projected)
            return np.flatnonzero(bad) + lo
        return None

    pending: list[tuple[int, str]] = []
    count = min(3 if repair else 4, len(slices))
    try:
        with ThreadPoolExecutor(count) as pool:
            # map yields in submission order even if later slices finish first.
            for bad in pool.map(project, slices):
                if bad is not None and bad.size:
                    _check_config(config)
                    _repair_rows(
                        data, result, bad, 0, src, dst, forward, limit, repair, pending
                    )
    except _ReplayPolygons:
        return transform_chunk(data, 0, src.srs, dst.srs, config, repair, limit, False)
    _check_config(config)
    return Chunk(result, pending)
