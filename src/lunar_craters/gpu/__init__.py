"""Optional GPU-accelerated kernels (CuPy / cuCIM).

Importing this package never imports cupy. Use :func:`is_cuda_available` to
probe at runtime; use :func:`get_backend` to pick a :class:`Backend`.

The high-level pipeline helper lives in :mod:`lunar_craters.gpu.accel` and
must be imported from its full path to avoid a circular import with
:mod:`lunar_craters.preprocess` (which depends on
:mod:`lunar_craters.gpu.backend` for its array-module dispatch).
"""

from .backend import (
    Backend,
    array_backend,
    cpu_backend,
    cuda_backend,
    get_backend,
    is_cuda_available,
)

__all__ = [
    "Backend",
    "array_backend",
    "cpu_backend",
    "cuda_backend",
    "get_backend",
    "is_cuda_available",
]
