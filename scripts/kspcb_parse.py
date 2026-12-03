"""Parsing helpers for KSPCB monthly lake water-quality PDFs (pure functions, tested).

Header names vary between months and some PDFs interleave rotated header text with
the normal text (e.g. "(mBOg/DL)" for "BOD (mg/L)"). Interleaving keeps the same
letters, so a garbled header is recognised as an anagram of a known clean header.
"""
from __future__ import annotations

import math
import re
from collections import Counter

# Canonical column -> regex on the letters-only, lower-case header.
CANON_REGEX: list[tuple[str, str]] = [
    ("sl_no", r"^s[lr]no$"),
    ("stn_code", r"s?tncode$"),
    ("sampling_month", r"^sampling(month|date)"),
    ("station_name", r"monitoringlocation|locationofmonitoring|^.{0,4}meofmonitoring"),
    ("latitude", r"^latitude"),
    ("longitude", r"^longitude"),
    ("use_class", r"^usebasedclass$"),
    ("temperature_c", r"^temperature"),
    ("do_mg_l", r"^dissolvedo"),
    ("ph", r"^ph$"),
    ("conductivity_umho_cm", r"^conductivity"),
    ("bod_mg_l", r"^bodmgl$"),
    ("nitrate_n_mg_l", r"^nitrate(n|asn)?mgl$|^nitraten"),
    ("ammonical_n_mg_l", r"^ammonicaln"),
    ("fecal_coliform_mpn_100ml", r"^fecaln?coliform"),
    ("total_coliform_mpn_100ml", r"^totalcoliform"),
]
# Clean reference headers, used to recognise garbled (interleaved) versions by their letters.
REFERENCE_HEADERS: dict[str, list[str]] = {
    "sl_no": ["Sl. No", "Sl.No"],
    "stn_code": ["STN Code"],
    "sampling_month": ["Sampling Month"],
    "station_name": ["Name Of Monitoring Location"],
    "use_class": ["Use Based Class"],
    "temperature_c": ["Temperature", "Temperature C0"],
    "do_mg_l": ["Dissolved O2 (mg/L)"],
    "ph": ["pH"],
    "conductivity_umho_cm": ["Conductivity (&micro;mho/cm)"],
    "bod_mg_l": ["BOD (mg/L)"],
    "nitrate_n_mg_l": ["NitrateN (mg/L)"],
    "ammonical_n_mg_l": ["Ammonical-N (mg/L)"],
    "fecal_coliform_mpn_100ml": ["Fecal Coliform (MPN/100ml)"],
    "total_coliform_mpn_100ml": ["Total Coliform (MPN/100ml)"],
}
VALUE_COLUMNS = ["temperature_c", "do_mg_l", "ph", "conductivity_umho_cm", "bod_mg_l", "nitrate_n_mg_l",
                 "ammonical_n_mg_l", "fecal_coliform_mpn_100ml", "total_coliform_mpn_100ml"]
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                          "nov", "dec"])}
MISSING_TOKENS = {"", "-", "--", "na", "n.a", "n.a.", "nil", "nd", "ns", "nr", "*"}


def letters(text: str | None) -> str:
    """Letters only, lower case ('Dissolved O2 (mg/L)' -> 'dissolvedomgl')."""
    return re.sub(r"[^a-z]", "", (text or "").lower())


_ANAGRAMS = {}
for _canon, _variants in REFERENCE_HEADERS.items():
    for _v in _variants:
        _ANAGRAMS["".join(sorted(letters(_v)))] = _canon


def canonical_column(header: str | None) -> tuple[str | None, str]:
    """Map a raw header cell to a canonical column; returns (column, method)."""
    key = letters(header)
    if not key:
        return None, "empty"
    for canon, pattern in CANON_REGEX:
        if re.search(pattern, key):
            return canon, "regex"
    anagram = _ANAGRAMS.get("".join(sorted(key)))
    if anagram:
        return anagram, "anagram"
    return None, "unmapped"


def parse_value(raw: str | None) -> tuple[float, str, float]:
    """Parse a measurement cell.

    Returns:
        (value, flag, limit): flag is "" for a plain number, "BDL" for below detection
        limit (value NaN, limit = the stated limit), "<" / ">" for censored values
        (value NaN, limit = the bound), "NA" for missing, "unparsed:<text>" otherwise.
    """
    text = re.sub(r"\s+", "", (raw or "").replace("\n", ""))
    if text.lower() in MISSING_TOKENS:
        return math.nan, "NA" if text else "", math.nan
    m = re.fullmatch(r"<?(\d+(?:\.\d+)?)\(?BDL\)?", text, flags=re.I)
    if m:
        return math.nan, "BDL", float(m.group(1))
    if re.fullmatch(r"\(?BDL\)?", text, flags=re.I):
        return math.nan, "BDL", math.nan
    m = re.fullmatch(r"([<>])=?(\d+(?:\.\d+)?)", text)
    if m:
        return math.nan, m.group(1), float(m.group(2))
    m = re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", text)
    if m:
        return float(text), "", math.nan
    # A unit fragment "ml)" from the header can bleed into the first data row, sometimes
    # interleaved with the digits ("m17l0)" = "ml)" + "170"). Remove only those characters.
    stripped = re.sub(r"[ml)]", "", text)
    if stripped != text and re.fullmatch(r"\d+(?:\.\d+)?", stripped) and set(re.sub(r"[\d.]", "", text)) <= set("ml)"):
        return float(stripped), "cleaned:unit-fragment", math.nan
    return math.nan, f"unparsed:{raw.strip() if raw else ''}", math.nan


def clean_coordinate(raw: str | None) -> float:
    """'12.85 471' / '"77.6123"' / '12.9716°' -> float; NaN when no number remains."""
    text = re.sub(r"[\s\"'`°,]+", "", (raw or "").replace("\n", ""))
    text = re.sub(r"\.{2,}", ".", text)
    m = re.fullmatch(r"-?\d+(?:\.\d+)?", text)
    return float(text) if m else math.nan


def fix_lat_lon(lat: float, lon: float) -> tuple[float, float, bool]:
    """Swap obviously exchanged Bengaluru coordinates (lat ~77, lon ~13); returns (lat, lon, swapped)."""
    if not (math.isnan(lat) or math.isnan(lon)) and 70 < lat < 85 and 8 < lon < 20:
        return lon, lat, True
    return lat, lon, False


def use_class_letter(raw: str | None) -> str | None:
    """'D (Propagation of wild life...)' -> 'D'; None when absent."""
    m = re.match(r"\s*(?:class\s*)?([A-E])\b", (raw or "").replace("\n", " "), flags=re.I)
    return m.group(1).upper() if m else None


def title_month_year(text: str) -> tuple[int | None, int | None]:
    """Month and (optional) year from a report title such as '...for the Month of October -2025'."""
    m = re.search(r"[Mm]onth\s*of\s*([A-Za-z]+)\s*[-–]?\s*(\d{4})?", re.sub(r"\s+", " ", text))
    if not m:
        return None, None
    month = MONTHS.get(m.group(1)[:3].lower())
    return month, int(m.group(2)) if m.group(2) else None


def sampling_month_number(raw: str | None) -> int | None:
    """Month number from a sampling-month cell ('Feb', 'Jan-26', '12-06-2026'); None if unclear."""
    text = (raw or "").strip().lower()
    m = re.match(r"([a-z]{3})", text)
    if m and m.group(1) in MONTHS:
        return MONTHS[m.group(1)]
    m = re.match(r"\d{1,2}[./-](\d{1,2})[./-]\d{2,4}", text)
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 12 else None


def mode_or_none(values: list) -> object | None:
    """Most common non-null value."""
    counts = Counter(v for v in values if v is not None)
    return counts.most_common(1)[0][0] if counts else None
