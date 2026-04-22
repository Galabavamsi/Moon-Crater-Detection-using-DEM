# GPU acceleration

The pipeline runs end-to-end on CPU with no extra dependencies. When
[CuPy](https://cupy.dev/) is installed, the heaviest preprocessing stages
(aspect, SOA, mean smoothing, positive-terrain difference, threshold + AND
fusion) transparently route through `cupyx.scipy.ndimage` and run on a CUDA
device. Morphology, connected components, and circle fitting stay on CPU
because the bridge / spur / area-open primitives we need have no published
GPU equivalent and are not the bottleneck at our raster sizes.

This is the **m5a** deliverable from `PLAN.md`.

---

## 1. Quick start

```bash
# Install the optional GPU extra (Linux + CUDA 12.x; pick the matching
# wheel for your driver if not on 12.x).
pip install lunar-craters[gpu]

# Or directly:
pip install cupy-cuda12x

# Then add --device cuda to the relevant CLIs.
python scripts/run_preprocess.py --config configs/mare.yaml --device cuda
python scripts/extract_craters.py --config configs/mare.yaml --device cuda
```

The `--device` flag accepts `cpu`, `cuda`, `auto`, or `config` (default,
which reads the per-region YAML's `compute.device` value).

> If you ask for `cuda` and CuPy isn't importable, the script raises a
> clear `RuntimeError` rather than silently falling back to CPU. Use
> `--device auto` if you want the silent fallback behaviour.

---

## 2. Architecture

```
┌──────────────────────────────────┐
│ user code / scripts/*.py          │
│   (numpy in, numpy out)           │
└────────────────┬─────────────────┘
                 │
                 ▼
   ┌────────────────────────────────┐
   │ lunar_craters.gpu.accel        │
   │   run_preprocess_on_device(    │
   │       dem_numpy, ..., backend) │
   │   → moves once to device,      │
   │     runs all stages,           │
   │     copies back to host        │
   └────────────────┬───────────────┘
                    │
                    ▼
   ┌────────────────────────────────┐
   │ lunar_craters.preprocess.*     │
   │   compute_aspect(arr, gx, gy)  │
   │   compute_soa_pair(arr, ...)   │
   │   mean_smooth(arr, window)     │
   │   compute_positive_terrain(arr)│
   │                                │
   │   ↳ each function asks         │
   │     `array_backend(arr)` for   │
   │     (xp, ndi) and dispatches.  │
   └────────────────┬───────────────┘
                    │
                    ▼
   ┌────────────────────────────────┐
   │ lunar_craters.gpu.backend      │
   │   array_backend(arr) → Backend │
   │   numpy.ndarray  → cpu_backend │
   │   cupy.ndarray   → cuda_backend│
   └────────────────────────────────┘
```

The preprocessing functions are *array-module-polymorphic* — they call
`array_backend(arr).xp` and `array_backend(arr).ndi` instead of importing
`numpy` and `scipy.ndimage` directly. This means a single source file
covers both CPU and GPU code paths, with no duplication and no `if
backend.is_gpu:` branches inside hot loops.

The CPU import path **never** imports CuPy; passing a `numpy.ndarray`
through `array_backend` returns a singleton `Backend(name="cpu", xp=numpy,
ndi=scipy.ndimage)`. CuPy is only imported on demand by `cuda_backend()`
the first time it's requested.

---

## 3. Public API

```python
from lunar_craters.gpu import (
    Backend,
    is_cuda_available,
    get_backend,
    cpu_backend,
    cuda_backend,
    array_backend,
)
from lunar_craters.gpu.accel import (
    PreprocessOutputs,
    run_preprocess_on_device,
    benchmark_pipeline,
)
```

Most users only need `run_preprocess_on_device`:

```python
import numpy as np
from lunar_craters.gpu.accel import run_preprocess_on_device

dem = ...  # numpy float32 raster
out = run_preprocess_on_device(
    dem,
    gx=120.0, gy=120.0,            # metres per pixel
    tau_soa=12.0, tau_pt=2.0,      # mare, calibrated (DECISIONS #0024)
    smooth_window=3,
    aspect_smooth_window=5,        # DECISIONS #0015
    backend="auto",                # "cpu" | "cuda" | "auto" | Backend
)
out.aspect, out.soa_corr, out.pt_diff, out.sp_mask  # all numpy arrays
out.backend_name  # 'cpu' or 'cuda'
```

To benchmark all backends present on the host:

```python
from lunar_craters.gpu.accel import benchmark_pipeline

table = benchmark_pipeline(
    dem,
    gx=120, gy=120, tau_soa=12.0, tau_pt=2.0,
    smooth_window=3, aspect_smooth_window=5, repeats=5,
)
print(table)
# {'cpu': {'mean_s': 1.84, 'min_s': 1.79, ..., 'speedup_vs_cpu': 1.00},
#  'cuda':{'mean_s': 0.21, 'min_s': 0.20, ..., 'speedup_vs_cpu': 8.76}}
```

---

## 4. What's GPU-accelerated, what isn't

| Stage                                    | CPU module                       | GPU?         |
| ---------------------------------------- | -------------------------------- | ------------ |
| Aspect (Horn 3×3 + atan2)                | `preprocess.aspect`              | yes (CuPy)   |
| Slope of aspect (gradient on circular angle) | `preprocess.soa`             | yes (CuPy)   |
| Reverse DEM                              | `preprocess.soa`                 | yes (CuPy)   |
| Mean smoothing (uniform_filter)          | `preprocess.smoothing`           | yes (cupyx)  |
| Positive-terrain difference + threshold  | `preprocess.positive_terrain`    | yes (CuPy)   |
| min-fusion / AND fusion                  | `gpu.accel.run_preprocess_on_device` | yes      |
| Closing (binary_closing)                 | `detect.morphology.closing`      | host-side    |
| Thinning (skimage)                       | `detect.morphology`              | host-side    |
| Bridge (LUT)                             | `detect.morphology`              | host-side    |
| Spur (LUT)                               | `detect.morphology`              | host-side    |
| Area opening                             | `detect.morphology`              | host-side    |
| Circle fitting (Kasa / Taubin / RANSAC)  | `detect.circle_fit`              | host-side    |
| Catalog matching, metrics, visualisation | `evaluate.*`                     | host-side    |

Morphology accepts CuPy arrays transparently — it copies once to host
inside `_as_bool` so callers can chain `run_preprocess_on_device` directly
into `run_morphology` without manual transfers.

---

## 5. Memory budget on a 12 GB RTX 3060

A 5120 × 5120 float32 raster is ~100 MB. The pipeline holds at most ~8
intermediates simultaneously (DEM, smoothed DEM, aspect obverse, aspect
reverse, SOA obverse, SOA reverse, SOA corrected, PT diff), so peak VRAM
is around **800 MB** for a 20° × 20° ROI at 256 ppd. That leaves plenty of
headroom for 512 ppd inputs (~3.2 GB peak) without tiling.

---

## 6. CPU/GPU parity tests

`tests/test_gpu_backend.py` includes parity tests that auto-skip when
CuPy isn't importable. On a host with a CUDA device they assert:

* `compute_aspect` agrees to within 1e-3° on a synthetic crater field.
* `run_preprocess_on_device` produces *bit-identical* `sp_mask`s on CPU
  and GPU for the same input.

Run them with `pytest tests/test_gpu_backend.py -v`. If you see them all
listed as `PASSED` (rather than `SKIPPED`), your GPU path is wired up.
