"""Parallel reprojection for GeoDataFrames and GeoSeries."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from ._errors import RepairWarning as RepairWarning

if TYPE_CHECKING:
    from .api import to_crs as to_crs

__all__ = ["RepairWarning", "to_crs"]


def __getattr__(name: str) -> Callable[..., object]:
    """Avoid importing GeoPandas when a spawned process loads the chunk worker."""
    if name == "to_crs":
        from .api import to_crs

        globals()[name] = to_crs
        return to_crs
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Include the public API in module introspection before its first use."""
    return sorted(set(globals()).union(__all__))
