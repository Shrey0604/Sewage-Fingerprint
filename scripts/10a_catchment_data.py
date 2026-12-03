"""Step 10a: data for catchments (exploratory, proposal RQ5). KSPCB not used.

Downloads, on ONE 30 m grid in EPSG:32643 covering the Bengaluru boundary + 10 km:
  dem_glo30_utm30.tif        Copernicus GLO-30 (COPERNICUS/DEM/GLO30, band DEM), bilinear
                             to the grid. NOTE: GLO-30 is a surface model (includes
                             buildings and trees), a known limitation in a dense city.
  builtup_frac_utm30.tif     ESA WorldCover v200 class 50 (built-up) as the fraction of
                             10 m pixels in each 30 m cell (reduceResolution mean)
and from OpenStreetMap (osmnx, bounding box of the grid):
  osm_waterways.gpkg         waterway = drain / canal / stream (lines)
  osm_wastewater_plants.gpkg man_made = wastewater_plant (points / polygons)

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\10a_catchment_data.py
Outputs in data/catchments/, plus data_provenance.json.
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
import numpy as np
import osmnx as ox
import rasterio
import requests
from rasterio.io import MemoryFile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "catchments"
EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
CELL_M = 30
BUFFER_M = 10_000
BOUNDARY_QUERY = "Bengaluru, Karnataka, India"
DEM_ID = "COPERNICUS/DEM/GLO30"
WORLDCOVER_ID = "ESA/WorldCover/v200"
BUILT_CLASS = 50
WATERWAY_TAGS = {"waterway": ["drain", "canal", "stream"]}
STP_TAGS = {"man_made": "wastewater_plant"}
OVERPASS_URLS = ("https://overpass-api.de/api", "https://maps.mail.ru/osm/tools/overpass/api")
HTTP_TIMEOUT_S = 300
OVERPASS_TIMEOUT_S = 120

log = logging.getLogger("10a_data")


def grid() -> tuple[list[float], int, int, gpd.GeoSeries]:
    """30 m grid (crs_transform, width, height) over the city boundary + BUFFER_M, snapped to 30 m."""
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(ROOT / "data" / "osm_cache")
    boundary = ox.geocode_to_gdf(BOUNDARY_QUERY).to_crs(UTM_EPSG)
    area = boundary.buffer(BUFFER_M)
    minx, miny, maxx, maxy = area.total_bounds
    x0, y1 = math.floor(minx / CELL_M) * CELL_M, math.ceil(maxy / CELL_M) * CELL_M
    width, height = math.ceil((maxx - x0) / CELL_M), math.ceil((y1 - miny) / CELL_M)
    return [CELL_M, 0, x0, 0, -CELL_M, y1], width, height, area


def download(image: ee.Image, transform: list[float], width: int, height: int, path: Path, nodata: float) -> dict:
    """Download one band on the grid as GeoTIFF, then rewrite it as a Cloud-Optimized GeoTIFF."""
    url = image.getDownloadURL({"crs": f"EPSG:{UTM_EPSG}", "crs_transform": transform,
                                "dimensions": f"{width}x{height}", "format": "GEO_TIFF"})
    resp = requests.get(url, timeout=HTTP_TIMEOUT_S)
    resp.raise_for_status()
    with MemoryFile(resp.content) as mem, mem.open() as src:
        data = src.read(1)
        profile = src.profile
    profile.update(driver="COG", compress="DEFLATE", nodata=nodata, BIGTIFF="IF_SAFER")
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)
    finite = data[np.isfinite(data) & (data != nodata)]
    return {"file": str(path.relative_to(ROOT)), "shape": list(data.shape), "min": float(finite.min()),
            "max": float(finite.max()), "nodata_cells": int((~np.isfinite(data) | (data == nodata)).sum())}


def osm_features(tags: dict, bbox: tuple[float, float, float, float]) -> gpd.GeoDataFrame:
    """osmnx features in a lon/lat bbox, trying each Overpass endpoint."""
    last = None
    for url in OVERPASS_URLS:
        ox.settings.overpass_url = url
        try:
            return ox.features_from_bbox(bbox=bbox, tags=tags).reset_index()
        except (requests.ConnectionError, requests.Timeout, ox._errors.ResponseStatusCodeError) as exc:
            log.warning("Overpass %s failed (%s)", url, type(exc).__name__)
            last = exc
    raise RuntimeError("All Overpass endpoints failed") from last


def raster_info(path: Path, nodata: float) -> dict:
    """Summary of an already-downloaded raster (rerun without downloading again)."""
    with rasterio.open(path) as src:
        data = src.read(1)
    finite = data[np.isfinite(data) & (data != nodata)]
    return {"file": str(path.relative_to(ROOT)), "shape": list(data.shape), "min": float(finite.min()),
            "max": float(finite.max()), "nodata_cells": int((~np.isfinite(data) | (data == nodata)).sum())}


def main() -> None:
    """Grid -> DEM and built-up fraction from Earth Engine -> OSM waterways and plants -> provenance.

    Idempotent: files already present are kept and only summarised.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    ox.settings.requests_timeout = OVERPASS_TIMEOUT_S
    ox.settings.overpass_rate_limit = False  # the status check could stall indefinitely on a mirror
    ee.Initialize(project=EE_PROJECT)
    transform, width, height, area = grid()
    log.info("Grid: %d x %d cells of %d m (%.0f km2)", width, height, CELL_M, width * height * CELL_M ** 2 / 1e6)
    region = ee.Geometry(area.to_crs(4326).union_all().envelope.__geo_interface__)

    dem_path, built_path = OUT / "dem_glo30_utm30.tif", OUT / "builtup_frac_utm30.tif"
    if dem_path.exists():
        dem_info = raster_info(dem_path, -9999.0)
    else:
        dem_col = ee.ImageCollection(DEM_ID).filterBounds(region).select("DEM")
        dem = dem_col.mosaic().setDefaultProjection(dem_col.first().projection()).resample("bilinear").toFloat()
        dem_info = download(dem.unmask(-9999), transform, width, height, dem_path, -9999.0)
    log.info("DEM: %s", dem_info)
    if built_path.exists():
        built_info = raster_info(built_path, -1.0)
    else:
        wc = ee.Image(ee.ImageCollection(WORLDCOVER_ID).first()).select("Map")
        built = (wc.eq(BUILT_CLASS).toFloat().reduceResolution(ee.Reducer.mean(), maxPixels=64)
                 .reproject(crs=f"EPSG:{UTM_EPSG}", crsTransform=transform))
        built_info = download(built.unmask(-1), transform, width, height, built_path, -1.0)
    log.info("Built-up fraction: %s", built_info)

    west, south, east, north = area.to_crs(4326).total_bounds
    bbox = (west, south, east, north)
    ways_path, plants_path = OUT / "osm_waterways.gpkg", OUT / "osm_wastewater_plants.gpkg"
    if ways_path.exists():
        ways = gpd.read_file(ways_path)
    else:
        ways = osm_features(WATERWAY_TAGS, bbox)
        ways = ways[ways.geom_type.isin(["LineString", "MultiLineString"])].to_crs(UTM_EPSG)
        ways = ways[[c for c in ("element", "id", "waterway", "name", "geometry") if c in ways.columns]]
        ways.to_file(ways_path, driver="GPKG")
    if plants_path.exists():
        plants = gpd.read_file(plants_path)
    else:
        plants = osm_features(STP_TAGS, bbox).to_crs(UTM_EPSG)
        plants = plants[[c for c in ("element", "id", "name", "operator", "capacity", "geometry") if c in plants.columns]]
        plants.to_file(plants_path, driver="GPKG")
    log.info("OSM: %d waterway lines (%.0f km), %d wastewater plant features", len(ways),
             ways.length.sum() / 1000, len(plants))

    prov = {"script": "scripts/10a_catchment_data.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "label": "exploratory (proposal RQ5)", "earthengine_api_version": ee.__version__,
            "grid": {"crs": f"EPSG:{UTM_EPSG}", "crs_transform": transform, "width": width, "height": height,
                     "extent": f"OSM boundary '{BOUNDARY_QUERY}' + {BUFFER_M} m buffer, snapped to {CELL_M} m"},
            "dem": {"collection": DEM_ID, "band": "DEM", "resampling": "bilinear", "nodata": -9999, **dem_info,
                    "limitation": "GLO-30 is a digital surface model (buildings and trees included)"},
            "builtup": {"collection": WORLDCOVER_ID, "class": BUILT_CLASS,
                        "method": "fraction of 10 m pixels with Map == 50 per 30 m cell (reduceResolution mean)", **built_info},
            "osm": {"waterway_tags": WATERWAY_TAGS, "n_waterways": len(ways), "waterway_km": float(ways.length.sum() / 1000),
                    "waterway_counts": ways["waterway"].value_counts().to_dict(), "stp_tags": STP_TAGS,
                    "n_stp_features": len(plants), "overpass_url": ox.settings.overpass_url, "licence": "ODbL"}}
    (OUT / "data_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
