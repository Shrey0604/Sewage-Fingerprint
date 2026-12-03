"""Step 02d: Landsat 8 check of the reference lakes' surface, Jan 2017 - Dec 2019.

Question: were Bellandur and Varthur green (vegetated) or bare in the dry seasons
before the documented 2019 drainage? Sentinel-2 SR is too sparse before 2019, so this
uses Landsat 8 Collection 2 Level 2 surface reflectance for the 3 reference lakes.

Per lake and month (10 m inward footprint, reduced on a 30 m EPSG:32643 grid):
  scale factors      SR = DN * 0.0000275 - 0.2
  cloud mask         QA_PIXEL bits 0 fill, 1 dilated cloud, 2 cirrus, 3 cloud,
                     4 cloud shadow, 5 snow must all be 0; QA_RADSAT must be 0
  indices            NDVI = (B5 - B4)/(B5 + B4), MNDWI = (B3 - B6)/(B3 + B6) per scene,
                     then the monthly median per pixel
  fractions          water = MNDWI > 0; green = NDVI > 0.3;
                     water_or_green = either; neither = 1 - water_or_green
  quality            l8_ok = valid_frac >= 0.6, else values set to missing

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\02d_landsat_check.py

Outputs:
    outputs/landsat_check_2017_2019.csv          monthly table
    outputs/landsat_check_seasonal.csv           Jan-Apr vs Jun-Sep by lake and year
    outputs/landsat_check_provenance.json
    outputs/thumbnails/landsat/*.png             April 2017 and April 2018 true colour
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import ee
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
from shapely.geometry import box, mapping  # noqa: E402

from landsat_common import (  # noqa: E402
    L8_ID, LANDSAT_SCALE_M, MIN_VALID_FRAC, MNDWI_WATER_MIN, NDVI_GREEN_MIN, QA_MASK_BITS, SR_ADD, SR_MULT,
    landsat_collection, month_fractions, qa_clear, scaled,
)

ROOT = Path(__file__).resolve().parents[1]
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
OUTPUT_DIR = ROOT / "outputs"
THUMB_DIR = OUTPUT_DIR / "thumbnails" / "landsat"

EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
REDUCE_CRS = f"EPSG:{UTM_EPSG}"
L8_SCALE_M = LANDSAT_SCALE_M
TILE_SCALE = 2

LAKES = ("Bellandur", "Varthur", "Jakkur")
MONTHS = ("2017-01", "2019-12")
THUMB_MONTHS = ("2017-04", "2018-04")
BOX_BUFFER_M = 200
THUMB_PX = 600
VIS = {"bands": ["SR_B4", "SR_B3", "SR_B2"], "min": 0.0, "max": 0.25, "gamma": 1.2}
HTTP_TIMEOUT_S = 120
EE_RETRIES = 3
EE_RETRY_WAIT_S = 30
VALUE_COLS = ["l8_ndvi_mean", "l8_water_frac", "l8_green_frac", "l8_water_or_green_frac", "l8_neither_frac"]

log = logging.getLogger("02d_landsat")


def extract(lakes: gpd.GeoDataFrame) -> pd.DataFrame:
    """Monthly lake means for MONTHS (one server request)."""
    fc = ee.FeatureCollection([
        ee.Feature(ee.Geometry(mapping(g)), {"lake_id": lid, "ref_lake": ref})
        for lid, ref, g in zip(lakes["lake_id"], lakes["ref_lake"], lakes["geom_inner_4326"])
    ])
    col = landsat_collection(fc.geometry().bounds(), ids=(L8_ID,))
    months = [p.strftime("%Y-%m") for p in pd.period_range(*MONTHS, freq="M")]

    def per_month(ym: str) -> ee.FeatureCollection:
        img = month_fractions(col, ee.Date(f"{ym}-01"))
        stats = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=L8_SCALE_M,
                                  crs=REDUCE_CRS, tileScale=TILE_SCALE)
        return stats.map(lambda f: ee.Feature(None, f.toDictionary()).set(
            "month", ym, "n_scenes", img.get("n_scenes")))

    # One request per year: a single 36-month request hit "Too many concurrent aggregations".
    chunks = []
    for year in sorted({m[:4] for m in months}):
        year_months = [m for m in months if m.startswith(year)]
        for attempt in range(1, EE_RETRIES + 1):
            try:
                chunks.append(ee.data.computeFeatures({
                    "expression": ee.FeatureCollection([per_month(m) for m in year_months]).flatten(),
                    "fileFormat": "PANDAS_DATAFRAME",
                }))
                break
            except ee.EEException as exc:
                if attempt == EE_RETRIES:
                    raise RuntimeError(f"Landsat {year}: Earth Engine failed {EE_RETRIES} times") from exc
                log.warning("%s attempt %d failed (%s); retrying in %d s", year, attempt, exc, EE_RETRY_WAIT_S)
                time.sleep(EE_RETRY_WAIT_S * attempt)
        log.info("Landsat %s: %d lake-months", year, len(chunks[-1]))
    table = pd.concat(chunks, ignore_index=True)
    table = table.reindex(columns=["lake_id", "ref_lake", "month", "n_scenes", "n_valid_obs", "valid",
                                   "ndvi", "water", "green", "water_or_green"])
    table = table.rename(columns={"valid": "l8_valid_frac", "n_valid_obs": "l8_valid_obs_mean",
                                  "ndvi": "l8_ndvi_mean", "water": "l8_water_frac",
                                  "green": "l8_green_frac", "water_or_green": "l8_water_or_green_frac"})
    table["l8_neither_frac"] = 1 - table["l8_water_or_green_frac"]
    expected = len(lakes) * len(months)
    if len(table) != expected:
        raise RuntimeError(f"Expected {expected} lake-months, got {len(table)}")
    table["l8_ok"] = table["l8_valid_frac"] >= MIN_VALID_FRAC
    table.loc[~table["l8_ok"], VALUE_COLS] = np.nan
    return table.sort_values(["ref_lake", "month"]).reset_index(drop=True)


def seasonal(table: pd.DataFrame) -> pd.DataFrame:
    """Jan-Apr vs Jun-Sep means per lake and calendar year (l8_ok months only)."""
    m = table["month"].str[5:7].astype(int)
    t = table.assign(year=table["month"].str[:4],
                     season=np.select([m.between(1, 4), m.between(6, 9)], ["Jan-Apr", "Jun-Sep"], ""))
    t = t[t["season"] != ""]
    g = t.groupby(["ref_lake", "year", "season"])
    out = g[VALUE_COLS].mean().join(g["l8_ok"].sum().rename("ok_months")).join(g.size().rename("months"))
    return out.reset_index()


def thumbnails(lakes: gpd.GeoDataFrame) -> list[dict]:
    """Clearest Landsat scene per lake for each THUMB_MONTHS month, true colour + shoreline."""
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    for _, row in lakes.iterrows():
        frame = gpd.GeoSeries([box(*row["geometry"].buffer(BOX_BUFFER_M).bounds), row["geometry"]],
                              crs=lakes.crs).to_crs(4326)
        region = ee.Geometry(mapping(frame.iloc[0]))
        outline = ee.Image().byte().paint(
            ee.FeatureCollection([ee.Feature(ee.Geometry(mapping(frame.iloc[1])))]), 1, 2
        ).visualize(palette=["ffff00"])
        for ym in THUMB_MONTHS:
            start = ee.Date(f"{ym}-01")
            col = ee.ImageCollection(L8_ID).filterBounds(region).filterDate(start, start.advance(1, "month"))
            if col.size().getInfo() == 0:
                records.append({"lake": row["ref_lake"], "month": ym, "file": None})
                continue
            scored = col.map(lambda img: img.set("clear", qa_clear(img).reduceRegion(
                reducer=ee.Reducer.mean(), geometry=region, scale=L8_SCALE_M, crs=REDUCE_CRS,
            ).get("QA_PIXEL")))
            scene = ee.Image(scored.sort("clear", False).first())
            info = ee.Dictionary({"date": scene.date().format("YYYY-MM-dd"), "clear": scene.get("clear"),
                                  "id": scene.get("system:index")}).getInfo()
            url = scaled(scene).visualize(**VIS).blend(outline).getThumbURL(
                {"region": region, "dimensions": THUMB_PX, "format": "png", "crs": REDUCE_CRS})
            resp = requests.get(url, timeout=HTTP_TIMEOUT_S)
            resp.raise_for_status()
            path = THUMB_DIR / f"{row['ref_lake']}_{ym}_{info['date']}.png"
            path.write_bytes(resp.content)
            log.info("%-9s %s -> Landsat scene %s, clear share %.2f", row["ref_lake"], ym, info["date"], info["clear"])
            records.append({"lake": row["ref_lake"], "month": ym, "scene_date": info["date"],
                            "scene_id": info["id"], "clear_share": info["clear"],
                            "file": str(path.relative_to(ROOT))})

    fig, axes = plt.subplots(len(THUMB_MONTHS), len(lakes), figsize=(4.5 * len(lakes), 4.5 * len(THUMB_MONTHS)))
    for ax, rec in zip(axes.T.ravel(), records):
        ax.set_axis_off()
        if rec["file"] is None:
            ax.set_title(f"{rec['lake']} {rec['month']}: no scene", fontsize=9)
            continue
        ax.imshow(mpimg.imread(ROOT / rec["file"]))
        ax.set_title(f"{rec['lake']}  {rec['scene_date']}  (clear {rec['clear_share']:.2f})", fontsize=9)
    fig.suptitle("Landsat 8 C2 L2 true colour, clearest scene in April (no cloud mask); "
                 "yellow = OSM shoreline", fontsize=11)
    fig.tight_layout()
    sheet = THUMB_DIR / "reference_lakes_apr2017_apr2018.png"
    fig.savefig(sheet, dpi=110)
    plt.close(fig)
    log.info("Wrote %s", sheet.relative_to(ROOT))
    return records


def main() -> None:
    """Run the Landsat check and save tables, thumbnails and provenance."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    ee.Initialize(project=EE_PROJECT)
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes")
    if lakes.crs.to_epsg() != UTM_EPSG:
        raise ValueError(f"{LAKES_GPKG.name} is not in EPSG:{UTM_EPSG}")
    inner = gpd.read_file(LAKES_GPKG, layer="lakes_inner10m")
    lakes = lakes[lakes["ref_lake"].isin(LAKES)].copy()
    if len(lakes) != len(LAKES):
        raise ValueError("Reference lakes missing from lakes.gpkg")
    lakes["geom_inner_4326"] = inner.set_index("lake_id").loc[lakes["lake_id"], "geometry"].to_crs(4326).values
    lakes = lakes.set_index("ref_lake", drop=False).loc[list(LAKES)].reset_index(drop=True)

    table = extract(lakes)
    table.to_csv(OUTPUT_DIR / "landsat_check_2017_2019.csv", index=False)
    summary = seasonal(table)
    summary.to_csv(OUTPUT_DIR / "landsat_check_seasonal.csv", index=False)
    log.info("Lake-months with >= %.0f%% valid pixels: %d of %d", 100 * MIN_VALID_FRAC,
             int(table["l8_ok"].sum()), len(table))
    records = thumbnails(lakes)

    prov = {
        "script": "scripts/02d_landsat_check.py",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "earthengine_api_version": ee.__version__,
        "collection": L8_ID,
        "months": list(MONTHS),
        "scale_factors": f"SR = DN * {SR_MULT} + ({SR_ADD})",
        "cloud_mask": f"QA_PIXEL bits {list(QA_MASK_BITS)} all 0 and QA_RADSAT == 0",
        "indices": {"ndvi": "normalizedDifference(SR_B5, SR_B4)", "mndwi": "normalizedDifference(SR_B3, SR_B6)"},
        "composite": "monthly median of per-scene indices",
        "rules": {"water": f"MNDWI > {MNDWI_WATER_MIN}", "green": f"NDVI > {NDVI_GREEN_MIN}",
                  "neither": "1 - share(water OR green)"},
        "quality_rule": f"l8_ok = valid_frac >= {MIN_VALID_FRAC}; values missing otherwise",
        "reduction": {"reducer": "mean (pixel-area weighted)", "scale_m": L8_SCALE_M, "crs": REDUCE_CRS,
                      "geometry": "10 m inward lake footprint (lakes.gpkg layer lakes_inner10m)"},
        "thumbnails": records,
        "outputs": ["outputs/landsat_check_2017_2019.csv", "outputs/landsat_check_seasonal.csv"],
    }
    (OUTPUT_DIR / "landsat_check_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 200):
        print(summary.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
