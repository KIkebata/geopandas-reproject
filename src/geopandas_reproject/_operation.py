"""Conservative reuse of coordinate-independent horizontal PROJ operations."""

from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError

from ._typing import OperationPair

# Accept only the operation grammar exercised by this optimization. Unknown
# steps or options may consult grids, other ordinates, or external resources.
_STEPS = {"pipeline", "tmerc", "utm", "webmerc", "unitconvert", "axisswap", "noop"}
_PARAMETERS = {
    "lat_0",
    "lon_0",
    "k",
    "k_0",
    "x_0",
    "y_0",
    "zone",
    "ellps",
    "a",
    "b",
    "rf",
    "xy_in",
    "xy_out",
}


def _static_xy(definition: str) -> bool:
    """Recognize fixed horizontal operations that can be rebuilt in each worker."""
    tokens = definition.split()
    if not tokens or not tokens[0].startswith("proj="):
        return False
    for token in tokens:
        if token in {"step", "inv", "south"}:
            continue
        key, sep, value = token.partition("=")
        if not sep or not value:
            return False
        if key == "proj" and value in _STEPS:
            continue
        if key == "order" and sorted(v.lstrip("-") for v in value.split(",")) == [
            "1",
            "2",
        ]:
            continue
        if key not in _PARAMETERS:
            return False
    return True


def static_horizontal(src: CRS, dst: CRS) -> bool:
    """Check both CRSs before sharing any coordinate-independent operation."""
    for crs in (src, dst):
        if (
            crs.is_bound
            or crs.is_compound
            or len(crs.axis_info) != 2
            or not (crs.is_projected or crs.is_geographic)
            or crs.datum is None
            or "Dynamic" in crs.datum.type_name
        ):
            return False
    return True


def operation_pair(src: CRS, dst: CRS) -> OperationPair | None:
    """Select forward and reverse XY operations for reuse across workers.

    Parameters
    ----------
    src : pyproj.CRS
        Source coordinate reference system.
    dst : pyproj.CRS
        Target coordinate reference system.

    Returns
    -------
    tuple of str or None
        PROJ definitions in source-to-target and target-to-source order.
        Both must be available before seeing any coordinates and pass the
        fixed horizontal operation checks. A return value of ``None`` leaves
        operation selection to each worker.
    """
    if not static_horizontal(src, dst):
        return None
    definitions = []
    for source, target in ((src, dst), (dst, src)):
        try:
            definition = Transformer.from_crs(source, target, always_xy=True).definition
        except ProjError:
            return None
        # Never sample a coordinate to resolve a regional operation.
        if not _static_xy(definition):
            return None
        definitions.append(definition)
    return definitions[0], definitions[1]
