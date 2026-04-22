# Dataset guide — SLDEM2015 and LU60645

This document explains **what** to download from the MIT imbrium server,
**why** each file matters, and **how** to fetch and use it on a workstation.

---

## 1. SLDEM2015 — the elevation data

Server: **[https://imbrium.mit.edu/DATA/SLDEM2015/](https://imbrium.mit.edu/DATA/SLDEM2015/)**

Top-level layout (from the MIT README):

```
SLDEM2015/
├── GLOBAL/     # single-file global mosaics (64 ppd, 128 ppd)
├── TILES/      # tiled products (256 ppd × 12 tiles, 512 ppd × 48 tiles)
└── README      # official product README
```

Each top-level family (topography, slope, slope-azimuth) contains both
`FLOAT_IMG/` (raw binary float32 + PDS `.LBL` label) and `JP2/`
(GeoJPEG2000).

### 1.1 Which product do we need?

For the paper's algorithm we only need the **DEM (topography)**. The slope
and slope-azimuth products are *derived* from it; we recompute them
ourselves to match the paper's conventions (see
[`DECISIONS.md`](../DECISIONS.md) entry #0001).

| Product family       | Need it? | Why                                                   |
| -------------------- | -------- | ----------------------------------------------------- |
| **Topography (DEM)** | **Yes**  | Primary input. Everything else is derived.            |
| Slope azimuth        | Optional | Shortcut for aspect; must be validated before use.    |
| Max slope            | No       | Not used by the paper.                                |

### 1.2 Which resolution?

| ppd | m/pixel at equator | Storage                  | RAM @ 20°×20° ROI | Our use                  |
| --- | ------------------ | ------------------------ | ----------------- | ------------------------ |
| 64  | ~500               | Small, 1 GLOBAL file     | <100 MB           | Smoke test only          |
| 128 | ~250               | Moderate, 1 GLOBAL file  | ~100 MB           | Acceptable for debug     |
| 256 | ~120               | 12 tiles                 | ~400 MB           | **Default** (paper ~100 m)|
| 512 | ~60                | 48 tiles, ~8 GB total    | ~1.6 GB per ROI   | Final high-fidelity runs |

### 1.3 File formats

- **`FLOAT_IMG`**
  - Single-precision binary rasters (float32, little-endian).
  - *Must* be read together with the sibling `.LBL` PDS label to know:
    LINES, LINE_SAMPLES, SAMPLE_TYPE, SCALING_FACTOR, OFFSET, MISSING_CONSTANT,
    projection parameters (CENTER_LONGITUDE, MAP_RESOLUTION, MAP_SCALE).
  - Preferred for scientific use (no lossy compression, exact values).

- **`JP2`**
  - GeoJPEG2000 with embedded GML/GeoTIFF-style georeferencing.
  - ~10–20× smaller on disk; easier to open in GIS tools.
  - We use it for *visualization* rasters (hillshade overlays), never for
    numerical inputs.

### 1.4 Georeferencing

SLDEM2015 is delivered in **simple cylindrical / equirectangular projection**
on the Moon, with the radius of 1737.4 km used as the reference sphere.
Key implications:

- **Pixel size in meters varies with latitude** as `m = r·cos(φ)·dλ`, where
  `dλ` is the pixel angular width in radians and `φ` is latitude. The SOA
  formula's `g` (grid spacing) must be recomputed per row.
- Longitude runs **0°–360° east** on the MIT server (verify per product via
  the label's `CENTER_LONGITUDE` and `LINE_PROJECTION_OFFSET`).

### 1.5 How to download — concrete steps

**Option A — interactive (good for an ROI):**

1. Go to the TILES directory for the resolution you need, e.g.
   `.../SLDEM2015/TOPOGRAPHY/TILES/256PPD/FLOAT_IMG/`.
2. Identify the tiles whose lon/lat bounds (encoded in the filename) cover
   your ROI. Each tile covers 90°×30° at 256 ppd or 30°×30° at 512 ppd — the
   README accompanying the tile directory lists the exact grid.
3. Download **both** the `.IMG` and the matching `.LBL`.

**Option B — scripted (good for reproducibility):**

Use `wget` with a targeted URL list. A helper script will live at
`scripts/download_sldem2015.sh` and will accept `--roi`, `--ppd`, and
`--product` flags. The script's job is:

1. Resolve `--roi` to a bbox.
2. Enumerate tiles that intersect the bbox.
3. `wget -c` each `.IMG` + `.LBL` into `data/raw/dem/`.
4. Verify file sizes against the label's predicted `LINES × LINE_SAMPLES × 4`.

**Option C — full mirror (only if you need global):**

```
wget -r -np -nH --cut-dirs=2 -R "index.html*" \
     https://imbrium.mit.edu/DATA/SLDEM2015/TOPOGRAPHY/GLOBAL/FLOAT_IMG/
```

⚠ Global mirroring can easily exceed tens of GB. Tile-targeted downloads
are almost always preferable.

### 1.6 Verification checklist after download

- [ ] `.IMG` size equals `LINES × LINE_SAMPLES × sizeof(float32)`.
- [ ] Label's `MAP_SCALE` matches the expected m/pixel for the ppd.
- [ ] Open in QGIS (drag the `.LBL`) — should overlay cleanly on a Moon
      basemap.
- [ ] `numpy.isfinite().mean()` ≥ 0.99 (most pixels valid).

---

## 2. LU60645 — the reference crater catalog

**Purpose:** the ground-truth catalog against which we score D / B / Q.

**Full name:** LU60645GT — 60,645 lunar craters with ground-truth verification,
compiled by Salamunićcar et al. from multiple legacy catalogs (Head 1975,
Andersson & Whitaker 1982, Rodionova et al. 1987, and later additions).

**Typical per-row fields:**
- `lon_deg` — center longitude (east, 0–360 or -180–180 depending on release)
- `lat_deg` — center latitude
- `diameter_km`
- `source_flags` — which legacy catalog(s) contributed this entry
- Optional: `rim_polygon_wkt` for a subset of entries (not used by v1)

**Where it lives in this project:**

```
data/external/lu60645/
├── LU60645.csv               # canonical copy (downloaded)
├── LU60645.sha256            # checksum sidecar
└── README.md                 # provenance notes, download URL, license
```

**How we use it:**

1. Load via `src/lunar_craters/io/catalog.py::load_lu60645`.
2. Filter to the ROI bbox.
3. Project to pixel coordinates using the ROI's geotransform.
4. Pass to `evaluate.matcher.match_catalog(detections, catalog)` to produce
   TP / FP / FN.
5. Render the result with `evaluate.visualization.render_overlay` — this is
   what produces the paper's Fig. 12-style image.

---

## 3. Disk budget cheat sheet

| Item                                                  | Approx size |
| ----------------------------------------------------- | ----------- |
| 128 ppd global DEM (FLOAT_IMG)                        | ~400 MB     |
| 256 ppd DEM tile                                      | ~300 MB     |
| 512 ppd DEM tile                                      | ~700 MB     |
| Full 256 ppd DEM set (12 tiles)                       | ~4 GB       |
| Full 512 ppd DEM set (48 tiles)                       | ~35 GB      |
| LU60645 catalog                                       | <10 MB      |
| Interim products per ROI (aspect, SOA, PT, masks)     | ~1–5× DEM   |

Plan for **≥20 GB free** even with a tile-targeted download strategy.
