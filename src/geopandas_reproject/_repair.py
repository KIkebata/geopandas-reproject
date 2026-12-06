"""Bounded repairs for invalid projected geometries and their collection members."""

from collections.abc import Iterator
from typing import cast

import numpy as np

import shapely
from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Polygon,
)
from shapely.geometry.base import BaseGeometry

from . import _lattice
from ._errors import RepairFailed
from ._validity import is_valid


class GeometryTypeError(ValueError):
    """Keep the source type separate from its diagnostic through process transport."""

    def describe(self, geometry_type: str | None = None) -> str:
        """Render the diagnostic using the caller's original geometry type."""
        prefix, stored_type, suffix = self.args
        return f"{prefix}{geometry_type or stored_type}{suffix}"

    def __str__(self) -> str:
        return self.describe()


def _member_error(index: int, error: ValueError) -> ValueError:
    """Prepend the member path while retaining a diagnostic's geometry type."""
    if isinstance(error, GeometryTypeError):
        prefix, kind, suffix = error.args
        return GeometryTypeError(f"part[{index}]: {prefix}", kind, suffix)
    kind = RepairFailed if isinstance(error, RepairFailed) else ValueError
    return kind(f"part[{index}]: {error}")


def validate_input(geom: BaseGeometry, horizontal: bool) -> None:
    """Diagnose a rejected input, reporting the path to a collection member."""
    if geom.is_empty:
        return
    if isinstance(geom, (MultiLineString, GeometryCollection)):
        for i, part in enumerate(geom.geoms):
            try:
                validate_input(part, horizontal)
            except ValueError as exc:
                raise _member_error(i, exc) from exc
    elif isinstance(geom, (LineString, Polygon, MultiPolygon)):
        if not horizontal:
            raise ValueError("iterative repair requires horizontal 2D CRSs")
        if shapely.get_coordinate_dimension(geom) != 2:
            raise GeometryTypeError(
                "expected a 2D input ", geom.geom_type, ": Z/M coordinates"
            )
    if not is_valid(geom):
        raise GeometryTypeError(
            "invalid input ", geom.geom_type, f": {shapely.is_valid_reason(geom)}"
        )


def _trial_shifts(limit: float) -> Iterator[float]:
    """Double the trial radius, testing the displacement limit exactly once."""
    step = min(5e-10, limit)
    while step < limit:
        yield step
        step = min(2 * step, limit)
    yield limit


def _repair_line(
    line: LineString,
    projected: LineString,
    src: CRS,
    dst: CRS,
    forward: Transformer,
    reverse: Transformer,
    limit: float,
) -> LineString:
    """Expand a collapsed line about its source bounding-box centre.

    Parameters
    ----------
    line : LineString
        Valid 2D line in source XY coordinates.
    projected : LineString
        Ordinary target projection of ``line`` whose vertices collapsed to
        a single XY. Its vertex sequence is the reference for target shifts.
    src : pyproj.CRS
        Horizontal source CRS for measuring the trial adjustments.
    dst : pyproj.CRS
        Horizontal target CRS for measuring shifts from ``projected``.
    forward : pyproj.Transformer
        Transforms source XY to target XY.
    reverse : pyproj.Transformer
        Transforms target XY back to source XY for the validity check.
    limit : float
        Maximum per-vertex displacement in local metres, applied separately
        to the adjusted source coordinates and the resulting target coordinates.

    Returns
    -------
    LineString
        Valid target line preserving vertex order, repetitions and closure.
        Distinct source vertices remain distinct in both the target and inverse
        projections. If the source is simple, both projections must be simple.

    Raises
    ------
    ValueError
        If a local metric or direction cannot be determined, or no trial
        passes the displacement and validity checks.
    """
    xy, order = np.unique(shapely.get_coordinates(line), axis=0, return_inverse=True)
    order = order.ravel()
    raw = shapely.get_coordinates(projected)
    scale = _lattice._metres_per_unit(src, xy[0])
    local = (xy - xy[0]) * scale
    radial = local - (local.min(axis=0) + local.max(axis=0)) * 0.5
    radius = np.linalg.norm(radial, axis=1).max()
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("cannot resolve the input line in the local metric")
    direction = (radial / radius) / scale
    projection_error = None
    for step in _trial_shifts(limit):
        adjusted = xy + direction * step
        if _lattice._max_shift(src, xy, adjusted) > limit:
            continue
        try:
            target = np.column_stack(forward.transform(*adjusted.T, errcheck=True))
            if not np.isfinite(target).all():
                raise ProjError("non-finite forward projection")
            # Distinct source vertices each have one ordinary projected reference.
            if dst.is_geographic:
                references = np.empty_like(target)
                references[order] = raw
                _lattice._match_longitude_branch(dst, target, references)
            if (
                len(np.unique(target, axis=0)) != len(xy)
                or _lattice._max_shift(dst, raw, target[order]) > limit
                or _lattice._changed_wrap(dst, raw, target[order])
            ):
                continue
            restored = np.column_stack(reverse.transform(*target.T, errcheck=True))
            if not np.isfinite(restored).all():
                raise ProjError("non-finite inverse projection")
        except ProjError as exc:
            # Another trial may still project successfully.
            projection_error = exc
            continue
        if len(np.unique(restored, axis=0)) != len(xy):
            continue
        if _lattice._changed_wrap(src, xy[order], restored[order]):
            continue
        fixed, inverse = LineString(target[order]), LineString(restored[order])
        if is_valid(fixed) and is_valid(inverse):
            if not line.is_simple or (fixed.is_simple and inverse.is_simple):
                return fixed
    if projection_error is not None:
        raise ValueError("projection failed during line repair") from projection_error
    raise RepairFailed("a valid LineString could not be reached within max_shift_m")


def _repair_multipolygon(
    source: MultiPolygon,
    projected: MultiPolygon,
    src: CRS,
    dst: CRS,
    forward: Transformer,
    reverse: Transformer,
    limit: float,
) -> MultiPolygon:
    """Repair individual polygons and solve interacting members together.

    Parameters
    ----------
    source, projected : MultiPolygon
        Valid source and ordinary target with corresponding parts in input order.
    src, dst : pyproj.CRS
        Horizontal source and target coordinate reference systems.
    forward, reverse : pyproj.Transformer
        Source-to-target and target-to-source XY transformations.
    limit : float
        Per-vertex displacement limit in metres in both coordinate systems.

    Returns
    -------
    MultiPolygon
        Valid target with independent valid members kept at ordinary coordinates.
    """
    originals = list(source.geoms)
    parts = list(projected.geoms)

    def repair_member(i: int) -> Polygon:
        try:
            solved_part, _, _ = _lattice.repair_invalid_polygon(
                originals[i],
                src,
                dst,
                forward,
                reverse,
                max_displacement_m=limit,
                projected_polygon=projected.geoms[i],
            )
        except ValueError as exc:
            raise _member_error(i, exc) from exc
        return cast(Polygon, solved_part)

    for i, part in enumerate(parts):
        if not is_valid(part):
            parts[i] = repair_member(i)

    def inverse(multi: MultiPolygon) -> MultiPolygon:
        coords = shapely.get_coordinates(multi)
        try:
            restored = np.column_stack(reverse.transform(*coords.T, errcheck=True))
        except ProjError as exc:
            raise ValueError(
                "inverse projection failed for repaired MultiPolygon"
            ) from exc
        if not np.isfinite(restored).all():
            raise ValueError("non-finite inverse projection for repaired MultiPolygon")
        return shapely.set_coordinates(multi, restored)

    fixed = shapely.multipolygons(parts)
    restored = inverse(fixed)
    if not is_valid(restored):
        invalid = np.flatnonzero(~is_valid(np.asarray(restored.geoms, dtype=object)))
        if invalid.size:
            for i in invalid:
                parts[i] = repair_member(int(i))
            fixed = shapely.multipolygons(parts)
            restored = inverse(fixed)
    if is_valid(fixed) and is_valid(restored):
        return fixed

    # Individual polygons may be valid while pairs overlap or share an edge.
    # Only members connected by such a conflict participate in a joint solve.
    neighbors = [set() for _ in parts]
    for multi in (fixed, restored):
        if is_valid(multi):
            continue
        members = np.asarray(multi.geoms, dtype=object)
        left, right = shapely.STRtree(members).query(members)
        for a, b in zip(left, right):
            if a < b and not is_valid(shapely.multipolygons([members[a], members[b]])):
                neighbors[a].add(b)
                neighbors[b].add(a)
    visited = set()
    for i, linked in enumerate(neighbors):
        if not linked or i in visited:
            continue
        group = {i}
        pending = [i]
        while pending:
            new = neighbors[pending.pop()] - group
            group.update(new)
            pending.extend(new)
        visited.update(group)
        ids = sorted(group)
        solved, _, _ = _lattice.repair_invalid_polygon(
            shapely.multipolygons([originals[j] for j in ids]),
            src,
            dst,
            forward,
            reverse,
            max_displacement_m=limit,
            projected_polygon=shapely.multipolygons([projected.geoms[j] for j in ids]),
        )
        for j, member in zip(ids, cast(MultiPolygon, solved).geoms, strict=True):
            parts[j] = member
    fixed = shapely.multipolygons(parts)
    if not is_valid(fixed) or not is_valid(inverse(fixed)):
        raise RepairFailed(
            "the repaired MultiPolygon or its inverse projection is invalid"
        )
    return fixed


def repair_geometry(
    source: BaseGeometry,
    projected: BaseGeometry,
    src: CRS,
    dst: CRS,
    forward: Transformer,
    reverse: Transformer,
    limit: float,
) -> BaseGeometry:
    """Repair a failed projection and check the result in both CRSs.

    Parameters
    ----------
    source : BaseGeometry
        Valid source geometry containing the original vertices. Lines and
        polygons to repair must be two-dimensional.
    projected : BaseGeometry
        Ordinary projection of ``source`` in the target CRS, with corresponding
        vertices and collection members in source order.
    src : pyproj.CRS
        Horizontal CRS of ``source``.
    dst : pyproj.CRS
        Horizontal CRS of ``projected``.
    forward : pyproj.Transformer
        Transforms source XY to target XY.
    reverse : pyproj.Transformer
        Transforms target XY back to source XY for the validity check.
    limit : float
        Maximum adjustment per source vertex and maximum displacement from
        its ordinary target projection, each measured in local metres.

    Returns
    -------
    BaseGeometry
        Repaired geometry in ``dst``, valid after inverse projection to ``src``.
        For a multipart line or geometry collection, valid projected members
        retain their coordinates and positions in the collection.

    Raises
    ------
    ValueError
        If a repair exceeds the bound, the result fails validation, or the
        geometry type cannot be repaired. Errors from recursive repairs
        identify the failing member by its zero-based part index.
    """
    if isinstance(source, (GeometryCollection, MultiLineString)) and isinstance(
        projected, type(source)
    ):
        parts = []
        for i, (before, after) in enumerate(
            zip(source.geoms, projected.geoms, strict=True)
        ):
            if not is_valid(after) or (after.is_empty and not before.is_empty):
                try:
                    after = repair_geometry(
                        before, after, src, dst, forward, reverse, limit
                    )
                except ValueError as exc:
                    raise _member_error(i, exc) from exc
            parts.append(after)
        fixed = (
            shapely.multilinestrings(parts)
            if isinstance(source, MultiLineString)
            else shapely.geometrycollections(parts)
        )
        # Untouched siblings also participate in the whole-feature inverse check.
        xy = shapely.get_coordinates(fixed)
        try:
            restored = np.column_stack(reverse.transform(*xy.T, errcheck=True))
        except ProjError as exc:
            raise ValueError(
                "inverse projection failed for repaired collection"
            ) from exc
        if not np.isfinite(restored).all():
            raise ValueError("non-finite inverse projection for repaired collection")
        if (
            is_valid(fixed)
            and not fixed.is_empty
            and is_valid(shapely.set_coordinates(fixed, restored))
        ):
            return fixed
        raise RepairFailed(
            "the repaired collection or its inverse projection is invalid"
        )
    if limit == 0:
        raise RepairFailed("repair requires a positive max_shift_m")
    if isinstance(source, LineString) and isinstance(projected, LineString):
        return _repair_line(source, projected, src, dst, forward, reverse, limit)
    if isinstance(source, MultiPolygon) and isinstance(projected, MultiPolygon):
        return _repair_multipolygon(
            source, projected, src, dst, forward, reverse, limit
        )
    if isinstance(source, Polygon) and isinstance(projected, Polygon):
        fixed, _, _ = _lattice.repair_invalid_polygon(
            source,
            src,
            dst,
            forward,
            reverse,
            max_displacement_m=limit,
            projected_polygon=projected,
        )
        return fixed
    raise GeometryTypeError("cannot repair a projected ", projected.geom_type, "")
