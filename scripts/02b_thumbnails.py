"""Step 02b: true-colour Sentinel-2 thumbnails of the reference lakes (visual check).

For each reference lake and month, picks the single scene with the highest mean
Cloud Score+ cs_cdf over a box 200 m around the lake (no cloud masking, so each
picture is one real scene), draws the OSM shoreline in yellow, and saves a PNG.
A contact sheet puts all lakes and months on one page.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\02b_thumbnails.py

Outputs:
    outputs/thumbnails/<lake>_<YYYY-MM>_<scene date>.png
    outputs/thumbnails/reference_lakes_2023.png   contact sheet
    outputs/thumbnails/thumbnails_provenance.json
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import ee
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import requests  # noqa: E402
from shapely.geometry import box, mapping  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
THUMB_DIR = ROOT / "outputs" / "thumbnails"

EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
REDUCE_CRS = f"EPSG:{UTM_EPSG}"
S2_ID = "COPERNICUS/S2_SR_HARMONIZED"
CSP_ID = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
CS_BAND = "cs_cdf"
CLEAR_SCALE_M = 20

LAKES = ("Bellandur", "Varthur", "Jakkur")
MONTHS = ("2023-01", "2023-04", "2023-07", "2023-10")
BOX_BUFFER_M = 200
THUMB_PX = 600
# Fixed stretch for every thumbnail so they are comparable (harmonized SR x 10000).
VIS = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 2500, "gamma": 1.2}
HTTP_TIMEOUT_S = 120

log = logging.getLogger("02b_thumbnails")


def clearest_scene(region: ee.Geometry, month: str) -> ee.Image | None:
    """Scene in the month with the highest mean cs_cdf over the region (None if no scenes)."""
    start = ee.Date(f"{month}-01")
    col = (
        ee.ImageCollection(S2_ID)
        .filterBounds(region)
        .filterDate(start, start.advance(1, "month"))
        .linkCollection(ee.ImageCollection(CSP_ID), [CS_BAND])
        .filter(ee.Filter.listContains("system:band_names", CS_BAND))
    )
    if col.size().getInfo() == 0:
        return None
    scored = col.map(lambda img: img.set("clear", img.select(CS_BAND).reduceRegion(
        reducer=ee.Reducer.mean(), geometry=region, scale=CLEAR_SCALE_M, crs=REDUCE_CRS,
    ).get(CS_BAND)))
    return ee.Image(scored.sort("clear", False).first())


def main() -> None:
    """Download one thumbnail per reference lake and month, then build a contact sheet."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    ee.Initialize(project=EE_PROJECT)

    lakes = gpd.read_file(LAKES_GPKG, layer="lakes")
    if lakes.crs.to_epsg() != UTM_EPSG:
        raise ValueError(f"{LAKES_GPKG.name} is not in EPSG:{UTM_EPSG}")
    records = []
    for name in LAKES:
        row = lakes[lakes["ref_lake"] == name]
        if len(row) != 1:
            raise ValueError(f"Reference lake {name} not found exactly once")
        shore = row.geometry.iloc[0]
        frame = gpd.GeoSeries([box(*shore.buffer(BOX_BUFFER_M).bounds), shore], crs=lakes.crs).to_crs(4326)
        region = ee.Geometry(mapping(frame.iloc[0]))
        outline = ee.Image().byte().paint(
            ee.FeatureCollection([ee.Feature(ee.Geometry(mapping(frame.iloc[1])))]), 1, 2
        ).visualize(palette=["ffff00"])
        for month in MONTHS:
            scene = clearest_scene(region, month)
            if scene is None:
                log.warning("%s %s: no Sentinel-2 scenes", name, month)
                records.append({"lake": name, "month": month, "file": None})
                continue
            info = ee.Dictionary({
                "date": scene.date().format("YYYY-MM-dd"),
                "clear": scene.get("clear"),
                "id": scene.get("system:index"),
            }).getInfo()
            url = scene.visualize(**VIS).blend(outline).getThumbURL(
                {"region": region, "dimensions": THUMB_PX, "format": "png", "crs": REDUCE_CRS}
            )
            response = requests.get(url, timeout=HTTP_TIMEOUT_S)
            response.raise_for_status()
            path = THUMB_DIR / f"{name}_{month}_{info['date']}.png"
            path.write_bytes(response.content)
            log.info("%-9s %s -> scene %s, mean cs_cdf %.2f", name, month, info["date"], info["clear"])
            records.append({"lake": name, "month": month, "scene_date": info["date"],
                            "scene_id": info["id"], "mean_cs_cdf": info["clear"],
                            "file": str(path.relative_to(ROOT))})

    fig, axes = plt.subplots(len(LAKES), len(MONTHS), figsize=(4 * len(MONTHS), 4 * len(LAKES)))
    for ax, rec in zip(axes.ravel(), records):
        ax.set_axis_off()
        if rec["file"] is None:
            ax.set_title(f"{rec['lake']} {rec['month']}: no scene", fontsize=9)
            continue
        ax.imshow(mpimg.imread(ROOT / rec["file"]))
        ax.set_title(f"{rec['lake']}  {rec['scene_date']}  (clear {rec['mean_cs_cdf']:.2f})", fontsize=9)
    fig.suptitle("Sentinel-2 true colour, clearest scene per month (no cloud mask); "
                 "yellow = OSM shoreline", fontsize=11)
    fig.tight_layout()
    sheet = THUMB_DIR / "reference_lakes_2023.png"
    fig.savefig(sheet, dpi=110)
    plt.close(fig)
    log.info("Wrote %s", sheet.relative_to(ROOT))

    prov = {
        "script": "scripts/02b_thumbnails.py",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "earthengine_api_version": ee.__version__,
        "collection": S2_ID,
        "scene_choice": f"highest mean {CSP_ID} {CS_BAND} over the box, scale {CLEAR_SCALE_M} m, {REDUCE_CRS}",
        "cloud_mask": "none (single real scene shown)",
        "box": f"lake shoreline bounds buffered {BOX_BUFFER_M} m in EPSG:{UTM_EPSG}",
        "visualisation": VIS,
        "dimensions_px": THUMB_PX,
        "thumbnails": records,
    }
    (THUMB_DIR / "thumbnails_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
