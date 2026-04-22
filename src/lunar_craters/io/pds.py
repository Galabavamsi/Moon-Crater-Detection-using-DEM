"""PDS3 ODL label parser + FLOAT_IMG reader.

Tailored for SLDEM2015 topography tiles but robust enough for any PDS3
``IMAGE`` product whose data is a single uncompressed band of binary floats.

This module has **no GDAL dependency** — the parser is pure Python and the
image payload is exposed through ``numpy.memmap`` for low-RAM reads.

Design notes
------------

*   ``parse_pds_label`` returns a nested ``dict`` that mirrors the
    ``OBJECT / END_OBJECT`` hierarchy in the label.  Units such as
    ``256 <pix/deg>`` are silently stripped before numeric parsing.
*   ``read_pds`` returns a :class:`PdsImage` containing the data array, the
    parsed label (as nested dict), and a fully populated
    :class:`Geotransform`.  When the label declares ``UNIT = KILOMETER``, the
    array is multiplied by 1000 so callers can assume metres — see
    DECISIONS.md #0011 for why.
*   A window (``row_slice`` / ``col_slice``) can be supplied to avoid loading
    the entire ~1.8 GB tile into RAM.

References
----------
PDS3 Standards Reference, Planetary Data System.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

from ..utils.geotransform import Geotransform

# -- SAMPLE_TYPE -> numpy dtype ------------------------------------------------
#
# PDS3 exposes endianness through the SAMPLE_TYPE enum rather than a separate
# field.  See the PDS Standards Reference for the full table; we only list the
# float families used by SLDEM2015 / LOLA products here.
_DTYPE_MAP = {
    ("PC_REAL", 32): "<f4",
    ("LSB_REAL", 32): "<f4",
    ("IEEE_REAL_LSB", 32): "<f4",
    ("MAC_REAL", 32): ">f4",
    ("SUN_REAL", 32): ">f4",
    ("MSB_REAL", 32): ">f4",
    ("IEEE_REAL", 32): ">f4",
    ("PC_REAL", 64): "<f8",
    ("LSB_REAL", 64): "<f8",
    ("IEEE_REAL_LSB", 64): "<f8",
    ("MAC_REAL", 64): ">f8",
    ("SUN_REAL", 64): ">f8",
    ("MSB_REAL", 64): ">f8",
    ("IEEE_REAL", 64): ">f8",
}


@dataclass
class PdsImage:
    """Container for a single PDS3 ``IMAGE`` product.

    Attributes
    ----------
    array
        2-D raster, north-up, in **meters** by default (see ``unit``).
    geotransform
        Fully populated :class:`Geotransform`.
    label
        The full parsed PDS3 label as a nested ``dict``.
    unit
        Physical unit of ``array`` values.  After ``read_pds`` runs with
        ``convert_to_meters=True`` (default), this is always ``"meter"``.
    body_radius_km
        Reference sphere radius used in the projection.
    source_path
        Path of the ``.IMG`` file that was loaded.
    """

    array: np.ndarray
    geotransform: Geotransform
    label: dict
    unit: str
    body_radius_km: float
    source_path: Path


# ----------------------------------------------------------------------------
# Label parser
# ----------------------------------------------------------------------------


def parse_pds_label(text: str) -> dict:
    """Parse PDS3 ODL label text into a nested ``dict``.

    Handles (in this order):

    1.  ``/* ... */`` comments (possibly multi-line).
    2.  Quoted strings ``"..."`` / ``'...'`` that may span multiple lines.
    3.  Sequences ``{ ... }`` and groups ``( ... )``.
    4.  ``OBJECT`` / ``END_OBJECT`` and ``GROUP`` / ``END_GROUP`` nesting.
    5.  Trailing unit annotations like ``256 <pix/deg>`` (stripped).

    Unknown / bare symbols are returned as plain strings.
    """
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)

    records = _split_into_records(text)

    root: dict[str, Any] = {}
    stack: list[dict[str, Any]] = [root]
    for rec in records:
        if rec.upper() == "END":
            break
        if "=" not in rec:
            continue
        key, _, value = rec.partition("=")
        key = key.strip().lstrip("^")
        value = value.strip()
        value = _strip_unit(value)
        parsed = _parse_value(value)

        up = key.upper()
        if up in ("OBJECT", "GROUP"):
            new: dict[str, Any] = {}
            name = str(parsed)
            stack[-1][name] = new
            stack.append(new)
        elif up in ("END_OBJECT", "END_GROUP"):
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1][key] = parsed
    return root


def _split_into_records(text: str) -> list[str]:
    """Split a comment-free label into logical ``KEY = VALUE`` records.

    Respects quote state and brace/paren depth across line boundaries so
    multi-line values are reassembled intact.
    """
    records: list[str] = []
    buf: list[str] = []
    in_quote = False
    quote_char = ""
    brace_depth = 0
    paren_depth = 0

    def _flush() -> None:
        text = "".join(buf).strip()
        if text:
            records.append(text)
        buf.clear()

    for line in text.splitlines():
        for ch in line:
            if in_quote:
                buf.append(ch)
                if ch == quote_char:
                    in_quote = False
                continue
            if ch in ('"', "'"):
                in_quote = True
                quote_char = ch
                buf.append(ch)
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
            elif ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
            buf.append(ch)

        if not in_quote and brace_depth == 0 and paren_depth == 0:
            _flush()
        else:
            buf.append(" ")

    _flush()
    return records


_UNIT_RE = re.compile(r"^(.*?)\s*<[^>]+>\s*$")


def _strip_unit(val: str) -> str:
    """Drop a trailing ``<unit>`` annotation, e.g. ``256 <pix/deg>``."""
    m = _UNIT_RE.match(val)
    return m.group(1).strip() if m else val


def _parse_value(val: str) -> Any:
    val = val.strip()
    if not val:
        return ""
    if val[0] == '"' and val[-1] == '"':
        return val[1:-1]
    if val[0] == "'" and val[-1] == "'":
        return val[1:-1]
    if val[0] == "{" and val[-1] == "}":
        items = _split_top_level(val[1:-1])
        return [_parse_value(x) for x in items if x.strip()]
    if val[0] == "(" and val[-1] == ")":
        items = _split_top_level(val[1:-1])
        return tuple(_parse_value(x) for x in items if x.strip())
    try:
        if "." in val or "e" in val.lower():
            return float(val)
        return int(val)
    except ValueError:
        return val


def _split_top_level(s: str) -> list[str]:
    """Split a comma-separated sequence, respecting quotes and nesting."""
    items: list[str] = []
    cur: list[str] = []
    in_quote = False
    quote_char = ""
    depth = 0
    for ch in s:
        if in_quote:
            cur.append(ch)
            if ch == quote_char:
                in_quote = False
            continue
        if ch in ('"', "'"):
            in_quote = True
            quote_char = ch
            cur.append(ch)
            continue
        if ch in "{(":
            depth += 1
            cur.append(ch)
        elif ch in "})":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(cur))
            cur.clear()
        else:
            cur.append(ch)
    if cur:
        items.append("".join(cur))
    return items


def _find_nested(d: dict, key: str) -> Optional[dict]:
    """Depth-first search for a named sub-dict inside a parsed label."""
    if key in d and isinstance(d[key], dict):
        return d[key]
    for v in d.values():
        if isinstance(v, dict):
            hit = _find_nested(v, key)
            if hit is not None:
                return hit
    return None


# ----------------------------------------------------------------------------
# IMG reader
# ----------------------------------------------------------------------------


def read_pds(
    img_path: str | Path,
    lbl_path: str | Path | None = None,
    *,
    memmap: bool = True,
    convert_to_meters: bool = True,
    row_slice: slice | None = None,
    col_slice: slice | None = None,
) -> PdsImage:
    """Load a PDS3 ``IMAGE`` product as a :class:`PdsImage`.

    Parameters
    ----------
    img_path
        Path to the ``.IMG`` / ``.img`` file.
    lbl_path
        Path to the sidecar ``.LBL``.  If ``None``, inferred by swapping the
        extension.
    memmap
        When ``True`` (default) the full array is memory-mapped; only the
        requested window is materialized.
    convert_to_meters
        When ``True`` (default), arrays declared with ``UNIT = KILOMETER``
        are multiplied by 1000 so callers get meters.
    row_slice, col_slice
        Optional subset to load into RAM.  ``None`` means "whole tile"; in
        that case the returned ``array`` is still a memmap view.
    """
    img_path = Path(img_path)
    lbl_path = Path(lbl_path) if lbl_path else _sibling_label(img_path)

    label = parse_pds_label(lbl_path.read_text())

    image = _find_nested(label, "IMAGE")
    if image is None:
        raise ValueError(f"No IMAGE object in label: {lbl_path}")
    proj = _find_nested(label, "IMAGE_MAP_PROJECTION")

    lines = int(image["LINES"])
    samples = int(image["LINE_SAMPLES"])
    sample_type = str(image["SAMPLE_TYPE"]).upper()
    sample_bits = int(image["SAMPLE_BITS"])
    scaling = float(image.get("SCALING_FACTOR", 1.0))
    unit_in = str(image.get("UNIT", "METER")).upper()

    dtype_key = (sample_type, sample_bits)
    if dtype_key not in _DTYPE_MAP:
        raise NotImplementedError(
            f"Unsupported SAMPLE_TYPE={sample_type} SAMPLE_BITS={sample_bits}"
        )
    dtype = np.dtype(_DTYPE_MAP[dtype_key])

    gt = _build_geotransform(proj, lines, samples)

    raw = np.memmap(img_path, dtype=dtype, mode="r", shape=(lines, samples))
    if row_slice is None and col_slice is None and memmap:
        arr: np.ndarray = raw
    else:
        rs = row_slice or slice(0, lines)
        cs = col_slice or slice(0, samples)
        arr = np.ascontiguousarray(raw[rs, cs]).astype(np.float32, copy=False)

    if scaling != 1.0:
        arr = (arr.astype(np.float32, copy=False) * np.float32(scaling))

    unit_out = unit_in
    if convert_to_meters and unit_in in {"KILOMETER", "KILOMETRE", "KM"}:
        arr = arr.astype(np.float32, copy=False) * np.float32(1000.0)
        unit_out = "METER"

    return PdsImage(
        array=arr,
        geotransform=gt,
        label=label,
        unit=unit_out.lower(),
        body_radius_km=gt.body_radius_km,
        source_path=img_path,
    )


def _sibling_label(img_path: Path) -> Path:
    for ext in (".LBL", ".lbl"):
        cand = img_path.with_suffix(ext)
        if cand.exists():
            return cand
    raise FileNotFoundError(f"No sibling .LBL found next to {img_path}")


def _build_geotransform(proj: Optional[dict], lines: int, samples: int) -> Geotransform:
    """Construct a :class:`Geotransform` from an IMAGE_MAP_PROJECTION block.

    Falls back to a pixel-coordinate geotransform (lon/lat degenerate) when
    the label has no projection — useful for non-map PDS products.
    """
    if proj is None:
        return Geotransform(
            map_resolution=1.0,
            line_proj_offset=0.0,
            sample_proj_offset=0.0,
            center_lat=0.0,
            center_lon=0.0,
            body_radius_km=1737.4,
            westernmost_longitude=0.0,
            easternmost_longitude=0.0,
            northernmost_latitude=0.0,
            southernmost_latitude=0.0,
            n_lines=lines,
            n_samples=samples,
        )
    return Geotransform(
        map_resolution=float(proj["MAP_RESOLUTION"]),
        line_proj_offset=float(proj["LINE_PROJECTION_OFFSET"]),
        sample_proj_offset=float(proj["SAMPLE_PROJECTION_OFFSET"]),
        center_lat=float(proj["CENTER_LATITUDE"]),
        center_lon=float(proj["CENTER_LONGITUDE"]),
        body_radius_km=float(proj["A_AXIS_RADIUS"]),
        westernmost_longitude=float(proj["WESTERNMOST_LONGITUDE"]),
        easternmost_longitude=float(proj["EASTERNMOST_LONGITUDE"]),
        northernmost_latitude=float(proj["MAXIMUM_LATITUDE"]),
        southernmost_latitude=float(proj["MINIMUM_LATITUDE"]),
        positive_longitude_direction=str(
            proj.get("POSITIVE_LONGITUDE_DIRECTION", "EAST")
        ),
        n_lines=lines,
        n_samples=samples,
    )
