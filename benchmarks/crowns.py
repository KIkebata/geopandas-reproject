"""Deterministic synthetic 2D outlines in Japan Plane Rectangular CS IX."""

import numpy as np

import geopandas as gpd
import shapely


def crowns(size=10000, scenario="sparse", seed=20261128):
    """Generate independent crowns. The observed failure rate depends on PROJ."""
    rng = np.random.default_rng(seed)
    centers = np.array([-10000, -35000]) + rng.uniform(-3000, 3000, (size, 2))
    fraction = {"sparse": 0.05, "clear": 0.0, "concentrated": 1.0, "skewed": 0.05}[
        scenario
    ]
    near_contact = rng.random(size) < fraction
    sides = np.full(size, 120)
    if scenario == "skewed":
        sides[: max(1, size // 20)] = 1200
        sides[size // 20 :] = 36
    shapes = np.empty(size, dtype=object)
    for count in np.unique(sides):
        rows = np.flatnonzero(sides == count)
        angle = np.arange(count) * 2 * np.pi / count
        radius = 1.5 + 0.12 * np.cos(5 * angle) + 0.10 * np.cos(9 * angle)
        outline = np.column_stack([radius * np.sin(angle), -radius * np.cos(angle)])
        notch = [[0, 0], [0.04, 0], [0.05, 0.03], [0.02, 0.003], [0.058, 0.055]]
        # Keep the notch clear of the adjoining arc even on the dense crowns.
        join = max(3, int(np.ceil(count / 40)))
        base = np.vstack([notch, outline[join:] - outline[0]])
        for group in np.array_split(rows, max(1, (len(rows) + 511) // 512)):
            local = np.broadcast_to(base, (len(group), *base.shape)).copy()
            local[near_contact[group], 3, 1] = 7e-10
            theta = rng.uniform(0, 2 * np.pi, len(group))
            c, s = np.cos(theta), np.sin(theta)
            rotation = np.stack([c, s, -s, c], axis=1).reshape(-1, 2, 2)
            xy = local @ rotation + centers[group, None, :]
            shapes[group] = shapely.polygons(xy)
    return gpd.GeoDataFrame({"crown_id": np.arange(size)}, geometry=shapes, crs=6677)
