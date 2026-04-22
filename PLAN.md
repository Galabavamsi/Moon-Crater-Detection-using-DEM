# Implementation Plan — DEM-based Lunar Crater Detection

> Source paper: Zhou et al., *Planetary and Space Science* 160 (2018),
> "Automatic detection of lunar craters based on DEM data with the terrain
> analysis method", DOI
> [10.1016/j.pss.2018.03.003](https://doi.org/10.1016/j.pss.2018.03.003).
>
> Deliverable target: **(C) full crater detection** — rim rasters + closed
> rim curves + crater circles + quantitative evaluation against a reference
> catalog, in a visualization matching the paper's Fig. 12.
>
> Implementation language: **Python** (with optional GPU acceleration via
> CuPy / PyTorch on the RTX 3060).
>
> **Note on reference catalog (2026-04-22):** during Phase 4 we switched the
> primary evaluation target from **LU60645** (this plan's original choice)
> to **Robbins 2018** for the headline numbers, because it (a) is downloadable
> and (b) matches the resolution regime the paper reports against for the
> mare. LU60645 stays as a secondary reference. See
> [`DECISIONS.md #0016`](./DECISIONS.md) for the switch rationale and
> [`DECISIONS.md #0024`](./DECISIONS.md) for the final calibrated numbers.
> Sections below that reference "LU60645" mostly still apply — swap the
> catalog name mentally where the text hasn't been updated.

---

## 0. Table of contents

1. [Goals and non-goals](#1-goals-and-non-goals)
2. [Dataset strategy — DEM vs MIT-precomputed slope](#2-dataset-strategy--dem-vs-mit-precomputed-slope)
3. [What is LU60645](#3-what-is-lu60645)
4. [End-to-end pipeline](#4-end-to-end-pipeline)
5. [Directory structure](#5-directory-structure)
6. [Module responsibilities](#6-module-responsibilities)
7. [Hardware plan (16 GB RAM + RTX 3060)](#7-hardware-plan-16-gb-ram--rtx-3060)
8. [Recalibration strategy](#8-recalibration-strategy)
9. [Evaluation protocol](#9-evaluation-protocol)
10. [Milestones](#10-milestones)
11. [Risks & mitigations](#11-risks--mitigations)
12. [Open questions](#12-open-questions)

---

## 1. Goals and non-goals

### Goals

- Faithfully reproduce the paper's CDA on the **D'Alembert** (highland) and
  **Mare Serenitatis** (mare) ROIs.
- Produce a **crater catalog** (center lat/lon, diameter, rim pixels).
- Produce a **Fig. 12-style visualization** with color-coded crater classes
  (common / undetected / false / true) overlaid on hillshade.
- Report **D, B, Q** against a human-verified crater catalog
  (**Robbins 2018** primary, LU60645 secondary — see #0016 / #0024).
- Be reusable on any other ROI, at any SLDEM2015 resolution.

### Non-goals (for v1)

- A deep-learning CDA — the paper is *terrain-analysis only*, and we match it.
- Global-Moon processing in a single pass (RAM constrained).
- 3D surface reconstruction or age estimation.

---

## 2. Dataset strategy — DEM vs MIT-precomputed slope

The MIT server ([imbrium.mit.edu/DATA/SLDEM2015/](https://imbrium.mit.edu/DATA/SLDEM2015/))
offers **three** related product families:

| Product family       | What it contains                                 | Relevance to paper            |
| -------------------- | ------------------------------------------------ | ----------------------------- |
| **DEM (topography)** | Raw elevation per pixel (meters)                 | **Primary input** for paper   |
| **Max slope**        | Precomputed surface tilt magnitude (degrees)     | *Not* used by this paper      |
| **Slope azimuth**    | Precomputed aspect (direction of steepest slope) | Can shortcut the aspect step  |

### Why this distinction matters

The paper's pipeline computes, from the DEM, an intermediate quantity called
**aspect** (direction of steepest descent per pixel), then differentiates that
aspect spatially to get **SOA** (slope of aspect) — the rim indicator.

- **DEM-only path (faithful to paper):** we compute aspect ourselves with a
  3×3 Horn / ArcGIS stencil. This gives us full control over the convention
  (range, reference direction, nodata handling) and matches the paper's
  equations exactly.
- **MIT-precomputed path (shortcut):** we read the slope-azimuth product
  directly and skip the aspect computation. Faster, less RAM, but we inherit
  MIT's convention (**azimuth in [-180, 180]°, clockwise from North**),
  which differs from the paper's [0, 360°) framing and forces an **unwrap
  conversion** before SOA.

### Recommendation

**Use DEM-only as the baseline** (correctness first), and **only** switch to
the precomputed slope azimuth after verifying on a known crater that both
paths agree to within a small tolerance. This gives us a sanity-check *and*
a faster inference path.

```mermaid
flowchart LR
    subgraph MIT["SLDEM2015 server"]
        DEM[DEM<br/>topography]
        AZ[Slope azimuth<br/>precomputed]
        SL[Max slope<br/>precomputed]
    end

    DEM -- "download<br/>(FLOAT_IMG + label)" --> IO1[io.pds reader]
    AZ  -. "optional<br/>shortcut" .-> IO2[io.pds reader]

    IO1 --> ASP[preprocess.aspect<br/>3×3 Horn stencil]
    IO2 -. "convert<br/>[-180,180] → [0,360)" .-> ASP2[aspect_from_mit]

    ASP  --> SOA[preprocess.soa]
    ASP2 --> SOA

    SOA --> PIPE[(downstream pipeline)]

    SL -. "unused" .-> SL
    classDef dim stroke-dasharray: 3 3;
    class AZ,IO2,ASP2,SL dim;
```

### What about resolution?

The paper says **100 m/pixel**. SLDEM2015 is provided at:

| ppd (pixels per degree) | ~m/pixel at equator | Format              |
| ----------------------- | ------------------- | ------------------- |
| 64                      | ~500                | GLOBAL single file  |
| 128                     | ~250                | GLOBAL single file  |
| 256                     | ~120                | 12 tiles            |
| 512                     | ~60                 | 48 tiles            |

**Choice:** **256 ppd** (≈120 m/pixel) is closest to the paper's 100 m. This
gives acceptable fidelity *and* fits 16 GB RAM. We will recalibrate thresholds
to the actual resolution (see §8).

---

## 3. What is LU60645

- **Full name:** LU60645GT (LU = Lunar; 60645 = number of entries; GT = Ground
  Truth)
- **Author:** Salamunićcar et al.; published alongside Salamunićcar &
  Lončarić's lunar-crater work, ~2012.
- **Contents:** ≈ **60,645 lunar impact craters**, consolidated from multiple
  prior catalogs (Head, Andersson-Whitaker, Rodionova, …) with ground-truth
  verification of each entry.
- **Per-crater fields (typical):** center longitude, center latitude, diameter
  (km), and provenance flags.
- **Role in the paper:** it is the **reference** against which detections are
  scored. Any crater the algorithm finds is a **True Positive** if its center
  and size match an LU60645 entry within a tolerance; otherwise it is a
  **False Positive**. Any LU60645 crater the algorithm misses is a **False
  Negative**.
- **Where to get it:** typically distributed as a plain table (CSV / ASCII)
  via supplementary material of the Salamunićcar papers; we will fetch and
  cache it into `data/external/lu60645/` during setup.

Metric definitions (paper, §3.2):

| Metric | Formula                       | Meaning                       |
| ------ | ----------------------------- | ----------------------------- |
| **D**  | TP / (TP + FN) × 100 %        | Detection rate / recall       |
| **B**  | FP / TP                        | Branching factor (lower = better) |
| **Q**  | TP / (TP + FP + FN) × 100 %    | Overall quality (Jaccard-like) |

Paper's reported numbers we are trying to approach:

| Area                       | D     | B    | Q     |
| -------------------------- | ----- | ---- | ----- |
| D'Alembert (highland)      | 89.9 % | 0.10 | 82.2 % |
| Mare Serenitatis (mare)    | 89.5 % | 0.05 | 85.9 % |

---

## 4. End-to-end pipeline

### 4.1 High-level flow

```mermaid
flowchart TD
    A[SLDEM2015 DEM tile<br/>FLOAT_IMG + PDS label] --> B[io.pds<br/>read + build geotransform]
    B --> C[utils.tiling<br/>crop to ROI bbox]

    C --> D1[preprocess.aspect<br/>3×3 Horn]
    C --> D2[preprocess.smoothing<br/>3×3 mean]

    D1 --> E1[preprocess.soa<br/>obverse SOA]
    C  --> R[reverse DEM<br/>H − DEM]
    R  --> D3[aspect on reverse]
    D3 --> E2[preprocess.soa<br/>reverse SOA]

    E1 --> F[fusion.min_soa<br/>min obverse, reverse]
    E2 --> F

    D2 --> G[preprocess.positive_terrain<br/>DEM − smoothed > τ_pt]

    F --> H[detect.threshold<br/>SOA ≥ τ_soa]
    H --> I[detect.fusion<br/>SOA_mask AND PT_mask  →  SP_x_y]
    G --> I

    I --> J[detect.morphology<br/>close → thin → bridge → spur → bwareaopen]
    J --> K[detect.extraction<br/>close curves → fit circles]

    K --> L[evaluate.matcher<br/>vs LU60645 with buffer]
    L --> M[evaluate.metrics<br/>D, B, Q, anastomosis]
    L --> N[evaluate.visualization<br/>Fig. 12-style overlay]
```

### 4.2 Data flow with intermediate artifacts on disk

```mermaid
flowchart LR
    raw[(data/raw/dem<br/>*.IMG + *.LBL)] --> step1
    step1[crop + rescale]:::s --> interim1[(data/interim/dem_roi.tif)]

    interim1 --> step2[aspect]:::s --> interim2[(data/interim/aspect.tif)]
    interim1 --> step3[smoothing]:::s --> interim3[(data/interim/dem_smooth.tif)]

    interim2 --> step4[SOA obverse]:::s --> interim4[(data/interim/soa_obv.tif)]
    interim1 --> step5[reverse DEM → aspect → SOA]:::s --> interim5[(data/interim/soa_rev.tif)]
    interim4 --> step6[min fusion]:::s
    interim5 --> step6 --> interim6[(data/interim/soa_corr.tif)]

    interim1 --> step7[PT = DEM − smooth]:::s
    interim3 --> step7 --> interim7[(data/interim/pt.tif)]

    interim6 --> step8[threshold + AND]:::s
    interim7 --> step8 --> interim8[(data/interim/sp_mask.tif)]

    interim8 --> step9[morphology]:::s --> interim9[(data/interim/rim_skeleton.tif)]
    interim9 --> step10[extraction]:::s --> processed[(data/processed/craters.geojson)]

    processed --> step11[evaluate]:::s --> results[(results/metrics/*.csv<br/>results/figures/*.png)]

    classDef s fill:#eef,stroke:#446,stroke-width:1px;
```

### 4.3 Paper-equation → module mapping

| Paper eq. / step               | Our module                                    |
| ------------------------------ | --------------------------------------------- |
| Eq. 2 `DEM_rev = H − DEM`      | `preprocess.soa.reverse_dem`                  |
| Eq. 3 `SOA = atan(√(fx²+fy²))` | `preprocess.soa.soa_from_aspect`              |
| Eqs. 4–5 gradient stencil      | `preprocess.soa._gradient_3x3`                |
| Eq. 6 min-fusion               | `detect.fusion.min_soa`                       |
| §2.2 positive terrain (DEM − mean-smoothed, threshold 0.91 / 0.76) | `preprocess.positive_terrain` |
| §2.3 morphology (close, thin, bridge, spur, area-open) | `detect.morphology`   |
| §3.2 D, B, Q                   | `evaluate.metrics`                            |
| §3.2.2 anastomosis             | `evaluate.metrics.rim_anastomosis`            |

---

## 5. Directory structure

```mermaid
flowchart TD
    ROOT[DIP/]
    ROOT --> README[README.md]
    ROOT --> PLAN[PLAN.md]
    ROOT --> DEC[DECISIONS.md]
    ROOT --> PAPER[paper/*.pdf]

    ROOT --> DOCS[docs/]
    DOCS --> DOC_DS[dataset.md]
    DOCS --> DOC_AL[algorithm.md]
    DOCS --> DOC_EV[evaluation.md]
    DOCS --> DOC_FIG[figures/]

    ROOT --> CFG[configs/]
    CFG --> CFG_D[default.yaml]
    CFG --> CFG_H[highland.yaml]
    CFG --> CFG_M[mare.yaml]

    ROOT --> DATA[data/]
    DATA --> RAW[raw/ dem + slope]
    DATA --> INT[interim/]
    DATA --> PROC[processed/]
    DATA --> EXT[external/lu60645/]

    ROOT --> SRC[src/lunar_craters/]
    SRC --> IO[io/]
    SRC --> PRE[preprocess/]
    SRC --> DET[detect/]
    SRC --> EVAL[evaluate/]
    SRC --> GPU[gpu/]
    SRC --> UTIL[utils/]
    SRC --> CLI[cli.py]

    ROOT --> SCR[scripts/]
    ROOT --> NB[notebooks/]
    ROOT --> TST[tests/]
    ROOT --> RES[results/]
```

Rationale (open-source friendly):

- **`src/` package layout** with subpackages → imports are stable and publish-ready.
- **`data/` split** into raw/interim/processed mirrors the widely used
  *Cookiecutter Data Science* convention → reviewers can discover artifacts.
- **`configs/` as YAML** → thresholds live in version control, not hard-coded.
- **`docs/` vs root markdown** → root files are for the repo landing; `docs/`
  is the technical deep-dive. `PLAN.md` and `DECISIONS.md` live at the root
  because they're living project meta-docs.

---

## 6. Module responsibilities

| Module                           | Responsibility                                                                                     | Key public fns                          |
| -------------------------------- | -------------------------------------------------------------------------------------------------- | --------------------------------------- |
| `io.pds`                         | Parse `.LBL` sidecar; memmap `.IMG` float32; return array + geotransform + nodata                  | `read_pds`, `write_pds`                 |
| `io.jp2`                         | Read/write JP2 via rasterio; map MIT-precomputed products                                          | `read_jp2`                              |
| `io.catalog`                     | Load LU60645, filter by bbox, write GeoJSON                                                        | `load_lu60645`, `filter_bbox`           |
| `preprocess.aspect`              | Compute aspect from DEM (Horn 3×3), producing degrees in [0, 360) with consistent convention      | `compute_aspect`                        |
| `preprocess.soa`                 | Slope-of-aspect with circular unwrapping; obverse & reverse variants                               | `compute_soa`, `reverse_dem`            |
| `preprocess.smoothing`           | Separable 3×3 mean filter (and parametrizable kernels)                                             | `mean_smooth`                           |
| `preprocess.positive_terrain`    | DEM − smoothed, threshold to binary                                                                | `compute_pt`                            |
| `detect.threshold`               | Apply SOA + PT thresholds from config                                                              | `threshold_soa`, `threshold_pt`         |
| `detect.fusion`                  | `min` fusion of obverse/reverse SOA; logical AND of SOA/PT masks                                   | `min_soa`, `intersect_masks`            |
| `detect.morphology`              | `bwmorph`-equivalent pipeline: close → thin → bridge → spur → areaopen                             | `postprocess_rims`                      |
| `detect.extraction`              | Trace closed rim curves → fit circles (least-squares + RANSAC fallback)                            | `extract_craters`                       |
| `evaluate.matcher`               | Buffer-based and center-distance matching to LU60645                                               | `match_catalog`                         |
| `evaluate.metrics`               | D, B, Q, rim anastomosis, per-ROI tables                                                           | `compute_dbq`, `rim_anastomosis`        |
| `evaluate.visualization`         | Fig. 12-style 4-class overlay on hillshade; PNG/GeoTIFF output                                     | `render_overlay`                        |
| `gpu.accel`                      | Optional CuPy-backed fast paths for aspect, SOA, smoothing, morphology                             | `to_gpu`, `from_gpu`, accelerated ops   |
| `utils.geotransform`             | Moon equirectangular ↔ lat/lon; pixel-size (m) from latitude                                       | `px_size_m`, `bbox_to_window`           |
| `utils.tiling`                   | Chunked read/write; handle 48-tile 512 ppd; memory-aware                                           | `tile_iter`                             |
| `utils.logging`                  | Structured `structlog`/`rich` logger; per-stage timing                                             | `get_logger`                            |
| `cli`                            | `run`, `download`, `evaluate`, `visualize` subcommands (Typer)                                     | —                                       |

---

## 7. Hardware plan (16 GB RAM + RTX 3060)

### Memory budget at 256 ppd

A 20°×20° ROI at 256 ppd is 5120×5120 pixels.

- float32 DEM raster: 100 MB
- Each intermediate float raster: 100 MB
- ~8 intermediates in-flight worst case: ~800 MB
- Plenty of headroom in 16 GB — **no tiling needed** for a single ROI.

At 512 ppd the same ROI is 10240×10240 ≈ 400 MB per raster → tile **on demand**.

### GPU utilization

```mermaid
flowchart LR
    subgraph CPU[CPU path — default]
        C1[numpy aspect]
        C2[scipy uniform_filter]
        C3[skimage.morphology]
    end

    subgraph GPU[GPU path — --device cuda]
        G1[cupy gradient / atan2]
        G2[cupy uniform_filter]
        G3[cucim.morphology]
    end

    CFG[[--device flag]] --> Dispatch{route}
    Dispatch -->|cpu| CPU
    Dispatch -->|cuda| GPU
    CPU --> OUT[rim mask]
    GPU --> OUT
```

The RTX 3060 (12 GB) easily fits a 10240² float32 raster and its intermediates;
GPU mostly wins on smoothing and morphology. Aspect / SOA are cheap enough
that GPU is a *nice-to-have*, not required.

---

## 8. Recalibration strategy

Since you're on 256 ppd (≈120 m/pixel) rather than the paper's exactly-100 m,
thresholds need verification/tuning.

```mermaid
flowchart LR
    start([Pick ROI with known craters]) --> baseline[Run pipeline with<br/>paper thresholds<br/>6.15 / 3.02 / 0.91 / 0.76]
    baseline --> visual[Inspect rim mask vs<br/>hillshade]

    visual --> ok{rims coherent<br/>+ noise acceptable?}
    ok -->|yes| freeze[Lock thresholds<br/>in configs/*.yaml]
    ok -->|no| sweep[Threshold sweep:<br/>τ_soa × τ_pt grid]
    sweep --> score[Score grid vs LU60645<br/>maximize Q]
    score --> freeze
    freeze --> prod[Use in production runs]
```

Calibration rules:

- Sweep **τ_soa** ∈ {3.0, 4.0, 5.0, 6.15, 7.5, 9.0} × **τ_pt** ∈ {0.5, 0.76, 0.91, 1.2}.
- Optimize **Q** (not D alone) to avoid rewarding false positives.
- Keep **highland** and **mare** thresholds separate (confirmed necessary by
  the paper).
- Store the winning thresholds, their Q, and the sweep table in
  `results/metrics/calibration_<region>.csv` and log a `DECISIONS.md` entry.

---

## 9. Evaluation protocol

```mermaid
sequenceDiagram
    participant Cat as LU60645
    participant Det as Detections
    participant Match as Matcher
    participant Met as Metrics
    participant Viz as Visualization

    Cat->>Match: catalog craters in ROI
    Det->>Match: detected craters
    Match->>Match: center-distance match<br/>+ buffer rim overlap
    Match-->>Met: TP, FN, FP
    Met->>Met: D = TP/(TP+FN)
    Met->>Met: B = FP/TP
    Met->>Met: Q = TP/(TP+FP+FN)
    Met-->>Viz: classified crater sets
    Match-->>Viz: rim pixels vs catalog circles
    Viz-->>Viz: render Fig. 12 overlay
```

Matching rules (following the paper):

1. A detection is a **TP** if its center is within a tolerance (e.g. ½ of the
   smaller diameter) of an LU60645 entry **and** the diameter ratio lies in
   [0.5, 2.0].
2. Otherwise, unmatched detections → **FP**.
3. Unmatched catalog entries → **FN**.
4. Additionally, report **rim anastomosis**: fraction of rim pixels within
   **400 m** of the visually-digitized rim (paper's Table 2).

Visualization legend must match the paper's Fig. 12:

- **White** — common craters (in both detection and LU60645)
- **Red**   — undetected craters (LU60645 only)
- **Green** — false craters (detection only)
- **Yellow**— true craters (detection only but visually valid, not in LU60645)

---

## 10. Milestones

```mermaid
gantt
    title  Lunar CDA implementation plan
    dateFormat  YYYY-MM-DD
    axisFormat  %b %d

    section Phase 1 — Data
    Manual download of Mare Serenitatis tile   :m1a, 2026-04-22, 1d
    Fetch LU60645 catalog               :m1b, 2026-04-22, 1d
    PDS + JP2 readers                   :m1c, after m1a, 2d
    Sanity-check hillshade render       :m1d, after m1c, 1d

    section Phase 2 — Core CDA
    Aspect + SOA (obverse & reverse)    :m2a, after m1c, 2d
    Mean-smoothing + positive terrain   :m2b, after m1c, 2d
    Thresholding + fusion               :m2c, after m2a, 1d
    Morphology (close/thin/bridge/spur) :m2d, after m2c, 2d

    section Phase 3 — Extraction
    Closed-curve tracing                :m3a, after m2d, 2d
    Circle fitting                      :m3b, after m3a, 2d

    section Phase 4 — Evaluation
    Catalog matcher + D/B/Q             :m4a, after m3b, 2d
    Fig 12-style visualization          :m4b, after m4a, 2d
    Threshold recalibration             :m4c, after m4b, 3d

    section Phase 5 — Polish
    GPU fast paths                      :m5a, after m4c, 2d
    Tests + docs + examples             :m5b, after m4c, 3d
```

Total: ~4 weeks of focused work for a single developer.

---

## 11. Risks & mitigations

| Risk                                                             | Likelihood | Impact | Mitigation                                                                |
| ---------------------------------------------------------------- | ---------- | ------ | ------------------------------------------------------------------------- |
| Aspect convention mismatch (MIT [-180,180] vs paper [0,360))     | High       | High   | Validation step on 1 crater; unit test comparing both paths               |
| `bwmorph` MATLAB ↔ `skimage` mismatch (thin/bridge/spur)         | Medium     | Medium | Use `skimage.morphology` thin + custom spur; snapshot tests on toy images |
| LU60645 availability / format drift                              | Medium     | Medium | Cache downloaded copy in `data/external/`; add checksum                   |
| Pixel size varies with latitude on equirectangular Moon products | High       | Medium | `utils.geotransform.px_size_m(lat)`; recompute g per row                  |
| Out-of-memory at 512 ppd                                         | Medium     | Low    | Tile-by-tile streaming via `utils.tiling`                                 |
| Paper omits `bwareaopen` parameter P                             | High       | Low    | Expose as config; tune via calibration sweep                              |
| Thresholds over-fit to D'Alembert                                | Medium     | Medium | Always evaluate on the mare ROI too before committing                     |

---

## 12. Open questions

These remain open and will be resolved via `DECISIONS.md` entries as we hit
them:

1. **Do we include the optional rim-anastomosis metric** in v1, or defer it?
2. **Do we ship a minimal conda env** or standard `requirements.txt` only?
3. **Circle fitting:** pure least-squares, RANSAC, or Hough on rim pixels?
4. **Visualization stack:** matplotlib-only, or add `folium` for an
   interactive map?
5. **Testing strategy:** synthetic Gaussian craters on flat DEMs as the
   smallest fixture? Yes, recommended.
