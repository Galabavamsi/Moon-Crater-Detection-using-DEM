# Algorithm reference — paper equations → code

A tight mapping from the paper's equations to the modules that will implement
them. Use this doc when reviewing a PR: every equation must have a direct
code home, and every code file must cite its paper origin in its module
docstring.

> Paper: Zhou et al. 2018 — *Automatic detection of lunar craters based on
> DEM data with the terrain analysis method.*

---

## 1. Symbols

| Symbol          | Meaning                                                     |
| --------------- | ----------------------------------------------------------- |
| `DEM(x, y)`     | Elevation raster (meters)                                   |
| `H`             | Max elevation in the ROI: `H = DEM.max()`                   |
| `DEM_rev`       | Reverse DEM, `H − DEM`                                      |
| `aspect(x, y)`  | Compass direction of steepest descent, [0°, 360°)           |
| `SOA(x, y)`     | Slope of aspect — magnitude of spatial change in aspect     |
| `S(x, y)`       | Binary SOA mask (after threshold)                           |
| `P(x, y)`       | Positive-terrain binary mask                                |
| `SP(x, y)`      | Final rim candidate mask, `S ∧ P`                           |
| `g`             | Grid spacing (meters per pixel) — **latitude-dependent**    |

---

## 2. Stage 1 — Aspect

The paper uses ArcGIS-style aspect: for each cell the surface normal is
estimated from elevations of the 8 neighbors, and the compass bearing of the
horizontal component of that normal is returned.

**Implementation (Horn 1981):**

```
fx = ((z[i+1,j-1] - z[i-1,j-1])
    + 2*(z[i+1,j  ] - z[i-1,j  ])
    +   (z[i+1,j+1] - z[i-1,j+1])) / (8*g)

fy = ((z[i-1,j+1] - z[i-1,j-1])
    + 2*(z[i  ,j+1] - z[i  ,j-1])
    +   (z[i+1,j+1] - z[i+1,j-1])) / (8*g)

aspect = (atan2(fy, -fx) * 180/π + 360) mod 360   # 0 = North, clockwise
```

Notes:

- `g` varies with latitude on equirectangular lunar maps.
- Flat cells (`fx == fy == 0`) are sentinel-encoded as `-1` (no aspect).

**Module:** `src/lunar_craters/preprocess/aspect.py`.

---

## 3. Stage 2 — Slope of aspect (SOA)

Paper Eqs. 3–5. The idea: *aspect* changes discontinuously across a crater
rim because the rim separates cells sloping inward from cells sloping
outward. So the magnitude of the spatial gradient of aspect spikes at rims.

```
fx_asp = (A[i-1,j-1] - A[i-1,j+1] + 2·(A[i,j-1] - A[i,j+1]) + A[i+1,j-1] - A[i+1,j+1]) / (8·g)
fy_asp = (A[i+1,j-1] - A[i-1,j-1] + 2·(A[i+1,j] - A[i-1,j]) + A[i+1,j+1] - A[i-1,j+1]) / (8·g)

SOA = atan( sqrt(fx_asp² + fy_asp²) ) · 180/π
```

**Circular unwrap:** because aspect is an angle with a 0/360 wrap, a naive
subtraction blows up across the north discontinuity. Before differentiating,
we replace `Aₙ − Aₘ` with the **shortest signed angular difference**:

```
def ang_diff(a, b):
    d = (a - b + 180) % 360 - 180
    return d
```

**Reverse-terrain trick (paper §2.1 + Eq. 6):** compute SOA on `DEM_rev`
independently, then take the per-pixel **minimum**:

```
SOA_corrected = min(SOA_obverse, SOA_reverse)
```

This cancels the systematic overcounting on the north-facing slope of every
crater (the paper's "after error elimination" step).

**Module:** `src/lunar_craters/preprocess/soa.py`.

---

## 4. Stage 3 — Positive terrain

The DEM minus a 3×3 mean-smoothed DEM highlights *local convexity* — crater
rims, peaks, central uplifts. The paper calls the thresholded binary raster
the **positive terrain**.

```
DEM_smooth = uniform_filter(DEM, size=3)       # separable 3x3 mean
R          = DEM - DEM_smooth                  # positive values = convex
P          = R >= τ_pt                         # paper: 0.91 (highland) / 0.76 (mare)
                                                # ours (Mare, calibrated): 2.0
                                                # see configs/mare.yaml + DECISIONS #0024
```

Sign convention is locked: **`DEM − smooth`**, threshold is **positive**,
rims are the **True** class. Recalibration may change `τ_pt` but never
this sign.

**Paper vs our calibrated thresholds.** The paper's τ values were
derived at ~100 m/pixel; we target SLDEM2015 at 256 ppd (~118 m/pixel),
and our SOA / PT distributions are shifted accordingly (see
[DECISIONS #0015](../DECISIONS.md) for the empirical distributions and
#0023 / #0024 for the sweep-calibrated values).

**Module:** `src/lunar_craters/preprocess/positive_terrain.py`.

---

## 5. Stage 4 — Fusion and thresholding

```
S  = SOA_corrected >= τ_soa     # paper: 6.15 (highland) / 3.02 (mare)
                                 # ours (Mare, calibrated): 12.0
                                 # see configs/mare.yaml + DECISIONS #0024
SP = S AND P
```

**Module:** `src/lunar_craters/detect/{threshold,fusion}.py`.

---

## 6. Stage 5 — Morphology

The paper's pipeline corresponds to MATLAB's `bwmorph`:

| Step          | MATLAB call                        | Python equivalent                                     |
| ------------- | ---------------------------------- | ----------------------------------------------------- |
| Close         | `imclose(SP, A)` with cross SE    | `skimage.morphology.binary_closing(SP, cross_3x3)`    |
| Thin          | `bwmorph(_, 'thin', Inf)`         | `skimage.morphology.thin(_, max_num_iter=None)`       |
| Bridge        | `bwmorph(_, 'bridge')`            | Custom lookup-table filter (ships with `scikit-image`'s `_misc`) |
| Clean         | `bwmorph(_, 'clean')`             | `skimage.morphology.remove_small_objects(_, min_size=2)` |
| Spur          | `bwmorph(_, 'spur', 20)`          | Iterative LUT pruning — 20 passes                     |
| Area opening  | `bwareaopen(_, P)`                | `skimage.morphology.remove_small_objects(_, min_size=P)` |

Parameter `P` is not given in the paper excerpt; we expose it as
`morphology.min_area` in config and tune in calibration.

**Module:** `src/lunar_craters/detect/morphology.py`.

---

## 7. Stage 6 — Crater extraction (rim → circle)

Rim pixels are now 1-px-wide skeleton fragments, often closed but not
guaranteed so. Extraction:

1. **Label** connected components of the skeleton.
2. For each component, **close gaps** under a max-gap heuristic (e.g. dilate
   by 1–2 px, skeletonize again, look for a closed loop).
3. Fit a circle to the rim pixels with an algebraic least-squares fit
   (Taubin / Kasa); fall back to **RANSAC** when residuals are high.
4. Keep only candidates with:
   - circle fit residual ≤ tolerance,
   - diameter within a reasonable min/max (e.g. 300 m – 50 km),
   - interior convexity consistent with a crater (optional sanity check).
5. Emit a `craters.geojson` feature per accepted candidate with
   `(lon, lat, diameter_km, fit_residual)`.

**Module:** `src/lunar_craters/detect/extraction.py`.

---

## 8. Stage 7 — Evaluation

See [`evaluation.md`](./evaluation.md) for the matcher and metrics.

---

## 9. Known departures from the paper

| Deviation                                                      | Reason                                                |
| -------------------------------------------------------------- | ----------------------------------------------------- |
| Aspect in [0, 360°), explicit circular unwrap                  | Robustness across the north discontinuity             |
| `bwareaopen` threshold exposed as config, not hard-coded       | Not specified in the paper excerpt                    |
| `g` recomputed per row                                         | Equirectangular Moon projection → latitude-dependent m/pixel |
| Optional GPU paths via CuPy                                    | Not in paper; purely a performance accelerator        |
| Circle fitting for diameter reporting                          | Paper text is ambiguous on how they report diameters  |
