"""Step 05b: KSPCB stations, coordinates, location-first matching to our lakes, summary.

KSPCB data is used ONLY for validation (CLAUDE.md rule 8). Nothing here touches the
satellite results; this step only builds stations, matches and per-lake summaries.

Stations: rows with an STN code are one station per code. Rows without a code
(Jul 2023, Jun-Sep 2026) are linked to a coded station by coordinates (within
LINK_RADIUS_M of the station's 2026 position) or, without coordinates, by a unique
exact normalised name. Coordinates come from the 2026 reports and are validated
(outside the Bengaluru box, > 200 m between months, lat/lon swaps).

Matching (location first, never forced):
  high    point inside a lake polygon (full shoreline, before the 10 m buffer) and the
          station name agrees with that lake's OSM name
  medium  point inside or within NEAR_M of a lake but the name does not confirm it
          (unnamed lake, or a weak name), or within NEAR_M and the name agrees
  low     conflict: the location points to one lake and the name strongly to another;
          or the name points to a lake whose polygon is > NEAR_M away; or names only
          (no coordinates and no STN link). Low matches are listed for manual checking
          and are NOT used in summaries.
  none    no lake within NEAR_M and no name candidate

Run from the project root (after 05_kspcb_extract.py):
    .venv\\Scripts\\python.exe scripts\\05b_kspcb_match.py
Outputs:
    data/kspcb/stations.csv, data/kspcb/kspcb_long.csv, data/kspcb/name_matches.csv,
    outputs/validation/kspcb_matches_map.png, outputs/validation/kspcb_lake_summary.csv,
    outputs/validation/kspcb_provenance.json
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

from kspcb_match import LOW_SCORE, match_lakes, normalise, score  # noqa: E402
from lake_meta import excluded_lakes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KS = ROOT / "data" / "kspcb"
VAL = ROOT / "outputs" / "validation"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
UTM = 32643
LINK_RADIUS_M = 100  # a no-code row within this distance of a coded station is that station
NEAR_M = 150  # sampling point within this distance of a lake edge counts as at the lake
COORD_SPREAD_FLAG_M = 200
BBOX_MARGIN_DEG = 0.03  # Bengaluru box = extent of our 119 lakes widened by this margin
NAME_CONTAIN_MIN = 4
TOKEN_MIN_LEN = 5
TOKEN_SCORE = 0.8
ADDRESS_WORDS = {"bengaluru", "bangalore", "bengalore", "road", "taluka", "east", "west", "north", "south", "layout",
                 "phase", "nagar", "sector", "near", "main", "village", "vill", "stage", "block", "cross"}
COLORS = {"high": "#2a78d6", "medium": "#eda100", "low": "#e87ba4", "none": "#9a9a9a"}

log = logging.getLogger("05b_kspcb_match")


def utm_points(df: pd.DataFrame, lat: str = "latitude", lon: str = "longitude") -> gpd.GeoSeries:
    """Lon/lat columns -> points in EPSG:32643 (NaN coordinates -> empty points)."""
    return gpd.GeoSeries.from_xy(df[lon], df[lat], crs=4326).to_crs(UTM)


def name_variants(station: str | None) -> list[str]:
    """Full name, the part before the first comma or bracket, and any bracketed alias."""
    text = station or ""
    variants = [text, re.split(r"[,(]", text)[0]]
    variants += re.findall(r"\(([^)]*)\)", text)
    return [v for v in dict.fromkeys(v.strip() for v in variants) if v]


def name_agrees(station: str | None, lake_name: str | None) -> bool:
    """Any name variant similar to the OSM name (score >= LOW_SCORE) or containing / contained in it."""
    b = normalise(lake_name or "")
    if not b:
        return False
    for v in name_variants(station):
        a = normalise(v)
        if a and (score(a, b) >= LOW_SCORE or (min(len(a), len(b)) >= NAME_CONTAIN_MIN and (a in b or b in a))):
            return True
    # Word level: one distinctive word of the station name matches the whole OSM name.
    words = {normalise(w) for w in re.split(r"[\s,()\-]+", station or "")}
    words = {w for w in words if len(w) >= TOKEN_MIN_LEN and w not in ADDRESS_WORDS}
    return any(score(w, b) >= TOKEN_SCORE for w in words)


def best_name_match(st: pd.DataFrame, lakes: gpd.GeoDataFrame) -> pd.DataFrame:
    """Name matcher on the primary name and on the bracketed alias; keep the better score per station."""
    primary = st["station_name"].fillna("").map(lambda s: name_variants(s)[1] if len(name_variants(s)) > 1 else s)
    alias = st["station_name"].fillna("").map(lambda s: next(iter(re.findall(r"\(([^)]*)\)", s)), ""))
    a = match_lakes(pd.DataFrame({"kspcb_name": primary}), lakes[["lake_id", "name", "geometry"]])
    b = match_lakes(pd.DataFrame({"kspcb_name": alias}), lakes[["lake_id", "name", "geometry"]])
    pick_b = b["score"].fillna(-1) > a["score"].fillna(-1)
    out = a.where(~pick_b, b)
    out.index = st.index
    return out


def build_stations(L: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Assign station_key to every row; one station table with validated coordinates."""
    L = L.copy()
    L["ym"] = L["report_year"].astype(str) + "-" + L["report_month"].astype(str).str.zfill(2)
    L["norm_name"] = L["station_name"].fillna("").map(normalise)
    L["stn_code"] = L["stn_code"].astype("Int64").astype(str).replace("<NA>", None)
    bad = L["stn_code"].notna() & ~L["stn_code"].fillna("").str.fullmatch(r"\d{4}")
    L.loc[bad, "row_note"] = L.loc[bad, "row_note"].fillna("") + f"; malformed STN code dropped"
    L.loc[bad, "stn_code"] = None  # e.g. '55556689' = two codes merged by the PDF table
    L["station_key"] = np.where(L["stn_code"].notna(), "STN" + L["stn_code"].fillna(""), None)
    L["link_method"] = np.where(L["stn_code"].notna(), "stn_code", None)

    coded = L[L["stn_code"].notna()]
    pos = coded.dropna(subset=["latitude", "longitude"]).groupby("station_key")[["latitude", "longitude"]].median()
    pos_utm = utm_points(pos.reset_index()).set_axis(pos.index)
    names_by_key = coded[coded["norm_name"] != ""].groupby("norm_name")["station_key"].agg(lambda s: set(s))

    for i in L.index[L["station_key"].isna()]:
        r = L.loc[i]
        if pd.notna(r["latitude"]) and pd.notna(r["longitude"]) and len(pos_utm):
            pt = utm_points(L.loc[[i]]).iloc[0]
            d = pos_utm.distance(pt)
            if d.min() <= LINK_RADIUS_M:
                L.at[i, "station_key"] = d.idxmin()
                L.at[i, "link_method"] = f"coords ({d.min():.0f} m)"
                continue
        keys = names_by_key.get(r["norm_name"], set()) if r["norm_name"] else set()
        if len(keys) == 1:
            L.at[i, "station_key"] = next(iter(keys))
            L.at[i, "link_method"] = "exact normalised name"
        else:
            L.at[i, "station_key"] = f"NAME:{r['norm_name'] or 'unnamed'}"
            L.at[i, "link_method"] = "none (own station)" if not keys else f"none (name matches {len(keys)} codes)"

    # Station table.
    lake_bounds = gpd.read_file(LAKES_GPKG, layer="lakes").to_crs(4326).total_bounds
    box = (lake_bounds[0] - BBOX_MARGIN_DEG, lake_bounds[1] - BBOX_MARGIN_DEG,
           lake_bounds[2] + BBOX_MARGIN_DEG, lake_bounds[3] + BBOX_MARGIN_DEG)
    rows = []
    for key, g in L.groupby("station_key"):
        names = g.loc[g["station_name"].notna(), "station_name"]
        xy = g.dropna(subset=["latitude", "longitude"])
        rec = {"station_key": key, "stn_code": g["stn_code"].dropna().iloc[0] if g["stn_code"].notna().any() else None,
               "station_name": names.mode().iloc[0] if len(names) else None,
               "names_seen": " | ".join(names.value_counts().index[:3]),
               "n_months": g["ym"].nunique(), "first_month": g["ym"].min(), "last_month": g["ym"].max(),
               "link_methods": ", ".join(sorted(set(g["link_method"].dropna()))),
               "n_coord_months": xy["ym"].nunique(), "latitude": np.nan, "longitude": np.nan,
               "coord_spread_m": np.nan, "latlon_swapped_fixed_months": int(g["latlon_swapped_fixed"].sum())}
        if len(xy):
            rec["latitude"], rec["longitude"] = xy["latitude"].median(), xy["longitude"].median()
            med = utm_points(pd.DataFrame({"latitude": [rec["latitude"]], "longitude": [rec["longitude"]]})).iloc[0]
            rec["coord_spread_m"] = float(utm_points(xy).distance(med).max())
        rows.append(rec)
    st = pd.DataFrame(rows)
    has = st["latitude"].notna()
    st["flag_outside_bengaluru_box"] = has & ~(st["longitude"].between(box[0], box[2]) & st["latitude"].between(box[1], box[3]))
    st["flag_coords_differ_gt200m"] = st["coord_spread_m"] > COORD_SPREAD_FLAG_M
    st["flag_latlon_swapped"] = st["latlon_swapped_fixed_months"] > 0
    st["flag_no_coords"] = ~has
    st["flag_first_seen_aug2026_or_later"] = st["first_month"] >= "2026-08"
    return L, st.sort_values("station_key").reset_index(drop=True), box


def match_stations(st: pd.DataFrame, lakes: gpd.GeoDataFrame) -> pd.DataFrame:
    """Location-first match of every station to a lake, confirmed by the name matcher."""
    name_only = best_name_match(st, lakes)
    out = []
    pts = utm_points(st)
    for i, r in st.iterrows():
        rec = {"station_key": r["station_key"], "stn_code": r["stn_code"], "station_name": r["station_name"],
               "latitude": r["latitude"], "longitude": r["longitude"], "loc_lake_id": None, "loc_lake_name": None,
               "loc_type": None, "distance_m": np.nan,
               "name_lake_id": name_only.at[i, "lake_id"], "name_lake_name": name_only.at[i, "osm_name"],
               "name_score": name_only.at[i, "score"], "name_confidence": name_only.at[i, "confidence"],
               "name_agrees_with_location": None, "matched_lake_id": None, "confidence": "none", "reason": ""}
        if pd.notna(r["latitude"]):
            pt = pts.iloc[i]
            inside = lakes[lakes.contains(pt)]
            if len(inside):
                lk, rec["loc_type"], rec["distance_m"] = inside.iloc[0], "inside", 0.0
            else:
                d = lakes.distance(pt)
                lk = lakes.loc[d.idxmin()]
                rec["distance_m"] = float(d.min())
                rec["loc_type"] = "near" if d.min() <= NEAR_M else None
            if rec["loc_type"]:
                rec["loc_lake_id"], rec["loc_lake_name"] = lk["lake_id"], lk["name"]
                agrees = name_agrees(r["station_name"], lk["name"])
                rec["name_agrees_with_location"] = agrees
                strong_other = (rec["name_confidence"] in ("high", "medium")
                                and pd.notna(rec["name_lake_id"]) and rec["name_lake_id"] != lk["lake_id"])
                rec["matched_lake_id"] = lk["lake_id"]
                if agrees and rec["loc_type"] == "inside":
                    rec["confidence"], rec["reason"] = "high", "inside the lake polygon and the name agrees"
                elif strong_other and not agrees:
                    rec["confidence"], rec["reason"] = "low", (f"conflict: location -> {lk['lake_id']}, name -> "
                                                               f"{rec['name_lake_id']} ({rec['name_confidence']})")
                elif agrees:
                    rec["confidence"], rec["reason"] = "medium", f"within {rec['distance_m']:.0f} m and the name agrees"
                else:
                    rec["confidence"], rec["reason"] = "medium", (f"{rec['loc_type']} ({rec['distance_m']:.0f} m); "
                                                                  "name does not confirm"
                                                                  + (" (lake unnamed in OSM)" if pd.isna(lk["name"]) else ""))
            elif rec["name_confidence"] in ("high", "medium", "low") and pd.notna(rec["name_lake_id"]):
                rec["matched_lake_id"], rec["confidence"] = rec["name_lake_id"], "low"
                rec["reason"] = f"name -> {rec['name_lake_id']} but the point is {rec['distance_m']:.0f} m from any lake"
            else:
                rec["reason"] = f"no lake within {NEAR_M} m ({rec['distance_m']:.0f} m) and no name candidate"
        elif pd.notna(rec["name_lake_id"]) and rec["name_confidence"] != "none":
            rec["matched_lake_id"], rec["confidence"] = rec["name_lake_id"], "low"
            rec["reason"] = f"name only (no coordinates, no STN link); name confidence {rec['name_confidence']}"
        else:
            rec["reason"] = "no coordinates and no name candidate"
        out.append(rec)
    return pd.DataFrame(out)


def censored_median(values: pd.Series, flags: pd.Series, limits: pd.Series) -> tuple[float, str]:
    """Median with below-detection values ranked lowest and '>' values highest.

    Returns (median, note). If the median position falls on a censored value the
    numeric median is NaN and the note says '<limit' or '>limit'.
    """
    ranked = []
    for v, f, lim in zip(values, flags, limits):
        if f == "BDL" or f == "<":
            ranked.append((-np.inf, f"<{lim:g}" if pd.notna(lim) else "<DL"))
        elif f == ">":
            ranked.append((np.inf, f">{lim:g}"))
        elif pd.notna(v):
            ranked.append((float(v), ""))
    if not ranked:
        return np.nan, "no data"
    ranked.sort(key=lambda t: t[0])
    n = len(ranked)
    mid = [ranked[(n - 1) // 2], ranked[n // 2]]
    if any(np.isinf(m[0]) for m in mid):
        return np.nan, mid[0][1] or mid[1][1]
    n_cens = sum(1 for v, _ in ranked if np.isinf(v))
    return float(np.mean([m[0] for m in mid])), (f"{n_cens} censored of {n}" if n_cens else "")


def summarise(long: pd.DataFrame, matches: pd.DataFrame, excluded: set[str]) -> pd.DataFrame:
    """Per matched lake (high + medium matches only)."""
    good = matches[matches["confidence"].isin(["high", "medium"]) & ~matches["matched_lake_id"].isin(excluded)]
    rows = []
    for lake_id, g in good.groupby("matched_lake_id"):
        samples = long[long["station_key"].isin(g["station_key"])]
        rec = {"lake_id": lake_id, "lake_name": g["loc_lake_name"].dropna().iloc[0] if g["loc_lake_name"].notna().any() else None,
               "match_confidence": "high" if (g["confidence"] == "high").any() else "medium",
               "stations": ", ".join(g["station_key"]), "n_stations": len(g), "n_samples": len(samples),
               "first_month": samples["ym"].min(), "last_month": samples["ym"].max(),
               "n_months": samples["ym"].nunique()}
        for col, label in (("bod_mg_l", "bod_mg_l"), ("fecal_coliform_mpn_100ml", "fecal_coliform_mpn_100ml"),
                           ("ammonical_n_mg_l", "ammonical_n_mg_l")):
            med, note = censored_median(samples[col], samples[f"{col}_flag"], samples[f"{col}_limit"])
            rec[f"median_{label}"], rec[f"median_{label}_note"] = med, note
        cls = samples["use_class"].dropna()
        rec["n_samples_with_class"] = len(cls)
        rec["pct_class_e"] = round(100 * (cls == "E").mean(), 1) if len(cls) else np.nan
        rows.append(rec)
    return pd.DataFrame(rows).sort_values("lake_id")


def plot_map(st: pd.DataFrame, matches: pd.DataFrame, lakes: gpd.GeoDataFrame, box: tuple) -> int:
    """KSPCB points over lake polygons, coloured by match confidence; returns points outside the frame."""
    pts = matches.dropna(subset=["latitude", "longitude"])
    g = gpd.GeoDataFrame(pts, geometry=gpd.points_from_xy(pts["longitude"], pts["latitude"]), crs=4326).to_crs(3857)
    frame = gpd.GeoSeries.from_xy([box[0], box[2]], [box[1], box[3]], crs=4326).to_crs(3857)
    fig, ax = plt.subplots(figsize=(9, 9.5))
    lakes.to_crs(3857).plot(ax=ax, color="#9cc3ec", edgecolor="#2a78d6", linewidth=0.4)
    for conf in ("none", "low", "medium", "high"):
        sub = g[g["confidence"] == conf]
        sub.plot(ax=ax, color=COLORS[conf], markersize=28, edgecolor="#222222", linewidth=0.5, zorder=3)
    ax.set_xlim(frame.x.min(), frame.x.max())
    ax.set_ylim(frame.y.min(), frame.y.max())
    try:
        cx.add_basemap(ax, source=cx.providers.Esri.WorldGrayCanvas, crs="EPSG:3857", attribution=False)
    except Exception as exc:  # noqa: BLE001 - basemap is decoration; the map is valid without it
        log.warning("Basemap unavailable: %s", exc)
    outside = int((~(g.geometry.x.between(frame.x.min(), frame.x.max()) & g.geometry.y.between(frame.y.min(), frame.y.max()))).sum())
    counts = matches.loc[matches["latitude"].notna(), "confidence"].value_counts()
    ax.legend(handles=[Line2D([], [], marker="o", linestyle="", markersize=7, markerfacecolor=COLORS[c],
                              markeredgecolor="#222222", label=f"{c} ({counts.get(c, 0)})")
                       for c in ("high", "medium", "low", "none")]
              + [Line2D([], [], color="#2a78d6", linewidth=3, label="OSM lake (>= 3 ha)")],
              loc="upper right", fontsize=8, title="KSPCB station match", title_fontsize=8, frameon=True)
    ax.set_axis_off()
    ax.set_title("KSPCB sampling points (2026 coordinates) and our lakes, by match confidence", fontsize=11)
    fig.text(0.01, 0.01, f"{outside} stations lie outside this frame (rural lakes, Aug 2026 onward). Stations without "
             "coordinates are not shown. Data: KSPCB via OpenCity/KSPCB; lakes: OSM. Basemap: Esri.", fontsize=7)
    fig.tight_layout()
    fig.savefig(VAL / "kspcb_matches_map.png", dpi=200)
    plt.close(fig)
    return outside


def main() -> None:
    """Stations -> coordinates -> matches -> long table -> map -> summary."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    VAL.mkdir(parents=True, exist_ok=True)
    raw = pd.read_csv(KS / "kspcb_long_raw.csv", dtype={"stn_code": "Int64"})
    long, st, box = build_stations(raw)
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").to_crs(UTM)
    excluded = excluded_lakes()
    matches = match_stations(st, lakes)
    matches["matched_lake_excluded"] = matches["matched_lake_id"].isin(excluded)

    st.to_csv(KS / "stations.csv", index=False)
    long = long.merge(st[["station_key", "latitude", "longitude"]].rename(
        columns={"latitude": "station_latitude", "longitude": "station_longitude"}), on="station_key", how="left")
    long.drop(columns=["norm_name"]).to_csv(KS / "kspcb_long.csv", index=False)
    matches.to_csv(KS / "name_matches.csv", index=False)
    outside = plot_map(st, matches, lakes, box)
    summary = summarise(long, matches, excluded)
    summary.to_csv(VAL / "kspcb_lake_summary.csv", index=False)

    months = sorted(long["ym"].unique())
    expected = pd.period_range(months[0], months[-1], freq="M").strftime("%Y-%m").tolist()
    report = {
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "months_covered": [months[0], months[-1]], "n_months": len(months),
        "missing_months": [m for m in expected if m not in months],
        "n_rows": len(long), "n_stations": len(st), "n_stations_with_coords": int(st["latitude"].notna().sum()),
        "station_flags": {c: int(st[c].sum()) for c in st.columns if c.startswith("flag_")},
        "row_links": long["link_method"].str.replace(r" \(\d+ m\)", "", regex=True).value_counts().to_dict(),
        "match_confidence_stations": matches["confidence"].value_counts().to_dict(),
        "lakes_by_best_confidence": matches[matches["matched_lake_id"].notna()].assign(
            rank=lambda d: d["confidence"].map({"high": 0, "medium": 1, "low": 2})).sort_values("rank")
            .drop_duplicates("matched_lake_id")["confidence"].value_counts().to_dict(),
        "lakes_in_summary": len(summary), "map_points_outside_frame": outside,
        "bengaluru_box_deg": [round(b, 4) for b in box],
        "rules": {"link_radius_m": LINK_RADIUS_M, "near_m": NEAR_M, "coord_spread_flag_m": COORD_SPREAD_FLAG_M,
                  "summary_uses": "high + medium matches only; excluded lakes removed",
                  "censored_median": "BDL ranked lowest; if the median falls on a censored value it is reported as <limit"},
        "use_rule": "KSPCB used only for validation (CLAUDE.md rule 8); no comparison with satellite results here",
    }
    (VAL / "kspcb_provenance.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("months_covered", "n_months", "missing_months", "n_rows", "n_stations",
                                             "n_stations_with_coords", "station_flags", "row_links",
                                             "match_confidence_stations", "lakes_by_best_confidence",
                                             "lakes_in_summary", "map_points_outside_frame")}, indent=1))


if __name__ == "__main__":
    main()
