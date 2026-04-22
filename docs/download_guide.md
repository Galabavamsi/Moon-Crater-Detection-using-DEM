# Manual download guide — Mare Serenitatis ROI

Step-by-step instructions for downloading the minimum set of files needed to
run the pipeline on **Mare Serenitatis** (our first target ROI).

> **Why Mare Serenitatis first?** See
> [`DECISIONS.md#0010`](../DECISIONS.md). Flat terrain = cleaner rim signal,
> easier first validation.

**Total download size:** ~1.76 GB for 256 ppd, ~2.64 GB for 512 ppd,
plus a few MB for the LU60645 catalog.

---

## 1. ROI definition

| Parameter           | Value                               |
| ------------------- | ----------------------------------- |
| Region              | Mare Serenitatis                    |
| Longitude range     | **11.26° E – 28.04° E**             |
| Latitude range      | **19.32° N – 34.63° N**             |
| Approx width        | ~510 km (at ~26°N mid-latitude)     |
| Approx height       | ~465 km                             |
| Config file         | `configs/mare.yaml`                 |

The ROI is entirely in the northern hemisphere, entirely east of the prime
meridian — this makes tile selection simple.

---

## 2. Which SLDEM2015 tiles to download

The MIT index at
[`/DATA/SLDEM2015/TILES/FLOAT_IMG/`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/)
uses filenames that encode the tile's bounding box:

```
SLDEM2015_<ppd>_<lat_min><NS>_<lat_max><NS>_<lon_min>_<lon_max>_FLOAT.{IMG,LBL}
```

- `ppd` = 256 or 512
- Latitudes are `0N`, `30N`, `60N`, `0S`, `30S`, `60S`
- Longitudes are `000`, `045`, `090`, `120`, `135`, `180`, `225`, `240`,
  `270`, `315`, `360` (degrees East)

### 2.1 At 256 ppd (~120 m/pixel) — **default**

256 ppd tiles are **60° latitude × 120° longitude**. Our ROI
(lat 19–35°N, lon 11–28°E) falls entirely inside one tile:

| File                                                                                                                                 | Size       |
| ------------------------------------------------------------------------------------------------------------------------------------ | ---------- |
| [`SLDEM2015_256_0N_60N_000_120_FLOAT.IMG`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_256_0N_60N_000_120_FLOAT.IMG) | **1.76 GB** |
| [`SLDEM2015_256_0N_60N_000_120_FLOAT.LBL`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_256_0N_60N_000_120_FLOAT.LBL) | ~5 KB      |

**You need both files.** The `.LBL` (PDS label) is the sidecar that tells any
reader what's inside the `.IMG` (dimensions, data type, projection).

### 2.2 At 512 ppd (~60 m/pixel) — optional high-resolution

512 ppd tiles are **30° × 45°**. Our ROI crosses lat=30°N, so **two** tiles
are needed (both in the lon 0°–45° strip):

| File                                                                                                                                     | Size       |
| ---------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| [`SLDEM2015_512_00N_30N_000_045_FLOAT.IMG`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_512_00N_30N_000_045_FLOAT.IMG) | **1.32 GB** |
| [`SLDEM2015_512_00N_30N_000_045_FLOAT.LBL`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_512_00N_30N_000_045_FLOAT.LBL) | ~5 KB      |
| [`SLDEM2015_512_30N_60N_000_045_FLOAT.IMG`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_512_30N_60N_000_045_FLOAT.IMG) | **1.32 GB** |
| [`SLDEM2015_512_30N_60N_000_045_FLOAT.LBL`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_512_30N_60N_000_045_FLOAT.LBL) | ~5 KB      |

Skip this section for the first run — 256 ppd is the default.

---

## 3. Tile selection cheat-sheet (for other ROIs)

```mermaid
flowchart TD
    A[Pick ROI bbox<br/>lon_min lon_max lat_min lat_max] --> B{ppd?}
    B -->|256| C[Tile lat span 60<br/>lon span 120]
    B -->|512| D[Tile lat span 30<br/>lon span 45]

    C --> E[lat_band<br/>0N_60N  OR  60S_0S]
    C --> F[lon_band<br/>000_120  120_240  240_360]
    D --> G[lat_band<br/>00N_30N  30N_60N<br/>30S_00S  60S_30S]
    D --> H[lon_band<br/>000_045 through 315_360]

    E --> I[Enumerate<br/>all lat lon<br/>crossings]
    F --> I
    G --> I
    H --> I
    I --> J[Download each<br/>IMG plus LBL]
```

**Rule of thumb:** if your bbox crosses a band boundary in either lat or
lon, you need **both** tiles on that axis.

---

## 4. How to actually download (three options)

### Option A — Browser (easiest, good for a single tile)

1. Open [`https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/`](https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/)
   in your browser.
2. Right-click `SLDEM2015_256_0N_60N_000_120_FLOAT.IMG` → **Save link as…**
3. Save into `data/raw/dem/` in this repo.
4. Repeat for the matching `.LBL`.
5. Expected time on a 50 Mbps line: ~5 min for the `.IMG`.

### Option B — `wget` (recommended — resumable, reproducible)

```bash
cd data/raw/dem/

BASE=https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG
TILE=SLDEM2015_256_0N_60N_000_120_FLOAT

wget -c "${BASE}/${TILE}.IMG"
wget -c "${BASE}/${TILE}.LBL"
```

- `-c` = **continue** a partial download if the connection drops.
- No auth required; the server is anonymous HTTPS.

For the 512 ppd pair:

```bash
cd data/raw/dem/

BASE=https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG

for T in SLDEM2015_512_00N_30N_000_045_FLOAT SLDEM2015_512_30N_60N_000_045_FLOAT; do
    wget -c "${BASE}/${T}.IMG"
    wget -c "${BASE}/${T}.LBL"
done
```

### Option C — `curl` (if `wget` is unavailable)

```bash
cd data/raw/dem/

BASE=https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG
TILE=SLDEM2015_256_0N_60N_000_120_FLOAT

curl -C - -O "${BASE}/${TILE}.IMG"
curl -C - -O "${BASE}/${TILE}.LBL"
```

`-C -` = continue from wherever a prior partial file left off.

---

## 5. Verify the download

Before running any pipeline code, make sure the file you got is the file
the server intended to send you:

### 5.1 File-size check

```bash
ls -la data/raw/dem/SLDEM2015_256_0N_60N_000_120_FLOAT.IMG
# Expected: 1887436800 bytes exactly (= 30720 × 15360 × 4 byte float32)
```

The math: at 256 ppd, a 60° × 120° tile is `60*256 = 15360` lines by
`120*256 = 30720` samples, each a 4-byte float. `30720 × 15360 × 4 =
1,887,436,800` bytes. If yours differs, re-download with `-c`.

### 5.2 Label inspection

Open the `.LBL` in any text editor — it's plain ASCII PDS3. Key fields:

```
LINES             = 15360
LINE_SAMPLES      = 30720
SAMPLE_TYPE       = PC_REAL           ; little-endian float32
SAMPLE_BITS       = 32
MAP_RESOLUTION    = 256 <pix/deg>
MAP_SCALE         = 118.45 <m/pix>    ; at equator
CENTER_LONGITUDE  = 60.0 <deg>        ; middle of 0–120 band
CENTER_LATITUDE   = 30.0 <deg>        ; middle of 0–60 band
```

(Exact values depend on the tile; the *structure* is what matters.)

### 5.3 Visual sanity check (optional, QGIS)

1. Open QGIS → **Layer → Add Raster Layer**.
2. Browse to the `.LBL` (not the `.IMG`) — QGIS reads PDS3 via GDAL.
3. You should see Mare Serenitatis as a recognizable dark, roughly-circular
   basin in the top-left quadrant of the tile.

If QGIS fails to open it, your copy of GDAL may be missing the PDS driver;
this is fine — our Python reader in `io/pds.py` will not depend on GDAL.

---

## 6. LU60645 reference catalog

Status: **not yet fetched**. Planned destination
`data/external/lu60645/LU60645.csv`.

There is no single canonical URL — the catalog has been redistributed
through multiple supplementary materials of Salamunićcar et al. papers and
mirrors. In Phase 1 we'll:

1. Pin a specific public mirror (once verified reachable from your network).
2. Cache its SHA-256 sidecar alongside the CSV so future re-runs are
   reproducible.
3. Ship a `scripts/fetch_lu60645.sh` that re-downloads and verifies.

**For now, skip this step.** The Phase 1–3 pipeline (rim extraction) runs
without the catalog; only Phase 4 (evaluation) needs it, and by then we'll
have pinned a source.

---

## 7. Expected layout after this step

```
data/
└── raw/
    └── dem/
        ├── SLDEM2015_256_0N_60N_000_120_FLOAT.IMG     (1.76 GB)
        └── SLDEM2015_256_0N_60N_000_120_FLOAT.LBL     (5 KB)
```

You're now ready for **Phase 1 — Data I/O** (the
`src/lunar_craters/io/pds.py` reader). No further downloads until we move
to evaluation.

---

## 8. Troubleshooting

| Symptom                                              | Likely cause                             | Fix                                                 |
| ---------------------------------------------------- | ---------------------------------------- | --------------------------------------------------- |
| Downloads stall at 100–500 MB then error out         | Flaky network / server idle-timeout      | `wget -c` again (resume)                            |
| `.IMG` file is ~4 KB of HTML                         | 404 served as HTML; filename typo        | Recheck against the live index                      |
| File size is 1.76 GB but reads look like noise       | Reading as `float32` **big-endian**      | `SAMPLE_TYPE = PC_REAL` = **little-endian**         |
| QGIS shows the tile as uniform black                 | Contrast stretch not applied             | Right-click layer → Properties → Symbology → Min/Max |
| "Permission denied" writing to `data/raw/dem/`       | Directory not writable                   | `mkdir -p data/raw/dem && chmod u+w data/raw/dem`   |
| Disk full mid-download                               | Need ≥2 GB free                          | Free up space or store outside the repo (symlink)   |
