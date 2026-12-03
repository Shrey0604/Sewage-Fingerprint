"""Step 03a: calibrate the Landsat NDMI threshold that splits wet green from dry green.

Wet green = floating weeds on water: green (NDVI > 0.3), non-water (MNDWI <= 0)
pixels inside Bellandur and Varthur (50 m inset) in Jan-Apr 2017-2018, before the
documented drainage, when Landsat and thumbnails show both lakes green from shore
to shore. Dry green = green, non-water pixels in the land ring 100-300 m around the
same lakes (other lakes removed) in April 2017 and April 2018 (dry grass, trees, crops).
The two lakes are weighted equally (each lake's histogram normalised to 1).

Threshold t minimises P(dry green NDMI > t) + P(wet green NDMI <= t).

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\03a_wet_green_calibration.py

Outputs:
    outputs/landsat_ndmi_threshold.json, outputs/landsat_ndmi_threshold_histogram.csv,
    outputs/landsat_ndmi_threshold_histogram.png
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import ee
import geopandas as gpd
import numpy as np

from landsat_common import (
    L8_ID, L9_ID, LANDSAT_SCALE_M, MNDWI_WATER_MIN, NDVI_GREEN_MIN, QA_MASK_BITS, landsat_collection,
)

extract02 = importlib.import_module("02_extract")  # histogram, equal-error, table and plot helpers

ROOT = Path(__file__).resolve().parents[1]
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
OUTPUT_DIR = ROOT / "outputs"
THRESHOLD_JSON = OUTPUT_DIR / "landsat_ndmi_threshold.json"

EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
WEED_LAKES = ("Bellandur", "Varthur")
WEED_MONTHS = [f"{y}-{m:02d}" for y in (2017, 2018) for m in (1, 2, 3, 4)]
LAND_MONTHS = ["2017-04", "2018-04"]
INSET_M = 50
RING_M = (100, 300)
NDMI_HIST = (-1.0, 1.0, 0.02)
COLORS = {"Bellandur": "#2a78d6", "Varthur": "#1baf7a", "land": "#eb6834"}

log = logging.getLogger("03a_wet_green")


def regions() -> tuple[dict[str, ee.Geometry], ee.Geometry]:
    """Lake interiors (inset) per weed lake and the combined land ring, built in EPSG:32643."""
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes")
    if lakes.crs.to_epsg() != UTM_EPSG:
        raise ValueError(f"{LAKES_GPKG.name} is not in EPSG:{UTM_EPSG}")
    all_water = lakes.geometry.union_all()
    interiors, rings = {}, []
    for name in WEED_LAKES:
        row = lakes[lakes["ref_lake"] == name]
        if len(row) != 1:
            raise ValueError(f"{name} not found exactly once")
        shore = row.geometry.iloc[0]
        inner = gpd.GeoSeries([shore.buffer(-INSET_M)], crs=lakes.crs)
        log.info("%s interior: %.1f ha", name, inner.area.iloc[0] / 1e4)
        interiors[name] = ee.Geometry(inner.to_crs(4326).iloc[0].__geo_interface__)
        rings.append(shore.buffer(RING_M[1]).difference(shore.buffer(RING_M[0])))
    land = gpd.GeoSeries([gpd.GeoSeries(rings, crs=lakes.crs).union_all().difference(all_water)], crs=lakes.crs)
    log.info("Land ring: %.1f ha", land.area.iloc[0] / 1e4)
    return interiors, ee.Geometry(land.to_crs(4326).iloc[0].__geo_interface__)


def main() -> None:
    """Build NDMI histograms, choose the threshold, save table, plot and JSON."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    ee.Initialize(project=EE_PROJECT)
    interiors, land = regions()
    footprint = land
    for geom in interiors.values():
        footprint = footprint.union(geom, 1)
    col = landsat_collection(footprint.bounds(1))

    def monthly(ym: str) -> ee.Image:
        start = ee.Date(f"{ym}-01")
        return col.filterDate(start, start.advance(1, "month")).median()

    def green_ndmi(months: list[str]) -> ee.Image:
        """NDMI of green, non-water pixels, one band per month."""
        imgs = []
        for ym in months:
            med = monthly(ym)
            keep = med.select("ndvi").gt(NDVI_GREEN_MIN).And(med.select("mndwi").lte(MNDWI_WATER_MIN))
            imgs.append(med.select("ndmi").updateMask(keep))
        return ee.ImageCollection(imgs).toBands()

    lo, hi, step = NDMI_HIST
    edges = np.arange(lo, hi + step / 2, step)
    weed_stack, land_stack = green_ndmi(WEED_MONTHS), green_ndmi(LAND_MONTHS)
    hists = {f"{name} green, Jan-Apr 2017-18": extract02.histogram(weed_stack, geom, lo, hi, step, LANDSAT_SCALE_M)
             for name, geom in interiors.items()}
    land_key = "Land ring green, Apr 2017-18"
    hists[land_key] = extract02.histogram(land_stack, land, lo, hi, step, LANDSAT_SCALE_M)
    if any(v.sum() == 0 for v in hists.values()):
        raise RuntimeError(f"Empty histogram: { {k: int(v.sum()) for k, v in hists.items()} }")

    weed_keys = [k for k in hists if k != land_key]
    weeds = sum(hists[k] / hists[k].sum() for k in weed_keys)  # equal weight per lake
    threshold, land_above, weed_below = extract02.equal_error_threshold(edges, hists[land_key], weeds)
    per_lake_below = {k.split()[0]: float(hists[k][edges[:-1] < threshold].sum() / hists[k].sum())
                      for k in weed_keys}

    # Share of ALL valid land-ring pixels in April that the full rule would call wet green.
    def wet_green(ym: str) -> ee.Image:
        med = monthly(ym)
        return (med.select("ndvi").gt(NDVI_GREEN_MIN).And(med.select("mndwi").lte(MNDWI_WATER_MIN))
                .And(med.select("ndmi").gt(threshold)))
    land_wet_share = extract02.region_mean(ee.ImageCollection([wet_green(m) for m in LAND_MONTHS]).toBands(),
                                           land, LANDSAT_SCALE_M)
    log.info("NDMI threshold %.2f | wet-green omission %.1f%% (Bellandur %.1f%%, Varthur %.1f%%) | "
             "dry-green commission %.1f%% | all land-ring pixels called wet green %.1f%%",
             threshold, 100 * weed_below, 100 * per_lake_below["Bellandur"], 100 * per_lake_below["Varthur"],
             100 * land_above, 100 * land_wet_share)

    extract02.save_histogram_table(edges, hists, OUTPUT_DIR / "landsat_ndmi_threshold_histogram.csv")
    extract02.plot_calibration(
        edges, hists,
        colors={weed_keys[0]: COLORS["Bellandur"], weed_keys[1]: COLORS["Varthur"], land_key: COLORS["land"]},
        threshold=threshold,
        note=(f"threshold NDMI {threshold:.2f}\nwet-green omission {weed_below:.1%}\n"
              f"dry-green commission {land_above:.1%}"),
        note_side="left",
        xlabel="Landsat 8/9 NDMI (B5 - B6) / (B5 + B6), monthly median, green non-water pixels",
        ylabel=f"Share of region's pixels per {step:g} bin",
        title="Wet green (weeds on Bellandur and Varthur, 2017-18) vs dry green (land ring, April)",
        path=OUTPUT_DIR / "landsat_ndmi_threshold_histogram.png",
        legend_loc="upper left",
    )
    record = {
        "ndmi_threshold": threshold,
        "rule": (f"water = MNDWI > {MNDWI_WATER_MIN}; green = NDVI > {NDVI_GREEN_MIN}; for green non-water pixels "
                 f"wet_green = NDMI > t, dry_green = NDMI <= t; bare = neither water nor green"),
        "method": "minimise P(dry green >= t) + P(wet green < t) over bin edges; lakes weighted equally",
        "wet_green_class": {"lakes": list(WEED_LAKES), "months": WEED_MONTHS, "region": f"lake polygon inset {INSET_M} m",
                            "assumption": "green lake surface before the 2019 drainage = floating weeds on water "
                                          "(Landsat check and thumbnails; not field-verified)"},
        "dry_green_class": {"months": LAND_MONTHS,
                            "region": f"ring {RING_M[0]}-{RING_M[1]} m outside both shorelines, minus all lakes >= 3 ha"},
        "wet_green_omission_frac": weed_below,
        "wet_green_omission_by_lake": per_lake_below,
        "dry_green_commission_frac": land_above,
        "all_land_ring_pixels_called_wet_green": land_wet_share,
        "pixels": {k: int(v.sum()) for k, v in hists.items()},
        "histogram_bins": list(NDMI_HIST),
        "landsat": {"collections": [L8_ID, L9_ID], "cloud_mask": f"QA_PIXEL bits {list(QA_MASK_BITS)} and QA_RADSAT",
                    "composite": "monthly per-pixel median", "scale_m": LANDSAT_SCALE_M, "crs": extract02.REDUCE_CRS},
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    THRESHOLD_JSON.write_text(json.dumps(record, indent=2), encoding="utf-8")
    log.info("Wrote %s", THRESHOLD_JSON.relative_to(ROOT))


if __name__ == "__main__":
    main()
