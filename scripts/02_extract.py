"""Step 02: monthly Sentinel-1, Sentinel-2 and CHIRPS series per lake (Earth Engine).

For each lake (10 m inward footprint from step 01) and calendar month:
  Sentinel-1  COPERNICUS/S1_GRD, IW, VV, descending pass only. Each scene gets a
              3x3 focal-median speckle filter; same-day slices are mosaicked; the
              monthly mean (dB) is thresholded into water / not water.
  Sentinel-2  COPERNICUS/S2_SR_HARMONIZED masked with Cloud Score+ cs_cdf >= 0.6.
              Per-scene MNDWI (B3, B11), NDVI (B8, B4) and NDCI (B5, B4), then the monthly
              median; NDCI is averaged over open-water pixels (median MNDWI > 0) only.
              The collection is already harmonized: no 2022 offset is applied.
  CHIRPS      UCSB-CHG/CHIRPS/DAILY summed to a monthly total (mm) at the lake centroid.

The S1 water threshold is calibrated from a histogram of Bellandur and Jakkur open
water against the land ring around them (CAL_YEAR monthly means).

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\02_extract.py --mode test   # 3 reference lakes, 2023
    .venv\\Scripts\\python.exe scripts\\02_extract.py --mode all    # every lake, Jan 2017 - Oct 2026 (S2 from Jan 2019)

Outputs (test mode):
    outputs/s1_threshold.json, s1_threshold_histogram.csv, s1_threshold_histogram.png
    outputs/test_2023.csv, outputs/provenance.json
"""
from __future__ import annotations

import argparse
import hashlib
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

from lake_meta import INTERVENTIONS_CSV, add_flags, load_interventions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "outputs"
LAKES_GPKG = DATA_DIR / "lakes.gpkg"
LAKES_GEOJSON = DATA_DIR / "lakes_4326.geojson"
THRESHOLD_JSON = OUTPUT_DIR / "s1_threshold.json"

EE_PROJECT = "sewage-fingerprint"
UTM_EPSG = 32643
REDUCE_CRS = f"EPSG:{UTM_EPSG}"
TILE_SCALE = 2
MAX_PIXELS = 1e10

S1_ID = "COPERNICUS/S1_GRD"  # already sigma0 in dB in Earth Engine (log scaling)
S1_PASS = "DESCENDING"  # probe 2026-12-03: 242 descending scenes (rel. orbit 165) vs 1 ascending
S1_SCALE_M = 10
S1_SPECKLE_RADIUS_M = 15  # square kernel of radius 15 m = 3x3 pixels at 10 m

S2_ID = "COPERNICUS/S2_SR_HARMONIZED"
CSP_ID = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
CS_BAND = "cs_cdf"
CS_THRESHOLD = 0.6
S2_SCALE_M = 10  # B11 (20 m native) is nearest-resampled to the 10 m grid
MNDWI_WATER_MIN = 0.0
S2_MIN_VALID_FRAC = 0.6  # below this, S2 values for the lake-month are set to missing
S2_VALUE_COLS = ["s2_water_frac", "s2_wet_frac", "s2_ndvi_mean", "s2_ndmi_mean", "s2_ndci_water_mean"]

# NDMI threshold for "wet vegetation" (wet area = open water OR NDMI above threshold).
NDMI_THRESHOLD_JSON = OUTPUT_DIR / "s2_ndmi_threshold.json"
NDMI_HIST = (-1.0, 1.0, 0.02)  # min, max, bin width
NDMI_DRY_MONTHS = ("2023-01", "2023-04")  # Jakkur open water and land ring
NDMI_WATER_LAKE = "Jakkur"
NDMI_WEED_LAKE, NDMI_WEED_MONTH = "Bellandur", "2023-03"

CHIRPS_ID = "UCSB-CHG/CHIRPS/DAILY"
CHIRPS_SCALE_M = 5566  # native 0.05 deg, nominalScale 5565.97 m

CAL_YEAR = 2023
CAL_LAKES = ("Bellandur", "Jakkur")
# Bellandur's interior is bimodal in 2023 (open water near -20 dB, a larger mode near
# -9 dB that overlaps land, bare drained lakebed in the 2023 thumbnails), so pooling it as "water"
# drags the threshold onto land. The threshold is fitted on the clean lake only;
# Bellandur's valley between its two modes is reported as an independent check.
CAL_THRESHOLD_LAKES = ("Jakkur",)
S1_THRESHOLD_DB_CONFIRMED = -15.0  # confirmed by the user 2026-12-03; calibration must reproduce it
BIMODAL_CHECK_LAKE = "Bellandur"
VALLEY_SEARCH_DB = (-19.0, -10.0)
VALLEY_SMOOTH_BINS = 5
CAL_WATER_INSET_M = 50  # open-water core: 50 m in from the full shoreline
CAL_LAND_RING_M = (100, 300)  # land ring between 100 m and 300 m outside the shoreline
HIST_MIN_DB, HIST_MAX_DB, HIST_BIN_DB = -35.0, 5.0, 0.25

TEST_LAKES = ("Bellandur", "Varthur", "Jakkur")
TEST_MONTHS = ("2023-01", "2023-12")
FULL_MONTHS = ("2017-01", "2026-10")  # S1 and CHIRPS
# S2 SR has 7 (2017) and 15 (2018) scenes over the lakes, none Jun-Sep (probe 2026-12-03),
# so S2 starts here; earlier months get empty S2 bands (s2_ok False).
S2_START = "2019-01"
CACHE_DIR = DATA_DIR / "ee_cache"  # one CSV per month; reruns skip finished months
EE_WORKERS = 6
EE_RETRIES = 3
EE_RETRY_WAIT_S = 30
SERIES_CSV = OUTPUT_DIR / "monthly_series.csv"
WEB_DIR = OUTPUT_DIR / "web"

COLOR_WATER_A, COLOR_LAND, COLOR_WATER_B = "#2a78d6", "#eb6834", "#1baf7a"

log = logging.getLogger("02_extract")


# ---------------------------------------------------------------- helpers
def month_list(first: str, last: str) -> list[str]:
    """Return 'YYYY-MM' strings from first to last inclusive."""
    return [p.strftime("%Y-%m") for p in pd.period_range(first, last, freq="M")]


def ee_geometry(geom) -> ee.Geometry:
    """Shapely geometry in EPSG:4326 -> ee.Geometry."""
    return ee.Geometry(mapping(geom))


def sha256(path: Path) -> str:
    """Hex SHA-256 of a file, for provenance."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def masked_bands(names: list[str]) -> ee.Image:
    """Fully masked placeholder bands (used when a month has no scenes)."""
    return ee.Image.constant([0] * len(names)).rename(names).updateMask(ee.Image(0))


def zero_bands(names: list[str]) -> ee.Image:
    """Unmasked zero bands (counts and valid fractions for an empty month)."""
    return ee.Image.constant([0] * len(names)).rename(names)


def daily_mosaics(col: ee.ImageCollection) -> ee.ImageCollection:
    """Merge images acquired on the same UTC day (S1 slices of one pass)."""
    days = col.aggregate_array("system:time_start").map(
        lambda t: ee.Date(t).format("YYYY-MM-dd")
    ).distinct()

    def mosaic(day):
        start = ee.Date(day)
        return col.filterDate(start, start.advance(1, "day")).mosaic().set(
            "system:time_start", start.millis()
        )

    return ee.ImageCollection(days.map(mosaic))


# ---------------------------------------------------------------- collections
def s1_collection(region: ee.Geometry) -> ee.ImageCollection:
    """Speckle-filtered S1 VV and VH (dB), IW, single orbit direction."""
    def speckle(img):
        filtered = img.select(["VV", "VH"]).focalMedian(
            radius=S1_SPECKLE_RADIUS_M, kernelType="square", units="meters"
        ).rename(["VV", "VH"])
        return ee.Image(filtered.copyProperties(img, ["system:time_start"]))

    return (
        ee.ImageCollection(S1_ID)
        .filterBounds(region)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        .filter(ee.Filter.eq("orbitProperties_pass", S1_PASS))
        .map(speckle)
    )


def s2_collection(region: ee.Geometry) -> ee.ImageCollection:
    """S2 SR harmonized with Cloud Score+ attached (scenes lacking cs_cdf dropped)."""
    return (
        ee.ImageCollection(S2_ID)
        .filterBounds(region)
        .linkCollection(ee.ImageCollection(CSP_ID), [CS_BAND])
        .filter(ee.Filter.listContains("system:band_names", CS_BAND))
    )


def s1_month(col: ee.ImageCollection, start: ee.Date, threshold_db: float) -> ee.Image:
    """Monthly S1 bands: mean VV, VH and VH/VV (dB), water flag, valid flag, dates.

    VH/VV is a ratio in linear units, so in dB it is the difference VH - VV,
    taken per pixel from the monthly means.
    """
    daily = daily_mosaics(col.filterDate(start, start.advance(1, "month")))
    mean = daily.mean()
    vv, vh = mean.select("VV"), mean.select("VH")
    built = (
        vv.rename("s1_vv_db")
        .addBands(vh.rename("s1_vh_db"))
        .addBands(vh.subtract(vv).rename("s1_vh_vv_db"))
        .addBands(vv.lt(threshold_db).rename("s1_water"))
        .addBands(ee.Image(1).updateMask(vv.mask()).unmask(0).rename("s1_valid"))
        .addBands(daily.count().select("VV").unmask(0).rename("s1_n_scenes"))
    )
    empty = masked_bands(["s1_vv_db", "s1_vh_db", "s1_vh_vv_db", "s1_water"]).addBands(
        zero_bands(["s1_valid", "s1_n_scenes"])
    )
    return ee.Image(ee.Algorithms.If(daily.size().gt(0), built, empty))


def s2_indices(col: ee.ImageCollection) -> ee.ImageCollection:
    """Per-scene Cloud Score+ masked MNDWI, NDVI, NDCI and NDMI."""
    def indices(img):
        clear = img.updateMask(img.select(CS_BAND).gte(CS_THRESHOLD))
        return ee.Image(
            clear.normalizedDifference(["B3", "B11"]).rename("mndwi")
            .addBands(clear.normalizedDifference(["B8", "B4"]).rename("ndvi"))
            .addBands(clear.normalizedDifference(["B5", "B4"]).rename("ndci"))
            .addBands(clear.normalizedDifference(["B8", "B11"]).rename("ndmi"))
            .copyProperties(img, ["system:time_start"])
        )

    return col.map(indices)


def s2_month(col: ee.ImageCollection, start: ee.Date, ndmi_threshold: float) -> ee.Image:
    """Monthly S2 bands: water and wet flags, NDVI, NDMI, open-water NDCI, valid flag, counts.

    Wet = median MNDWI > MNDWI_WATER_MIN OR median NDMI > ndmi_threshold.
    NDCI is kept only on open-water pixels, so its lake mean is a mean over open
    water (masked when a lake has no open water).
    """
    month = col.filterDate(start, start.advance(1, "month"))
    idx = s2_indices(month)
    med = idx.median()
    mndwi = med.select("mndwi")
    open_water = mndwi.gt(MNDWI_WATER_MIN)
    wet = open_water.Or(med.select("ndmi").gt(ndmi_threshold))
    built = (
        open_water.rename("s2_water")
        .addBands(wet.rename("s2_wet"))
        .addBands(med.select("ndvi").rename("s2_ndvi"))
        .addBands(med.select("ndmi").rename("s2_ndmi"))
        .addBands(med.select("ndci").updateMask(open_water).rename("s2_ndci_water"))
        .addBands(ee.Image(1).updateMask(mndwi.mask()).unmask(0).rename("s2_valid"))
        .addBands(month.select("B3").count().unmask(0).rename("s2_n_scenes"))
        .addBands(idx.select("mndwi").count().unmask(0).rename("s2_n_valid"))
    )
    return ee.Image(ee.Algorithms.If(month.size().gt(0), built, s2_empty()))


def s2_empty() -> ee.Image:
    """S2 bands for a month without usable scenes: values masked, coverage and counts zero."""
    return masked_bands(["s2_water", "s2_wet", "s2_ndvi", "s2_ndmi", "s2_ndci_water"]).addBands(
        zero_bands(["s2_valid", "s2_n_scenes", "s2_n_valid"])
    )


def chirps_month(start: ee.Date) -> ee.Image:
    """Monthly CHIRPS total (mm) and the number of daily images summed."""
    days = ee.ImageCollection(CHIRPS_ID).filterDate(start, start.advance(1, "month"))
    built = days.select("precipitation").sum().rename("rain_mm").addBands(
        ee.Image.constant(days.size()).toInt().rename("rain_n_days")
    )
    empty = masked_bands(["rain_mm"]).addBands(zero_bands(["rain_n_days"]))
    return ee.Image(ee.Algorithms.If(days.size().gt(0), built, empty))


# ---------------------------------------------------------------- S1 threshold
def calibration_regions() -> dict[str, gpd.GeoSeries]:
    """Open-water cores of the calibration lakes and the land ring around them (UTM)."""
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes")
    if lakes.crs.to_epsg() != UTM_EPSG:
        raise ValueError(f"{LAKES_GPKG.name} is not in EPSG:{UTM_EPSG}")
    all_water = lakes.geometry.union_all()
    regions: dict[str, gpd.GeoSeries] = {}
    rings = []
    for name in CAL_LAKES:
        row = lakes[lakes["ref_lake"] == name]
        if len(row) != 1:
            raise ValueError(f"Calibration lake {name} not found exactly once in {LAKES_GPKG.name}")
        shore = row.geometry.iloc[0]
        regions[f"{name} interior"] = gpd.GeoSeries([shore.buffer(-CAL_WATER_INSET_M)], crs=lakes.crs)
        inner, outer = CAL_LAND_RING_M
        rings.append(shore.buffer(outer).difference(shore.buffer(inner)))
    land = gpd.GeoSeries(rings, crs=lakes.crs).union_all().difference(all_water)
    regions["Land ring"] = gpd.GeoSeries([land], crs=lakes.crs)
    for key, geo in regions.items():
        log.info("Calibration region %-22s %.1f ha", key, geo.area.iloc[0] / 1e4)
    return regions


def histogram(image: ee.Image, region: ee.Geometry, lo: float, hi: float, step: float,
              scale_m: float) -> np.ndarray:
    """Whole-pixel counts per bin in [lo, hi), pooled over all bands (months) of the image."""
    n_bins = int(round((hi - lo) / step))
    result = image.reduceRegion(
        reducer=ee.Reducer.fixedHistogram(lo, hi, n_bins).unweighted(),
        geometry=region,
        scale=scale_m,
        crs=REDUCE_CRS,
        maxPixels=MAX_PIXELS,
        tileScale=TILE_SCALE,
    ).getInfo()
    counts = np.zeros(n_bins)
    for band, hist in result.items():
        if hist is None:
            log.warning("Histogram band %s returned no pixels", band)
            continue
        counts += np.asarray(hist)[:, 1]
    return counts


def equal_error_threshold(edges: np.ndarray, low: np.ndarray,
                          high: np.ndarray) -> tuple[float, float, float]:
    """Bin edge t minimising P(low >= t) + P(high < t).

    Args:
        edges: Bin edges (len = bins + 1).
        low: Counts of the class expected below the threshold.
        high: Counts of the class expected above the threshold.

    Returns:
        (t, share of low at or above t, share of high below t).
    """
    low_cdf = np.concatenate([[0], np.cumsum(low)]) / low.sum()
    high_cdf = np.concatenate([[0], np.cumsum(high)]) / high.sum()
    best = int(np.argmin((1 - low_cdf) + high_cdf))
    return float(edges[best]), float(1 - low_cdf[best]), float(high_cdf[best])


def region_mean(image: ee.Image, region: ee.Geometry, scale_m: float) -> float:
    """Mean over a region of a 0/1 image, averaged over its bands (months)."""
    result = image.reduceRegion(
        reducer=ee.Reducer.mean(), geometry=region, scale=scale_m, crs=REDUCE_CRS,
        maxPixels=MAX_PIXELS, tileScale=TILE_SCALE,
    ).getInfo()
    values = [v for v in result.values() if v is not None]
    if not values:
        raise RuntimeError("region_mean: no valid pixels in any band")
    return float(np.mean(values))


def save_histogram_table(edges: np.ndarray, hists: dict[str, np.ndarray], path: Path) -> None:
    """Write bin edges and per-region pixel counts to CSV (the data behind each plot)."""
    table = pd.DataFrame({"bin_low": edges[:-1], "bin_high": edges[1:]})
    for k, v in hists.items():
        key = "".join(c if c.isalnum() else "_" for c in k.lower()).strip("_")
        table[f"{key}_px"] = v.astype(int)
    table.to_csv(path, index=False)


def histogram_valley(edges: np.ndarray, counts: np.ndarray) -> float:
    """Centre of the lowest smoothed bin inside VALLEY_SEARCH_DB."""
    centers = (edges[:-1] + edges[1:]) / 2
    smooth = np.convolve(counts / counts.sum(), np.ones(VALLEY_SMOOTH_BINS) / VALLEY_SMOOTH_BINS, "same")
    window = (centers > VALLEY_SEARCH_DB[0]) & (centers < VALLEY_SEARCH_DB[1])
    return float(centers[window][np.argmin(smooth[window])])


def calibrate_threshold() -> float:
    """Pick the VV threshold that minimises water omission + land commission."""
    regions = calibration_regions()
    region_ee = {k: ee_geometry(v.to_crs(4326).iloc[0]) for k, v in regions.items()}
    bbox = ee_geometry(gpd.GeoSeries(
        [g.iloc[0] for g in regions.values()], crs=f"EPSG:{UTM_EPSG}"
    ).to_crs(4326).union_all().envelope)
    col = s1_collection(bbox)
    months = [ee.Date(f"{m}-01") for m in month_list(f"{CAL_YEAR}-01", f"{CAL_YEAR}-12")]
    stack = ee.ImageCollection(
        [daily_mosaics(col.filterDate(m, m.advance(1, "month"))).mean().select("VV") for m in months]
    ).toBands()

    edges = np.arange(HIST_MIN_DB, HIST_MAX_DB + HIST_BIN_DB / 2, HIST_BIN_DB)
    hists = {k: histogram(stack, g, HIST_MIN_DB, HIST_MAX_DB, HIST_BIN_DB, S1_SCALE_M)
             for k, g in region_ee.items()}
    land = hists["Land ring"]
    water = sum(hists[f"{name} interior"] for name in CAL_THRESHOLD_LAKES)
    pooled = sum(hists[f"{name} interior"] for name in CAL_LAKES)
    if water.sum() == 0 or land.sum() == 0:
        raise RuntimeError("Calibration histogram is empty; cannot choose a threshold.")

    threshold, omission, commission = equal_error_threshold(edges, water, land)
    pooled_thr, pooled_om, pooled_com = equal_error_threshold(edges, pooled, land)
    valley = histogram_valley(edges, hists[f"{BIMODAL_CHECK_LAKE} interior"])
    check_share = hists[f"{BIMODAL_CHECK_LAKE} interior"]
    check_below = float(check_share[edges[:-1] < threshold].sum() / check_share.sum())
    log.info(
        "S1 VV threshold %.2f dB (fit on %s vs land) | water omission %.1f%% | land commission %.1f%%",
        threshold, "+".join(CAL_THRESHOLD_LAKES), 100 * omission, 100 * commission,
    )
    log.info("  check: %s valley between its modes at %.2f dB; %.1f%% of its interior pixels below threshold",
             BIMODAL_CHECK_LAKE, valley, 100 * check_below)
    log.info("  rejected: pooled %s gives %.2f dB (omission %.1f%%, commission %.1f%%)",
             "+".join(CAL_LAKES), pooled_thr, 100 * pooled_om, 100 * pooled_com)

    save_histogram_table(edges, hists, OUTPUT_DIR / "s1_threshold_histogram.csv")
    plot_calibration(
        edges, hists,
        colors={f"{CAL_LAKES[0]} interior": COLOR_WATER_A, f"{CAL_LAKES[1]} interior": COLOR_WATER_B,
                "Land ring": COLOR_LAND},
        threshold=threshold,
        note=(f"threshold {threshold:.2f} dB\n(fit: {'+'.join(CAL_THRESHOLD_LAKES)} vs land)\n"
              f"water omission {omission:.1%}\nland commission {commission:.1%}"),
        note_side="left",
        xlabel="Sentinel-1 VV backscatter, monthly mean (dB)",
        ylabel=f"Share of region's pixels per {HIST_BIN_DB:g} dB bin",
        title=f"Sentinel-1 VV: lake interiors (50 m inset) vs surrounding land, {CAL_YEAR} (descending pass)",
        path=OUTPUT_DIR / "s1_threshold_histogram.png",
    )

    record = {
        "threshold_db": threshold,
        "method": "minimise P(water >= t) + P(land < t) over bin edges",
        "water_class_lakes": list(CAL_THRESHOLD_LAKES),
        "water_omission_frac": omission,
        "land_commission_frac": commission,
        "check_valley_db": {BIMODAL_CHECK_LAKE: valley},
        "check_share_below_threshold": {BIMODAL_CHECK_LAKE: check_below},
        "rejected_pooled_threshold": {
            "lakes": list(CAL_LAKES), "threshold_db": pooled_thr,
            "water_omission_frac": pooled_om, "land_commission_frac": pooled_com,
            "reason": f"{BIMODAL_CHECK_LAKE} interior is bimodal; its high-backscatter mode overlaps land",
        },
        "calibration_year": CAL_YEAR,
        "histogram_lakes": list(CAL_LAKES),
        "water_region": f"lake polygon inset by {CAL_WATER_INSET_M} m (EPSG:{UTM_EPSG})",
        "land_region": f"ring {CAL_LAND_RING_M[0]}-{CAL_LAND_RING_M[1]} m outside shoreline, minus all lakes >= 3 ha",
        "pixels": {k: int(v.sum()) for k, v in hists.items()},
        "histogram_bins_db": [HIST_MIN_DB, HIST_MAX_DB, HIST_BIN_DB],
        "image": "monthly mean of daily-mosaicked, speckle-filtered S1 VV (dB), 12 months pooled",
        "scale_m": S1_SCALE_M,
        "crs": REDUCE_CRS,
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    THRESHOLD_JSON.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return threshold


def plot_calibration(edges: np.ndarray, hists: dict[str, np.ndarray], colors: dict[str, str],
                     threshold: float, note: str, note_side: str, xlabel: str, ylabel: str,
                     title: str, path: Path, legend_loc: str = "upper right") -> None:
    """Save a calibration histogram (share of each region's pixels per bin) with its threshold."""
    fig, ax = plt.subplots(figsize=(8, 4.5))
    centers = (edges[:-1] + edges[1:]) / 2
    for k, v in hists.items():
        share = v / v.sum()
        ax.plot(centers, share, color=colors[k], linewidth=2, label=f"{k} (n = {int(v.sum()):,} px)")
        peak = int(np.argmax(share))
        ax.annotate(k, (centers[peak], share[peak]), xytext=(4, 4), textcoords="offset points",
                    fontsize=8, color="#333333")
    ax.axvline(threshold, color="#333333", linewidth=1, linestyle="--")
    pad = 0.01 * (edges[-1] - edges[0])
    left = note_side == "left"
    ax.text(threshold - pad if left else threshold + pad, ax.get_ylim()[1] * 0.62, note,
            fontsize=8, color="#333333", va="top", ha="right" if left else "left")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(fontsize=8, frameon=False, loc=legend_loc)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------- S2 NDMI threshold
def calibrate_ndmi() -> float:
    """Pick the NDMI threshold separating wet lake vegetation from dry land.

    Fit: Bellandur's non-open-water surface (MNDWI <= 0) in March vs the land ring
    in the dry months. Jakkur open water is plotted for reference only, because open
    water is already counted as wet through MNDWI.
    """
    regions = calibration_regions()
    region_ee = {k: ee_geometry(v.to_crs(4326).iloc[0]) for k, v in regions.items()}
    bbox = ee_geometry(gpd.GeoSeries(
        [g.iloc[0] for g in regions.values()], crs=f"EPSG:{UTM_EPSG}"
    ).to_crs(4326).union_all().envelope)
    idx = s2_indices(s2_collection(bbox))

    def monthly(ym: str) -> ee.Image:
        start = ee.Date(f"{ym}-01")
        return idx.filterDate(start, start.advance(1, "month")).median()

    dry = [monthly(m) for m in month_list(*NDMI_DRY_MONTHS)]
    water_ndmi = ee.ImageCollection(
        [m.select("ndmi").updateMask(m.select("mndwi").gt(MNDWI_WATER_MIN)) for m in dry]).toBands()
    land_ndmi = ee.ImageCollection([m.select("ndmi") for m in dry]).toBands()
    weed_month = monthly(NDMI_WEED_MONTH)
    weed_ndmi = weed_month.select("ndmi").updateMask(weed_month.select("mndwi").lte(MNDWI_WATER_MIN))

    dry_label = f"{NDMI_DRY_MONTHS[0][5:]}-{NDMI_DRY_MONTHS[1][5:]}/{NDMI_DRY_MONTHS[0][:4]}"
    water_key = f"{NDMI_WATER_LAKE} open water ({dry_label})"
    weed_key = f"{NDMI_WEED_LAKE} non-water surface ({NDMI_WEED_MONTH})"
    land_key = f"Land ring ({dry_label})"
    lo, hi, step = NDMI_HIST
    hists = {
        water_key: histogram(water_ndmi, region_ee[f"{NDMI_WATER_LAKE} interior"], lo, hi, step, S2_SCALE_M),
        weed_key: histogram(weed_ndmi, region_ee[f"{NDMI_WEED_LAKE} interior"], lo, hi, step, S2_SCALE_M),
        land_key: histogram(land_ndmi, region_ee["Land ring"], lo, hi, step, S2_SCALE_M),
    }
    if any(v.sum() == 0 for v in hists.values()):
        raise RuntimeError(f"Empty NDMI histogram: { {k: int(v.sum()) for k, v in hists.items()} }")
    edges = np.arange(lo, hi + step / 2, step)
    threshold, land_above, weed_below = equal_error_threshold(edges, hists[land_key], hists[weed_key])

    # Error rates of the full wet rule (MNDWI > 0 OR NDMI > t), not just the NDMI part.
    def wet(m: ee.Image) -> ee.Image:
        return m.select("mndwi").gt(MNDWI_WATER_MIN).Or(m.select("ndmi").gt(threshold))

    rule = {
        "bellandur_march_wet_share": region_mean(
            wet(weed_month), region_ee[f"{NDMI_WEED_LAKE} interior"], S2_SCALE_M),
        "bellandur_march_open_water_share": region_mean(
            weed_month.select("mndwi").gt(MNDWI_WATER_MIN), region_ee[f"{NDMI_WEED_LAKE} interior"], S2_SCALE_M),
        "jakkur_dry_wet_share": region_mean(
            ee.ImageCollection([wet(m) for m in dry]).toBands(), region_ee[f"{NDMI_WATER_LAKE} interior"], S2_SCALE_M),
        "land_ring_dry_wet_share": region_mean(
            ee.ImageCollection([wet(m) for m in dry]).toBands(), region_ee["Land ring"], S2_SCALE_M),
    }
    log.info("S2 NDMI threshold %.2f | Bellandur non-water below threshold %.1f%% | land commission %.1f%%",
             threshold, 100 * weed_below, 100 * land_above)
    log.info("  wet rule: Bellandur Mar wet %.1f%% (open water alone %.1f%%) | Jakkur dry wet %.1f%% | "
             "land ring dry wet %.1f%%", *(100 * v for v in rule.values()))

    save_histogram_table(edges, hists, OUTPUT_DIR / "s2_ndmi_threshold_histogram.csv")
    plot_calibration(
        edges, hists,
        colors={water_key: COLOR_WATER_B, weed_key: COLOR_WATER_A, land_key: COLOR_LAND},
        threshold=threshold,
        note=(f"threshold NDMI {threshold:.2f}\n(fit: {NDMI_WEED_LAKE} vs land)\n"
              f"Bellandur non-water below {weed_below:.1%}\nland commission {land_above:.1%}"),
        note_side="left",
        xlabel="Sentinel-2 NDMI (B8 - B11) / (B8 + B11), monthly median",
        ylabel=f"Share of region's pixels per {step:g} bin",
        title="Sentinel-2 NDMI: wet lake vegetation vs dry land (Cloud Score+ masked)",
        path=OUTPUT_DIR / "s2_ndmi_threshold_histogram.png",
        legend_loc="upper left",
    )
    record = {
        "ndmi_threshold": threshold,
        "wet_rule": f"median MNDWI > {MNDWI_WATER_MIN} OR median NDMI > threshold",
        "method": "minimise P(land >= t) + P(weed < t) over bin edges",
        "fit_classes": {"high (wet vegetation)": weed_key, "low (dry land)": land_key},
        "reference_only": water_key,
        "bellandur_nonwater_below_frac": weed_below,
        "land_commission_frac": land_above,
        "wet_rule_shares": rule,
        "pixels": {k: int(v.sum()) for k, v in hists.items()},
        "histogram_bins": list(NDMI_HIST),
        "regions": {"lake": f"lake polygon inset by {CAL_WATER_INSET_M} m (EPSG:{UTM_EPSG})",
                    "land": f"ring {CAL_LAND_RING_M[0]}-{CAL_LAND_RING_M[1]} m outside shoreline, minus all lakes >= 3 ha"},
        "image": f"monthly median of per-scene NDMI/MNDWI, {CSP_ID} {CS_BAND} >= {CS_THRESHOLD}",
        "scale_m": S2_SCALE_M,
        "crs": REDUCE_CRS,
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    NDMI_THRESHOLD_JSON.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return threshold


# ---------------------------------------------------------------- extraction
def load_lakes(names: tuple[str, ...] | None) -> gpd.GeoDataFrame:
    """Load lake footprints (EPSG:4326), optionally only the named reference lakes."""
    lakes = gpd.read_file(LAKES_GEOJSON)
    if names is not None:
        lakes = lakes[lakes["ref_lake"].isin(names)].copy()
        missing = set(names) - set(lakes["ref_lake"])
        if missing:
            raise ValueError(f"Reference lakes missing from {LAKES_GEOJSON.name}: {sorted(missing)}")
    # Centroids are computed in UTM, then returned to EPSG:4326 for CHIRPS sampling.
    lakes["centroid"] = lakes.to_crs(UTM_EPSG).geometry.centroid.to_crs(4326)
    log.info("Lakes in this run: %d", len(lakes))
    return lakes


def to_fc(lakes: gpd.GeoDataFrame, geometry_col: str) -> ee.FeatureCollection:
    """Lakes as an ee.FeatureCollection carrying only lake_id."""
    return ee.FeatureCollection([
        ee.Feature(ee_geometry(geom), {"lake_id": lid})
        for lid, geom in zip(lakes["lake_id"], lakes[geometry_col])
    ])


def extract_months(lakes: gpd.GeoDataFrame, months: list[str], threshold_db: float,
                   ndmi_threshold: float) -> pd.DataFrame:
    """Reduce S1, S2 and CHIRPS monthly images over every lake for the given months.

    S2 values are set to missing (not filled) where s2_valid_frac < S2_MIN_VALID_FRAC.
    """
    polys = to_fc(lakes, "geometry")
    points = to_fc(lakes, "centroid")
    region = polys.geometry().bounds()
    s1 = s1_collection(region)
    s2 = s2_collection(region)
    lake_reducer = ee.Reducer.mean().combine(ee.Reducer.max(), sharedInputs=True)

    def lake_stats(ym: str) -> ee.FeatureCollection:
        start = ee.Date(f"{ym}-01")
        s2_img = s2_month(s2, start, ndmi_threshold) if ym >= S2_START else s2_empty()
        img = s1_month(s1, start, threshold_db).addBands(s2_img)
        fc = img.reduceRegions(collection=polys, reducer=lake_reducer,
                               scale=S1_SCALE_M, crs=REDUCE_CRS, tileScale=TILE_SCALE)
        return fc.map(lambda f: ee.Feature(None, f.toDictionary()).set("month", ym))

    def rain_stats(ym: str) -> ee.FeatureCollection:
        start = ee.Date(f"{ym}-01")
        fc = chirps_month(start).reduceRegions(collection=points, reducer=ee.Reducer.first(),
                                               scale=CHIRPS_SCALE_M, tileScale=TILE_SCALE)
        return fc.map(lambda f: ee.Feature(None, f.toDictionary()).set("month", ym))

    stats = ee.data.computeFeatures({
        "expression": ee.FeatureCollection([lake_stats(m) for m in months]).flatten(),
        "fileFormat": "PANDAS_DATAFRAME",
    })
    rain = ee.data.computeFeatures({
        "expression": ee.FeatureCollection([rain_stats(m) for m in months]).flatten(),
        "fileFormat": "PANDAS_DATAFRAME",
    })
    log.info("Rows returned: lake stats %d, rain %d", len(stats), len(rain))

    rename = {
        "s1_vv_db_mean": "s1_vv_db_mean",
        "s1_vh_db_mean": "s1_vh_db_mean",
        "s1_vh_vv_db_mean": "s1_vh_vv_db_mean",
        "s1_water_mean": "s1_water_frac",
        "s1_valid_mean": "s1_valid_frac",
        "s1_n_scenes_max": "s1_n_scenes",
        "s2_water_mean": "s2_water_frac",
        "s2_wet_mean": "s2_wet_frac",
        "s2_ndvi_mean": "s2_ndvi_mean",
        "s2_ndmi_mean": "s2_ndmi_mean",
        "s2_ndci_water_mean": "s2_ndci_water_mean",
        "s2_valid_mean": "s2_valid_frac",
        "s2_n_scenes_max": "s2_n_scenes",
        "s2_n_valid_mean": "s2_valid_obs_mean",
    }
    stats = stats.reindex(columns=["lake_id", "month", *rename]).rename(columns=rename)
    rain = rain.reindex(columns=["lake_id", "month", "rain_mm", "rain_n_days"])
    out = stats.merge(rain, on=["lake_id", "month"], how="outer", validate="one_to_one")
    meta = lakes[["lake_id", "name", "ref_lake", "inner_area_ha"]]
    out = meta.merge(out, on="lake_id", how="right", validate="one_to_many")
    out = out.sort_values(["lake_id", "month"]).reset_index(drop=True)
    expected = len(lakes) * len(months)
    if len(out) != expected:
        raise RuntimeError(f"Expected {expected} lake-months, got {len(out)}")

    out["s2_ok"] = out["s2_valid_frac"] >= S2_MIN_VALID_FRAC
    out.loc[~out["s2_ok"], S2_VALUE_COLS] = np.nan
    log.info("S2 lake-months below %.0f%% valid (values set to missing): %d of %d",
             100 * S2_MIN_VALID_FRAC, int((~out["s2_ok"]).sum()), len(out))
    return out


def seasonal_summary(table: pd.DataFrame) -> pd.DataFrame:
    """Mean per lake for Jan-Apr (dry) and Jun-Sep (monsoon); S2 means use s2_ok months only."""
    month_num = table["month"].str[5:7].astype(int)
    season = np.select([month_num.between(1, 4), month_num.between(6, 9)],
                       ["Jan-Apr", "Jun-Sep"], default="")
    t = table.assign(season=season)
    t = t[t["season"] != ""]
    cols = ["s1_water_frac", "s2_water_frac", "s2_wet_frac", "s2_ndvi_mean"]
    grouped = t.groupby(["ref_lake", "season"])
    summary = grouped[cols].mean().join(grouped["s2_ok"].sum().rename("s2_ok_months"))
    return summary.join(grouped.size().rename("months")).reset_index()


def extract_month_cached(lakes: gpd.GeoDataFrame, ym: str, threshold_db: float,
                         ndmi_threshold: float) -> pd.DataFrame:
    """One month for all lakes, read from CACHE_DIR if present, else computed with retries."""
    path = CACHE_DIR / f"{ym}.csv"
    if path.exists():
        return pd.read_csv(path)
    for attempt in range(1, EE_RETRIES + 1):
        try:
            table = extract_months(lakes, [ym], threshold_db, ndmi_threshold)
            break
        except ee.EEException as exc:
            if attempt == EE_RETRIES:
                raise RuntimeError(f"{ym}: Earth Engine failed {EE_RETRIES} times") from exc
            log.warning("%s attempt %d failed (%s); retrying in %d s", ym, attempt, exc, EE_RETRY_WAIT_S)
            time.sleep(EE_RETRY_WAIT_S * attempt)
    tmp = path.with_suffix(".tmp")
    table.to_csv(tmp, index=False)
    tmp.replace(path)  # atomic: a crash never leaves a half-written month
    return table


def run_full(threshold_db: float, ndmi_threshold: float) -> tuple[pd.DataFrame, gpd.GeoDataFrame, list[str]]:
    """Extract every lake for FULL_MONTHS in parallel monthly requests; add flags."""
    lakes = load_lakes(None)
    months = month_list(*FULL_MONTHS)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = sum((CACHE_DIR / f"{m}.csv").exists() for m in months)
    log.info("Full run: %d lakes x %d months (%d months already cached)", len(lakes), len(months), cached)
    started = time.monotonic()
    parts: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=EE_WORKERS) as pool:
        futures = {pool.submit(extract_month_cached, lakes, m, threshold_db, ndmi_threshold): m
                   for m in months}
        for done, future in enumerate(as_completed(futures), start=1):
            parts[futures[future]] = future.result()
            if done % 10 == 0 or done == len(months):
                log.info("  %d/%d months done (%.0f s)", done, len(months), time.monotonic() - started)

    series = pd.concat([parts[m] for m in months], ignore_index=True)
    expected = len(lakes) * len(months)
    if len(series) != expected:
        raise RuntimeError(f"Expected {expected} lake-months, got {len(series)}")
    series = add_flags(series, load_interventions(lakes), FULL_MONTHS)
    return series.sort_values(["lake_id", "month"]).reset_index(drop=True), lakes, months


def write_web_json(series: pd.DataFrame, path: Path) -> None:
    """Monthly series as {lake_id: {column: [values...]}} for the web viewer (NaN -> null)."""
    cols = ["month", "water_year", "intervention_month", "s1_water_frac", "s1_vv_db_mean",
            "s1_vh_db_mean", "s1_vh_vv_db_mean", "s2_ok", *S2_VALUE_COLS, "rain_mm"]
    payload = {
        "description": "Monthly per-lake series; see monthly_series_provenance.json",
        "lakes": {
            lid: {c: [None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)
                      for v in group[c]] for c in cols}
            for lid, group in series.groupby("lake_id")
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


def write_provenance(path: Path, mode: str, lakes: gpd.GeoDataFrame, months: list[str],
                     threshold_db: float, ndmi_threshold: float, outputs: list[Path]) -> None:
    """Record everything needed to reproduce the extraction."""
    prov = {
        "script": "scripts/02_extract.py",
        "mode": mode,
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ee_project": EE_PROJECT,
        "earthengine_api_version": ee.__version__,
        "lakes_file": str(LAKES_GEOJSON.relative_to(ROOT)),
        "lakes_file_sha256": sha256(LAKES_GEOJSON),
        "lake_geometry": "10 m inward footprint from step 01",
        "lake_ids": lakes["lake_id"].tolist(),
        "months": [months[0], months[-1]],
        "sentinel1": {
            "collection": S1_ID,
            "filters": {"instrumentMode": "IW", "polarisation": ["VV", "VH"], "orbitProperties_pass": S1_PASS},
            "bands": {"s1_vv_db_mean": "mean VV (dB)", "s1_vh_db_mean": "mean VH (dB)",
                      "s1_vh_vv_db_mean": "mean of per-pixel VH - VV in dB (= VH/VV ratio)"},
            "units": "dB as delivered by Earth Engine (no further log conversion)",
            "speckle_filter": f"focalMedian radius {S1_SPECKLE_RADIUS_M} m square (3x3 px) per scene",
            "same_day_slices": "mosaicked per UTC day before monthly mean",
            "monthly_composite": "mean of daily mosaics (dB)",
            "water_rule": f"monthly mean VV < {threshold_db} dB",
            "threshold_source": str(THRESHOLD_JSON.relative_to(ROOT)),
            "n_scenes": "max over lake of distinct acquisition dates with data",
        },
        "sentinel2": {
            "collection": S2_ID,
            "cloud_mask": f"{CSP_ID} band {CS_BAND} >= {CS_THRESHOLD} (linkCollection)",
            "offset_correction": "none: harmonized collection, 2022 offset already removed",
            "indices": {"mndwi": "normalizedDifference(B3, B11)", "ndvi": "normalizedDifference(B8, B4)",
                        "ndci": "normalizedDifference(B5, B4)", "ndmi": "normalizedDifference(B8, B11)"},
            "wet_rule": f"median MNDWI > {MNDWI_WATER_MIN} OR median NDMI > {ndmi_threshold}",
            "ndmi_threshold_source": str(NDMI_THRESHOLD_JSON.relative_to(ROOT)),
            "quality_rule": (f"s2_ok = s2_valid_frac >= {S2_MIN_VALID_FRAC}; where not ok, "
                             f"{', '.join(S2_VALUE_COLS)} are missing (no gap filling)"),
            "ndci_rule": f"median NDCI, mean over pixels with median MNDWI > {MNDWI_WATER_MIN} only",
            "monthly_composite": "median of per-scene indices",
            "water_rule": f"median MNDWI > {MNDWI_WATER_MIN}",
            "band_resolution_note": "B5 and B11 are 20 m native, nearest-resampled to the 10 m reduction grid",
            "ndci_note": "kept as a column; did not separate the reference lakes in the 2023 test",
            "start_month": S2_START,
            "start_reason": "S2 SR has 7 (2017) and 15 (2018) scenes over the lakes and none Jun-Sep; "
                            "months before start_month have s2_ok False and missing values",
            "n_scenes": "max over lake of scenes in month (before cloud mask)",
            "valid_obs_mean": "mean over lake of cloud-free observations per pixel",
        },
        "chirps": {
            "collection": CHIRPS_ID,
            "monthly": "sum of daily precipitation (mm)",
            "sampling": "Reducer.first at lake centroid (centroid computed in EPSG:32643)",
            "scale_m": CHIRPS_SCALE_M,
        },
        "lake_reduction": {
            "reducer": "mean + max (sharedInputs), default pixel-area weighting",
            "scale_m": S1_SCALE_M,
            "crs": REDUCE_CRS,
            "tileScale": TILE_SCALE,
            "fractions": "water fractions are shares of VALID pixels; valid_frac gives coverage",
        },
        "flags": {
            "water_year": "June Y to May Y+1 is water year Y",
            "wy_complete": f"all 12 months of the water year inside {months[0]}..{months[-1]}",
            "intervention_month / intervention_wy": (
                f"month inside, or water year overlapping, a documented period in "
                f"{INTERVENTIONS_CSV.relative_to(ROOT)} (blank end = open); flagged, never dropped"),
            "interventions_sha256": sha256(INTERVENTIONS_CSV),
        },
        "outputs": [str(p.relative_to(ROOT)) for p in outputs],
    }
    path.write_text(json.dumps(prov, indent=2), encoding="utf-8")
    log.info("Wrote %s", path.relative_to(ROOT))


def main() -> None:
    """Calibrate (test mode) and extract monthly series."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["test", "all"], required=True)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUTPUT_DIR.mkdir(exist_ok=True)
    ee.Initialize(project=EE_PROJECT)
    log.info("Earth Engine initialised (project %s, api %s)", EE_PROJECT, ee.__version__)

    if args.mode == "test":
        threshold = calibrate_threshold()
        if threshold != S1_THRESHOLD_DB_CONFIRMED:
            raise RuntimeError(f"S1 calibration gave {threshold} dB, not the confirmed "
                               f"{S1_THRESHOLD_DB_CONFIRMED} dB; review before continuing.")
        ndmi_threshold = calibrate_ndmi()
        lakes = load_lakes(TEST_LAKES)
        months = month_list(*TEST_MONTHS)
        table = extract_months(lakes, months, threshold, ndmi_threshold)
        out_csv = OUTPUT_DIR / "test_2023.csv"
        table.to_csv(out_csv, index=False)
        summary = seasonal_summary(table)
        summary_csv = OUTPUT_DIR / "test_2023_seasonal_summary.csv"
        summary.to_csv(summary_csv, index=False)
        log.info("Wrote %s and %s", out_csv.relative_to(ROOT), summary_csv.relative_to(ROOT))
        write_provenance(OUTPUT_DIR / "provenance.json", "test", lakes, months, threshold, ndmi_threshold,
                         [out_csv, summary_csv, THRESHOLD_JSON, OUTPUT_DIR / "s1_threshold_histogram.png",
                          OUTPUT_DIR / "s1_threshold_histogram.csv", NDMI_THRESHOLD_JSON,
                          OUTPUT_DIR / "s2_ndmi_threshold_histogram.png",
                          OUTPUT_DIR / "s2_ndmi_threshold_histogram.csv"])
        with pd.option_context("display.width", 250, "display.max_columns", 30):
            print(summary.round(3).to_string(index=False))
    else:
        s1_record = json.loads(THRESHOLD_JSON.read_text(encoding="utf-8"))
        threshold = s1_record["threshold_db"]
        if threshold != S1_THRESHOLD_DB_CONFIRMED:
            raise RuntimeError(f"{THRESHOLD_JSON.name} holds {threshold} dB, not the confirmed "
                               f"{S1_THRESHOLD_DB_CONFIRMED} dB; rerun --mode test.")
        ndmi_threshold = json.loads(NDMI_THRESHOLD_JSON.read_text(encoding="utf-8"))["ndmi_threshold"]
        log.info("Thresholds from test calibration: S1 VV %.2f dB, NDMI %.2f", threshold, ndmi_threshold)
        series, lakes, months = run_full(threshold, ndmi_threshold)
        series.to_csv(SERIES_CSV, index=False)
        web_json = WEB_DIR / "monthly_series.json"
        write_web_json(series, web_json)
        log.info("Wrote %s (%d rows) and %s", SERIES_CSV.relative_to(ROOT), len(series),
                 web_json.relative_to(ROOT))
        write_provenance(OUTPUT_DIR / "monthly_series_provenance.json", "all", lakes, months,
                         threshold, ndmi_threshold,
                         [SERIES_CSV, web_json, THRESHOLD_JSON, NDMI_THRESHOLD_JSON])
        log.info("S1 valid lake-months: %d of %d | S2 ok lake-months: %d of %d (from %s) | "
                 "intervention lake-months: %d",
                 int((series["s1_valid_frac"] > 0).sum()), len(series),
                 int(series["s2_ok"].sum()), int((series["month"] >= S2_START).sum()), S2_START,
                 int(series["intervention_month"].sum()))


if __name__ == "__main__":
    main()
