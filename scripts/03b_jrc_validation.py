"""Step 03b: validate the Sentinel-1 water fraction against JRC Global Surface Water.

JRC/GSW1_4/MonthlyHistory band `water`: 0 = no data, 1 = not water, 2 = water
(Landsat-based, independent of our radar processing). For every lake and month
where both exist (2017-2021), compare our S1 water fraction with the JRC share of
valid pixels that are water. JRC months with < 60 % valid lake pixels are dropped.

Run from the project root (needs outputs/monthly_series.csv from step 02):
    .venv\\Scripts\\python.exe scripts\\03b_jrc_validation.py

Outputs (outputs/validation/):
    jrc_vs_s1_pairs.csv, jrc_vs_s1_by_lake.csv, jrc_vs_s1_metrics.json,
    jrc_vs_s1_scatter.png, jrc_provenance.json
"""
from __future__ import annotations

import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import ee
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from shapely.geometry import mapping  # noqa: E402

from lake_meta import excluded_lakes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "outputs" / "validation"
LAKES_GEOJSON = DATA_DIR / "lakes_4326.geojson"
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
LANDSAT_DRY_CSV = ROOT / "outputs" / "landsat_dry_season.csv"  # step 03, for the three-way check
CACHE_DIR = DATA_DIR / "ee_cache_jrc"

EE_PROJECT = "sewage-fingerprint"
JRC_ID = "JRC/GSW1_4/MonthlyHistory"
JRC_SCALE_M = 30
REDUCE_CRS = "EPSG:32643"
TILE_SCALE = 2
MONTHS = ("2017-01", "2021-12")
MIN_JRC_VALID_FRAC = 0.6
MIN_PAIRS_PER_LAKE = 6
TOP_N_DISAGREE = 10
EE_WORKERS = 4
EE_RETRIES = 3
EE_RETRY_WAIT_S = 30

log = logging.getLogger("03b_jrc")


def jrc_month(fc: ee.FeatureCollection, ym: str) -> pd.DataFrame:
    """JRC water share of valid pixels and valid fraction per lake for one month."""
    start = ee.Date(f"{ym}-01")
    col = ee.ImageCollection(JRC_ID).filterDate(start, start.advance(1, "month"))
    water_band = ee.Image(col.first()).select("water")
    valid = water_band.gt(0)
    img = ee.Image(ee.Algorithms.If(
        col.size().gt(0),
        water_band.eq(2).updateMask(valid).rename("jrc_water").addBands(valid.rename("jrc_valid")),
        ee.Image.constant(0).updateMask(ee.Image(0)).rename("jrc_water").addBands(
            ee.Image.constant(0).rename("jrc_valid")),
    ))
    stats = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=JRC_SCALE_M,
                              crs=REDUCE_CRS, tileScale=TILE_SCALE)
    stats = stats.map(lambda f: ee.Feature(None, f.toDictionary()).set("month", ym, "jrc_images", col.size()))
    return ee.data.computeFeatures({"expression": stats, "fileFormat": "PANDAS_DATAFRAME"})


def cached(ym: str, fc: ee.FeatureCollection) -> pd.DataFrame:
    """Cached JRC month with retries."""
    path = CACHE_DIR / f"{ym}.csv"
    if path.exists():
        return pd.read_csv(path)
    for attempt in range(1, EE_RETRIES + 1):
        try:
            table = jrc_month(fc, ym)
            break
        except ee.EEException as exc:
            if attempt == EE_RETRIES:
                raise RuntimeError(f"JRC {ym}: Earth Engine failed {EE_RETRIES} times") from exc
            log.warning("JRC %s attempt %d failed (%s); retrying", ym, attempt, exc)
            time.sleep(EE_RETRY_WAIT_S * attempt)
    tmp = path.with_suffix(".tmp")
    table.to_csv(tmp, index=False)
    tmp.replace(path)
    return table


def metrics(a: pd.Series, b: pd.Series) -> dict[str, float | None]:
    """Agreement of a (S1) with b (JRC): n, Pearson/Spearman r (None if a side is constant), mean diff, MAE, RMSE."""
    diff = a - b
    constant = a.nunique() < 2 or b.nunique() < 2
    return {"n": int(len(a)),
            "pearson_r": None if constant else float(a.corr(b)),
            "spearman_r": None if constant else float(a.corr(b, method="spearman")),
            "mean_diff_s1_minus_jrc": float(diff.mean()), "mae": float(diff.abs().mean()),
            "rmse": float(np.sqrt((diff ** 2).mean()))}


def diagnostics(pairs: pd.DataFrame) -> dict:
    """Disagreement by calendar month, and a three-way check against our own Landsat MNDWI.

    If S1 agrees with our Landsat (MNDWI > 0) while both differ from JRC in the same
    lake-months, the gap lies in JRC's classification rather than in the radar.
    """
    cal = pairs["month"].str[5:7]
    by_month = [{"month": m, **metrics(g["s1_water_frac"], g["jrc_water_frac"])}
                for m, g in pairs.groupby(cal)]
    landsat = pd.read_csv(LANDSAT_DRY_CSV)
    three = pairs.merge(landsat.loc[landsat["ok"], ["lake_id", "month", "water_frac"]].rename(
        columns={"water_frac": "landsat_water_frac"}), on=["lake_id", "month"], validate="one_to_one")
    three.to_csv(OUT_DIR / "jrc_s1_landsat_three_way_pairs.csv", index=False)

    def agree(a: str, b: str) -> dict:
        d = three[a] - three[b]
        return {"n": int(len(three)), "pearson_r": float(three[a].corr(three[b])),
                "mean_diff": float(d.mean()), "mae": float(d.abs().mean())}

    return {"by_calendar_month": by_month,
            "three_way_jan_apr": {"s1_vs_jrc": agree("s1_water_frac", "jrc_water_frac"),
                                  "s1_vs_our_landsat": agree("s1_water_frac", "landsat_water_frac"),
                                  "our_landsat_vs_jrc": agree("landsat_water_frac", "jrc_water_frac")}}


def main() -> None:
    """Extract JRC monthly water for all lakes, compare with S1, save metrics and plots."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    ee.Initialize(project=EE_PROJECT)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    lakes = gpd.read_file(LAKES_GEOJSON)
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry(mapping(g)), {"lake_id": lid})
                               for lid, g in zip(lakes["lake_id"], lakes.geometry)])
    last_jrc = ee.Date(ee.ImageCollection(JRC_ID).aggregate_max("system:time_start")).format("YYYY-MM").getInfo()
    log.info("JRC MonthlyHistory last month: %s", last_jrc)
    months = [p.strftime("%Y-%m") for p in pd.period_range(*MONTHS, freq="M")]

    parts = {}
    with ThreadPoolExecutor(max_workers=EE_WORKERS) as pool:
        futures = {pool.submit(cached, m, fc): m for m in months}
        for fut in as_completed(futures):
            parts[futures[fut]] = fut.result()
    jrc = pd.concat([parts[m] for m in months], ignore_index=True)
    jrc = jrc.reindex(columns=["lake_id", "month", "jrc_images", "jrc_water", "jrc_valid"]).rename(
        columns={"jrc_water": "jrc_water_frac", "jrc_valid": "jrc_valid_frac"})
    if len(jrc) != len(lakes) * len(months):
        raise RuntimeError(f"JRC rows {len(jrc)} != {len(lakes) * len(months)}")

    series = pd.read_csv(SERIES_CSV, usecols=["lake_id", "name", "ref_lake", "month", "s1_water_frac",
                                              "intervention_month"])
    pairs = series.merge(jrc, on=["lake_id", "month"], how="inner", validate="one_to_one")
    excluded = excluded_lakes()
    pairs = pairs[~pairs["lake_id"].isin(excluded)]
    log.info("Excluded as not a lake: %s", sorted(excluded))
    n_all = len(pairs)
    pairs = pairs[(pairs["jrc_valid_frac"] >= MIN_JRC_VALID_FRAC) & pairs["s1_water_frac"].notna()].copy()
    log.info("Lake-months: %d in window, %d with JRC valid >= %.0f%% and S1 data",
             n_all, len(pairs), 100 * MIN_JRC_VALID_FRAC)
    pairs.to_csv(OUT_DIR / "jrc_vs_s1_pairs.csv", index=False)

    overall = metrics(pairs["s1_water_frac"], pairs["jrc_water_frac"])
    no_iv = pairs[~pairs["intervention_month"]]
    by_lake = []
    for lid, g in pairs.groupby("lake_id"):
        row = {"lake_id": lid, "name": g["name"].iloc[0], "ref_lake": g["ref_lake"].iloc[0]}
        row.update(metrics(g["s1_water_frac"], g["jrc_water_frac"]))
        row["s1_mean"], row["jrc_mean"] = g["s1_water_frac"].mean(), g["jrc_water_frac"].mean()
        by_lake.append(row)
    by_lake = pd.DataFrame(by_lake).sort_values("mae", ascending=False)
    by_lake.to_csv(OUT_DIR / "jrc_vs_s1_by_lake.csv", index=False)
    eligible = by_lake[by_lake["n"] >= MIN_PAIRS_PER_LAKE]
    top = eligible.head(TOP_N_DISAGREE)

    summary = {
        "overall": overall,
        "excluding_intervention_months": metrics(no_iv["s1_water_frac"], no_iv["jrc_water_frac"]),
        "reference_lakes": {ref: metrics(g["s1_water_frac"], g["jrc_water_frac"])
                            for ref, g in pairs.groupby("ref_lake")},
        "pairs_by_calendar_month": pairs["month"].str[5:7].value_counts().sort_index().to_dict(),
        "lakes_with_pairs": int(pairs["lake_id"].nunique()),
        "lakes_eligible_for_ranking": int(len(eligible)),
        "top_disagreeing_lakes": top[["lake_id", "name", "n", "mae", "mean_diff_s1_minus_jrc",
                                      "s1_mean", "jrc_mean"]].round(3).to_dict("records"),
    }
    (OUT_DIR / "jrc_vs_s1_metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    diag = diagnostics(pairs)
    (OUT_DIR / "jrc_vs_s1_diagnostics.json").write_text(json.dumps(diag, indent=2), encoding="utf-8")
    log.info("Three-way, Jan-Apr same lake-months: %s", json.dumps(diag["three_way_jan_apr"]))

    fig, ax = plt.subplots(figsize=(6, 5.5))
    hb = ax.hexbin(pairs["jrc_water_frac"], pairs["s1_water_frac"], gridsize=35, bins="log",
                   cmap="Blues", mincnt=1, extent=(0, 1, 0, 1))
    ax.plot([0, 1], [0, 1], color="#333333", linewidth=1, linestyle="--", label="1:1")
    fig.colorbar(hb, ax=ax, label="Lake-months per cell (log)")
    ax.set_xlabel("JRC GSW monthly water fraction (share of valid pixels)")
    ax.set_ylabel("Sentinel-1 water fraction (VV < -15 dB)")
    ax.set_title(f"S1 vs JRC, {MONTHS[0]} to {MONTHS[1]}, {overall['n']:,} lake-months\n"
                 f"r = {overall['pearson_r']:.2f}, mean diff (S1 - JRC) = {overall['mean_diff_s1_minus_jrc']:+.3f}, "
                 f"MAE = {overall['mae']:.3f}", fontsize=10)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.legend(loc="upper left", frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "jrc_vs_s1_scatter.png", dpi=200)
    plt.close(fig)

    prov = {
        "script": "scripts/03b_jrc_validation.py",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "earthengine_api_version": ee.__version__,
        "collection": JRC_ID, "collection_last_month": last_jrc,
        "jrc_rule": "share of valid (water band 1 or 2) pixels with water == 2",
        "jrc_quality_rule": f"jrc_valid_frac >= {MIN_JRC_VALID_FRAC}",
        "s1_source": "outputs/monthly_series.csv s1_water_frac (VV < -15 dB)",
        "months": list(MONTHS),
        "reduction": {"reducer": "mean (pixel-area weighted)", "scale_m": JRC_SCALE_M, "crs": REDUCE_CRS,
                      "geometry": "10 m inward lake footprint"},
        "ranking": f"lakes with >= {MIN_PAIRS_PER_LAKE} pairs, sorted by MAE",
    }
    (OUT_DIR / "jrc_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("overall", "excluding_intervention_months", "reference_lakes",
                                              "pairs_by_calendar_month", "lakes_with_pairs")}, indent=1))
    print(top[["lake_id", "name", "n", "mae", "mean_diff_s1_minus_jrc", "s1_mean", "jrc_mean"]].round(3)
          .to_string(index=False))


if __name__ == "__main__":
    main()
