#!/usr/bin/env bash
# Regenerate all QA and publication figures under results/figures/.
#
# Prerequisites (same as README quickstart):
#   - venv:  python -m venv .venv && source .venv/bin/activate && pip install -e .
#   - data:   data/interim/dem_roi.tif + masks from run_preprocess.py;
#             data/processed/craters.csv from extract_craters.py;
#             Robbins 2018 CSV for evaluate.py
#
# Usage:  bash scripts/render_results_figures.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -f .venv/bin/activate ]]; then
  # shellcheck source=/dev/null
  source .venv/bin/activate
fi

mkdir -p results/figures results/metrics

need() {
  if [[ ! -f "$1" ]]; then
    echo "error: missing required file: $1" >&2
    exit 1
  fi
}

need data/interim/dem_roi.tif
need data/interim/soa_mask.tif
need data/interim/pt_mask.tif
need data/interim/sp_mask.tif
need data/processed/craters.csv

echo "[1/7] hillshade"
python scripts/hillshade_preview.py \
  --dem data/interim/dem_roi.tif \
  --out results/figures/dem_roi_hillshade.png

echo "[2/7] preprocess overlays (full ROI + Bessel zoom)"
python scripts/preview_masks.py \
  --out results/figures/preprocess_overlays.png
python scripts/preview_masks.py \
  --zoom-lon-min 17 --zoom-lon-max 19 \
  --zoom-lat-min 21 --zoom-lat-max 23 \
  --out results/figures/preprocess_overlays_zoom_bessel.png

echo "[3/7] morphology stages (Bessel zoom — canonical panels)"
python scripts/preview_morph.py \
  --zoom-lon-min 17 --zoom-lon-max 19 \
  --zoom-lat-min 21 --zoom-lat-max 23 \
  --out results/figures/morph_stages_bessel_v2.png \
  --dpi 200
cp -f results/figures/morph_stages_bessel_v2.png results/figures/morph_stages_bessel.png
cp -f results/figures/morph_stages_bessel_v2.png results/figures/morph_stages.png

echo "[4/7] crater overlays (full, D>=5 km filter, Bessel zoom)"
python scripts/preview_craters.py \
  --out results/figures/craters_overlay.png
python scripts/preview_craters.py \
  --out results/figures/craters_overlay_full.png
python scripts/preview_craters.py \
  --min-diameter-km 5.0 \
  --out results/figures/craters_overlay_d5km.png
python scripts/preview_craters.py \
  --zoom-lon-min 17 --zoom-lon-max 19 \
  --zoom-lat-min 21 --zoom-lat-max 23 \
  --out results/figures/craters_overlay_bessel.png

ROBBINS="data/external/robbins_2018/lunar_crater_database_robbins_2018.csv"
if [[ ! -f "$ROBBINS" ]]; then
  echo "warn: skip Fig.12 — missing $ROBBINS (run bash scripts/fetch_robbins_2018.sh)" >&2
  echo "done (partial)."
  exit 0
fi

echo "[5/7] Fig. 12 (default out names)"
python scripts/evaluate.py \
  --config configs/mare.yaml \
  --reference "$ROBBINS" \
  --reference-format robbins \
  --min-diameter-km 5.0 \
  --out-metrics results/metrics/metrics.json \
  --out-pairs results/metrics/matched_pairs.csv \
  --out-fig results/figures/fig12_overlay.png \
  --out-fig-zoom results/figures/fig12_overlay_zoom.png

echo "[6/7] Fig. 12 (D>=5 km explicit filenames for docs)"
python scripts/evaluate.py \
  --config configs/mare.yaml \
  --reference "$ROBBINS" \
  --reference-format robbins \
  --min-diameter-km 5.0 \
  --out-metrics results/metrics/metrics_d5km.json \
  --out-pairs results/metrics/matched_pairs_d5km.csv \
  --out-fig results/figures/fig12_overlay_d5km.png \
  --out-fig-zoom results/figures/fig12_overlay_zoom_d5km.png

echo "[7/7] done — see results/figures/README.md for file index"
ls -lh results/figures/*.png | awk '{print $9, $5}'
