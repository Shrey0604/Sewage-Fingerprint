"""Step 05a: parse every KSPCB lake water-quality PDF into one tidy table.

KSPCB data is used ONLY for validation (CLAUDE.md rule 8). This step only parses.

Per file: report month/year from the title (characters read by position, so rotated
header text does not garble it); where the title has no year, the year is inferred
from the PDF CreationDate/ModDate using the lag observed in every dated file, and
recorded as inferred; where nothing supports a year it stays unknown. Tables come from
pdfplumber; the file without tables is parsed from word positions (see parse_words).
Duplicate reports (same month, same content) are listed and only one is kept.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\05_kspcb_extract.py
Outputs:
    data/kspcb/kspcb_long_raw.csv     one row per station per report (kept reports)
    data/kspcb/reports.csv            one row per file: date, how it was found, rows, duplicates
    data/kspcb/column_mapping.csv     raw header -> canonical column, per file (audit)
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pdfplumber

from kspcb_parse import (
    MONTHS, VALUE_COLUMNS, canonical_column, clean_coordinate, fix_lat_lon, letters, mode_or_none, parse_value,
    sampling_month_number, title_month_year, use_class_letter,
)

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "kspcb" / "raw"
OUT = ROOT / "data" / "kspcb"
TITLE_BAND_PT = 70  # title characters sit in the top ~70 pt of page 1
MAX_REPORT_LAG_MONTHS = 4  # upper bound checked against all dated files before use
KEEP = ["stn_code", "sampling_month", "station_name", "latitude", "longitude", "use_class", *VALUE_COLUMNS]

log = logging.getLogger("05_kspcb_extract")


# ---------------------------------------------------------------- dates
def title_text(pdf: pdfplumber.PDF) -> str:
    """Upright characters of the top band of page 1, read line by line, left to right."""
    chars = [c for c in pdf.pages[0].chars if c["top"] < TITLE_BAND_PT and c.get("upright", True)]
    text = "".join(c["text"] for c in sorted(chars, key=lambda c: (round(c["top"]), c["x0"])))
    if title_month_year(text)[0] is None:  # fall back to the page text
        text = pdf.pages[0].extract_text() or ""
    return text


def pdf_date(pdf: pdfplumber.PDF) -> tuple[date | None, str]:
    """CreationDate, else ModDate, as a date; with which field was used."""
    for key in ("CreationDate", "ModDate"):
        raw = str(pdf.metadata.get(key, ""))
        m = re.search(r"(\d{4})(\d{2})(\d{2})", raw)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), key
    return None, ""


def months_between(year: int, month: int, d: date) -> int:
    """Whole months from (year, month) to the month of d."""
    return (d.year - year) * 12 + d.month - month


# ---------------------------------------------------------------- tables
MIN_HEADER_MATCHES = 4  # a row is the header when at least this many cells map to known columns


def text_column(data: list[list], candidates: list[int]) -> int | None:
    """Among unmapped columns, the one whose cells are most often long non-class text (station names)."""
    best, best_share = None, 0.0
    for j in candidates:
        cells = [r[j] for r in data if j < len(r) and r[j]]
        if not cells:
            continue
        texty = [c for c in cells if len(letters(c)) >= 5 and not use_class_letter(c)]
        share = len(texty) / len(data)
        if share > best_share:
            best, best_share = j, share
    return best if best_share >= 0.5 else None


def table_rows(pdf: pdfplumber.PDF) -> tuple[list[dict], list[dict]]:
    """Rows as {canonical: raw cell} from pdfplumber tables, plus the header-mapping audit."""
    rows, audit, mapping = [], [], None
    for pno, page in enumerate(pdf.pages):
        for table in page.extract_tables():
            start = 0
            for i, row in enumerate(table[:8]):
                mapped = [canonical_column(c) for c in row]
                if sum(1 for canon, _ in mapped if canon) < MIN_HEADER_MATCHES:
                    continue
                mapping = {}
                for j, (cell, (canon, how)) in enumerate(zip(row, mapped)):
                    audit.append({"page": pno + 1, "col": j, "raw_header": re.sub(r"\s+", " ", cell or ""),
                                  "canonical": canon, "method": how})
                    if canon and canon not in mapping.values():
                        mapping[j] = canon
                if "station_name" not in mapping.values():
                    j = text_column(table[i + 1:], [k for k in range(len(row)) if k not in mapping])
                    if j is not None:
                        mapping[j] = "station_name"
                        audit.append({"page": pno + 1, "col": j, "raw_header": re.sub(r"\s+", " ", row[j] or ""),
                                      "canonical": "station_name", "method": "fallback: mostly-text column"})
                start = i + 1
                break
            if mapping is None:
                continue
            for row in table[start:]:
                rec = {canon: row[j] for j, canon in mapping.items() if j < len(row)}
                for part in split_merged(rec):
                    name = (part.get("station_name") or "").strip()
                    if re.search(r"monitoring|location", name, flags=re.I):
                        continue
                    if not any(parse_value(part.get(c))[1] in ("", "BDL", "<", ">") and
                               (not math.isnan(parse_value(part.get(c))[0]) or parse_value(part.get(c))[1])
                               for c in VALUE_COLUMNS if c in part):
                        continue  # legend or note rows carry no measurement
                    if not name and not part.get("_merged"):
                        continue
                    part["_page"] = pno + 1
                    rows.append(part)
    return rows, audit


def split_merged(rec: dict) -> list[dict]:
    """Split a row that pdfplumber merged from k stations (every value cell has k lines)."""
    counts = [len(str(rec[c]).strip().split("\n")) for c in VALUE_COLUMNS if rec.get(c) and str(rec[c]).strip()]
    if not counts or max(counts) == 1:
        return [rec]
    k = Counter(counts).most_common(1)[0][0]
    if k == 1 or sum(c == k for c in counts) < 0.8 * len(counts):
        return [rec]  # not a clean merge: keep as is (values stay unparsed and flagged)
    parts = [{"_merged": f"split 1 row into {k}"} for _ in range(k)]
    for key, value in rec.items():
        lines = str(value).strip().split("\n") if value is not None else [None]
        for i, p in enumerate(parts):
            if len(lines) == k:
                p[key] = lines[i]
            elif key in VALUE_COLUMNS or key in ("stn_code", "sampling_month"):
                p[key] = None
            elif key == "station_name":
                p[key] = None  # names wrap over a different number of lines: cannot be split safely
                p["_merged"] += "; station name not splittable"
            else:
                p[key] = value
    return parts


def parse_words(pdf: pdfplumber.PDF) -> tuple[list[dict], list[dict]]:
    """Fallback for a PDF without ruled tables: rebuild rows from word positions.

    Each record line starts with a token like '4530Aug' (STN code + month). Header words
    on page 1 are clustered by x into columns; every word inside a record's vertical band
    is assigned to the nearest header column by x and joined top to bottom, so values
    wrapped over two lines (e.g. '0.2' / '(BDL)') are put back together.
    """
    anchor = re.compile(r"^(\d{4})([A-Z][a-z]{2})$")
    page0 = pdf.pages[0]
    words0 = page0.extract_words()
    first_anchor_top = min(w["top"] for w in words0 if anchor.match(w["text"]))
    # The header ends at its last line of units; words below it belong to the first record.
    header_bottom = max(w["top"] for w in words0 if w["top"] < first_anchor_top
                        and re.search(r"\(mg/L\)|mho/cm\)|100m?l\)", w["text"]))
    x_of: dict[str, float] = {}
    x1_of: dict[str, float] = {}
    for w in words0:  # left-most occurrence ("Dissolved" heads both DO and TDS)
        if w["top"] <= header_bottom + 1:
            if w["x0"] < x_of.get(w["text"], float("inf")):
                x_of[w["text"]], x1_of[w["text"]] = w["x0"], w["x1"]
    # Names start right after the sampling-month column (they are wider than the "Name" header word).
    name_x0, use_x0, do_x0 = x1_of["Month"] + 1, x_of["Use"], x_of["Dissolved"]
    header = sorted([w for w in words0 if w["top"] <= header_bottom + 1 and w["x0"] >= do_x0 - 1],
                    key=lambda w: (w["x0"] + w["x1"]) / 2)
    # Cluster header words into columns by x-centre gaps.
    cols, current = [], [header[0]]
    for w in header[1:]:
        prev = current[-1]
        if (w["x0"] + w["x1"]) / 2 - (prev["x0"] + prev["x1"]) / 2 > 9:
            cols.append(current)
            current = [w]
        else:
            current.append(w)
    cols.append(current)
    centres, labels, audit = [], [], []
    for c in cols:
        text = " ".join(w["text"] for w in sorted(c, key=lambda w: w["top"]))
        centres.append(float(np.mean([(w["x0"] + w["x1"]) / 2 for w in c])))
        labels.append(text)
    canon = []
    for j, text in enumerate(labels):
        name, how = canonical_column(text)
        canon.append(name)
        audit.append({"page": 1, "col": j, "raw_header": text, "canonical": name, "method": f"words-{how}"})

    rows = []
    for pno, page in enumerate(pdf.pages):
        words = page.extract_words()
        anchors = sorted([w for w in words if anchor.match(w["text"])], key=lambda w: w["top"])
        for k, a in enumerate(anchors):
            top = (anchors[k - 1]["top"] + a["top"]) / 2 if k else a["top"] - 30
            bottom = (a["top"] + anchors[k + 1]["top"]) / 2 if k + 1 < len(anchors) else a["top"] + 30
            band = [w for w in words if top <= w["top"] < bottom and w is not a
                    and not (pno == 0 and w["top"] <= header_bottom + 1)]
            name_words, class_words, cells = [], [], {}
            for w in band:
                xc = (w["x0"] + w["x1"]) / 2
                if name_x0 - 2 <= w["x0"] < use_x0 - 2:
                    name_words.append(w)
                elif use_x0 - 2 <= w["x0"] < do_x0 - 2:
                    class_words.append(w)
                elif w["x0"] >= do_x0 - 2:
                    cells.setdefault(int(np.argmin([abs(xc - c) for c in centres])), []).append(w)
            m = anchor.match(a["text"])
            rec = {"stn_code": m.group(1), "sampling_month": m.group(2), "_page": pno + 1}
            order = lambda ws: sorted(ws, key=lambda w: (round(w["top"]), w["x0"]))  # noqa: E731
            rec["station_name"] = " ".join(w["text"] for w in order(name_words))
            rec["use_class"] = " ".join(w["text"] for w in order(class_words))
            for j, ws in cells.items():
                if canon[j] is not None:
                    rec[canon[j]] = "".join(w["text"] for w in order(ws))
            rows.append(rec)
    return rows, audit


# ---------------------------------------------------------------- tidy
def tidy(rows: list[dict]) -> pd.DataFrame:
    """Cell strings -> typed columns with BDL / censoring flags."""
    out = []
    for r in rows:
        rec = {"stn_code": re.sub(r"\D", "", r.get("stn_code") or "") or None,
               "sampling_month_raw": (r.get("sampling_month") or "").replace("\n", " ").strip() or None,
               "station_name": re.sub(r"\s+", " ", r.get("station_name") or "").strip(),
               "use_class": use_class_letter(r.get("use_class")),
               "page": r.get("_page"), "row_note": r.get("_merged")}
        lat, lon = clean_coordinate(r.get("latitude")), clean_coordinate(r.get("longitude"))
        lat, lon, swapped = fix_lat_lon(lat, lon)
        rec.update(latitude=lat, longitude=lon, latlon_swapped_fixed=swapped,
                   coord_raw=None if r.get("latitude") is None else f"{r.get('latitude')} | {r.get('longitude')}")
        for c in VALUE_COLUMNS:
            v, flag, lim = parse_value(r.get(c)) if c in r else (math.nan, "absent", math.nan)
            rec[c], rec[f"{c}_flag"], rec[f"{c}_limit"] = v, flag, lim
        out.append(rec)
    return pd.DataFrame(out)


def content_hash(df: pd.DataFrame) -> str:
    """Order-independent hash of station names and core measurements."""
    core = df[["station_name", "do_mg_l", "bod_mg_l", "ph", "conductivity_umho_cm"]].copy()
    core["station_name"] = core["station_name"].map(letters)
    lines = sorted(core.map(lambda v: "" if pd.isna(v) else str(v)).agg("|".join, axis=1))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def main() -> None:
    """Parse all PDFs, resolve dates, detect duplicates, write tidy outputs."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    reports, frames, audits = [], {}, []
    for f in sorted(RAW.glob("*.pdf")):
        with pdfplumber.open(f) as pdf:
            title = re.sub(r"\s+", " ", title_text(pdf))
            t_month, t_year = title_month_year(title)
            meta_date, meta_key = pdf_date(pdf)
            n_tables = sum(len(p.extract_tables()) for p in pdf.pages)
            if n_tables:
                rows, audit = table_rows(pdf)
                method = "pdfplumber tables"
            else:
                rows, audit = parse_words(pdf)
                method = "word positions (no tables in PDF)"
        df = tidy(rows)
        for a in audit:
            a["file"] = f.name
        audits += audit
        sampling_mode = mode_or_none([sampling_month_number(s) for s in df["sampling_month_raw"]]) if len(df) else None
        month = t_month or sampling_mode
        reports.append({
            "file": f.name, "title": title[:160], "title_month": t_month, "title_year": t_year,
            "sampling_month_mode": sampling_mode, "report_month": month,
            "month_source": "title" if t_month else ("sampling-month column" if sampling_mode else "unknown"),
            "pdf_date": meta_date, "pdf_date_field": meta_key, "parse_method": method, "n_rows": len(df),
            "title_mentions_nwmp": bool(re.search(r"NWMP|National\s+water", title, flags=re.I)),
            "title_mentions_rural": bool(re.search(r"Rural", title, flags=re.I)),
        })
        frames[f.name] = df
        log.info("%-44s %-34s rows %3d  title=%s/%s", f.name[:44], method, len(df), t_month, t_year)

    rep = pd.DataFrame(reports)
    # Lag between report month and PDF date in files whose title states the year.
    dated = rep[rep["title_year"].notna() & rep["pdf_date"].notna()].copy()
    dated["lag_months"] = [months_between(int(y), int(m), d) for y, m, d in
                           zip(dated["title_year"], dated["title_month"], dated["pdf_date"])]
    lag_min, lag_max = int(dated["lag_months"].min()), int(dated["lag_months"].max())
    log.info("Report-to-PDF-date lag in %d dated files: %d to %d months", len(dated), lag_min, lag_max)
    if lag_max > MAX_REPORT_LAG_MONTHS:
        raise RuntimeError(f"Observed lag {lag_max} exceeds the bound {MAX_REPORT_LAG_MONTHS}; revisit year inference")

    years, sources = [], []
    for _, r in rep.iterrows():
        if pd.notna(r["title_year"]):
            years.append(int(r["title_year"]))
            sources.append("title")
        elif pd.notna(r["report_month"]) and r["pdf_date"] is not None:
            d = r["pdf_date"]
            cands = [y for y in (d.year - 1, d.year) if lag_min <= months_between(y, int(r["report_month"]), d) <= lag_max]
            if len(cands) == 1:
                years.append(cands[0])
                sources.append(f"inferred: PDF {r['pdf_date_field']} {d.isoformat()} is "
                               f"{months_between(cands[0], int(r['report_month']), d)} months after "
                               f"{cands[0]}-{int(r['report_month']):02d}; all {len(dated)} dated files show a "
                               f"lag of {lag_min}-{lag_max} months")
            else:
                years.append(None)
                sources.append("unknown: PDF date does not fix a single year")
        else:
            years.append(None)
            sources.append("unknown: no title year and no PDF date")
    rep["report_year"], rep["year_source"] = years, sources

    # Duplicates: same report month, and identical content anywhere.
    rep["content_hash"] = [content_hash(frames[f]) if len(frames[f]) else "" for f in rep["file"]]
    rep["duplicate_of"] = None
    rep = rep.sort_values(["report_year", "report_month", "n_rows", "file"], ascending=[True, True, False, True])
    seen_month, seen_hash = {}, {}
    for i, r in rep.iterrows():
        key = (r["report_year"], r["report_month"])
        if r["content_hash"] and r["content_hash"] in seen_hash:
            rep.at[i, "duplicate_of"] = f"{seen_hash[r['content_hash']]} (identical content)"
        elif pd.notna(r["report_year"]) and key in seen_month:
            rep.at[i, "duplicate_of"] = f"{seen_month[key]} (same month, different content: CHECK)"
        else:
            seen_month.setdefault(key, r["file"])
            seen_hash.setdefault(r["content_hash"], r["file"])
    rep["kept"] = rep["duplicate_of"].isna() & rep["report_year"].notna()
    rep.to_csv(OUT / "reports.csv", index=False)
    pd.DataFrame(audits).to_csv(OUT / "column_mapping.csv", index=False)

    long = []
    for _, r in rep[rep["kept"]].iterrows():
        df = frames[r["file"]].copy()
        df.insert(0, "source_file", r["file"])
        df.insert(1, "report_year", int(r["report_year"]))
        df.insert(2, "report_month", int(r["report_month"]))
        df.insert(3, "report_date_source", r["year_source"] if r["year_source"] != "title" else "title")
        long.append(df)
    long = pd.concat(long, ignore_index=True)
    long.to_csv(OUT / "kspcb_long_raw.csv", index=False)
    log.info("Kept %d of %d reports; %d station-rows", int(rep["kept"].sum()), len(rep), len(long))
    print(rep[["file", "report_year", "report_month", "month_source", "year_source", "n_rows", "duplicate_of",
               "kept"]].to_string(index=False))


if __name__ == "__main__":
    main()
