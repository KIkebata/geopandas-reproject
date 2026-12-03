"""Preserve LinearRing members across polygon repair and WKB transport."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import shapely

from ._typing import IndexArray, ObjectArray


@dataclass
class RingLayout:
    """Ring positions at one level and the collections containing deeper rings."""

    rings: IndexArray
    collections: dict[int, tuple[shapely.GeometryType, RingLayout]]
    polygons: IndexArray

    @classmethod
    def find(
        cls, data: ObjectArray, *, split_polygons: bool = False, wrap_rings: bool = True
    ) -> RingLayout | None:
        """Locate rings using their original geometry types.

        Parameters
        ----------
        data : ndarray of object
            Input rows or the ordered members of a collection.
        split_polygons : bool, default False
            Preserve mixed XY/XYZ polygon ring dimensions across projection and WKB.
        wrap_rings : bool, default True
            Record LinearRing positions for repair or process transport.

        Returns
        -------
        RingLayout or None
            Positions of LinearRings, polygons with mixed XY/XYZ boundaries,
            and the collection branches leading to either kind of geometry.
        """
        types = shapely.get_type_id(data)
        rings = (
            np.flatnonzero(types == shapely.GeometryType.LINEARRING)
            if wrap_rings
            else np.empty(0, dtype=np.intp)
        )
        polygons = np.empty(0, dtype=np.intp)
        if split_polygons and np.any(types == 3):
            candidates = np.flatnonzero(
                (types == 3)
                & shapely.has_z(data)
                & (shapely.get_num_interior_rings(data) > 0)
            )
            if candidates.size and shapely.geos_version >= (3, 12, 0):
                candidates = candidates[~shapely.has_m(data[candidates])]
            if candidates.size:
                boundaries, owners = shapely.get_rings(
                    data[candidates], return_index=True
                )
                polygons = candidates[np.unique(owners[~shapely.has_z(boundaries)])]
        collections = {}
        containers = (
            ((types == 7) | (types == 5))
            if wrap_rings
            else np.zeros(len(data), dtype=bool)
        )
        if split_polygons and np.any((types == 6) | (types == 7)):
            containers |= ((types == 6) | (types == 7)) & shapely.has_z(data)
        rows = np.flatnonzero(containers)
        if rows.size:
            parts, owners = shapely.get_parts(data[rows], return_index=True)
            child_types = shapely.get_type_id(parts)
            interesting = (
                np.isin(child_types, [2, 5, 7])
                if wrap_rings
                else np.zeros(len(parts), dtype=bool)
            )
            if split_polygons:
                interesting |= np.isin(child_types, [3, 6, 7]) & shapely.has_z(parts)
            for owner in np.unique(owners[interesting]):
                lo, hi = owners.searchsorted([owner, owner + 1])
                layout = cls.find(
                    parts[lo:hi], split_polygons=split_polygons, wrap_rings=wrap_rings
                )
                if layout is not None:
                    i = int(rows[owner])
                    collections[i] = (shapely.GeometryType(types[i]), layout)
        return (
            cls(rings, collections, polygons)
            if rings.size or collections or polygons.size
            else None
        )

    def replace(self, data: ObjectArray, *, restore: bool) -> ObjectArray:
        """Wrap recorded rings as polygon shells or extract the transformed rings.

        Parameters
        ----------
        data : ndarray of object
            Geometries in the same member order used to record this layout.
        restore : bool
            False wraps source rings before projection. True extracts rings
            from the corresponding projected shells after worker results arrive.

        Returns
        -------
        ndarray of object
            A copy with the recorded positions replaced. Siblings retain their
            geometry types and coordinates, including empty members.
        """
        result = data.copy()
        if self.rings.size:
            convert = shapely.get_exterior_ring if restore else shapely.polygons
            result[self.rings] = convert(data[self.rings])
        for pos in self.polygons:
            geometry = data.item(int(pos))
            if restore:
                rings = shapely.get_exterior_ring(shapely.get_parts(geometry))
                result[pos] = shapely.polygons(rings[0], holes=rings[1:])
            else:
                # One polygon per boundary retains its dimension in WKB and
                # its exact closure, including three-coordinate rings.
                result[pos] = shapely.geometrycollections(
                    np.asarray(shapely.polygons(shapely.get_rings(geometry)))
                )
        for i, (kind, layout) in self.collections.items():
            parts = np.asarray(data.item(i).geoms, dtype=object)
            members = layout.replace(parts, restore=restore)
            # A MultiLineString can contain a LinearRing but cannot carry its
            # temporary polygon shell. Restore the original container on return.
            if restore and kind == shapely.GeometryType.MULTILINESTRING:
                result[i] = shapely.multilinestrings(members)
            elif restore and kind == shapely.GeometryType.MULTIPOLYGON:
                result[i] = shapely.multipolygons(members)
            else:
                result[i] = shapely.geometrycollections(members)
        return result
