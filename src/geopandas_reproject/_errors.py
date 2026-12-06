"""Diagnostic categories shared by the caller and projection workers."""


class RepairFailed(ValueError):
    """Iterative repair could not meet its constraints for this row."""


class RepairWarning(UserWarning):
    """Report unsuccessful repair attempts when reprojection can continue."""
