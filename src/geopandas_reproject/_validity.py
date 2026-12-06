"""Geometry validation without process-wide warning filter changes."""

from typing import Any

import numpy as np

import shapely


def is_valid(geometry: Any) -> Any:
    """Run the GEOS validity predicate with a thread-local NumPy error policy."""
    # Shapely 2.1/2.2 wrap this ufunc in warnings.catch_warnings(). Overlapping
    # exits can leave an ignore-all filter installed on Python 3.10-3.13.
    with np.errstate(invalid="ignore"):
        return shapely.lib.is_valid(geometry)
