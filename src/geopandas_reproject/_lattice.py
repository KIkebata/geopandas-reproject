"""Open sub-resolution gaps before transforming a valid polygonal boundary."""

from collections import deque
from collections.abc import Iterator
from fractions import Fraction
from functools import partial
from threading import local
from typing import TypeAlias

import numpy as np

import shapely
from pyproj import CRS, Geod, Transformer
from pyproj.exceptions import ProjError
from shapely.geometry import MultiPolygon, Polygon

from ._errors import RepairFailed
from ._typing import FloatArray, IndexArray, ObjectArray
from ._validity import is_valid

Constraint: TypeAlias = tuple[np.intp, np.intp, np.intp, float, FloatArray, float]
_MAX_QUERY_PAIRS = 500_000
_local = local()


def _degree_axes(crs: CRS) -> bool:
    degree = np.pi / 180
    return all(
        abs(axis.unit_conversion_factor - degree) <= 1e-12 * degree
        for axis in crs.axis_info[:2]
    )


def _degree_geod(crs: CRS) -> Geod:
    """Reuse the ellipsoid for repeated metre checks on the same worker and CRS."""
    if getattr(_local, "geographic_crs", None) is not crs:
        if not _degree_axes(crs):
            raise ValueError("Geographic coordinates must use degrees")
        geod = crs.get_geod()
        if geod is None:
            raise ValueError("No ellipsoid available for the displacement check")
        _local.geod = geod
        _local.geographic_crs = crs
    return _local.geod


def _match_longitude_branch(
    crs: CRS, candidate: FloatArray, reference: FloatArray
) -> None:
    """Keep trial longitudes on the same 360-degree branch as their reference XY."""
    if crs.is_geographic:
        turns = np.rint((candidate[:, 0] - reference[:, 0]) / 360)
        wrapped = turns != 0
        candidate[wrapped, 0] -= 360 * turns[wrapped]


def _changed_wrap(
    crs: CRS, before: FloatArray, after: FloatArray, edges: np.ndarray | None = None
) -> bool:
    """Check that each geographic edge stays on its ordinary longitude branch."""
    if not crs.is_geographic or (
        np.ptp(after[:, 0]) < 180 and np.ptp(before[:, 0]) < 180
    ):
        return False
    changed = np.rint(np.diff(before[:, 0]) / 360) != np.rint(
        np.diff(after[:, 0]) / 360
    )
    return bool(changed.any() if edges is None else changed[edges].any())


def _max_shift(
    crs: CRS, before: FloatArray, after: FloatArray, metres: FloatArray | None = None
) -> float:
    """Measure the largest displacement between corresponding vertices.

    Parameters
    ----------
    crs : pyproj.CRS
        Horizontal CRS of both coordinate arrays, in always-XY order.
    before, after : ndarray of shape (n, 2)
        Original and trial coordinates in native CRS units.
    metres : ndarray of shape (2,), optional
        Previously checked metres per projected axis unit for this CRS.

    Returns
    -------
    float
        Maximum in metres, using projected axis units or ellipsoidal geodesics.
        A non-finite distance disqualifies the trial.
    """
    if crs.is_projected:
        if metres is None:
            metres = _metres_per_unit(crs, before[0])
        distances = np.linalg.norm((after - before) * metres, axis=1)
    else:
        distances = _degree_geod(crs).inv(*before.T, *after.T)[2]
    maximum = float(np.max(distances))
    return maximum if np.isfinite(maximum) else np.inf


def _trial_widths(limit: float) -> Iterator[float]:
    """Try the established crown widths first, extending up to the requested limit."""
    for width in (5e-9, 2e-8, 1e-7, 5e-7):
        if width >= limit:
            yield limit
            return
        yield width
    width = 5e-7
    while width < limit:
        width = min(limit, width * 2)
        yield width


def _metres_per_unit(crs: CRS, point: FloatArray) -> FloatArray:
    """Compute local scale factors for source-coordinate displacements.

    Parameters
    ----------
    crs : pyproj.CRS
        Horizontal source CRS. Projected axes must share a linear unit.
        Geographic axes must use degrees.
    point : ndarray of shape (2,)
        Reference vertex in source XY order. For a geographic CRS, its
        longitude and latitude locate the ellipsoidal distance calculation.

    Returns
    -------
    ndarray of shape (2,)
        Metres per source X unit and per source Y unit, respectively.
    """
    if crs.is_projected:
        factors = [axis.unit_conversion_factor for axis in crs.axis_info[:2]]
        if factors[0] != factors[1]:
            raise ValueError("The projected horizontal axes must use the same unit")
        return np.asarray(factors)
    if crs.is_geographic:
        if not _degree_axes(crs):
            raise ValueError("The geographic source must use degrees")
        lon, lat = point
        geod = crs.get_geod()
        if geod is None:
            raise ValueError(
                "Source CRS does not define an ellipsoid for the local metric"
            )
        # The factors only define the local metric for the displacement trial.
        step = 1e-5
        east = geod.inv(lon, lat, lon + step, lat)[2] / step
        north_lat = lat - step if lat + step > 90 else lat + step
        north = geod.inv(lon, lat, lon, north_lat)[2] / step
        if not np.all(np.isfinite([east, north])) or min(east, north) <= 0:
            raise ValueError("Cannot define the local source metric at this latitude")
        return np.array([east, north])
    raise ValueError("A projected or geographic horizontal CRS is required")


def _nearby_pairs(
    points: ObjectArray,
    objects: ObjectArray,
    windows: ObjectArray,
    radius: float,
    edges: IndexArray | None = None,
) -> Iterator[tuple[np.intp, np.intp]]:
    """Find nearby vertex pairs or vertices near nonincident edges.

    Parameters
    ----------
    points : ndarray of Point
        Unique vertices in local XY coordinates measured in metres.
    objects : ndarray of geometry
        The same points in the same order for a vertex search, or one segment
        per row of ``edges`` for a vertex-to-edge search.
    windows : ndarray of geometry
        One search envelope per point, in the same local coordinates. Only
        the bounds of each geometry are used for the spatial index query.
    radius : float
        Maximum point-to-object distance in metres.
    edges : ndarray of shape (m, 2), optional
        Indices into ``points`` for the two endpoints of each segment.

    Yields
    ------
    tuple of int
        Indices into ``points`` and ``objects``, respectively. Each vertex pair
        is yielded once. A vertex-to-edge pair excludes the edge's endpoints.
    """
    tree = shapely.STRtree(objects)
    # A block can match only objects inside its combined envelope. Count those
    # before materializing a potentially dense Cartesian product of indices.
    budget = _MAX_QUERY_PAIRS
    batch = 1024
    bounds = (
        shapely.bounds(windows)
        if min(len(points), batch) * len(objects) > budget
        else None
    )
    blocks = [
        (start, min(start + batch, len(points)))
        for start in reversed(range(0, len(points), batch))
    ]
    while blocks:
        start, stop = blocks.pop()
        size = stop - start
        if bounds is not None and size > 1 and size * len(objects) > budget:
            local = bounds[start:stop]
            envelope = shapely.box(*local[:, :2].min(axis=0), *local[:, 2:].max(axis=0))
            if size * len(tree.query(envelope)) > budget:
                mid = start + size // 2
                blocks.extend([(mid, stop), (start, mid)])
                continue
        i, j = tree.query(windows[start:stop])
        i += start
        if edges is None:
            keep = i < j
        else:
            a, b = edges[j].T
            keep = (i != a) & (i != b)
        i, j = i[keep], j[keep]
        near = shapely.dwithin(points[i], objects[j], radius)
        yield from zip(i[near], j[near])


def _sparse_edge_pairs(
    xy: FloatArray, edges: IndexArray, low: FloatArray, high: FloatArray, radius: float
) -> tuple[IndexArray, IndexArray] | None:
    """Find edge hits when each vertex's X window excludes the next vertex.

    Parameters
    ----------
    xy : ndarray of shape (n, 2)
        Unique source vertices in local metres. The caller supplies them
        sorted by X and then Y so the X bounds can be searched in order.
    edges : ndarray of shape (m, 2)
        Pairs of indices into ``xy`` for connected ring vertices.
    low, high : ndarray of shape (n, 2)
        Inclusive bounds of each vertex's search envelope in local metres.
    radius : float
        Maximum distance from a vertex to a nonincident edge in metres.

    Returns
    -------
    tuple of ndarray or None
        Vertex and edge indices in vertex order. Return None when vertex
        pairs are possible, the candidate array would be large, or several
        qualifying edges need the spatial index's existing constraint order.
    """
    if np.any(high[:-1, 0] >= xy[1:, 0]) or np.any(low[1:, 0] <= xy[:-1, 0]):
        return None
    # In this order, only vertices strictly between the two endpoint indices
    # can qualify. Keep the original inclusive bound for the tree fallback.
    left = np.minimum(edges[:, 0], edges[:, 1])
    right = np.maximum(edges[:, 0], edges[:, 1])
    span = right - left
    if int(span.sum(dtype=np.int64)) + len(edges) > min(8 * len(xy), _MAX_QUERY_PAIRS):
        return None

    counts = np.maximum(span - 1, 0)
    edge = np.repeat(np.arange(len(edges), dtype=np.intp), counts)
    vertex = np.arange(len(edge), dtype=np.intp) + np.repeat(
        left + 1 - (np.cumsum(counts, dtype=np.intp) - counts), counts
    )
    y0, y1 = xy[left, 1], xy[right, 1]
    keep = (high[vertex, 1] >= np.minimum(y0, y1)[edge]) & (
        low[vertex, 1] <= np.maximum(y0, y1)[edge]
    )
    vertex, edge = vertex[keep], edge[keep]
    if len(vertex):
        near = shapely.dwithin(
            shapely.points(xy[vertex]), shapely.linestrings(xy[edges[edge]]), radius
        )
        vertex, edge = vertex[near], edge[near]
        if len(vertex) > 1:
            order = np.argsort(vertex)
            vertex, edge = vertex[order], edge[order]
            if np.any(vertex[1:] == vertex[:-1]):
                return None
    return vertex, edge


def _constraints(
    xy: FloatArray,
    edges: IndexArray,
    width: float,
    original: FloatArray,
    metres: FloatArray,
) -> list[Constraint]:
    """Describe the gaps between nearby vertices and polygon boundaries.

    Parameters
    ----------
    xy : ndarray of shape (n, 2)
        Local XY offsets of the unique source vertices, in metres.
    edges : ndarray of shape (m, 2)
        Pairs of row indices into ``xy`` for consecutive ring vertices.
    width : float
        Desired gap in metres. The search radius is three times this width.
    original : ndarray of shape (n, 2)
        Corresponding XY values in native source CRS units, used to resolve
        near-coincident vertices and ambiguous orientations.
    metres : ndarray of shape (2,)
        Local metres per source X unit and per source Y unit.

    Returns
    -------
    list of tuple
        Each entry contains ``(v, a, b, t, normal, gap)`` for a vertex and
        its nearest point on the segment from vertex ``a`` to ``b``.
        The unitless fraction ``t`` is measured from ``a``, the unit vector
        ``normal`` points towards ``v``, and ``gap`` is the separation in metres.
        For a vertex pair, ``a == b`` and ``t == 0``.
    """
    radius = 3 * width
    # STRtree.query uses just the bounding box of each query geometry. Its
    # diagonal takes two coordinates and has the same envelope as a square.
    low = np.nextafter(xy - radius, -np.inf)
    high = np.nextafter(xy + radius, np.inf)
    sparse = _sparse_edge_pairs(xy, edges, low, high, radius)
    rows = []
    if sparse is None:
        points = np.asarray(shapely.points(xy))
        windows = np.asarray(shapely.linestrings(np.stack([low, high], axis=1)))
        for a, b in _nearby_pairs(points, points, windows, radius):
            difference = xy[a] - xy[b]
            distance = np.linalg.norm(difference)
            if distance == 0:
                difference = (original[a] - original[b]) * metres
                distance = np.linalg.norm(difference)
            if distance:
                rows.append((a, b, b, 0.0, difference / distance, distance))

        segments = np.asarray(shapely.linestrings(xy[edges]))
        edge_pairs = _nearby_pairs(points, segments, windows, radius, edges)
    else:
        edge_pairs = zip(*sparse)
    for v, e in edge_pairs:
        a, b = edges[e]
        tangent = xy[b] - xy[a]
        length = np.linalg.norm(tangent)
        if length == 0:
            tangent = (original[b] - original[a]) * metres
            length = np.linalg.norm(tangent)
        if length == 0:
            continue
        unit = tangent / length
        relative = xy[v] - xy[a]
        fraction = relative @ unit / length
        if not 0 < fraction < 1:
            continue
        normal = np.array([-unit[1], unit[0]])
        # The sign decides which side of a boundary a vertex must stay on.
        # When the local metric arithmetic is within its own uncertainty,
        # take the determinant of the original binary coordinates exactly.
        side = relative @ normal
        uncertainty = 32 * np.finfo(float).eps * np.max(np.abs(xy[[a, b, v]]))
        if abs(side) <= uncertainty:
            ax, ay = map(Fraction, original[a])
            bx, by = map(Fraction, original[b])
            vx, vy = map(Fraction, original[v])
            determinant = (bx - ax) * (vy - ay) - (by - ay) * (vx - ax)
            side = float(determinant) * metres.prod() / length
        if side != 0:
            rows.append((v, a, b, fraction, np.copysign(1.0, side) * normal, abs(side)))
    return rows


def _open_gaps(
    xy: FloatArray,
    edges: IndexArray,
    width: float,
    original: FloatArray,
    metres: FloatArray,
) -> FloatArray:
    """Compute vertex displacements that widen nearby polygon boundary gaps.

    Parameters
    ----------
    xy : ndarray of shape (n, 2)
        Local XY offsets of the unique source vertices, in metres.
    edges : ndarray of shape (m, 2)
        Pairs of indices into ``xy`` identifying each ring segment.
    width : float
        Requested minimum separation in metres for this trial.
    original : ndarray of shape (n, 2)
        Corresponding vertices in native source CRS units.
    metres : ndarray of shape (2,)
        Local metres per source X unit and per source Y unit.

    Returns
    -------
    ndarray of shape (n, 2)
        Trial XY displacement in metres for each row of ``original``. The
        caller divides by ``metres`` before adding it to the source vertices.
    """
    constraints = _constraints(xy, edges, width, original, metres)
    delta = np.zeros_like(xy)
    for _ in range(32):
        largest = 0.0
        for v, a, b, t, normal, gap in constraints:
            left = 1 - t
            separation = gap + (delta[v] - left * delta[a] - t * delta[b]) @ normal
            deficit = width - separation
            if deficit <= 0:
                continue
            # Smallest joint change of the three endpoint displacements that
            # satisfies this linearized separation constraint.
            move = normal * (deficit / (1 + left**2 + t * t))
            delta[v] += move
            delta[a] -= left * move
            delta[b] -= t * move
            largest = max(largest, deficit)
        if largest < width * 0.01:
            break
    return delta


def repair_invalid_polygon(
    polygon: Polygon | MultiPolygon,
    source_crs: CRS,
    target_crs: CRS,
    forward_transformer: Transformer,
    reverse_transformer: Transformer,
    *,
    max_displacement_m: float = 1e-6,
    projected_polygon: Polygon | MultiPolygon | None = None,
) -> tuple[Polygon | MultiPolygon, float, float]:
    """Repair an invalid projection by widening gaps in the source polygon.

    Parameters
    ----------
    polygon : Polygon or MultiPolygon
        Valid, nonempty 2D geometry with finite XY coordinates in ``source_crs``.
    source_crs : pyproj.CRS
        Horizontal CRS used to convert source vertex adjustments to metres.
    target_crs : pyproj.CRS
        Horizontal CRS used to measure shifts from the ordinary projection.
    forward_transformer : pyproj.Transformer
        Transforms source XY to target XY.
    reverse_transformer : pyproj.Transformer
        Transforms target XY back to source XY to check inverse validity.
    max_displacement_m : float, default 1e-6
        Maximum source and target displacement of each vertex in metres.
    projected_polygon : Polygon or MultiPolygon, optional
        Ordinary output of ``forward_transformer`` for ``polygon``, with vertices
        in the same order. If supplied, only moved vertices are reprojected.

    Returns
    -------
    repaired : Polygon or MultiPolygon
        Valid target geometry with the original vertex order and ring winding.
        Its inverse projection is also valid and nonempty.
    displacement_m : float
        Largest actual source vertex adjustment in local metres.
    trial_width_m : float
        Gap width requested for the successful trial, in metres.

    Raises
    ------
    ValueError
        If the source metric cannot be computed or no trial produces an
        acceptable geometry within the source displacement limit.
    """
    # Choose the same solver origin and constraint order for permutations of
    # multipart features. Restore the caller's part order before returning.
    order = None
    if isinstance(polygon, MultiPolygon):
        parts = list(polygon.geoms)
        order = sorted(
            range(len(parts)),
            key=lambda i: (parts[i].is_empty, parts[i].bounds, parts[i].wkb),
        )
        polygon = shapely.multipolygons([parts[i] for i in order])
        if isinstance(projected_polygon, MultiPolygon):
            projected_polygon = shapely.multipolygons(
                [projected_polygon.geoms[i] for i in order]
            )
    coords = shapely.get_coordinates(polygon)
    forward = partial(forward_transformer.transform, errcheck=True)
    backward = partial(reverse_transformer.transform, errcheck=True)
    # For finite XY pairs, complex sorting uses the same (x, y) order. This
    # zero-copy key avoids NumPy's slower structured row comparisons.
    keys = np.ascontiguousarray(coords).view(np.complex128).ravel()
    unique_keys, ids = np.unique(keys, return_inverse=True)
    unique = unique_keys.view(np.float64).reshape(-1, 2)
    metres = _metres_per_unit(source_crs, coords[0])
    xy = (unique - coords[0]) * metres
    connected = ids[:-1] != ids[1:]
    single_shell = isinstance(polygon, Polygon) and len(polygon.interiors) == 0
    if single_shell:
        winding = shapely.is_ccw(shapely.get_exterior_ring(polygon))
    else:
        rings = shapely.get_rings(shapely.get_parts(polygon))
        winding = shapely.is_ccw(rings)
        counts = shapely.get_num_coordinates(rings)
        connected[np.cumsum(counts[counts > 0], dtype=np.intp)[:-1] - 1] = False
    edges = np.column_stack([ids[:-1][connected], ids[1:][connected]])
    raw_xy = (
        shapely.get_coordinates(projected_polygon)
        if projected_polygon is not None
        else np.column_stack(forward(*coords.T))
    )
    widths = deque(_trial_widths(max_displacement_m))
    seen = set(widths)
    projection_error = None
    while widths:
        width = widths.popleft()
        delta = _open_gaps(xy, edges, width, unique, metres)
        adjusted = unique + delta / metres
        displacement = _max_shift(source_crs, unique, adjusted, metres)
        source = shapely.set_coordinates(polygon, adjusted[ids])
        if not is_valid(source):
            continue
        try:
            moved = np.any(adjusted != unique, axis=1)[ids]
            if not moved.any():
                continue
            target_xy = raw_xy.copy()
            moved_xy = np.column_stack(forward(*adjusted[ids[moved]].T))
            if not np.isfinite(moved_xy).all():
                raise ProjError("non-finite forward projection")
            _match_longitude_branch(target_crs, moved_xy, raw_xy[moved])
            target_xy[moved] = moved_xy
            if _changed_wrap(target_crs, raw_xy, target_xy, connected):
                continue
            shift = max(
                displacement, _max_shift(target_crs, raw_xy[moved], target_xy[moved])
            )
            if shift > max_displacement_m:
                smaller = width * min(0.5, max_displacement_m / shift)
                if smaller > 0 and smaller not in seen:
                    widths.append(smaller)
                    seen.add(smaller)
                continue
            target = shapely.set_coordinates(polygon, target_xy)
            if not is_valid(target) or target.is_empty:
                continue
            target_keys = target_xy.view(np.complex128)
            if np.unique(target_keys).size != len(unique):
                continue
            boundaries = (
                shapely.get_exterior_ring(target)
                if single_shell
                else shapely.get_rings(shapely.get_parts(target))
            )
            if not np.array_equal(winding, shapely.is_ccw(boundaries)):
                continue
            inverse_xy = np.column_stack(backward(*target_xy.T))
            if not np.isfinite(inverse_xy).all():
                raise ProjError("non-finite inverse projection")
            restored = shapely.set_coordinates(target, inverse_xy)
        except ProjError as exc:
            # Preserve trial retries without masking a failed projection as
            # an exhausted displacement bound when no candidate succeeds.
            projection_error = exc
            continue
        if is_valid(restored) and not restored.is_empty:
            if source_crs.is_geographic and _changed_wrap(
                source_crs, coords, inverse_xy, connected
            ):
                continue
            if order is not None and isinstance(target, MultiPolygon):
                target = shapely.multipolygons(
                    [target.geoms[i] for i in np.argsort(order)]
                )
            return target, float(displacement), width
    if projection_error is not None:
        raise ValueError(
            "projection failed during polygon repair"
        ) from projection_error
    raise RepairFailed(
        "A valid result could not be reached within the displacement bound"
    )
