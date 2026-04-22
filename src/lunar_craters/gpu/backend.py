"""Optional GPU backend: pick the array module + ndimage namespace at runtime.

The whole project is happy on CPU using ``numpy`` + ``scipy.ndimage``. When
``cupy`` (and ``cupyx.scipy.ndimage``) are installed, this module exposes a
matching :class:`Backend` for the GPU. The preprocessing functions in
:mod:`lunar_craters.preprocess` are polymorphic on array type, so calling
them with a ``cupy.ndarray`` automatically routes through
``cupyx.scipy.ndimage`` instead of ``scipy.ndimage``.

The CPU import path never imports ``cupy`` — installing this package without
the optional ``[gpu]`` extra is fully supported. Detection / lazy import is
handled by :func:`is_cuda_available` and :func:`cuda_backend`.

Usage
-----

>>> from lunar_craters.gpu import get_backend
>>> backend = get_backend("auto")  # cuda if available, else cpu
>>> backend.name
'cpu'
>>> dem_dev = backend.to_device(dem)
>>> from lunar_craters.preprocess import compute_soa_pair
>>> aspect, soa_obv, soa_rev, soa = compute_soa_pair(dem_dev, gx, gy)
>>> soa_host = backend.to_host(soa)

The ``--device`` flag on the CLIs (``run_preprocess.py``,
``extract_craters.py``) is forwarded to :func:`get_backend`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import scipy.ndimage as _scipy_ndi


@dataclass(frozen=True)
class Backend:
    """A pair of (array module, ndimage module) plus a few host/device helpers.

    Attributes
    ----------
    name
        Human label, ``'cpu'`` or ``'cuda'``.
    xp
        Array module — :mod:`numpy` or :mod:`cupy`.
    ndi
        N-d image module — :mod:`scipy.ndimage` or :mod:`cupyx.scipy.ndimage`.
    is_gpu
        ``True`` for the cuda backend, ``False`` for cpu. Convenience flag so
        callers don't have to introspect ``name``.
    """

    name: str
    xp: Any
    ndi: Any
    is_gpu: bool

    def to_device(self, arr: np.ndarray) -> Any:
        """Move ``arr`` onto this backend's device.

        For the CPU backend this is :func:`numpy.asarray`. For the cuda
        backend it is :func:`cupy.asarray`.
        """
        if not self.is_gpu:
            return np.asarray(arr)
        return self.xp.asarray(arr)

    def to_host(self, arr: Any) -> np.ndarray:
        """Bring ``arr`` back to host memory as a :class:`numpy.ndarray`.

        Safe to call on a host array — it just round-trips through
        :func:`numpy.asarray`.
        """
        if not self.is_gpu:
            return np.asarray(arr)
        return self.xp.asnumpy(arr)

    def synchronize(self) -> None:
        """Block until all queued device work has completed (no-op on CPU)."""
        if not self.is_gpu:
            return
        try:
            self.xp.cuda.runtime.deviceSynchronize()
        except Exception:
            pass


_CPU_BACKEND = Backend(name="cpu", xp=np, ndi=_scipy_ndi, is_gpu=False)


def cpu_backend() -> Backend:
    """Return the singleton CPU backend (numpy + scipy.ndimage)."""
    return _CPU_BACKEND


def is_cuda_available() -> bool:
    """Return ``True`` iff ``cupy`` imports *and* a CUDA device is visible.

    Never raises; failure modes (no cupy, no driver, no device) all return
    ``False`` so the caller can branch on a single boolean.
    """
    try:
        import cupy  # noqa: F401
    except Exception:
        return False
    try:
        import cupy as _cp

        return int(_cp.cuda.runtime.getDeviceCount()) > 0
    except Exception:
        return False


def cuda_backend() -> Backend:
    """Return a CUDA :class:`Backend`. Raises if cupy / a device is missing.

    Importing this function is cheap; the cupy import only happens when it
    is *called*, so the package remains usable without the gpu extra.
    """
    try:
        import cupy
        import cupyx.scipy.ndimage as _cu_ndi
    except ImportError as exc:  # pragma: no cover - depends on optional dep
        raise RuntimeError(
            "cuda backend requested but cupy is not installed. "
            "Install with `pip install lunar-craters[gpu]` (or `pip install "
            "cupy-cuda12x`) and ensure a CUDA driver is available."
        ) from exc
    if int(cupy.cuda.runtime.getDeviceCount()) == 0:  # pragma: no cover
        raise RuntimeError("cuda backend requested but no CUDA device is visible.")
    return Backend(name="cuda", xp=cupy, ndi=_cu_ndi, is_gpu=True)


def get_backend(device: str = "cpu") -> Backend:
    """Resolve a ``device`` string to a :class:`Backend`.

    Parameters
    ----------
    device
        One of ``'cpu'``, ``'cuda'``, ``'auto'``.
        ``'auto'`` selects cuda when available, else falls back to cpu.

    Raises
    ------
    RuntimeError
        If ``device='cuda'`` but cupy / a CUDA device is unavailable.
    ValueError
        If ``device`` is not one of the supported strings.
    """
    if device == "cpu":
        return cpu_backend()
    if device == "cuda":
        return cuda_backend()
    if device == "auto":
        return cuda_backend() if is_cuda_available() else cpu_backend()
    raise ValueError(
        f"unknown device {device!r}; expected one of 'cpu', 'cuda', 'auto'."
    )


def array_backend(arr: Any) -> Backend:
    """Return the :class:`Backend` matching the array type of ``arr``.

    This is the duck-typing entry point used by the polymorphic preprocessing
    functions: pass a ``numpy.ndarray`` and you get the CPU backend; pass a
    ``cupy.ndarray`` and you get the cuda backend with the matching
    ``cupyx.scipy.ndimage``.
    """
    if isinstance(arr, np.ndarray):
        return _CPU_BACKEND
    module = type(arr).__module__
    if module.startswith("cupy"):
        return cuda_backend()
    # Last-resort: treat anything ducktyping-as-numpy as CPU.
    return _CPU_BACKEND
