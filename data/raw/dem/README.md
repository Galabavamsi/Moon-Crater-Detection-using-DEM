# Raw DEM inputs (`data/raw/dem/`)

Place **SLDEM2015** PDS products here before cropping:

- `*.IMG` — elevation array (IEEE float, signed byte order per label)
- `*.LBL` — PDS label (metadata, map projection, scaling)

This directory is **gitignored for large binaries** except:

| File | Purpose |
| ---- | ------- |
| [`moon_dem_preview.png`](moon_dem_preview.png) | **Committed** downsampled hillshade (~900 px wide) so the repo always has a viewable “moon DEM” asset next to the raw-data instructions. It matches the Mare Serenitatis ROI style after crop + shade (not a substitute for scientific analysis on the float GeoTIFF). |

## Generate your own preview from the cropped ROI

After `prepare_roi.py` writes `data/interim/dem_roi.tif`:

```bash
python scripts/hillshade_preview.py \
  --dem data/interim/dem_roi.tif \
  --out data/raw/dem/my_preview.png
```

Use any output path you like; only `moon_dem_preview.png` is tracked in git by exception in the root `.gitignore`.

See also: [`docs/download_guide.md`](../../docs/download_guide.md) for tile acquisition.
