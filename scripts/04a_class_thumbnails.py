"""Step 04a: visual check of the rule classes with Sentinel-2 true-colour thumbnails.

Random sample (fixed seed) of lakes per Method A class: 12 "seasonal", 4 from each
other class. For each lake: clearest October 2024 (monsoon end) and March 2025 (dry
season) scene, i.e. water year 2024, no cloud mask, OSM shoreline in yellow.
Lakes whose water year 2024 is an intervention year are flagged in the title.

Run from the project root (after step 04):
    .venv\\Scripts\\python.exe scripts\\04a_class_thumbnails.py
Outputs: outputs/classification/thumbnails/*.png, contact sheets, sample CSV, provenance.
"""
from __future__ import annotations

import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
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

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "classification"
THUMBS = OUT / "thumbnails"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
CLASSES_CSV = OUT / "lake_classes.csv"
YEAR_CLASSES_CSV = OUT / "lake_year_classes.csv"

EE_PROJECT = "sewage-fingerprint"
REDUCE_CRS = "EPSG:32643"
S2_ID = "COPERNICUS/S2_SR_HARMONIZED"
CSP_ID = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
SEED = 42
SAMPLE = {"seasonal": 12, "persistent clear water": 4, "persistent weedy": 4}
MONTHS = (("2024-10", "Oct 2024"), ("2025-03", "Mar 2025"))
WATER_YEAR = 2024
BOX_BUFFER_M = 200
THUMB_PX = 320
VIS = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 2500, "gamma": 1.2}
WORKERS = 4
LOW_S1_MAX = 0.1  # --mode low_s1: lakes whose S1 water never exceeds this in 2017-2026
LOW_S1_NEAR = 0.15  # near misses shown separately

log = logging.getLogger("04a_thumbs")


def thumb(row: pd.Series, ym: str) -> dict:
    """Download the clearest scene of a month for one lake; returns a record."""
    region = ee.Geometry(mapping(row["box4326"]))
    start = ee.Date(f"{ym}-01")
    col = (ee.ImageCollection(S2_ID).filterBounds(region).filterDate(start, start.advance(1, "month"))
           .linkCollection(ee.ImageCollection(CSP_ID), ["cs_cdf"])
           .filter(ee.Filter.listContains("system:band_names", "cs_cdf")))
    scored = col.map(lambda img: img.set("clear", img.select("cs_cdf").reduceRegion(
        ee.Reducer.mean(), region, scale=20, crs=REDUCE_CRS).get("cs_cdf")))
    scene = ee.Image(scored.sort("clear", False).first())
    info = ee.Dictionary({"date": scene.date().format("YYYY-MM-dd"), "clear": scene.get("clear")}).getInfo()
    outline = ee.Image().byte().paint(ee.FeatureCollection([ee.Feature(ee.Geometry(mapping(row["shore4326"])))]),
                                      1, 2).visualize(palette=["ffff00"])
    url = scene.visualize(**VIS).blend(outline).getThumbURL(
        {"region": region, "dimensions": THUMB_PX, "format": "png", "crs": REDUCE_CRS})
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    path = THUMBS / f"{row['lake_id']}_{ym}.png"
    path.write_bytes(resp.content)
    return {"lake_id": row["lake_id"], "month": ym, "scene_date": info["date"], "mean_cs_cdf": info["clear"],
            "file": str(path.relative_to(ROOT))}


def sheet(sample: pd.DataFrame, recs: pd.DataFrame, path: Path, title: str) -> None:
    """Contact sheet: 4 lakes per row, each as an Oct | Mar pair."""
    per_row = 4
    rows = int(np.ceil(len(sample) / per_row))
    fig, axes = plt.subplots(rows, per_row * 2, figsize=(per_row * 2 * 2.3, rows * 2.75))
    axes = np.atleast_2d(axes)
    for ax in axes.ravel():
        ax.set_axis_off()
    for i, (_, lake) in enumerate(sample.iterrows()):
        r, c = divmod(i, per_row)
        for j, (ym, label) in enumerate(MONTHS):
            ax = axes[r, c * 2 + j]
            rec = recs[(recs["lake_id"] == lake["lake_id"]) & (recs["month"] == ym)].iloc[0]
            ax.imshow(mpimg.imread(ROOT / rec["file"]))
            flag = " [interv.]" if lake["intervention_2024"] else ""
            ax.set_title(f"{lake['lake_id']} {label}{flag}\n{str(lake['name'])[:22]} (clear {rec['mean_cs_cdf']:.2f})",
                         fontsize=6.5)
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def low_s1_lakes(max_s1: float, near_max: float) -> pd.DataFrame:
    """Lakes whose S1 water never exceeds max_s1 (2017-2026), plus near misses up to near_max."""
    s = pd.read_csv(ROOT / "outputs" / "monthly_series.csv")
    g = s.groupby("lake_id").agg(name=("name", "first"), max_s1=("s1_water_frac", "max")).reset_index()
    g = g[g["max_s1"] <= near_max].sort_values(["max_s1", "lake_id"])
    g["rule_class"] = np.where(g["max_s1"] <= max_s1, f"S1 water never > {max_s1}",
                               f"near miss (max <= {near_max})")
    return g


def main() -> None:
    """Sample lakes (or take the low-S1 list), download thumbnails in parallel, build contact sheets."""
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["classes", "low_s1", "custom"], default="classes")
    parser.add_argument("--lakes", default="", help="custom mode: comma-separated lake_ids")
    parser.add_argument("--months", default="", help="custom mode: comma-separated YYYY-MM")
    parser.add_argument("--tag", default="custom", help="custom mode: output name suffix")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    ee.Initialize(project=EE_PROJECT)
    THUMBS.mkdir(parents=True, exist_ok=True)
    classes = pd.read_csv(CLASSES_CSV)
    years = pd.read_csv(YEAR_CLASSES_CSV)
    iv = years[years["water_year"] == WATER_YEAR].set_index("lake_id")["intervention_wy"]
    if args.mode == "custom":
        ids, months = args.lakes.split(","), args.months.split(",")
        lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id").loc[ids]
        sample = pd.DataFrame({"lake_id": ids, "name": lakes["name"].values})
        sample["shore4326"] = lakes.geometry.to_crs(4326).values
        sample["box4326"] = gpd.GeoSeries([box(*g.buffer(BOX_BUFFER_M).bounds) for g in lakes.geometry],
                                          crs=lakes.crs).to_crs(4326).values
        jobs = [(row, ym) for _, row in sample.iterrows() for ym in months]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            recs = pd.DataFrame(list(pool.map(lambda j: thumb(*j), jobs)))
        fig, axes = plt.subplots(len(ids), len(months), figsize=(3.2 * len(months), 3.2 * len(ids)), squeeze=False)
        for i, lid in enumerate(ids):
            for j, ym in enumerate(months):
                rec = recs[(recs["lake_id"] == lid) & (recs["month"] == ym)].iloc[0]
                axes[i, j].imshow(mpimg.imread(ROOT / rec["file"]))
                axes[i, j].set_title(f"{lid} {sample.loc[i, 'name']}\n{rec['scene_date']} (clear {rec['mean_cs_cdf']:.2f})",
                                     fontsize=7)
                axes[i, j].set_axis_off()
        fig.suptitle("Sentinel-2 true colour, clearest scene per month (no cloud mask); yellow = OSM shoreline",
                     fontsize=9)
        fig.tight_layout()
        fig.savefig(OUT / f"visual_check_{args.tag}.png", dpi=130)
        plt.close(fig)
        recs.to_csv(OUT / f"visual_check_{args.tag}.csv", index=False)
        print(recs[["lake_id", "month", "scene_date", "mean_cs_cdf"]].to_string(index=False))
        return
    if args.mode == "low_s1":
        sample = low_s1_lakes(LOW_S1_MAX, LOW_S1_NEAR)
        sample["intervention_2024"] = sample["lake_id"].map(iv).fillna(False).astype(bool)
        lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id").loc[sample["lake_id"]]
        sample["shore4326"] = lakes.geometry.to_crs(4326).values
        sample["box4326"] = gpd.GeoSeries([box(*g.buffer(BOX_BUFFER_M).bounds) for g in lakes.geometry],
                                          crs=lakes.crs).to_crs(4326).values
        jobs = [(row, ym) for _, row in sample.iterrows() for ym, _ in MONTHS]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            recs = pd.DataFrame(list(pool.map(lambda j: thumb(*j), jobs)))
        sheet(sample, recs, OUT / "visual_check_low_s1.png",
              f"Lakes with S1 water never > {LOW_S1_MAX} (2017-2026), then near misses (max <= {LOW_S1_NEAR}); "
              "each pair = Oct 2024 | Mar 2025")
        sample.drop(columns=["shore4326", "box4326"]).to_csv(OUT / "visual_check_low_s1.csv", index=False)
        print(sample[["lake_id", "name", "max_s1", "rule_class"]].to_string(index=False))
        return
    rng = np.random.default_rng(SEED)
    picks = []
    for cls, n in SAMPLE.items():
        pool = classes[classes["rule_class"] == cls]["lake_id"].sort_values().to_numpy()
        chosen = rng.choice(pool, size=min(n, len(pool)), replace=False)
        picks += [{"lake_id": lid, "rule_class": cls} for lid in sorted(chosen)]
    sample = pd.DataFrame(picks).merge(classes[["lake_id", "name"]], on="lake_id")
    sample["intervention_2024"] = sample["lake_id"].map(iv).fillna(False).astype(bool)

    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id").loc[sample["lake_id"]]
    sample["shore4326"] = lakes.geometry.to_crs(4326).values
    sample["box4326"] = gpd.GeoSeries([box(*g.buffer(BOX_BUFFER_M).bounds) for g in lakes.geometry],
                                      crs=lakes.crs).to_crs(4326).values
    jobs = [(row, ym) for _, row in sample.iterrows() for ym, _ in MONTHS]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        recs = pd.DataFrame(list(pool.map(lambda j: thumb(*j), jobs)))
    log.info("Downloaded %d thumbnails", len(recs))

    sheet(sample[sample["rule_class"] == "seasonal"], recs, OUT / "visual_check_seasonal.png",
          f"Rule class 'seasonal': {SAMPLE['seasonal']} random lakes (seed {SEED}); each pair = Oct 2024 | Mar 2025")
    sheet(sample[sample["rule_class"] != "seasonal"], recs, OUT / "visual_check_other.png",
          "Rule classes 'persistent clear water' (row 1) and 'persistent weedy' (row 2); Oct 2024 | Mar 2025")
    sample.drop(columns=["shore4326", "box4326"]).to_csv(OUT / "visual_check_sample.csv", index=False)
    prov = {"script": "scripts/04a_class_thumbnails.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "collection": S2_ID, "scene_choice": "highest mean cs_cdf over the box, no cloud mask",
            "sample": SAMPLE, "seed": SEED, "months": [m for m, _ in MONTHS], "box_buffer_m": BOX_BUFFER_M,
            "visualisation": VIS, "thumbnails": recs.to_dict("records")}
    (OUT / "visual_check_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    print(sample[["lake_id", "name", "rule_class", "intervention_2024"]].to_string(index=False))


if __name__ == "__main__":
    main()
