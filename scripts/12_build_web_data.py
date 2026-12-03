"""Build the website data layer: copy and trim everything the site needs into web/public/data/.

Every value comes from a file in outputs/ (a few geometry/reference inputs from data/); nothing is
computed that is not a direct copy, a rounding, a filter, a count or a lookup. Missing values are
written as null (never NaN, never filled). Every JSON file is re-read with a strict parser that
rejects NaN/Infinity, and the total size is checked against the 10 MB budget.

Run: .venv\\Scripts\\python.exe scripts\\12_build_web_data.py
"""
from __future__ import annotations

import json
import math
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DATA = ROOT / "data"
WEB = ROOT / "web" / "public" / "data"
BUDGET_BYTES = 10 * 1024 * 1024
UTM = "EPSG:32643"

manifest: list[dict] = []


# ---------------------------------------------------------------- helpers
def clean(o):
    """Recursively turn NaN/inf/numpy scalars into JSON-safe values (NaN -> None)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if o is pd.NaT:
        return None
    return o


def rnd(v, nd=3):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)


def write_json(name: str, obj, sources: list[str], description: str):
    path = WEB / name
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(clean(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text(text, encoding="utf-8")
    manifest.append({"file": name, "bytes": path.stat().st_size, "sources": sources, "description": description})


def copy_file(src: Path, name: str, description: str):
    dst = WEB / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    manifest.append({"file": name, "bytes": dst.stat().st_size,
                     "sources": [str(src.relative_to(ROOT)).replace("\\", "/")], "description": description})


def round_coords(geom, nd=5):
    if isinstance(geom, (list, tuple)):
        if geom and isinstance(geom[0], (int, float)):
            return [round(geom[0], nd), round(geom[1], nd)]
        return [round_coords(g, nd) for g in geom]
    return geom


def stat(value, source: str, note: str | None = None):
    d = {"value": clean(value), "source": source}
    if note:
        d["note"] = note
    return d


def strict_parse(path: Path):
    def bad(c):
        raise ValueError(f"{path.name}: non-JSON constant {c}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=bad)


# ---------------------------------------------------------------- inputs
lakes_geo = json.loads((OUT / "web" / "lakes.geojson").read_text(encoding="utf-8"))
classes = pd.read_csv(OUT / "classification" / "lake_classes.csv")
scores = pd.read_csv(OUT / "score" / "dry_season_wetness_scores.csv")
rq5 = pd.read_csv(OUT / "catchments" / "rq5_lakes.csv")
large_d = pd.read_csv(OUT / "catchments" / "rq5_posthoc_large_plant_distances.csv")
events = pd.read_csv(OUT / "switches" / "switch_events.csv")
kspcb = pd.read_csv(OUT / "validation" / "kspcb_lake_summary.csv")
embedding = json.loads((OUT / "web" / "lake_embedding.json").read_text(encoding="utf-8"))
flags = pd.read_csv(DATA / "lake_flags.csv")
labels = pd.read_csv(DATA / "labels.csv")

name_to_id = dict(zip(classes["name"], classes["lake_id"]))

# ---------------------------------------------------------------- large plants (post-hoc RQ5 subset)
plants = gpd.read_file(DATA / "catchments" / "osm_wastewater_plants.gpkg").to_crs(UTM)
plants["footprint_ha"] = plants.geometry.area / 10_000
large = plants[(plants.geom_type.isin(["Polygon", "MultiPolygon"])) & (plants["footprint_ha"] >= 0.5)].copy()
posthoc_meta = json.loads((OUT / "catchments" / "rq5_posthoc_large_plants.json").read_text(encoding="utf-8"))
assert len(large) == posthoc_meta["n_plants_footprint_ge_0p5ha"], (len(large), posthoc_meta["n_plants_footprint_ge_0p5ha"])
large["plant_id"] = [f"P{i:03d}" for i in range(1, len(large) + 1)]

lakes_utm = gpd.read_file(DATA / "lakes.gpkg", layer="lakes").to_crs(UTM)
lake_geom = dict(zip(lakes_utm["lake_id"], lakes_utm.geometry))
nearest_plant = {}
for lid, g in lake_geom.items():
    d = large.geometry.distance(g)
    i = d.idxmin()
    nearest_plant[lid] = (large.at[i, "plant_id"], large.at[i, "name"] if isinstance(large.at[i, "name"], str) else None,
                          float(d.min()) / 1000)

# cross-check our nearest distance against the RQ5 output (same geometry, same CRS)
chk = large_d.set_index("lake_id")["nearest_large_stp_km"]
diffs = [abs(nearest_plant[l][2] - chk[l]) for l in chk.index if l in nearest_plant]
assert max(diffs) < 0.005, f"nearest large plant distance differs from rq5 output by {max(diffs):.4f} km"

pts = large.copy()
pts["geometry"] = pts.geometry.representative_point()
pts = pts.to_crs("EPSG:4326")
plants_fc = {"type": "FeatureCollection", "features": []}
for r in pts.itertuples():
    plants_fc["features"].append({"type": "Feature",
                                  "properties": {"id": r.plant_id, "name": r.name if isinstance(r.name, str) else None,
                                                 "operator": r.operator if isinstance(r.operator, str) else None,
                                                 "footprint_ha": rnd(r.footprint_ha, 2)},
                                  "geometry": {"type": "Point", "coordinates": round_coords([r.geometry.x, r.geometry.y])}})
write_json("plants_large.geojson", plants_fc,
           ["data/catchments/osm_wastewater_plants.gpkg", "outputs/catchments/rq5_posthoc_large_plants.json"],
           "POST-HOC RQ5 subset: OSM man_made=wastewater_plant polygons with footprint >= 0.5 ha (area in EPSG:32643), as points")

# ---------------------------------------------------------------- lakes
sc = scores.set_index("lake_id")
rq = rq5.set_index("lake_id")
ks_ids = set(kspcb["lake_id"])
emb = embedding["lakes"]
ref_label = {name_to_id.get(r.lake_name): r.label for r in labels.itertuples()}
ev_changed = events[events["class_changed"] == True].groupby("lake_id").size()

feats = []
for f in lakes_geo["features"]:
    p = f["properties"]
    lid = p["lake_id"]
    excluded = p["final_class"] == "not a lake (excluded)"
    q = {
        "id": lid, "name": p["name"] or f"Unnamed lake {lid}", "osm_name": p["name"], "area_ha": rnd(p["area_ha"], 1), "ref": p.get("ref_lake"),
        "label": ref_label.get(lid),
        "excluded": excluded,
        "final_class": None if excluded else p["final_class"],
        "confidence": None if excluded else p["confidence"],
        "current_class": None if excluded else p["current_class"],
        "current_confidence": p["current_class_confidence"],
        "n_switches": p["n_switches"],
        "n_class_switches": int(ev_changed.get(lid, 0)),
        "ls_water": rnd(p["ls_water"]), "ls_wet_green": rnd(p["ls_wet_green"]),
        "ls_dry_green": rnd(p["ls_dry_green"]), "ls_bare": rnd(p["ls_bare"]),
        "s1_dry_water": rnd(p["s1_dry_water"]), "s1_wet_water": rnd(p["s1_wet_water"]),
        "score": None, "score_lo": None, "score_hi": None, "score_rank": None, "score_n_years": None,
        "rain_slope_per_100mm": None,
        "downstream": None, "n_upstream_direct": None, "n_upstream_total": None,
        "catchment_total_km2": None, "built_share_total": None, "tiny_catchment": None,
        "nearest_large_plant": None, "nearest_large_plant_name": None, "nearest_large_plant_km": None,
        "kspcb": lid in ks_ids,
        "cnn_type": emb.get(lid, {}).get("cnn_type"),
    }
    if lid in flags["lake_id"].values:
        q["excluded_reason"] = flags.set_index("lake_id").at[lid, "reason"]
    if lid in sc.index:
        s = sc.loc[lid]
        q.update(score=rnd(s["score"]), score_lo=rnd(s["score_lo"]), score_hi=rnd(s["score_hi"]),
                 score_rank=None if pd.isna(s["rank"]) else int(s["rank"]), score_n_years=int(s["n_years"]),
                 rain_slope_per_100mm=rnd(s["slope_per_100mm"], 4))
        if q["score"] is None:
            q["score_rank"] = None
    if lid in rq.index:
        r = rq.loc[lid]
        q.update(downstream=None if pd.isna(r["downstream_lake_id"]) else r["downstream_lake_id"],
                 n_upstream_direct=int(r["n_upstream_direct"]), n_upstream_total=int(r["n_upstream_total"]),
                 catchment_total_km2=rnd(r["total_area_km2"], 2), built_share_total=rnd(r["built_share_total"]),
                 tiny_catchment=bool(r["flag_tiny_catchment"]))
    if lid in nearest_plant and not excluded:
        pid, pname, km = nearest_plant[lid]
        q.update(nearest_large_plant=pid, nearest_large_plant_name=pname, nearest_large_plant_km=rnd(km, 3))
    feats.append({"type": "Feature", "properties": q, "geometry": {"type": f["geometry"]["type"],
                                                                   "coordinates": round_coords(f["geometry"]["coordinates"])}})
write_json("lakes.geojson", {"type": "FeatureCollection", "features": feats},
           ["outputs/web/lakes.geojson", "outputs/score/dry_season_wetness_scores.csv", "outputs/catchments/rq5_lakes.csv",
            "outputs/switches/switch_events.csv", "outputs/validation/kspcb_lake_summary.csv",
            "outputs/web/lake_embedding.json", "data/labels.csv", "data/lake_flags.csv"],
           "119 OSM water bodies (117 lakes + 2 excluded non-lakes), EPSG:4326, with class, confidence, score, chain and plant lookups")

# ---------------------------------------------------------------- monthly series (columnar)
ms = json.loads((OUT / "web" / "monthly_series.json").read_text(encoding="utf-8"))["lakes"]
months = ms["L001"]["month"]
series = {}
for lid, d in ms.items():
    assert d["month"] == months, lid
    ok = d["s2_ok"]
    series[lid] = {
        "s1": [rnd(v) for v in d["s1_water_frac"]],
        "rain": [rnd(v, 1) for v in d["rain_mm"]],
        "s2": [rnd(v) if o else None for v, o in zip(d["s2_water_frac"], ok)],
        "ndvi": [rnd(v) if o else None for v, o in zip(d["s2_ndvi_mean"], ok)],
        "iv": [1 if v else 0 for v in d["intervention_month"]],
    }
write_json("series.json", {"months": months, "fields": {
    "s1": "Sentinel-1 water fraction (VV < -15 dB)", "rain": "CHIRPS monthly rain at the lake, mm",
    "s2": "Sentinel-2 MNDWI water fraction (null where S2 valid < 60 %)", "ndvi": "Sentinel-2 mean NDVI (same mask)",
    "iv": "1 = month inside a documented intervention"}, "lakes": series},
    ["outputs/web/monthly_series.json"], "Monthly per-lake series Jan 2017 - Oct 2026, columnar, rounded")

# ---------------------------------------------------------------- periods + switch events
lp = json.loads((OUT / "web" / "lake_periods.json").read_text(encoding="utf-8"))  # contains a bare NaN; cleaned below
periods = {}
for lid, d in lp["lakes"].items():
    periods[lid] = {"current_class": clean(d.get("current_class")), "periods": [
        {"start": x["start"], "end": x["end"], "class": clean(x.get("class")), "confidence": clean(x.get("confidence")),
         "mean_s1_water": rnd(x.get("mean_s1_water")), "intervention": bool(x.get("intervention"))}
        for x in d["periods"]], "events": []}
for r in events.itertuples():
    periods.setdefault(r.lake_id, {"current_class": None, "periods": [], "events": []})["events"].append({
        "date": r.date, "from": clean(r.from_class), "to": clean(r.to_class), "class_changed": bool(r.class_changed),
        "methods": r.methods_agreeing, "dates_by_method": r.dates_by_method,
        "s1_12mo_before": rnd(r.s1_water_12mo_before), "s1_12mo_after": rnd(r.s1_water_12mo_after),
        "documented_within_3mo": bool(r.documented_event_within_3mo)})
write_json("periods.json", {"description": lp["description"],
                            "s1_12mo_note": "s1_12mo_before/after = mean Sentinel-1 water fraction over the 12 months before / after the switch",
                            "lakes": periods},
           ["outputs/web/lake_periods.json", "outputs/switches/switch_events.csv"],
           "Class periods between agreed switches, and every agreed switch event (NaN in source written as null)")

# ---------------------------------------------------------------- Landsat dry-season shares
ly = pd.read_csv(OUT / "landsat_dry_season_yearly.csv")
landsat = {}
for lid, g in ly.groupby("lake_id"):
    landsat[lid] = [{"year": int(r.year), "water": rnd(r.water_frac), "wet_green": rnd(r.wet_green_frac),
                     "dry_green": rnd(r.dry_green_frac), "bare": rnd(r.bare_frac), "ok_months": int(r.ok_months),
                     "usable": bool(r.usable), "intervention": bool(r.intervention)} for r in g.sort_values("year").itertuples()]
write_json("landsat.json", {"description": "Landsat 8/9 Jan-Apr shares of lake pixels: water (MNDWI > 0), wet green and dry green "
                            "(NDVI > 0.3 split at NDMI 0.34), bare; months under 60 % valid skipped",
                            "caveat": "Green means NDVI > 0.3. NDVI alone cannot separate floating weeds from grass on a dry bed; "
                                      "the wet/dry split at NDMI 0.34 was tuned on Bellandur and Varthur.",
                            "lakes": landsat},
           ["outputs/landsat_dry_season_yearly.csv", "outputs/landsat_ndmi_threshold.json"], "Dry-season (Jan-Apr) surface shares per lake and year")

# ---------------------------------------------------------------- interventions + documented events
iv = pd.read_csv(DATA / "interventions.csv")
de = pd.read_csv(DATA / "documented_events.csv")
it = pd.read_csv(OUT / "switches" / "independent_test.csv")
mv = pd.read_csv(OUT / "switches" / "method_validation.csv")


def urls(s):
    return [u.strip() for u in str(s).split(";") if u.strip().startswith("http")]


agreed_label = [m for m in it["method_setting"].unique() if m.lower().startswith("agreed")]
assert len(agreed_label) == 1, it["method_setting"].unique()
it_ag = it[it["method_setting"] == agreed_label[0]]
ev_json = {
    "interventions": [{"lake_id": name_to_id.get(r.lake_name), "lake_name": r.lake_name, "start": r.start[:7],
                       "end": None if pd.isna(r.end) else r.end[:7], "type": r.type, "urls": urls(r.source_url),
                       "end_source": clean(r.end_source)} for r in iv.itertuples()],
    "documented_events": [],
    "independent_test_setting": agreed_label[0],
}
for r in de.itertuples():
    lid = name_to_id.get(r.lake_name)
    t = it_ag[(it_ag["lake_name"] == r.lake_name) & (it_ag["date"] == str(r.date))]
    ev_json["documented_events"].append({
        "lake_id": lid, "lake_name": r.lake_name, "event": r.event, "date": str(r.date), "precision": r.date_precision,
        "urls": urls(r.source_url), "date_note": clean(r.date_note),
        "detected": bool(t["detected"].iloc[0]) if len(t) else None,
        "lag_months": rnd(t["nearest_lag_months"].iloc[0], 0) if len(t) else None,
        "window_months": int(t["window_months"].iloc[0]) if len(t) else None})
write_json("events.json", ev_json, ["data/interventions.csv", "data/documented_events.csv", "outputs/switches/independent_test.csv"],
           "Documented interventions and independent test events with news source URLs and detection result (agreed method)")

# ---------------------------------------------------------------- KSPCB (validation only)
nm = pd.read_csv(DATA / "kspcb" / "name_matches.csv")
st = pd.read_csv(DATA / "kspcb" / "stations.csv")
kl = {}
for r in kspcb.itertuples():
    kl[r.lake_id] = {"lake_name": r.lake_name, "match_confidence": r.match_confidence, "stations": r.stations,
                     "n_stations": int(r.n_stations), "n_samples": int(r.n_samples), "first_month": r.first_month,
                     "last_month": r.last_month, "n_months": int(r.n_months),
                     "median_bod_mg_l": rnd(r.median_bod_mg_l, 2), "median_bod_note": clean(r.median_bod_mg_l_note),
                     "median_fecal_coliform_mpn_100ml": rnd(r.median_fecal_coliform_mpn_100ml, 0),
                     "median_fecal_coliform_note": clean(r.median_fecal_coliform_mpn_100ml_note),
                     "median_ammonical_n_mg_l": rnd(r.median_ammonical_n_mg_l, 3),
                     "median_ammonical_n_note": clean(r.median_ammonical_n_mg_l_note),
                     "pct_class_e": rnd(r.pct_class_e, 1)}
write_json("kspcb.json", {"label": "Measured by KSPCB",
                          "note": "KSPCB monthly lake water-quality reports (OpenCity), Jul 2023 - Oct 2026. Used only to check results, "
                                  "never to set thresholds, features, classes or labels. High and medium station-lake matches only.",
                          "lakes": kl},
           ["outputs/validation/kspcb_lake_summary.csv"], "KSPCB medians for the 81 high/medium-matched lakes (validation only)")

stm = st.merge(nm[["station_key", "matched_lake_id", "confidence"]], on="station_key", how="left")
stm = stm[stm["latitude"].notna() & (stm["flag_outside_bengaluru_box"] == False)]
st_fc = {"type": "FeatureCollection", "features": []}
for r in stm.itertuples():
    used = isinstance(r.confidence, str) and r.confidence in ("high", "medium")
    st_fc["features"].append({"type": "Feature", "properties": {
        "key": r.station_key, "code": clean(r.stn_code), "name": r.station_name,
        "lake_id": r.matched_lake_id if used else None, "match": r.confidence if isinstance(r.confidence, str) else "none",
        "used": used, "n_months": int(r.n_months)},
        "geometry": {"type": "Point", "coordinates": round_coords([r.longitude, r.latitude])}})
write_json("kspcb_stations.geojson", st_fc, ["data/kspcb/stations.csv", "data/kspcb/name_matches.csv"],
           "KSPCB stations with coordinates inside the Bengaluru box; 'used' = high/medium match (validation only)")

h1r = pd.read_csv(OUT / "validation" / "h1_results.csv")
h1u = pd.read_csv(OUT / "validation" / "h1_units.csv")
write_json("kspcb_h1.json", {
    "label": "Measured by KSPCB", "hypothesis": "H1 (frozen 2026-12-03): lakes with persistent water have higher median "
    "ammonical-N and fecal coliform than low water / dry vegetated bed lakes in the same period. One-sided Mann-Whitney U.",
    "results": [{k: clean(v) for k, v in row.items()} for row in h1r.to_dict("records")],
    "units": [{"lake_id": r.lake_id, "group": r.group, "n_samples": int(r.n_samples),
               "ammonical_n_mg_l": rnd(r.ammonical_n_mg_l, 3), "ammonical_n_note": clean(r.ammonical_n_mg_l_note),
               "fecal_coliform_mpn_100ml": rnd(r.fecal_coliform_mpn_100ml, 0),
               "fecal_coliform_note": clean(r.fecal_coliform_mpn_100ml_note)} for r in h1u.itertuples()]},
    ["outputs/validation/h1_results.csv", "outputs/validation/h1_units.csv"], "Frozen H1 test results and lake-period units")

# ---------------------------------------------------------------- catchments, chains, embedding
for src, name, desc, keep in [
    (OUT / "web" / "catchments.geojson", "catchments.geojson", "Incremental catchments from the GLO-30 surface model (exploratory)", None),
    (OUT / "web" / "lake_chains.geojson", "chains.geojson", "Straight links from each lake to the next lake downstream (D8 trace)", None)]:
    g = json.loads(src.read_text(encoding="utf-8"))
    for f in g["features"]:
        f["geometry"]["coordinates"] = round_coords(f["geometry"]["coordinates"])
        f["properties"] = {k: (rnd(v, 3) if isinstance(v, float) else v) for k, v in f["properties"].items()}
    write_json(name, g, [str(src.relative_to(ROOT)).replace("\\", "/")], desc)

write_json("embedding.json", embedding, ["outputs/web/lake_embedding.json"],
           "POST-HOC CNN autoencoder version A (no rain): latent position, type and similar lakes, with caveat")

# ---------------------------------------------------------------- city outline (Nominatim cache)
city = None
for fp in (DATA / "osm_cache").glob("*.json"):
    d = json.loads(fp.read_text(encoding="utf-8"))
    if isinstance(d, list) and d and isinstance(d[0], dict) and "geojson" in d[0]:
        city = d[0]
        city_src = fp
        break
assert city is not None, "Nominatim city boundary not found in data/osm_cache"
write_json("city.geojson", {"type": "FeatureCollection", "features": [{"type": "Feature",
           "properties": {"name": city.get("display_name"), "osm_id": city.get("osm_id")},
           "geometry": {"type": city["geojson"]["type"], "coordinates": round_coords(city["geojson"]["coordinates"], 4)}}]},
           [str(city_src.relative_to(ROOT)).replace("\\", "/")], "OSM city boundary (Nominatim), for the map outline")

# ---------------------------------------------------------------- Landsat scenes (story section 3)
prov = json.loads((OUT / "figures" / "data" / "landsat_thumbnails_provenance.json").read_text(encoding="utf-8"))
scenes = []
for s in prov["scenes"]:
    tif = ROOT / s["file"].replace("\\", "/")
    with rasterio.open(tif) as r:
        arr = np.moveaxis(r.read(), 0, -1)
        tr = r.transform
    scale = 4
    img = Image.fromarray(arr).resize((arr.shape[1] * scale, arr.shape[0] * scale), Image.NEAREST)
    out_name = f"scenes/{Path(s['file'].replace(chr(92), '/')).stem}.png"
    (WEB / "scenes").mkdir(parents=True, exist_ok=True)
    img.save(WEB / out_name, optimize=True)
    # lake outline in image pixel coordinates (same EPSG:32643 grid)
    geom = lake_geom[s["lake_id"]]
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    rings = []
    for pg in polys:
        for ring in [pg.exterior, *pg.interiors]:
            rings.append([[round((x - tr.c) / tr.a * scale, 1), round((y - tr.f) / tr.e * scale, 1)] for x, y in ring.coords])
    yrow = ly[(ly["lake_id"] == s["lake_id"]) & (ly["year"] == int(s["month"][:4]))]
    shares = None
    if len(yrow):
        r0 = yrow.iloc[0]
        shares = {"water": rnd(r0.water_frac), "wet_green": rnd(r0.wet_green_frac), "dry_green": rnd(r0.dry_green_frac),
                  "bare": rnd(r0.bare_frac), "year": int(r0.year)}
    scenes.append({"lake_id": s["lake_id"], "lake": s["lake"], "month": s["month"], "scene_id": s["scene_id"],
                   "scene_date": s["scene_date"], "file": out_name, "width": img.width, "height": img.height,
                   "pixel_m": 30 / scale * scale, "outline": rings, "jan_apr_shares": shares})
    manifest.append({"file": out_name, "bytes": (WEB / out_name).stat().st_size,
                     "sources": [s["file"].replace("\\", "/")], "description": f"Landsat true colour {s['lake']} {s['scene_date']}, 4x nearest upscale"})
write_json("scenes.json", {"visualisation": prov["visualisation"], "note": "Landsat 8/9 C2 L2 true colour, 30 m pixels shown "
                           "enlarged without smoothing. Shares are the Jan-Apr means for that year, not this single scene.",
                           "scenes": scenes},
           ["outputs/figures/data/landsat_thumbnails_provenance.json", "outputs/landsat_dry_season_yearly.csv", "data/lakes.gpkg"],
           "Landsat scenes used in F2 with lake outlines in pixel coordinates")

# ---------------------------------------------------------------- headline numbers (story + methods)
fcc = pd.read_csv(OUT / "classification" / "final_class_counts.csv").set_index("final_class")
run_meta = json.loads((OUT / "classification" / "run_meta.json").read_text(encoding="utf-8"))
score_prov = json.loads((OUT / "score" / "score_provenance.json").read_text(encoding="utf-8"))
lyrs = pd.read_csv(OUT / "score" / "dry_season_wetness_lake_years.csv")
comp = pd.read_csv(OUT / "cnn_posthoc" / "comparison.csv")
kw = pd.read_csv(OUT / "catchments" / "rq5_kruskal.csv")
ph = pd.read_csv(OUT / "catchments" / "rq5_posthoc_large_plants.csv")
acc = pd.read_csv(OUT / "validation" / "kspcb_pairing_accounting.csv").set_index("step")["rows"]
reports = pd.read_csv(DATA / "kspcb" / "reports.csv")
expl = pd.read_csv(OUT / "validation" / "exploratory_quality_results.csv")

slopes = scores["slope_per_100mm"].dropna()
city_rain = lyrs.groupby("water_year")["rain_monsoon_mm"].mean()
agreed = mv[mv["method_setting"].str.startswith("Agreed")].iloc[0]
lag_bel = int(re.search(r"([+-]\d+) mo", agreed["Bellandur drained 2019-04"]).group(1))
lag_var = int(re.search(r"([+-]\d+) mo", agreed["Varthur drained 2019-08"]).group(1))
nay = events[(events["lake_id"] == "L114")].iloc[0]
ph_all = ph[ph["subset"] == "all lakes"].iloc[0]

det = it_ag.drop_duplicates(["lake_name", "date"])
stats = {
    "n_lakes": stat(int(fcc["total"].sum()), "outputs/classification/final_class_counts.csv"),
    "n_excluded": stat(len(flags), "data/lake_flags.csv"),
    "class_counts": stat({c: {k: int(fcc.at[c, k]) for k in ["total", "high", "moderate", "low"]} for c in fcc.index},
                         "outputs/classification/final_class_counts.csv"),
    "n_persistent": stat(int(fcc.at["persistent open water", "total"] + fcc.at["weed-covered water", "total"]),
                         "outputs/classification/final_class_counts.csv", "persistent open water + weed-covered water"),
    "slope_median": stat(rnd(slopes.median(), 4), "outputs/score/dry_season_wetness_scores.csv", "Theil-Sen slope per 100 mm"),
    "slope_q1": stat(rnd(slopes.quantile(0.25), 4), "outputs/score/dry_season_wetness_scores.csv"),
    "slope_q3": stat(rnd(slopes.quantile(0.75), 4), "outputs/score/dry_season_wetness_scores.csv"),
    "slope_n": stat(int(slopes.size), "outputs/score/dry_season_wetness_scores.csv"),
    "slope_n_beyond_005": stat(int((slopes.abs() > 0.05).sum()), "outputs/score/dry_season_wetness_scores.csv"),
    "rain_min_mm": stat(rnd(lyrs["rain_monsoon_mm"].min(), 0), "outputs/score/dry_season_wetness_lake_years.csv"),
    "rain_max_mm": stat(rnd(lyrs["rain_monsoon_mm"].max(), 0), "outputs/score/dry_season_wetness_lake_years.csv"),
    "city_rain_by_wy": stat({int(k): rnd(v, 0) for k, v in city_rain.items()}, "outputs/score/dry_season_wetness_lake_years.csv",
                            "mean over lakes of CHIRPS Jun-Nov rain of water year Y"),
    "rain_p10_mm": stat(rnd(score_prov["rain_p10_mm"], 0), "outputs/score/score_provenance.json"),
    "n_scored": stat(int(score_prov["n_lakes_scored"]), "outputs/score/score_provenance.json"),
    "n_switch_events": stat(len(events), "outputs/switches/switch_events.csv"),
    "n_lakes_with_switch": stat(int(events["lake_id"].nunique()), "outputs/switches/switch_events.csv"),
    "n_class_changing": stat(int(events["class_changed"].sum()), "outputs/switches/switch_events.csv"),
    "n_lakes_class_changing": stat(int(events.loc[events["class_changed"] == True, "lake_id"].nunique()),
                                   "outputs/switches/switch_events.csv"),
    "false_alarm_rate": stat(rnd(agreed["false_alarm_rate_per_lake_year"], 2), "outputs/switches/method_validation.csv",
                             "agreed breaks per lake-year in lakes without documented events (upper bound: real undocumented changes count too)"),
    "lag_bellandur_2019": stat(lag_bel, "outputs/switches/method_validation.csv"),
    "lag_varthur_2019": stat(lag_var, "outputs/switches/method_validation.csv"),
    "independent_hits": stat(int(det["detected"].sum()), "outputs/switches/independent_test.csv"),
    "independent_n": stat(int(len(det)), "outputs/switches/independent_test.csv"),
    "nayandahalli_switch": stat({"date": nay["date"], "s1_12mo_before": rnd(nay["s1_water_12mo_before"], 2),
                                 "s1_12mo_after": rnd(nay["s1_water_12mo_after"], 2)}, "outputs/switches/switch_events.csv",
                                "12-month mean Sentinel-1 water fraction before and after the switch"),
    "h1": stat([{k: clean(v) for k, v in r.items()} for r in h1r.to_dict("records")], "outputs/validation/h1_results.csv"),
    "kspcb_paired_samples": stat(int(acc["paired samples used"]), "outputs/validation/kspcb_pairing_accounting.csv"),
    "kspcb_h1_lakes": stat(int(h1u["lake_id"].nunique()), "outputs/validation/h1_units.csv"),
    "kspcb_reports": stat(int(reports["kept"].sum()) if reports["kept"].dtype == bool else int(len(reports)), "data/kspcb/reports.csv"),
    "kspcb_matched_lakes": stat(len(kspcb), "outputs/validation/kspcb_lake_summary.csv"),
    "exploratory_quality": stat([{k: clean(v) for k, v in r.items()} for r in expl.to_dict("records")],
                                "outputs/validation/exploratory_quality_results.csv", "POST-HOC"),
    "large_plants_n": stat(int(ph_all["n_plants_used"]), "outputs/catchments/rq5_posthoc_large_plants.csv"),
    "all_plants_n": stat(int(posthoc_meta["n_plants_total"]), "outputs/catchments/rq5_posthoc_large_plants.json"),
    "large_plant_km": stat({"weed-covered water": rnd(ph_all["median_km_weed-covered water"], 3),
                            "persistent open water": rnd(ph_all["median_km_persistent open water"], 2),
                            "low water / dry vegetated bed": rnd(ph_all["median_km_low water / dry vegetated bed"], 2)},
                           "outputs/catchments/rq5_posthoc_large_plants.csv", "POST-HOC; median distance to nearest plant >= 0.5 ha"),
    "large_plant_kw_p": stat(rnd(ph_all["kw_p"], 4), "outputs/catchments/rq5_posthoc_large_plants.csv", "POST-HOC"),
    "builtup_kw": stat([{k: clean(v) for k, v in r.items()} for r in kw.to_dict("records")], "outputs/catchments/rq5_kruskal.csv"),
    "bellandur_upstream": stat({"direct": int(rq.at["L001", "n_upstream_direct"]), "total": int(rq.at["L001", "n_upstream_total"]),
                                "downstream": rq.at["L001", "downstream_lake_id"]}, "outputs/catchments/rq5_lakes.csv"),
    "n_chain_links": stat(int(rq["downstream_lake_id"].notna().sum()), "outputs/catchments/rq5_lakes.csv"),
    "ari_kmeans_fingerprint_vs_rule": stat(rnd(run_meta["agreement_ari_lake_level"]["final_class_vs_kmeans_original"], 2),
                                           "outputs/classification/run_meta.json"),
    "cnn_comparison": stat([{k: clean(v) for k, v in r.items()} for r in comp.to_dict("records")], "outputs/cnn_posthoc/comparison.csv"),
    "n_lake_years": stat(int(score_prov["n_lake_years_used"]), "outputs/score/score_provenance.json"),
    "ndmi_threshold": stat(rnd(json.loads((OUT / "landsat_ndmi_threshold.json").read_text(encoding="utf-8"))["ndmi_threshold"], 2),
                           "outputs/landsat_ndmi_threshold.json"),
    "ndvi_green": stat(float(re.search(r"NDVI > ([0-9.]+)", json.loads((OUT / "dry_season_provenance.json").read_text(encoding="utf-8"))["caveat"]).group(1)),
                       "outputs/dry_season_provenance.json"),
    "score_min_years": stat(int(score_prov["config"]["min_years"]), "outputs/score/score_provenance.json"),
    "s1_threshold_db": stat(rnd(json.loads((OUT / "s1_threshold.json").read_text(encoding="utf-8"))["threshold_db"], 1), "outputs/s1_threshold.json"),
    "kspcb_first_month": stat(str(kspcb["first_month"].min()), "outputs/validation/kspcb_lake_summary.csv"),
    "kspcb_last_month": stat(str(kspcb["last_month"].max()), "outputs/validation/kspcb_lake_summary.csv"),
    "large_plant_min_ha": stat(float(re.search(r">= ([0-9.]+) ha", posthoc_meta["label"]).group(1)),
                               "outputs/catchments/rq5_posthoc_large_plants.json"),
}
write_json("stats.json", stats, sorted({v["source"] for v in stats.values()}),
           "Headline numbers for the story and methods pages, each with its source file")

# ---------------------------------------------------------------- CSV downloads
for src, desc in [(OUT / "classification" / "lake_classes.csv", "Lake classes and confidence"),
                  (OUT / "score" / "dry_season_wetness_scores.csv", "Dry-season wetness scores"),
                  (OUT / "switches" / "switch_events.csv", "Agreed switch events"),
                  (OUT / "switches" / "lake_periods.csv", "Class periods between switches"),
                  (OUT / "landsat_dry_season_yearly.csv", "Landsat Jan-Apr shares per lake and year"),
                  (OUT / "validation" / "kspcb_lake_summary.csv", "KSPCB medians for matched lakes (validation only)"),
                  (OUT / "catchments" / "rq5_lakes.csv", "Catchments, chains and plant distances (exploratory)")]:
    copy_file(src, f"csv/{src.name}", desc)

# ---------------------------------------------------------------- Sentinel-2 lake scenes (made by 12d_web_hires_imagery.py)
s2dir = WEB / "scenes_s2"
if (s2dir / "scenes_s2.json").exists():
    for f in sorted(s2dir.iterdir()):
        manifest.append({"file": f"scenes_s2/{f.name}", "bytes": f.stat().st_size, "sources": ["scripts/12d_web_hires_imagery.py (Earth Engine, display only)"],
                         "description": "Sentinel-2 Jan-Apr median true colour of a reference lake, 10 m" if f.suffix == ".webp" else "Provenance of the Sentinel-2 lake scenes"})

# ---------------------------------------------------------------- validate + manifest
total = 0
for p in sorted(WEB.rglob("*")):
    if p.is_file() and p.suffix in (".json", ".geojson"):
        strict_parse(p)
    if p.is_file():
        total += p.stat().st_size
manifest_obj = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "script": "scripts/12_build_web_data.py", "crs": "EPSG:4326 for all GeoJSON",
                "missing_values": "null, never filled", "total_bytes": total, "budget_bytes": BUDGET_BYTES,
                "files": sorted(manifest, key=lambda m: m["file"])}
(WEB / "manifest.json").write_text(json.dumps(manifest_obj, indent=1, allow_nan=False), encoding="utf-8")
strict_parse(WEB / "manifest.json")
total += (WEB / "manifest.json").stat().st_size
assert total < BUDGET_BYTES, f"data layer is {total / 1e6:.2f} MB, over budget"
for m in sorted(manifest, key=lambda m: -m["bytes"]):
    print(f"{m['bytes'] / 1024:8.1f} kB  {m['file']}")
print(f"total {total / 1024 / 1024:.2f} MB in {len(manifest) + 1} files; every JSON parsed strictly (no NaN)")
