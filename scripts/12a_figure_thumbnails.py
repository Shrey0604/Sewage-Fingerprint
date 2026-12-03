"""Step 12a: Landsat true-colour scenes for figure F2 (Bellandur Mar 2017 and Mar 2023, Jakkur Mar 2023).

For each lake and month: the Landsat 8/9 C2 L2 scene with the highest clear share (QA_PIXEL bits
0-5 clear) over the lake box (lake + 300 m), visualised as true colour (SR_B4/B3/B2, scaled
reflectance 0-0.25, gamma 1.2, as in step 02d) and downloaded as an RGB GeoTIFF on a 30 m grid in
EPSG:32643 so the shoreline can be overlaid exactly. No cloud mask is applied to the picture.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\12a_figure_thumbnails.py
Outputs: outputs/figures/data/landsat_<lake>_<YYYY-MM>.tif, landsat_thumbnails_provenance.json
"""
from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import ee
import geopandas as gpd
import requests
from shapely.geometry import mapping

from landsat_common import L8_ID, qa_clear, scaled

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "figures" / "data"
EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
SCALE_M = 30
BOX_BUFFER_M = 300
MIN_ASPECT = 1.85  # width / height of the figure panels
L9_ID = "LANDSAT/LC09/C02/T1_L2"
VIS = {"bands": ["SR_B4", "SR_B3", "SR_B2"], "min": 0.0, "max": 0.25, "gamma": 1.2}
SCENES = [("Bellandur", "L001", "2017-03"), ("Bellandur", "L001", "2023-03"), ("Jakkur", "L006", "2023-03"),
          ("Jakkur", "L006", "2023-02"), ("Jakkur", "L006", "2024-03")]
HTTP_TIMEOUT_S = 180

log = logging.getLogger("12a_thumbs")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    ee.Initialize(project=EE_PROJECT)
    lakes = gpd.read_file(ROOT / "data" / "lakes.gpkg", layer="lakes").set_index("lake_id").to_crs(UTM_EPSG)
    records = []
    for name, lid, ym in SCENES:
        minx, miny, maxx, maxy = lakes.loc[lid].geometry.buffer(BOX_BUFFER_M).bounds
        if (maxx - minx) / (maxy - miny) < MIN_ASPECT:  # widen narrow boxes so all panels share one shape
            grow = (MIN_ASPECT * (maxy - miny) - (maxx - minx)) / 2
            minx, maxx = minx - grow, maxx + grow
        x0, y1 = math.floor(minx / SCALE_M) * SCALE_M, math.ceil(maxy / SCALE_M) * SCALE_M
        w, h = math.ceil((maxx - x0) / SCALE_M), math.ceil((y1 - miny) / SCALE_M)
        box = gpd.GeoSeries.from_xy([x0, x0 + w * SCALE_M], [y1 - h * SCALE_M, y1], crs=UTM_EPSG).to_crs(4326)
        region = ee.Geometry.Rectangle([box.x.min(), box.y.min(), box.x.max(), box.y.max()])
        start = ee.Date(f"{ym}-01")
        col = (ee.ImageCollection(L8_ID).merge(ee.ImageCollection(L9_ID))
               .filterBounds(region).filterDate(start, start.advance(1, "month")))
        scored = col.map(lambda img: img.set("clear", qa_clear(img).reduceRegion(
            reducer=ee.Reducer.mean(), geometry=region, scale=SCALE_M, crs=f"EPSG:{UTM_EPSG}").get("QA_PIXEL")))
        scene = ee.Image(scored.sort("clear", False).first())
        info = ee.Dictionary({"date": scene.date().format("YYYY-MM-dd"), "clear": scene.get("clear"),
                              "id": scene.get("system:id"), "n_scenes": col.size()}).getInfo()
        url = scaled(scene).visualize(**VIS).getDownloadURL({
            "crs": f"EPSG:{UTM_EPSG}", "crs_transform": [SCALE_M, 0, x0, 0, -SCALE_M, y1],
            "dimensions": f"{w}x{h}", "format": "GEO_TIFF"})
        resp = requests.get(url, timeout=HTTP_TIMEOUT_S)
        resp.raise_for_status()
        path = OUT / f"landsat_{name}_{ym}.tif"
        path.write_bytes(resp.content)
        log.info("%s %s: %s (clear %.2f of %d scenes)", name, ym, info["date"], info["clear"], info["n_scenes"])
        records.append({"lake": name, "lake_id": lid, "month": ym, "scene_id": info["id"], "scene_date": info["date"],
                        "clear_share_box": info["clear"], "n_scenes_in_month": info["n_scenes"],
                        "file": str(path.relative_to(ROOT)), "grid": {"crs": f"EPSG:{UTM_EPSG}",
                        "crs_transform": [SCALE_M, 0, x0, 0, -SCALE_M, y1], "width": w, "height": h}})
    (OUT / "landsat_thumbnails_provenance.json").write_text(json.dumps({
        "script": "scripts/12a_figure_thumbnails.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "earthengine_api_version": ee.__version__, "collections": [L8_ID, L9_ID],
        "selection": "highest QA_PIXEL clear share (bits 0-5) over lake box + 300 m in the month; reduceRegion mean, "
                     f"scale {SCALE_M} m, EPSG:{UTM_EPSG}", "visualisation": VIS,
        "scale_factors": "SR * 0.0000275 - 0.2", "cloud_mask_applied_to_picture": False, "scenes": records},
        indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
