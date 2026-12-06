"""Types shared by the public interface, chunk workers and polygon solver."""

from typing import Literal, TypeAlias

import numpy as np
from numpy.typing import NDArray

Backend: TypeAlias = Literal["threads", "processes"]
RepairMethod: TypeAlias = Literal["iterative"] | None
FailureAction: TypeAlias = Literal["raise", "null", "keep", "drop"]
WorkerMode: TypeAlias = Literal["iterative", "try_iterative"] | None
FloatArray: TypeAlias = NDArray[np.float64]
IndexArray: TypeAlias = NDArray[np.intp]
ObjectArray: TypeAlias = NDArray[np.object_]
GridConfig: TypeAlias = tuple[str, str, bool]
OperationPair: TypeAlias = tuple[str, str]
