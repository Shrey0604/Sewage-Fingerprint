"""High-resolution imagery for the website (display only, never used in any analysis).

1. Basemap tiles: Sentinel-2 SR harmonized, Cloud Score+ (cs_cdf >= 0.6), median Jan-Apr 2026, true colour,
   fetched at ~10 m (Sentinel-2's native resolution) in EPSG:3857 as a 4 x 4 grid, stitched, lightly sharpened
   and cut into 256 px WebP XYZ tiles z9-z14 (z14 ~ 9.5 m per pixel). MapLibre over-zooms beyond z14.
2. Lake scenes for the story: Sentinel-2 Jan-Apr median of Bellandur (2017 and 2023) and Jakkur (2024) on the
   same UTM 43N boxes as figure F2, at 10 m. Shares shown next to them stay the Landsat values (the feature).

Writes web/public/basemap/s2tiles/, web/public/data/scenes_s2/ and provenance JSON (rule 4).
Run: .venv\\Scripts\\python.exe scripts\\12d_web_hires_imagery.py
"""
from __future__ import annotations

import io
import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
TILES = ROOT / "web" / "public" / "basemap" / "s2tiles"
SCENES = ROOT / "web" / "public" / "data" / "scenes_s2"
EE_PROJECT = "sewage-fingerprint"
WEST, SOUTH, EAST, NORTH = 77.38, 12.76, 77.86, 13.21
GRID = 4
UNITS_PER_PX = 10.0  # EPSG:3857 units per pixel (~9.7 m on the ground at 13 N)
VIS = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 2600, "gamma": 1.15}
ZOOMS = range(9, 15)
BG = (17, 16, 14)
R = 20037508.342789244


def merc(lon, lat):
    return lon * R / 180, math.log(math.tan((90 + lat) * math.pi / 360)) * R / math.pi


def s2_composite(ee, region, start, end):
    col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region).filterDate(start, end)
           .linkCollection(ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"), ["cs_cdf"]))
    n = col.size().getInfo()
    img = col.map(lambda im: im.updateMask(im.select("cs_cdf").gte(0.6))).median()
    return img, n


def fetch(url):
    r = requests.get(url, timeout=900)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def basemap(ee):
    region = ee.Geometry.Rectangle([WEST, SOUTH, EAST, NORTH], None, False)
    comp, n = s2_composite(ee, region, "2026-01-01", "2026-05-01")
    rgb = comp.visualize(**VIS)
    x0, y0 = merc(WEST, SOUTH)
    x1, y1 = merc(EAST, NORTH)
    W = round((x1 - x0) / UNITS_PER_PX)
    H = round((y1 - y0) / UNITS_PER_PX)
    xs = [round(i * W / GRID) for i in range(GRID + 1)]
    ys = [round(j * H / GRID) for j in range(GRID + 1)]
    jobs = []
    for i in range(GRID):
        for j in range(GRID):
            px0, px1, py0, py1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            gx0, gx1 = x0 + px0 * UNITS_PER_PX, x0 + px1 * UNITS_PER_PX
            gy1, gy0 = y1 - py0 * UNITS_PER_PX, y1 - py1 * UNITS_PER_PX
            geom = ee.Geometry.Rectangle([gx0, gy0, gx1, gy1], "EPSG:3857", False)
            url = rgb.getThumbURL({"region": geom, "dimensions": f"{px1 - px0}x{py1 - py0}", "crs": "EPSG:3857", "format": "png"})
            jobs.append(((px0, py0), url))
    cache = ROOT / "data" / "ee_cache" / "web_s2_mosaic_2026.png"
    if cache.exists() and Image.open(cache).size == (W, H):
        mosaic = Image.open(cache).convert("RGB")
        print("  mosaic from cache", cache.name)
    else:
        mosaic = Image.new("RGB", (W, H), BG)
        with ThreadPoolExecutor(4) as ex:
            for (pos, _), img in zip(jobs, ex.map(lambda j: fetch(j[1]), jobs)):
                mosaic.paste(img, pos)
                print("  piece", pos, img.size)
        cache.parent.mkdir(parents=True, exist_ok=True)
        mosaic.save(cache)
    mosaic = mosaic.filter(ImageFilter.UnsharpMask(radius=1.1, percent=55, threshold=2))
    # feather the outer ~3 km to transparent so the sharp city blends into the dimmed regional layer (12e)
    import numpy as np
    feather = 300
    ex = np.minimum(np.arange(W, dtype="int32"), W - 1 - np.arange(W, dtype="int32"))[None, :]
    ey = np.minimum(np.arange(H, dtype="int32"), H - 1 - np.arange(H, dtype="int32"))[:, None]
    alpha = (np.clip(np.minimum(ex, ey).astype("float32") / feather, 0, 1) ** 1.5 * 255).astype("uint8")
    mosaic = mosaic.convert("RGBA")
    mosaic.putalpha(Image.fromarray(alpha))
    count, size = 0, 0
    import shutil
    shutil.rmtree(TILES, ignore_errors=True)
    for z in ZOOMS:
        span = 2 * R / 2 ** z
        upp = span / 256  # target EPSG:3857 units per tile pixel
        scale = UNITS_PER_PX / upp
        level = mosaic.resize((max(1, round(W * scale)), max(1, round(H * scale))), Image.Resampling.LANCZOS)
        tx0, tx1 = int((x0 + R) // span), int((x1 + R) // span)
        ty0, ty1 = int((R - y1) // span), int((R - y0) // span)
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                ox = round((-R + tx * span - x0) / upp)
                oy = round((y1 - (R - ty * span)) / upp)
                tile = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
                tile.paste(level.crop((max(0, ox), max(0, oy), min(level.width, ox + 256), min(level.height, oy + 256))), (max(0, -ox), max(0, -oy)))
                p = TILES / str(z) / str(tx)
                p.mkdir(parents=True, exist_ok=True)
                f = p / f"{ty}.webp"
                if tile.getbbox() is None:
                    continue
                tile.save(f, "WEBP", quality=82, method=5)
                count += 1
                size += f.stat().st_size
        print(f"  z{z} done")
    return {"collection": "COPERNICUS/S2_SR_HARMONIZED", "cloud_mask": "Cloud Score+ cs_cdf >= 0.6", "date_range": ["2026-01-01", "2026-05-01"],
            "n_scenes": n, "reducer": "median", "visualisation": VIS, "crs": "EPSG:3857", "units_per_px": UNITS_PER_PX,
            "mosaic_px": [W, H], "sharpen": "PIL UnsharpMask radius 1.1, 55 %, threshold 2 (display only)",
            "tiles": {"url": "/basemap/s2tiles/{z}/{x}/{y}.webp", "minzoom": min(ZOOMS), "maxzoom": max(ZOOMS), "tileSize": 256,
                      "bounds": [WEST, SOUTH, EAST, NORTH], "count": count, "bytes": size}}


def scenes(ee):
    prov = json.loads((ROOT / "outputs" / "figures" / "data" / "landsat_thumbnails_provenance.json").read_text(encoding="utf-8"))
    wanted = {("L001", "2017"), ("L001", "2023"), ("L006", "2024")}
    out = []
    SCENES.mkdir(parents=True, exist_ok=True)
    for s in prov["scenes"]:
        key = (s["lake_id"], s["month"][:4])
        if key not in wanted:
            continue
        wanted.discard(key)
        t = s["grid"]["crs_transform"]
        w, h = s["grid"]["width"], s["grid"]["height"]
        x0, y1 = t[2], t[5]
        x1, y0 = x0 + w * t[0], y1 + h * t[4]
        geom = ee.Geometry.Rectangle([x0, y0, x1, y1], "EPSG:32643", False)
        yr = s["month"][:4]
        comp, n = s2_composite(ee, geom, f"{yr}-01-01", f"{yr}-05-01")
        if n == 0:
            print("  no Sentinel-2 scenes for", key)
            continue
        px = (round((x1 - x0) / 10), round((y1 - y0) / 10))
        url = comp.visualize(**VIS).getThumbURL({"region": geom, "dimensions": f"{px[0]}x{px[1]}", "crs": "EPSG:32643", "format": "png"})
        img = fetch(url)
        big = img.resize((img.width * 3, img.height * 3), Image.Resampling.LANCZOS).filter(ImageFilter.UnsharpMask(radius=1.4, percent=45, threshold=2))
        name = f"s2_{s['lake']}_{yr}.webp"
        big.save(SCENES / name, "WEBP", quality=88, method=6)
        out.append({"lake_id": s["lake_id"], "lake": s["lake"], "year": int(yr), "file": f"scenes_s2/{name}", "width": big.width, "height": big.height,
                    "n_scenes": n, "date_range": [f"{yr}-01-01", f"{yr}-05-01"], "grid_epsg32643": [x0, y0, x1, y1], "scale_m": 10,
                    "display_upscale": 3})
        print("  scene", name, img.size, "->", big.size, "from", n, "scenes")
    return out


if __name__ == "__main__":
    import ee
    ee.Initialize(project=EE_PROJECT)
    if not (SCENES / "scenes_s2.json").exists():
        print("lake scenes ...")
        sc = scenes(ee)
        (SCENES / "scenes_s2.json").write_text(json.dumps({"script": "scripts/12d_web_hires_imagery.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "collection": "COPERNICUS/S2_SR_HARMONIZED + Cloud Score+ cs_cdf >= 0.6, median Jan-Apr", "visualisation": VIS,
        "note": "Display only. Lake outlines and the water / green / bare shares shown beside them come from Landsat (outputs/landsat_dry_season_yearly.csv).",
            "ee_version": ee.__version__, "scenes": sc}, indent=1), encoding="utf-8")
    print("basemap tiles ...")
    b = basemap(ee)
    p = ROOT / "web" / "public" / "basemap" / "basemap.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta["satellite_tiles"] = b
    meta["satellite_tiles_script"] = "scripts/12d_web_hires_imagery.py"
    meta["satellite_tiles_run_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"tiles: {b['tiles']['count']} files, {b['tiles']['bytes'] / 1e6:.1f} MB")
