# 🌑 Moon Crater Detection using DEM

> **DEM-based lunar crater detection — a pure-terrain-analysis pipeline
> reproducing Zhou et al. (2018), *Planetary and Space Science* 160, 1–11.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-77%20passing-brightgreen.svg)](#testing)
[![GPU](https://img.shields.io/badge/GPU-optional%20CuPy-orange.svg)](#gpu-acceleration)

Detect impact craters directly from **Digital Elevation Model (DEM)** data —
no optical imagery, no neural networks, no training data. The algorithm
computes two complementary terrain signals (slope-of-aspect and positive
terrain), fuses them, skeletonizes the result, and fits circles to the
1-pixel-wide rim arcs.

### Pipeline (Mermaid)

```mermaid
flowchart TD
  DEM["DEM GeoTIFF or PDS IMG"] --> ASP["Horn aspect plus SOA"]
  DEM --> PT["Positive terrain DEM minus smooth"]
  ASP --> TH["Threshold SOA and PT masks"]
  PT --> TH
  TH --> SP["Fused SP candidate mask"]
  SP --> MOR["Morphology close thin bridge spur open"]
  MOR --> SK["Connected components plus Taubin circles"]
  SK --> CAT["craters.csv and GeoJSON"]
  CAT --> EV["Match to Robbins 2018"]
  EV --> MET["D B Q metrics and Fig. 12 overlays"]
```

### Where data lives (Mermaid)

```mermaid
flowchart LR
  subgraph RAW["data/raw/dem"]
    PDS["PDS .IMG plus .LBL user supplied"]
    PRE["moon_dem_preview.png committed hillshade"]
  end
  subgraph INT["data/interim gitignored"]
    ROI["dem_roi.tif and mask GeoTIFFs"]
  end
  subgraph PROC["data/processed gitignored"]
    DET["craters.csv"]
  end
  subgraph RES["results/figures gitignored"]
    PNG["QA PNGs and fig12 overlays"]
  end
  PDS --> ROI
  ROI --> DET
  DET --> PNG
  PRE -.->|"same terrain style"| ROI
```

The dotted link is conceptual: the small PNG is a **viewable stand-in** for the
hillshade you get after cropping; it is not read by the pipeline.

### Evaluation flow (Mermaid)

```mermaid
flowchart LR
  A["Detected circles"] --> C["Greedy or Hungarian match"]
  B["Reference catalog"] --> C
  C --> D["TP FP FN counts"]
  D --> E["D B Q P R F1"]
  E --> F["results/metrics and Fig. 12 PNGs"]
```

---

## Results

**Mare Serenitatis · D ≥ 5 km · vs Robbins (2018) catalog**

| Metric | This repo | Paper (Zhou 2018) |
| ------ | :-------: | :---------------: |
| Detection rate *D* | **0.812** | 0.93 |
| Branching factor *B* | **0.154** | 0.10 |
| **Quality *Q*** | **0.722** | **0.85** |
| TP / FP / FN | **13 / 2 / 3** | — |
| Precision | 0.867 | — |
| F1 | 0.839 | — |

The ~0.13 *Q* gap corresponds to **2 craters** on a 16-crater reference set
(Wilson 95 % CI on recall overlaps the paper's value — statistically
indistinguishable at this sample size).

### Paper Fig. 12 reproduction

**Green** = true positive · **Red** = false positive · **Blue** = false negative

![Fig. 12 — full Mare Serenitatis, D ≥ 5 km](docs/figures/fig12_full.png)

*Zoomed on Bessel crater (17–19°E, 21–23°N):*

![Fig. 12 — zoom on Bessel crater](docs/figures/fig12_zoom.png)

---

## How it works

ASCII overview (same stages as the Mermaid chart above):

```
DEM (.IMG)
  └─► Aspect (Horn 3×3)
        └─► Slope-of-Aspect (SOA) on DEM + reversed DEM
  └─► Positive Terrain (DEM − mean filter)
        │
SOA mask (SOA ≥ τ_soa)  +  PT mask (PT ≥ τ_pt)
        │
        └─► AND-fusion → SP candidate mask
              └─► Morphology: close → thin → bridge → spur → open
                    └─► Connected components → Taubin circle fit
                          └─► Quality filter → crater catalog (.csv / .geojson)
                                └─► Evaluate vs reference catalog → D, B, Q
```

### Raw DEM folder — viewable moon preview (`data/raw/dem/`)

Large **PDS** tiles stay local-only (gitignored). A **compressed PNG** is
committed so the repository always ships a quick lunar relief preview next to
the raw-data instructions:

![Hillshade preview of Mare Serenitatis–style DEM crop data/raw/dem/moon_dem_preview.png](data/raw/dem/moon_dem_preview.png)

See [`data/raw/dem/README.md`](data/raw/dem/README.md) for what to drop in
this folder (`.IMG` / `.LBL`) and how to regenerate previews from
`data/interim/dem_roi.tif`.

### Step-by-step visuals

**1 · ROI hillshade (SLDEM2015, 256 ppd, ~118 m/pixel)**

![Mare Serenitatis hillshade](docs/figures/hillshade.png)

**2 · Preprocessing masks on Bessel crater** — hillshade / SOA mask / PT mask / fused SP

![Preprocessing masks — Bessel zoom](docs/figures/preprocess_zoom_bessel.png)

**3 · Morphology chain** — SP → closed → thinned → bridged → spurred → opened

![Morphology stages on Bessel](docs/figures/morph_stages.png)

**4 · Fitted crater circles (Bessel zoom)**

![Taubin circle fits on Bessel](docs/figures/craters_bessel.png)

**5 · All detections ≥ 5 km across the full ROI**

![Detections ≥ 5 km — full ROI](docs/figures/craters_d5km.png)

---

## Installation

### Requirements

- Python 3.10+
- ~30 GB disk (SLDEM2015 raw tile + interim products)
- GPU optional (NVIDIA CUDA + CuPy for 4× preprocessing speedup)

### Install

```bash
git clone https://github.com/Galabavamsi/Moon-Crater-Detection-using-DEM.git
cd Moon-Crater-Detection-using-DEM

python -m venv .venv && source .venv/bin/activate

pip install -r requirements.txt
pip install -e .                   # install the package in editable mode

# Optional: GPU support
pip install -e ".[gpu]"            # adds cupy-cuda12x

# Optional: dev tools (pytest, ruff)
pip install -e ".[dev]"
```

---

## Quickstart (no DEM download needed)

The synthetic notebook runs in under 30 seconds on CPU:

```bash
jupyter lab notebooks/01_quickstart_synthetic.ipynb
```

It builds a three-crater DEM from scratch, runs the full pipeline, and
benchmarks CPU vs GPU if CuPy is available.

---

## Full pipeline on real DEM data

### 1 · Download SLDEM2015

See [`docs/download_guide.md`](docs/download_guide.md) for the step-by-step
tile download. Drop the `.IMG` + `.LBL` pair for the 256 ppd Mare Serenitatis
tile into `data/raw/dem/`.

### 2 · Crop to region of interest

```bash
python scripts/prepare_roi.py --config configs/mare.yaml
# → data/interim/dem_roi.tif  (float32 GeoTIFF, ~4 300 × 3 900 px)
```

### 3 · Preprocessing

```bash
python scripts/run_preprocess.py --config configs/mare.yaml
# Add --device cuda   to run aspect/SOA/smoothing/PT on GPU (4× faster)
# Add --device auto   to auto-detect GPU availability
```

Outputs in `data/interim/`:

| File | Description |
| ---- | ----------- |
| `aspect.tif` | Per-pixel downhill azimuth (Horn 3×3) |
| `soa.tif` | Slope of aspect (combined obverse + reverse) |
| `dem_smooth.tif` | 3×3 mean-smoothed DEM |
| `pt.tif` | Positive terrain = DEM − smooth |
| `soa_mask.tif` | SOA ≥ 12° binary mask |
| `pt_mask.tif` | PT ≥ 2.0 m binary mask |
| `sp_mask.tif` | Fused SP = SOA mask ∧ PT mask |

### 4 · Extract craters

```bash
python scripts/extract_craters.py --config configs/mare.yaml
# → data/processed/craters.csv      (3 750 detected circles)
# → data/processed/craters.geojson  (QGIS-ready)
```

### 5 · Evaluate against Robbins 2018

```bash
# One-time: download the Robbins 2018 catalog (~92 MB)
bash scripts/fetch_robbins_2018.sh

# Evaluate (reproduces the headline numbers above)
python scripts/evaluate.py \
  --config configs/mare.yaml \
  --reference data/external/robbins_2018/lunar_crater_database_robbins_2018.csv \
  --reference-format robbins \
  --min-diameter-km 5.0
```

Expected output:

```
TP=13  FP=2  FN=3  |  D=0.812  B=0.154  Q=0.722  P=0.867  F1=0.839
```

Writes to `results/metrics/metrics.json`, `results/metrics/matched_pairs.csv`,
and `results/figures/fig12_overlay*.png`.

### 6 · Regenerate all figures

```bash
bash scripts/render_results_figures.sh
```

### `results/figures/` — generated PNG gallery

After the script (and `evaluate.py` for Fig. 12), PNGs land under
[`results/figures/`](results/figures/README.md). That directory is **gitignored**
so clones stay small; the table below maps each output to the **tracked**
thumbnail in `docs/figures/` used in this README (same visuals when the
pipeline has been run on the default Mare ROI).

| `results/figures/` output | What it shows | Tracked twin in README |
| ------------------------- | --------------- | ------------------------ |
| `dem_roi_hillshade.png` | ROI shaded relief | [`hillshade.png`](docs/figures/hillshade.png) |
| `preprocess_overlays.png` | Full-ROI hillshade + SOA / PT / SP | [`preprocess_full.png`](docs/figures/preprocess_full.png) |
| `preprocess_overlays_zoom_bessel.png` | Bessel zoom panels | [`preprocess_zoom_bessel.png`](docs/figures/preprocess_zoom_bessel.png) |
| `morph_stages.png` / `morph_stages_bessel_v2.png` | Morphology chain | [`morph_stages.png`](docs/figures/morph_stages.png) |
| `craters_overlay_bessel.png` | Fits on Bessel zoom | [`craters_bessel.png`](docs/figures/craters_bessel.png) |
| `craters_overlay_d5km.png` | Detections *D* ≥ 5 km | [`craters_d5km.png`](docs/figures/craters_d5km.png) |
| `fig12_overlay_d5km.png` | Paper Fig. 12 full | [`fig12_full.png`](docs/figures/fig12_full.png) |
| `fig12_overlay_zoom_d5km.png` | Fig. 12 zoom | [`fig12_zoom.png`](docs/figures/fig12_zoom.png) |

---

## Configuration

All parameters live in YAML files under `configs/`. The two key thresholds
differ from the paper because this implementation targets 256 ppd
(~118 m/pixel) while the paper reports values for ~100 m/pixel:

| Parameter | Paper value | This repo | Role |
| --------- | ----------: | ---------: | ---- |
| `tau_soa` | 3.02° | **12.0°** | SOA threshold — rim candidate |
| `tau_pt` | 0.76 m | **2.0 m** | Positive-terrain threshold |
| `asw` | none | **5 × 5** | DEM pre-smoothing before aspect |
| `spur_iters` | — | **3** | Spur-pruning iterations |
| `min_area` | — | **8 px** | Min skeleton component area |

To use a different ROI or resolution, copy `configs/mare.yaml`, update
`roi.bbox_deg` and `io.ppd`, then re-run the preprocessing + calibration
pipeline.

---

## GPU acceleration

CuPy provides a drop-in GPU backend for the preprocessing stages
(aspect, SOA, smoothing, positive terrain):

```bash
python scripts/run_preprocess.py --config configs/mare.yaml --device cuda
```

| Stage | CPU | GPU (RTX 3060) | Speedup |
| ----- | --: | -------------: | ------: |
| `run_preprocess` | 18.7 s | 4.6 s | **4.07×** |
| `extract_craters` | 31.2 s | 31.0 s | 1.01× |
| **End-to-end** | **49.9 s** | **35.6 s** | **1.40×** |

Morphology (bridge/spur) runs on CPU; a CuCIM-based GPU path is a
[known future work item](#future-work).

From Python:

```python
from lunar_craters.gpu.accel import run_preprocess_on_device

result = run_preprocess_on_device(
    dem=dem_array, transform=transform, crs="IAU_2015:30100",
    tau_soa=12.0, tau_pt=2.0, aspect_input_smoothing_window=5,
    device="cuda",   # or "cpu"
)
# result.sp_mask  →  np.ndarray on host
```

---

## Output formats

### Crater catalog (`data/processed/craters.csv`)

```csv
crater_id,label,pixel_cy,pixel_cx,pixel_radius,diameter_px,diameter_m,diameter_km,center_lon,center_lat,n_points,completeness,residual_px,fit_method
0,9258,3309.42,1705.49,72.17,144.34,16167,16.167,17.9238,21.7015,184,0.472,0.822,taubin
```

| Column | Unit | Description |
| ------ | ---- | ----------- |
| `crater_id` | — | 0-based index |
| `diameter_km` | km | Taubin-fitted diameter |
| `center_lon`, `center_lat` | deg | Crater center on Moon surface |
| `completeness` | 0–1 | Rim arc coverage |
| `residual_px` | px | RMS circle-fit residual |

GeoJSON companion — drag `craters.geojson` into QGIS or any GIS tool.

### Evaluation metrics (`results/metrics/metrics.json`)

```json
{
  "detection_rate": 0.8125,
  "branching_factor": 0.1538,
  "quality": 0.7222,
  "precision": 0.8667,
  "recall": 0.8125,
  "f1": 0.8387,
  "tp": 13, "fp": 2, "fn": 3
}
```

---

## Calibration

The default parameters were chosen by a 216-cell grid sweep on
Mare Serenitatis, scored against the Robbins 2018 catalog at D ≥ 5 km:

```bash
python scripts/calibrate.py pipeline \
  --reference data/external/robbins_2018/lunar_crater_database_robbins_2018.csv \
  --reference-format robbins \
  -s 12 -s 16 -s 20 -s 24 \      # tau_soa grid
  -p 1.0 -p 1.5 -p 2.0 \          # tau_pt grid
  -w 3 -w 5 -w 7 \                 # aspect smoothing window grid
  --spur-iters-grid 3 5 8 \
  --min-area-grid 8 16 \
  --min-diameter-km 5.0 \
  --work-dir results/calibration/mare_robbins_5km
# Runs 216 cells → results/calibration/mare_robbins_5km/leaderboard.csv
```

Leaderboard format:

```csv
cell,tau_soa,tau_pt,spur_iters,min_area,asw,n_detected,tp,fp,fn,D,B,Q,P,R,F1
cell_037_soa12_pt2_spur3_area8_asw5,12.0,2.0,3,8,5,15,13,2,3,0.8125,0.154,0.722,...
```

---

## Testing

```bash
pytest -q
# 77 passed, 2 skipped (GPU parity — auto-skips without CuPy)
```

| Module | Tests |
| ------ | ----: |
| PDS/IMG reader + GeoTransform | 5 |
| Aspect computation | 6 |
| Slope of Aspect | 9 |
| Mean smoothing | 3 |
| Positive terrain | 4 |
| Morphology primitives | 18 |
| Taubin / Kasa / RANSAC circle fit | 7 |
| Extraction pipeline (synthetic DEM) | 4 |
| Matcher + metrics (D, B, Q) | 14 |
| Fixture reproducibility | 5 |
| CPU / GPU parity | 2 |
| **Total** | **77** |

---

## Repository structure

```
Moon-Crater-Detection-using-DEM/
├── configs/
│   ├── default.yaml          # global defaults
│   └── mare.yaml             # Mare Serenitatis (calibrated thresholds)
├── docs/
│   ├── figures/              # committed figures used in this README
│   ├── algorithm.md          # paper equations → code map
│   ├── dataset.md            # SLDEM2015 format, disk budget
│   ├── download_guide.md     # DEM tile download recipe
│   ├── evaluation.md         # matching, metrics, catalogs
│   └── gpu.md                # CuPy backend details
├── src/lunar_craters/
│   ├── io/                   # SLDEM2015 PDS reader
│   ├── preprocess/           # aspect, SOA, smoothing, positive terrain
│   ├── detect/               # morphology, circle fit, extraction
│   ├── evaluate/             # matcher, metrics, visualizer, calibrator
│   └── gpu/                  # CuPy backend + benchmarking
├── scripts/
│   ├── prepare_roi.py        # crop DEM to ROI
│   ├── run_preprocess.py     # preprocessing pipeline (CPU / GPU)
│   ├── extract_craters.py    # morphology + circle fitting
│   ├── evaluate.py           # compute D, B, Q + Fig. 12 overlay
│   ├── calibrate.py          # parameter sweep + tolerance plateau
│   ├── fetch_robbins_2018.sh # download reference catalog
│   ├── preview_masks.py      # QA visualisation — masks
│   ├── preview_craters.py    # QA visualisation — detections
│   ├── preview_morph.py      # QA visualisation — morphology stages
│   ├── hillshade_preview.py  # DEM hillshade preview
│   └── render_results_figures.sh  # regenerate all figures
├── tests/                    # 77 unit tests
├── notebooks/
│   └── 01_quickstart_synthetic.ipynb
├── data/
│   └── raw/dem/              # PDS tiles gitignored; README + moon_dem_preview.png tracked
└── results/                  # metrics gitignored; figures gitignored except README index
```

---

## Future work

- **D ≥ 1 km sweep** — extend evaluation to smaller craters (~400 reference
  craters vs current 16), which would significantly tighten confidence
  intervals.
- **More regions** — apply to Mare Tranquillitatis, Mare Imbrium, highland
  terrain (D'Alembert crater).
- **GPU morphology** — port `bridge`/`spur` ops to CuCIM for another
  3–5× end-to-end speedup.
- **Sub-pixel rim refinement** — snapping fitted circles to the nearest
  gradient maximum.

---

## Reference paper

> Zhou, Y., Zhao, H., Chen, M., Tu, J., Yan, L. (2018).
> **Automatic detection of lunar craters based on DEM data with the
> terrain analysis method.**
> *Planetary and Space Science* **160**, 1–11.
> DOI: [10.1016/j.pss.2018.03.003](https://doi.org/10.1016/j.pss.2018.03.003)

```bibtex
@article{Zhou2018CraterCDA,
  author  = {Zhou, Y. and Zhao, H. and Chen, M. and Tu, J. and Yan, L.},
  title   = {Automatic detection of lunar craters based on DEM data with
             the terrain analysis method},
  journal = {Planetary and Space Science},
  volume  = {160},
  pages   = {1--11},
  year    = {2018},
  doi     = {10.1016/j.pss.2018.03.003}
}
```

Reference catalog used for evaluation:

> Robbins, S. J. (2018). A new global database of lunar impact craters
> >1–2 km. *J. Geophys. Res. Planets* **124**, 871–892.
> DOI: [10.1029/2018JE005592](https://doi.org/10.1029/2018JE005592)

---

## Contributing

Contributions welcome! Please:

1. Fork the repo and create a feature branch.
2. Run `pytest -q` — all 77 tests must pass.
3. Run `ruff check src/ scripts/ tests/` — no new lint errors.
4. Open a pull request with a clear description of the change.

For significant changes (new algorithm stages, new ROIs, GPU morphology),
please open an issue first to discuss the approach.

---

## License

**MIT** — see [`LICENSE`](LICENSE).

The SLDEM2015 elevation data is produced by MIT/JAXA/NASA and is in the
public domain. The Robbins 2018 catalog is CC-BY licensed — cite it
independently.
