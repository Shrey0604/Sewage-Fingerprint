"""Step 03: dry-season (Jan-Apr) surface classes for every lake.

Fingerprint sensor (one sensor for the whole period): Landsat 8 + 9 Collection 2
Level 2, Jan-Apr of 2017-2026. Cross-check only: Sentinel-2 SR harmonized with
Cloud Score+, Jan-Apr of 2019-2026, same index thresholds.

Per lake (10 m inward footprint) and month: shares of valid pixels that are water
(MNDWI > 0), green (NDVI > 0.3), water-or-green and bare (neither), mean NDVI,
valid fraction and scene counts. Months with valid fraction < 0.6 keep their row
with ok = False and missing values (never filled).

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\03_dry_season.py

Outputs:
    outputs/landsat_dry_season.csv, outputs/s2_dry_season.csv,
    outputs/dry_season_provenance.json
"""
from __future__ import annotations

import hashlib
import importlib
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import ee
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import mapping

from landsat_common import (
    FRACTION_BANDS, L8_ID, L9_ID, LANDSAT_SCALE_M, MIN_VALID_FRAC, MNDWI_WATER_MIN, NDVI_GREEN_MIN,
    QA_MASK_BITS, SR_ADD, SR_MULT, class_bands, fraction_bands, landsat_collection, month_fractions,
)

extract02 = importlib.import_module("02_extract")  # S2 collection, Cloud Score+ masking and indices

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "outputs"
LAKES_GEOJSON = DATA_DIR / "lakes_4326.geojson"
NDMI_THRESHOLD_JSON = OUTPUT_DIR / "landsat_ndmi_threshold.json"  # step 03a

EE_PROJECT = "sewage-fingerprint"
REDUCE_CRS = "EPSG:32643"
TILE_SCALE = 2
DRY_MONTHS = (1, 2, 3, 4)
LANDSAT_YEARS = range(2017, 2027)
S2_YEARS = range(2019, 2027)
EE_WORKERS = 4
EE_RETRIES = 3
EE_RETRY_WAIT_S = 30

log = logging.getLogger("03_dry_season")


def months_for(years: range) -> list[str]:
    """'YYYY-MM' for the dry-season months of the given years."""
    return [f"{y}-{m:02d}" for y in years for m in DRY_MONTHS]


def s2_month_fractions(col: ee.ImageCollection, start: ee.Date) -> ee.Image:
    """Same class bands as landsat_common.month_fractions, from Cloud Score+ masked S2."""
    month = col.filterDate(start, start.advance(1, "month"))
    idx = extract02.s2_indices(month)
    med = idx.median()
    built = class_bands(med.select("ndvi"), med.select("mndwi")).addBands(
        ee.Image(1).updateMask(med.select("mndwi").mask()).unmask(0).rename("valid")
    ).addBands(idx.select("mndwi").count().unmask(0).rename("n_valid_obs"))
    empty = (ee.Image.constant([0] * len(FRACTION_BANDS)).rename(FRACTION_BANDS)
             .updateMask(ee.Image(0))
             .addBands(ee.Image.constant([0, 0]).rename(["valid", "n_valid_obs"])))
    return ee.Image(ee.Algorithms.If(month.size().gt(0), built, empty)).set("n_scenes", month.size())


def reduce_month(image_fn: Callable[[ee.Date], ee.Image], fc: ee.FeatureCollection,
                 ym: str, scale_m: float) -> pd.DataFrame:
    """Lake means of one monthly class image (one Earth Engine request)."""
    img = image_fn(ee.Date(f"{ym}-01"))
    stats = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=scale_m,
                              crs=REDUCE_CRS, tileScale=TILE_SCALE)
    stats = stats.map(lambda f: ee.Feature(None, f.toDictionary()).set("month", ym, "n_scenes", img.get("n_scenes")))
    return ee.data.computeFeatures({"expression": stats, "fileFormat": "PANDAS_DATAFRAME"})


def cached_month(cache_dir: Path, ym: str, compute: Callable[[], pd.DataFrame]) -> pd.DataFrame:
    """Read a cached month or compute it with retries and cache it atomically."""
    path = cache_dir / f"{ym}.csv"
    if path.exists():
        return pd.read_csv(path)
    for attempt in range(1, EE_RETRIES + 1):
        try:
            table = compute()
            break
        except ee.EEException as exc:
            if attempt == EE_RETRIES:
                raise RuntimeError(f"{cache_dir.name} {ym}: Earth Engine failed {EE_RETRIES} times") from exc
            log.warning("%s %s attempt %d failed (%s); retrying", cache_dir.name, ym, attempt, exc)
            time.sleep(EE_RETRY_WAIT_S * attempt)
    tmp = path.with_suffix(".tmp")
    table.to_csv(tmp, index=False)
    tmp.replace(path)
    return table


def run_sensor(name: str, months: list[str], image_fn: Callable[[ee.Date], ee.Image], scale_m: float,
               fc: ee.FeatureCollection, lakes: gpd.GeoDataFrame, bands: list[str],
               cache_tag: str = "") -> pd.DataFrame:
    """All lakes x months for one sensor, in parallel monthly requests; tidy and flag quality."""
    cache_dir = DATA_DIR / f"ee_cache_{name}_dry{cache_tag}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    parts: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=EE_WORKERS) as pool:
        futures = {pool.submit(cached_month, cache_dir, m,
                               lambda m=m: reduce_month(image_fn, fc, m, scale_m)): m for m in months}
        for done, fut in enumerate(as_completed(futures), start=1):
            parts[futures[fut]] = fut.result()
            if done % 10 == 0 or done == len(months):
                log.info("  %s: %d/%d months (%.0f s)", name, done, len(months), time.monotonic() - started)
    table = pd.concat([parts[m] for m in months], ignore_index=True)
    table = table.reindex(columns=["lake_id", "month", "n_scenes", "n_valid_obs", "valid", *bands])
    table = table.rename(columns={
        "n_valid_obs": "valid_obs_mean", "valid": "valid_frac", "ndvi": "ndvi_mean", "water": "water_frac",
        "green": "green_frac", "water_or_green": "water_or_green_frac", "bare": "bare_frac",
        "ndmi": "ndmi_mean", "wet_green": "wet_green_frac", "dry_green": "dry_green_frac"})
    expected = len(lakes) * len(months)
    if len(table) != expected:
        raise RuntimeError(f"{name}: expected {expected} lake-months, got {len(table)}")
    table["ok"] = table["valid_frac"] >= MIN_VALID_FRAC
    value_cols = [c for c in ["ndvi_mean", "water_frac", "green_frac", "water_or_green_frac", "bare_frac",
                              "ndmi_mean", "wet_green_frac", "dry_green_frac"] if c in table.columns]
    table.loc[~table["ok"], value_cols] = np.nan
    table.insert(2, "year", table["month"].str[:4].astype(int))
    table = lakes[["lake_id", "name", "ref_lake"]].merge(table, on="lake_id", how="right", validate="one_to_many")
    log.info("%s: %d lake-months, %d ok (>= %.0f%% valid)", name, len(table), int(table["ok"].sum()),
             100 * MIN_VALID_FRAC)
    return table.sort_values(["lake_id", "month"]).reset_index(drop=True)


def main() -> None:
    """Extract Landsat and S2 dry-season classes for all lakes and save tables + provenance."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    ee.Initialize(project=EE_PROJECT)
    lakes = gpd.read_file(LAKES_GEOJSON)
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry(mapping(g)), {"lake_id": lid})
                               for lid, g in zip(lakes["lake_id"], lakes.geometry)])
    region = fc.geometry().bounds()
    log.info("Lakes: %d", len(lakes))

    landsat = landsat_collection(region)
    ndmi_threshold = json.loads(NDMI_THRESHOLD_JSON.read_text(encoding="utf-8"))["ndmi_threshold"]
    log.info("Landsat NDMI wet/dry green threshold: %.2f (%s)", ndmi_threshold, NDMI_THRESHOLD_JSON.name)
    ls = run_sensor("landsat", months_for(LANDSAT_YEARS), lambda d: month_fractions(landsat, d, ndmi_threshold),
                    LANDSAT_SCALE_M, fc, lakes, fraction_bands(True), cache_tag=f"_ndmi{ndmi_threshold:+.2f}")
    s2 = extract02.s2_collection(region)
    s2t = run_sensor("s2", months_for(S2_YEARS), lambda d: s2_month_fractions(s2, d),
                     extract02.S2_SCALE_M, fc, lakes, FRACTION_BANDS)
    ls.to_csv(OUTPUT_DIR / "landsat_dry_season.csv", index=False)
    s2t.to_csv(OUTPUT_DIR / "s2_dry_season.csv", index=False)

    prov = {
        "script": "scripts/03_dry_season.py",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "earthengine_api_version": ee.__version__,
        "lakes_file": str(LAKES_GEOJSON.relative_to(ROOT)),
        "lakes_file_sha256": hashlib.sha256(LAKES_GEOJSON.read_bytes()).hexdigest(),
        "lake_geometry": "10 m inward footprint from step 01",
        "dry_months": list(DRY_MONTHS),
        "classes": {"water": f"median MNDWI > {MNDWI_WATER_MIN}", "green": f"median NDVI > {NDVI_GREEN_MIN}",
                    "water_or_green": "water OR green", "bare": "NOT (water OR green)"},
        "quality_rule": f"ok = valid_frac >= {MIN_VALID_FRAC}; values missing otherwise (no filling)",
        "caveat": "NDVI > 0.3 cannot separate floating weeds from grass on a dry lakebed",
        "landsat": {
            "role": "fingerprint sensor (one sensor for the whole period)",
            "collections": [L8_ID, L9_ID],
            "years": [LANDSAT_YEARS[0], LANDSAT_YEARS[-1]],
            "scale_factors": f"SR = DN * {SR_MULT} + ({SR_ADD})",
            "cloud_mask": f"QA_PIXEL bits {list(QA_MASK_BITS)} all 0 and QA_RADSAT == 0",
            "indices": {"ndvi": "SR_B5, SR_B4", "mndwi": "SR_B3, SR_B6", "ndmi": "SR_B5, SR_B6"},
            "wet_dry_green": f"green non-water pixels: wet_green NDMI > {ndmi_threshold}, dry_green NDMI <= {ndmi_threshold}"
                             f" (threshold from {NDMI_THRESHOLD_JSON.relative_to(ROOT)}); water + wet_green + dry_green + bare = 1",
            "composite": "monthly per-pixel median of per-scene indices (L8 and L9 merged)",
            "scale_m": LANDSAT_SCALE_M,
            "output": "outputs/landsat_dry_season.csv",
        },
        "sentinel2": {
            "role": "cross-check only",
            "collection": extract02.S2_ID,
            "cloud_mask": f"{extract02.CSP_ID} {extract02.CS_BAND} >= {extract02.CS_THRESHOLD}",
            "offset_correction": "none (harmonized collection)",
            "indices": {"ndvi": "B8, B4", "mndwi": "B3, B11 (20 m, nearest-resampled)"},
            "years": [S2_YEARS[0], S2_YEARS[-1]],
            "scale_m": extract02.S2_SCALE_M,
            "output": "outputs/s2_dry_season.csv",
        },
        "reduction": {"reducer": "mean (pixel-area weighted)", "crs": REDUCE_CRS, "tileScale": TILE_SCALE},
    }
    (OUTPUT_DIR / "dry_season_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    log.info("Wrote landsat_dry_season.csv, s2_dry_season.csv, dry_season_provenance.json")


if __name__ == "__main__":
    main()
