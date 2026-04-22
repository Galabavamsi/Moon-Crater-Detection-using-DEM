#!/usr/bin/env bash
# Fetch the Robbins (2018/2019) lunar crater database (~92 MB ZIP bundle) and
# unpack the CSV into data/external/robbins_2018/.
#
# Run-once and idempotent.
#
# Why a separate shell script (and not Python)?
#   * The USGS Astropedia mirror frequently rate-limits / TLS-resets automated
#     downloads; you may need to retry from your home network or use a
#     browser to grab the bundle and drop it into data/external/robbins_2018/.
#   * Running it as a script keeps the slow, one-time download out of any
#     CI / pytest path.
#
# Usage:
#   bash scripts/fetch_robbins_2018.sh
#
# Manual fallback (if every mirror below fails):
#   1. Open in a browser:
#        https://astrogeology.usgs.gov/search/map/moon_crater_database_v1_robbins
#   2. Click the "Download" link (~91.77 MB, ZIP bundle).
#   3. Place the ZIP at:
#        data/external/robbins_2018/robbins_2018.zip
#   4. Re-run this script.  It will detect the local ZIP and skip the download.
#
# Output:
#   data/external/robbins_2018/lunar_crater_database_robbins_2018.csv
#   data/external/robbins_2018/provenance.txt
set -euo pipefail

DEST="data/external/robbins_2018"
CSV="${DEST}/lunar_crater_database_robbins_2018.csv"
ZIP="${DEST}/robbins_2018.zip"

# Working mirrors, in order of preference.
# (1) Astropedia direct: the canonical "Online File Link" advertised on the
#     USGS landing page.  Most reliable in our testing.
# (2) CKAN resource:     same file, different host; sometimes TLS-resets.
MIRRORS=(
  "https://astropedia.astrogeology.usgs.gov/download/Moon/Research/Craters/lunar_crater_database_robbins_2018"
  "https://astrogeology.usgs.gov/ckan/dataset/f89f5478-b69a-486c-b9b5-30d7b0c5ad2b/resource/c4f25cc2-4f8a-4207-a845-5e176da3ac5a/download/lunar_crater_database_robbins_2018"
)

# A real Robbins ZIP is ~91 MB; anything below this is an HTML error page or
# a partial download.  Reject early.
MIN_BYTES=$((50 * 1024 * 1024))   # 50 MB safety floor

mkdir -p "${DEST}"

# Short-circuit: CSV already in place.
if [ -s "${CSV}" ] && ! head -c 16 "${CSV}" | grep -qiE '<!doctype|<html'; then
    echo "[robbins] already present: ${CSV}"
    exit 0
fi

# Helper: validate that "${ZIP}" is a real, large ZIP (and not an HTML error
# page that some CDNs return with HTTP 200).
validate_zip () {
    local f="$1"
    [ -s "${f}" ] || return 1
    local size
    size=$(stat -c '%s' "${f}")
    if [ "${size}" -lt "${MIN_BYTES}" ]; then
        echo "[robbins] WARN: ${f} is only ${size} bytes (< 50 MB) - looks like an error page"
        return 1
    fi
    # `file` returns "Zip archive data" for real ZIPs.
    if ! file -b "${f}" | grep -qi '^zip'; then
        echo "[robbins] WARN: ${f} is not a ZIP archive: $(file -b "${f}" | head -c 80)"
        return 1
    fi
    return 0
}

# Try each mirror in turn; keep the first one that yields a valid ZIP.
if [ ! -f "${ZIP}" ] || ! validate_zip "${ZIP}"; then
    rm -f "${ZIP}"
    for url in "${MIRRORS[@]}"; do
        echo "[robbins] trying mirror: ${url}"
        if curl -L --fail --connect-timeout 30 --max-time 1800 \
                --retry 3 --retry-delay 5 \
                -A "DIP-crater-detection/1.0 (research)" \
                -o "${ZIP}" "${url}"; then
            if validate_zip "${ZIP}"; then
                echo "[robbins] download OK: ${ZIP} ($(du -h "${ZIP}" | cut -f1))"
                break
            else
                rm -f "${ZIP}"
            fi
        else
            echo "[robbins] curl failed for ${url} (will try next mirror)"
            rm -f "${ZIP}"
        fi
    done
fi

if [ ! -f "${ZIP}" ]; then
    cat >&2 <<EOF

[robbins] ERROR: every mirror failed.

Manual fallback:
  1. In a browser, open:
       https://astrogeology.usgs.gov/search/map/moon_crater_database_v1_robbins
  2. Click "Download" (~91.77 MB, ZIP bundle).
  3. Save the file as:
       ${ZIP}
  4. Re-run:
       bash scripts/fetch_robbins_2018.sh

You can also keep using the curated fallback catalog at:
  data/external/named_craters_mare_serenitatis.csv
which is what the evaluation pipeline defaults to.
EOF
    exit 1
fi

# The bundle ships the CSV inside a 'data/' subdirectory.  -j flattens.
echo "[robbins] unpacking ${ZIP}"
unzip -j -o "${ZIP}" "*lunar_crater_database_robbins_2018.csv" -d "${DEST}"

# Final sanity: CSV should be tens of MB and start with a header line, not HTML.
if [ ! -s "${CSV}" ]; then
    echo "[robbins] ERROR: ${CSV} not found after unzip" >&2
    exit 1
fi
if head -c 16 "${CSV}" | grep -qiE '<!doctype|<html'; then
    echo "[robbins] ERROR: extracted file is HTML, not CSV.  Removing." >&2
    rm -f "${CSV}"
    exit 1
fi
echo "[robbins] CSV OK: ${CSV} ($(du -h "${CSV}" | cut -f1))"

cat > "${DEST}/provenance.txt" <<EOF
Source     : ${MIRRORS[0]}
Downloaded : $(date -u +"%Y-%m-%dT%H:%M:%SZ")
SHA256     : $(sha256sum "${CSV}" | awk '{print $1}')
Notes      : Robbins (2019) JGR Planets, doi:10.1029/2018JE005592.
             1.3M lunar craters, complete down to ~1-2 km diameter.
             CSV columns of interest:
               LON_CIRC_IMG  -> center longitude (deg, positive east, 0..360)
               LAT_CIRC_IMG  -> center latitude  (deg)
               DIAM_CIRC_IMG -> diameter         (km)
EOF

# Free the ZIP - we keep only the CSV + provenance.
rm -f "${ZIP}"
echo "[robbins] done."
