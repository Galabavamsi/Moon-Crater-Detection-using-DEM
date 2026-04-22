# `results/figures/` — rendered PNGs

Large rasters under `data/interim/` are gitignored; these PNGs are **generated
artifacts** (also gitignored) except for this index file. The root
[`README.md`](../README.md) uses **tracked** copies under `docs/figures/` and
[`data/raw/dem/moon_dem_preview.png`](../../data/raw/dem/moon_dem_preview.png) so
clones render images without running the pipeline; this folder holds the
full-resolution outputs once you run the script below.

Regenerate everything in one shot (requires completed preprocess + extract +
Robbins catalog):

```bash
bash scripts/render_results_figures.sh
```

## File index

| File | What it shows | Produced by |
| ---- | --------------- | ------------- |
| `dem_roi_hillshade.png` | Shaded relief of the ROI DEM | `scripts/hillshade_preview.py` |
| `preprocess_overlays.png` | 2×2 hillshade + SOA / PT / SP masks (full ROI) | `scripts/preview_masks.py` |
| `preprocess_overlays_zoom_bessel.png` | Same, cropped on Bessel crater | `preview_masks.py` + zoom bbox |
| `preprocess_overlays_default.png` | Legacy QA name; re-create with `preview_masks.py` if needed | manual / old run |
| `morph_stages.png` | Morphology chain on Bessel zoom (copy of `…_v2`) | `render_results_figures.sh` |
| `morph_stages_bessel.png` | Same | ↑ |
| `morph_stages_bessel_v2.png` | SP → closed → thinned → bridged → spurred → opened | `scripts/preview_morph.py` |
| `craters_overlay.png` | All fitted circles on hillshade (default path) | `scripts/preview_craters.py` |
| `craters_overlay_full.png` | Same, explicit filename for docs | `preview_craters.py` |
| `craters_overlay_d5km.png` | Only detections with *D* ≥ 5 km | `preview_craters.py --min-diameter-km 5` |
| `craters_overlay_bessel.png` | Bessel zoom | `preview_craters.py` + zoom bbox |
| `fig12_overlay.png` | Paper Fig. 12 — TP/FP/FN on hillshade | `scripts/evaluate.py` |
| `fig12_overlay_zoom.png` | Fig. 12 zoom (default bbox on Bessel) | `evaluate.py` |
| `fig12_overlay_d5km.png` | Same as `fig12_overlay.png` when eval uses *D* ≥ 5 km | `evaluate.py` |
| `fig12_overlay_zoom_d5km.png` | Zoom companion | `evaluate.py` |

Typical DPI: 180–200 for publication-style PNGs; full-ROI images are multi‑MB.
