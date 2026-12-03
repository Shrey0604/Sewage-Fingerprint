"""Regional context around Bengaluru for the website map (display only).

The 10 m city tiles (12d) cover only the study frame, so the map showed black beyond it. This adds:
1. A lower-resolution Sentinel-2 Jan-Apr 2026 median (Cloud Score+ cs_cdf >= 0.6) of the surrounding region,
   ~58 m per pixel, as WebP XYZ tiles z7-z11 (web/public/basemap/s2wide/). The site draws it dimmed and
   desaturated so Bengaluru stays the focus.
2. Terrain-RGB tiles z7-z12 over the same region, so 3D terrain has no cliff at the old frame edge:
   regional Copernicus GLO-30 (120 m) with the project's 30 m city DEM on top where it exists.

Run: .venv\\Scripts\\python.exe scripts\\12e_web_regional_context.py
"""
from __future__ import annotations

import io
import json
import math
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.warp import Resampling, reproject

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "basemap"
CACHE = ROOT / "data" / "ee_cache"
EE_PROJECT = "sewage-fingerprint"
WIDE = (76.95, 12.35, 78.30, 13.62)
UNITS_PER_PX = 60.0
GRID = 4
VIS = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 2600, "gamma": 1.15}
BG = (17, 16, 14)
R = 20037508.342789244
CITY_DEM = ROOT / "data" / "catchments" / "dem_glo30_utm30.tif"


def merc(lon, lat):
    return lon * R / 180, math.log(math.tan((90 + lat) * math.pi / 360)) * R / math.pi


def fetch(url, tries=5):
    import time
    for k in range(tries):
        r = requests.get(url, timeout=900)
        if r.status_code in (429, 500, 502, 503, 504) and k < tries - 1:
            time.sleep(8 * (k + 1))
            continue
        r.raise_for_status()
        return r.content


def tile_range(z, x0, y0, x1, y1):
    span = 2 * R / 2 ** z
    return span, range(int((x0 + R) // span), int((x1 + R) // span) + 1), range(int((R - y1) // span), int((R - y0) // span) + 1)


def satellite(ee):
    region = ee.Geometry.Rectangle(list(WIDE), None, False)
    col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region).filterDate("2026-01-01", "2026-05-01")
           .linkCollection(ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"), ["cs_cdf"]))
    n = col.size().getInfo()
    rgb = col.map(lambda im: im.updateMask(im.select("cs_cdf").gte(0.6))).median().visualize(**VIS)
    x0, y0 = merc(WIDE[0], WIDE[1]); x1, y1 = merc(WIDE[2], WIDE[3])
    W, H = round((x1 - x0) / UNITS_PER_PX), round((y1 - y0) / UNITS_PER_PX)
    cache = CACHE / "web_s2_regional_2026.png"
    if cache.exists() and Image.open(cache).size == (W, H):
        mosaic = Image.open(cache).convert("RGB")
    else:
        xs = [round(i * W / GRID) for i in range(GRID + 1)]
        ys = [round(j * H / GRID) for j in range(GRID + 1)]
        jobs = []
        for i in range(GRID):
            for j in range(GRID):
                gx0, gx1 = x0 + xs[i] * UNITS_PER_PX, x0 + xs[i + 1] * UNITS_PER_PX
                gy1, gy0 = y1 - ys[j] * UNITS_PER_PX, y1 - ys[j + 1] * UNITS_PER_PX
                geom = ee.Geometry.Rectangle([gx0, gy0, gx1, gy1], "EPSG:3857", False)
                jobs.append(((xs[i], ys[j]), rgb.getThumbURL({"region": geom, "dimensions": f"{xs[i + 1] - xs[i]}x{ys[j + 1] - ys[j]}", "crs": "EPSG:3857", "format": "png"})))
        mosaic = Image.new("RGB", (W, H), BG)
        with ThreadPoolExecutor(3) as ex:
            for (pos, _), raw in zip(jobs, ex.map(lambda j: fetch(j[1]), jobs)):
                mosaic.paste(Image.open(io.BytesIO(raw)).convert("RGB"), pos)
        CACHE.mkdir(parents=True, exist_ok=True)
        mosaic.save(cache)
    out = OUT / "s2wide"
    shutil.rmtree(out, ignore_errors=True)
    count = size = 0
    for z in range(7, 12):
        span, xr, yr = tile_range(z, x0, y0, x1, y1)
        upp = span / 256
        level = mosaic.resize((max(1, round(W * UNITS_PER_PX / upp)), max(1, round(H * UNITS_PER_PX / upp))), Image.Resampling.LANCZOS)
        for tx in xr:
            for ty in yr:
                ox, oy = round((-R + tx * span - x0) / upp), round((y1 - (R - ty * span)) / upp)
                tile = Image.new("RGB", (256, 256), BG)
                tile.paste(level.crop((max(0, ox), max(0, oy), min(level.width, ox + 256), min(level.height, oy + 256))), (max(0, -ox), max(0, -oy)))
                p = out / str(z) / str(tx); p.mkdir(parents=True, exist_ok=True)
                tile.save(p / f"{ty}.webp", "WEBP", quality=78, method=5)
                count += 1; size += (p / f"{ty}.webp").stat().st_size
    return {"collection": "COPERNICUS/S2_SR_HARMONIZED", "cloud_mask": "Cloud Score+ cs_cdf >= 0.6", "date_range": ["2026-01-01", "2026-05-01"],
            "n_scenes": n, "reducer": "median", "visualisation": VIS, "units_per_px": UNITS_PER_PX,
            "tiles": {"url": "/basemap/s2wide/{z}/{x}/{y}.webp", "minzoom": 7, "maxzoom": 11, "tileSize": 256, "bounds": list(WIDE), "count": count, "bytes": size}}


def regional_dem(ee):
    tif = CACHE / "web_dem_regional_120m.tif"
    if not tif.exists():
        dem = ee.ImageCollection("COPERNICUS/DEM/GLO30").select("DEM").filterBounds(ee.Geometry.Rectangle(list(WIDE))).mosaic()
        url = dem.getDownloadURL({"region": ee.Geometry.Rectangle(list(WIDE), None, False), "scale": 120, "crs": "EPSG:4326", "format": "GEO_TIFF"})
        raw = fetch(url)
        if raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                raw = zf.read([n for n in zf.namelist() if n.endswith(".tif")][0])
        CACHE.mkdir(parents=True, exist_ok=True)
        tif.write_bytes(raw)
    return tif


def terrain(reg_tif: Path):
    out = OUT / "terrain"
    shutil.rmtree(out, ignore_errors=True)
    x0, y0 = merc(WIDE[0], WIDE[1]); x1, y1 = merc(WIDE[2], WIDE[3])
    count = 0
    with rasterio.open(reg_tif) as reg, rasterio.open(CITY_DEM) as city:
        rd, cd = reg.read(1).astype("float32"), city.read(1).astype("float32")
        for z in range(7, 13):
            span, xr, yr = tile_range(z, x0, y0, x1, y1)
            for tx in xr:
                for ty in yr:
                    minx, maxy = -R + tx * span, R - ty * span
                    tr = rasterio.transform.from_bounds(minx, maxy - span, minx + span, maxy, 256, 256)
                    a = np.full((256, 256), np.nan, "float32")
                    reproject(rd, a, src_transform=reg.transform, src_crs=reg.crs, src_nodata=reg.nodata, dst_transform=tr, dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.bilinear)
                    b = np.full((256, 256), np.nan, "float32")
                    reproject(cd, b, src_transform=city.transform, src_crs=city.crs, src_nodata=city.nodata, dst_transform=tr, dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.bilinear)
                    a = np.where(np.isnan(b), a, b)
                    if np.isnan(a).all():
                        continue
                    a = np.where(np.isnan(a), float(np.nanmedian(a)), a)
                    v = np.round((a + 10000) * 10).astype("int64")
                    rgb = np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255], -1).astype("uint8")
                    p = out / str(z) / str(tx); p.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(rgb).save(p / f"{ty}.png", optimize=True)
                    count += 1
    return {"source": "Copernicus GLO-30 regional mosaic at 120 m (Earth Engine COPERNICUS/DEM/GLO30), with data/catchments/dem_glo30_utm30.tif (30 m) on top inside the study area",
            "encoding": "mapbox terrain-RGB", "zooms": [7, 12], "tile_size": 256, "tiles": count, "bounds": list(WIDE)}


if __name__ == "__main__":
    import ee
    ee.Initialize(project=EE_PROJECT)
    print("regional satellite ..."); s = satellite(ee); print("  ", s["tiles"]["count"], "tiles", round(s["tiles"]["bytes"] / 1e6, 1), "MB")
    print("regional DEM ..."); t = terrain(regional_dem(ee)); print("  ", t["tiles"], "terrain tiles")
    p = OUT / "basemap.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta["satellite_regional"] = s
    meta["terrain"] = t
    meta["regional_script"] = "scripts/12e_web_regional_context.py"
    meta["regional_run_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print("done")
