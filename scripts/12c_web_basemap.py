"""Self-hosted basemap for the website (no runtime tile servers).

1. Satellite: Sentinel-2 SR harmonized, Cloud Score+ masked (cs_cdf >= 0.6), median of Jan-Apr 2026
   (the dry season the project studies), true colour, fetched from Earth Engine as 2 x 2 JPEG quadrants
   in EPSG:3857 so MapLibre can place each one as an image source without warping.
2. Terrain: Copernicus GLO-30 (already on disk for step 10, a surface model) resampled to Web Mercator
   and written as Mapbox terrain-RGB PNG tiles z8-z12 for MapLibre 3D terrain and hillshade.

Writes web/public/basemap/ and a provenance JSON next to it (rule 4).
Run: .venv\\Scripts\\python.exe scripts\\12c_web_basemap.py
"""
from __future__ import annotations

import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.warp import Resampling, reproject, transform_bounds

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "basemap"
EE_PROJECT = "sewage-fingerprint"
# city boundary bounds (lon 77.46-77.78, lat 12.83-13.14) plus a margin for the map frame
WEST, SOUTH, EAST, NORTH = 77.38, 12.76, 77.86, 13.21
DATE_START, DATE_END = "2026-01-01", "2026-05-01"
CS_THRESHOLD = 0.6
QUAD_PX = 2400  # width of each quadrant; ~12 m per pixel over the frame
VIS = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 2600, "gamma": 1.15}
TERRAIN_ZOOMS = range(8, 13)
DEM = ROOT / "data" / "catchments" / "dem_glo30_utm30.tif"


def merc(lon, lat):
    x = lon * 20037508.34 / 180
    y = math.log(math.tan((90 + lat) * math.pi / 360)) * 20037508.34 / math.pi
    return x, y


def satellite():
    import ee
    ee.Initialize(project=EE_PROJECT)
    region = ee.Geometry.Rectangle([WEST, SOUTH, EAST, NORTH], None, False)
    s2 = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region).filterDate(DATE_START, DATE_END)
          .linkCollection(ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"), ["cs_cdf"]))
    n_scenes = s2.size().getInfo()
    comp = s2.map(lambda im: im.updateMask(im.select("cs_cdf").gte(CS_THRESHOLD))).median()
    rgb = comp.visualize(**VIS)
    x0, y0 = merc(WEST, SOUTH)
    x1, y1 = merc(EAST, NORTH)
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    quads = []
    for qi, (qx0, qx1) in enumerate([(x0, xm), (xm, x1)]):
        for qj, (qy0, qy1) in enumerate([(ym, y1), (y0, ym)]):  # top row first
            w = QUAD_PX
            h = round(QUAD_PX * (qy1 - qy0) / (qx1 - qx0))
            geom = ee.Geometry.Rectangle([qx0, qy0, qx1, qy1], "EPSG:3857", False)
            url = rgb.getThumbURL({"region": geom, "dimensions": f"{w}x{h}", "crs": "EPSG:3857", "format": "jpg"})
            r = requests.get(url, timeout=600)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            name = f"s2_{'nw' if qj == 0 and qi == 0 else 'ne' if qj == 0 else 'sw' if qi == 0 else 'se'}.jpg"
            img.save(OUT / name, quality=84, optimize=True, progressive=True)
            inv = lambda x, y: (x * 180 / 20037508.34, math.degrees(2 * math.atan(math.exp(y * math.pi / 20037508.34)) - math.pi / 2))
            corners = [inv(qx0, qy1), inv(qx1, qy1), inv(qx1, qy0), inv(qx0, qy0)]  # tl, tr, br, bl
            quads.append({"file": name, "width": img.width, "height": img.height,
                          "coordinates": [[round(a, 6), round(b, 6)] for a, b in corners]})
            print("  ", name, img.size, f"{(OUT / name).stat().st_size / 1e6:.2f} MB")
    return {"collection": "COPERNICUS/S2_SR_HARMONIZED", "cloud_mask": "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED cs_cdf >= 0.6",
            "date_range": [DATE_START, DATE_END], "n_scenes": n_scenes, "reducer": "median", "visualisation": VIS,
            "crs": "EPSG:3857", "approx_scale_m": round((x1 - x0) / 2 / QUAD_PX, 1), "ee_version": ee.__version__,
            "quadrants": quads}


def tile_bounds(z, x, y):
    n = 2 ** z
    size = 2 * 20037508.34 / n
    minx = -20037508.34 + x * size
    maxy = 20037508.34 - y * size
    return minx, maxy - size, minx + size, maxy


def terrain():
    out = OUT / "terrain"
    count = 0
    with rasterio.open(DEM) as src:
        dem = src.read(1).astype("float32")
        nodata = src.nodata
        b = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        for z in TERRAIN_ZOOMS:
            n = 2 ** z
            tx0 = int((b[0] + 180) / 360 * n); tx1 = int((b[2] + 180) / 360 * n)
            ty = lambda lat: int((1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n)
            for x in range(tx0, tx1 + 1):
                for y in range(ty(b[3]), ty(b[1]) + 1):
                    minx, miny, maxx, maxy = tile_bounds(z, x, y)
                    dst = np.full((256, 256), np.nan, dtype="float32")
                    reproject(dem, dst, src_transform=src.transform, src_crs=src.crs, src_nodata=nodata,
                              dst_transform=rasterio.transform.from_bounds(minx, miny, maxx, maxy, 256, 256),
                              dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.bilinear)
                    if np.isnan(dst).all():
                        continue
                    valid = dst[~np.isnan(dst)]
                    dst = np.where(np.isnan(dst), float(np.median(valid)), dst)  # edge padding only, outside the DEM
                    v = np.round((dst + 10000) * 10).astype("int64")  # Mapbox terrain-RGB encoding
                    rgb = np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255], axis=-1).astype("uint8")
                    p = out / str(z) / str(x)
                    p.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(rgb).save(p / f"{y}.png", optimize=True)
                    count += 1
    return {"source": "data/catchments/dem_glo30_utm30.tif (Copernicus GLO-30, a surface model incl. buildings/trees)",
            "encoding": "mapbox terrain-RGB: height = -10000 + (R*65536 + G*256 + B) * 0.1",
            "zooms": [min(TERRAIN_ZOOMS), max(TERRAIN_ZOOMS)], "tile_size": 256, "tiles": count, "bounds": [round(v, 4) for v in b],
            "resampling": "bilinear to EPSG:3857; cells outside the DEM padded with the tile median (outside the study area)"}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    print("terrain tiles ...")
    t = terrain()
    print("  ", t["tiles"], "tiles")
    print("satellite mosaic from Earth Engine ...")
    s = satellite()
    prov = {"script": "scripts/12c_web_basemap.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "frame_wgs84": [WEST, SOUTH, EAST, NORTH], "satellite": s, "terrain": t,
            "attribution": "Contains modified Copernicus Sentinel data 2026; Copernicus GLO-30 DEM"}
    (OUT / "basemap.json").write_text(json.dumps(prov, indent=1), encoding="utf-8")
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"basemap total {total / 1e6:.1f} MB")
