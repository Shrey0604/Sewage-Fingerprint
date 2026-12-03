"""Step 01: build the Bengaluru lake polygons from OpenStreetMap.

Downloads OSM water polygons inside the Bengaluru city boundary, cleans them in
EPSG:32643, merges duplicate mappings of the same lake, keeps lakes of at least
3 ha, adds a 10 m inward buffer (the extraction footprint that keeps shoreline
pixels out), and flags the reference lakes.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\01_lakes.py

Outputs:
    data/lakes.gpkg            layers "lakes" (full polygon) and "lakes_inner10m"
    data/lakes_4326.geojson    inner-10 m footprint in EPSG:4326, for Earth Engine
    data/lakes_provenance.json query, versions and per-step counts
    outputs/lakes_map.png      quick-look map on a basemap
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import osmnx as ox  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
import shapely  # noqa: E402
from scipy.sparse import coo_matrix  # noqa: E402
from scipy.sparse.csgraph import connected_components  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "outputs"

BOUNDARY_QUERY = "Bengaluru, Karnataka, India"
OVERPASS_URLS = (
    "https://overpass-api.de/api",
    "https://maps.mail.ru/osm/tools/overpass/api",
)
OVERPASS_ROUNDS = 2
OSM_TAGS: dict[str, str | list[str] | bool] = {
    "natural": "water",
    "water": ["lake", "reservoir", "pond"],
    "landuse": "reservoir",
}
LAKE_WATER_VALUES = {"lake", "reservoir", "pond"}
# Many Bengaluru lakes are tagged natural=water with no water=* subtag; keep them.
# Features whose water=* is anything else (river, canal, wastewater, pool...) are dropped.
INCLUDE_UNTAGGED_WATER = True

UTM_EPSG = 32643
MIN_AREA_HA = 3.0
INNER_BUFFER_M = 10.0
# Two OSM polygons are the same lake when their overlap covers at least this
# share of the smaller one. Lakes that only touch along a bund are not merged.
MERGE_OVERLAP_FRAC = 0.10
# Channel-shaped polygons (rivers, streams tagged natural=water with no subtag)
# lose most of their area to the inward buffer; lakes keep roughly 50-95 %.
MIN_INNER_AREA_FRAC = 0.40
M2_PER_HA = 10_000.0
REFERENCE_LAKES = ("Bellandur", "Varthur", "Jakkur")
BASEMAP = cx.providers.Esri.WorldGrayCanvas  # keyless; CARTO tiles now need an API key
NAME_COLUMNS = ("name", "name:en", "alt_name", "old_name")

log = logging.getLogger("01_lakes")
counts: list[dict[str, object]] = []


def record(step: str, n_in: int, n_out: int, note: str = "") -> None:
    """Log and store a features-in / features-out line for one step."""
    counts.append({"step": step, "in": n_in, "out": n_out, "note": note})
    log.info("%-34s in %5d -> out %5d  %s", step, n_in, n_out, note)


def get_boundary() -> gpd.GeoDataFrame:
    """Geocode the city boundary polygon from OSM via Nominatim."""
    boundary = ox.geocode_to_gdf(BOUNDARY_QUERY)
    if boundary.empty or not boundary.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise ValueError(f"Geocoding '{BOUNDARY_QUERY}' did not return a polygon.")
    area_km2 = boundary.to_crs(UTM_EPSG).area.iloc[0] / 1e6
    log.info(
        "Boundary: %s (osm %s/%s), %.1f km2, CRS %s",
        boundary["display_name"].iloc[0],
        boundary["osm_type"].iloc[0],
        boundary["osm_id"].iloc[0],
        area_km2,
        boundary.crs,
    )
    return boundary


def download_water(boundary: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Download OSM features carrying any of OSM_TAGS in the boundary's bounding box.

    The bounding box keeps the Overpass request small (the detailed city polygon
    gets HTTP 413 from some servers); keep_inside() applies the real boundary.
    Tries each Overpass endpoint OVERPASS_ROUNDS times; raises if all fail.
    """
    west, south, east, north = boundary.total_bounds
    last_error: Exception | None = None
    attempts = [url for _ in range(OVERPASS_ROUNDS) for url in OVERPASS_URLS]
    for url in attempts:
        ox.settings.overpass_url = url
        try:
            raw = ox.features_from_bbox(bbox=(west, south, east, north), tags=OSM_TAGS)
            break
        except (requests.ConnectionError, requests.Timeout, ox._errors.ResponseStatusCodeError) as exc:
            log.warning("Overpass endpoint %s failed (%s); trying next.", url, type(exc).__name__)
            last_error = exc
    else:
        raise RuntimeError("All Overpass endpoints failed.") from last_error
    log.info("Overpass endpoint used: %s", ox.settings.overpass_url)
    raw = raw.reset_index()
    raw["osm_ref"] = raw["element"].astype(str) + "/" + raw["id"].astype(str)
    log.info("Downloaded CRS: %s", raw.crs)
    return raw


def filter_tags(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Keep polygons tagged as standing water bodies."""
    n0 = len(gdf)
    poly = gdf[gdf.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    record("keep polygon geometries", n0, len(poly), "drops nodes and lines")

    for col in ("natural", "water", "landuse"):
        if col not in poly.columns:
            poly[col] = pd.NA
    candidate = (poly["natural"] == "water") | (poly["landuse"] == "reservoir")
    log.info(
        "water=* values on natural=water / landuse=reservoir polygons:\n%s",
        poly.loc[candidate, "water"].fillna("<none>").value_counts().to_string(),
    )
    water_ok = poly["water"].isin(LAKE_WATER_VALUES)
    if INCLUDE_UNTAGGED_WATER:
        water_ok |= poly["water"].isna()
    kept = poly[candidate & water_ok].copy()
    record(
        "tag filter",
        len(poly),
        len(kept),
        "natural=water or landuse=reservoir; water in lake/reservoir/pond or untagged",
    )
    return kept


def polygon_part(geom: shapely.Geometry) -> shapely.Geometry | None:
    """Return only the polygonal part of a repaired geometry (None if none)."""
    if geom is None or geom.is_empty:
        return None
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [g for g in getattr(geom, "geoms", []) if g.geom_type in ("Polygon", "MultiPolygon")]
    if not parts:
        return None
    return shapely.union_all(parts)


def clean_and_project(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Repair geometries with make_valid and reproject to UTM 43N."""
    if gdf.crs is None:
        raise ValueError("Downloaded layer has no CRS; refusing to guess.")
    n0 = len(gdf)
    invalid = ~gdf.geometry.is_valid
    n_invalid = int(invalid.sum())
    gdf = gdf.copy()
    gdf.loc[invalid, "geometry"] = shapely.make_valid(gdf.loc[invalid, "geometry"].values)
    gdf["geometry"] = [polygon_part(g) for g in gdf.geometry]
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    if not gdf.geometry.is_valid.all():
        raise ValueError("make_valid left invalid geometries.")
    gdf = gdf.set_crs(gdf.crs, allow_override=False).to_crs(UTM_EPSG)
    record("make_valid + to EPSG:32643", n0, len(gdf), f"{n_invalid} repaired")
    return gdf


def keep_inside(gdf: gpd.GeoDataFrame, boundary: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Keep lakes whose interior point lies inside the city boundary (no clipping)."""
    city = boundary.to_crs(UTM_EPSG).geometry.iloc[0]
    inside = gdf.geometry.representative_point().within(city)
    out = gdf[inside].copy()
    record("inside city boundary", len(gdf), len(out), "representative point within boundary")
    return out


def first_name(row: pd.Series) -> str | None:
    """Return the first non-empty name among NAME_COLUMNS."""
    for col in NAME_COLUMNS:
        value = row.get(col)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return None


def merge_duplicates(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Union OSM polygons that map the same lake (overlap >= MERGE_OVERLAP_FRAC).

    Uses a spatial-index self join, so it scales as O(n log n) in features.
    """
    gdf = gdf.reset_index(drop=True)
    n0 = len(gdf)
    area = gdf.geometry.area.to_numpy()
    pairs = gpd.sjoin(gdf[["geometry"]], gdf[["geometry"]], predicate="intersects")
    i = pairs.index.to_numpy()
    j = pairs["index_right"].to_numpy()
    mask = i < j
    i, j = i[mask], j[mask]
    inter = shapely.intersection(gdf.geometry.values[i], gdf.geometry.values[j])
    overlap = shapely.area(inter) >= MERGE_OVERLAP_FRAC * np.minimum(area[i], area[j])
    i, j = i[overlap], j[overlap]
    graph = coo_matrix((np.ones(len(i)), (i, j)), shape=(n0, n0))
    _, group = connected_components(graph, directed=False)
    gdf["group"] = group

    gdf["_name"] = gdf.apply(first_name, axis=1)
    gdf["_name_en"] = gdf["name:en"] if "name:en" in gdf.columns else pd.NA
    gdf["_area"] = area
    rows = []
    for _, members in gdf.sort_values("_area", ascending=False).groupby("group", sort=False):
        named = members[members["_name"].notna()]
        lead = named.iloc[0] if not named.empty else members.iloc[0]
        rows.append(
            {
                "name": lead["_name"],
                "name_en": lead["_name_en"] if isinstance(lead["_name_en"], str) else None,
                "osm_refs": ";".join(sorted(members["osm_ref"])),
                "n_osm_parts": len(members),
                "water_tag": lead["water"] if isinstance(lead["water"], str) else None,
                "geometry": shapely.union_all(members.geometry.values),
            }
        )
    merged = gpd.GeoDataFrame(rows, geometry="geometry", crs=gdf.crs)
    record(
        "merge duplicate mappings",
        n0,
        len(merged),
        f"{int((merged['n_osm_parts'] > 1).sum())} lakes built from >1 OSM polygon",
    )
    return merged


def filter_area(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Keep lakes of at least MIN_AREA_HA (area in EPSG:32643)."""
    gdf = gdf.copy()
    gdf["area_ha"] = gdf.geometry.area / M2_PER_HA
    out = gdf[gdf["area_ha"] >= MIN_AREA_HA].copy()
    record(f"area >= {MIN_AREA_HA:g} ha", len(gdf), len(out))
    return out


def add_inner_buffer(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add the inward buffer footprint; drop lakes it erases entirely."""
    gdf = gdf.copy()
    inner = gdf.geometry.buffer(-INNER_BUFFER_M)
    gdf["geom_inner"] = inner
    gdf["inner_area_ha"] = inner.area / M2_PER_HA
    out = gdf[~inner.is_empty].copy()
    record(f"inward {INNER_BUFFER_M:g} m buffer non-empty", len(gdf), len(out))

    keep_frac = out["inner_area_ha"] / out["area_ha"]
    channel = keep_frac < MIN_INNER_AREA_FRAC
    for _, row in out[channel].iterrows():
        log.info("  dropped as channel-shaped: '%s' %.1f ha, keeps %.0f%% after buffer",
                 row["name"], row["area_ha"], 100 * row["inner_area_ha"] / row["area_ha"])
    n_before = len(out)
    out = out[~channel].copy()
    record(f"inner/outer area >= {MIN_INNER_AREA_FRAC:g}", n_before, len(out),
           "drops rivers and streams mapped as natural=water")
    out = out.sort_values(["area_ha", "osm_refs"], ascending=[False, True]).reset_index(drop=True)
    out.insert(0, "lake_id", [f"L{k:03d}" for k in range(1, len(out) + 1)])
    return out


def flag_references(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Flag the largest lake whose name contains each reference keyword."""
    gdf = gdf.copy()
    gdf["ref_lake"] = None
    names = (gdf["name"].fillna("") + " " + gdf["name_en"].fillna("")).str.casefold()
    for ref in REFERENCE_LAKES:
        hits = gdf[names.str.contains(ref.casefold(), regex=False)]
        if hits.empty:
            log.warning("Reference lake %s: NOT FOUND in the lake set", ref)
            continue
        best = hits["area_ha"].idxmax()
        gdf.loc[best, "ref_lake"] = ref
        for idx, row in hits.iterrows():
            log.info(
                "Reference %-9s candidate %s '%s' %.1f ha%s",
                ref, row["lake_id"], row["name"], row["area_ha"],
                "  <- flagged" if idx == best else "",
            )
    return gdf


def save(gdf: gpd.GeoDataFrame) -> None:
    """Write the GeoPackage layers and the EPSG:4326 GeoJSON footprint."""
    cols = ["lake_id", "name", "name_en", "ref_lake", "water_tag",
            "n_osm_parts", "osm_refs", "area_ha", "inner_area_ha"]
    full = gdf[cols + ["geometry"]].set_geometry("geometry")
    inner = gpd.GeoDataFrame(gdf[cols], geometry=gdf["geom_inner"], crs=gdf.crs)
    gpkg = DATA_DIR / "lakes.gpkg"
    if gpkg.exists():
        gpkg.unlink()
    full.to_file(gpkg, layer="lakes", driver="GPKG")
    inner.to_file(gpkg, layer="lakes_inner10m", driver="GPKG")
    inner.to_crs(4326).to_file(DATA_DIR / "lakes_4326.geojson", driver="GeoJSON")
    log.info("Wrote %s (layers lakes, lakes_inner10m) and lakes_4326.geojson", gpkg.name)


def plot_map(gdf: gpd.GeoDataFrame, boundary: gpd.GeoDataFrame) -> None:
    """Quick-look map of the lake set on a muted basemap (Web Mercator, display only)."""
    lakes = gdf.set_geometry("geometry").to_crs(3857)
    city = boundary.to_crs(3857)
    fig, ax = plt.subplots(figsize=(9, 9))
    city.boundary.plot(ax=ax, color="#555555", linewidth=1.0)
    lakes.plot(ax=ax, color="#2b7bba", edgecolor="#1a4f7a", linewidth=0.3)
    refs = lakes[lakes["ref_lake"].notna()]
    refs.plot(ax=ax, color="#e66101", edgecolor="#7f3500", linewidth=0.6)
    for _, row in refs.iterrows():
        pt = row.geometry.representative_point()
        ax.annotate(row["ref_lake"], (pt.x, pt.y), xytext=(6, 6), textcoords="offset points",
                    fontsize=9, fontweight="bold", color="#7f3500")
    try:
        cx.add_basemap(ax, source=BASEMAP, crs=lakes.crs, attribution=False)
        basemap_note = f"Basemap: {BASEMAP.attribution}"
    except (requests.RequestException, OSError, ValueError) as exc:
        log.warning("Basemap tiles unavailable (%s); map saved without basemap.", exc)
        basemap_note = "Basemap unavailable at run time"

    # Scale bar: Web Mercator stretches distance by 1/cos(latitude).
    lat = float(boundary.geometry.iloc[0].centroid.y)
    bar_m = 5_000
    bar_len = bar_m / np.cos(np.radians(lat))
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    bx, by = x0 + 0.05 * (x1 - x0), y0 + 0.05 * (y1 - y0)
    ax.plot([bx, bx + bar_len], [by, by], color="black", linewidth=3)
    ax.text(bx + bar_len / 2, by + 0.012 * (y1 - y0), "5 km", ha="center", fontsize=9)

    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D
    ax.legend(
        handles=[
            Patch(color="#2b7bba", label=f"OSM lake ≥ {MIN_AREA_HA:g} ha (n = {len(lakes)})"),
            Patch(color="#e66101", label="Reference lake"),
            Line2D([], [], color="#555555", label="City boundary (OSM)"),
        ],
        loc="upper right", fontsize=9, frameon=True,
    )
    ax.set_title(f"Bengaluru lakes of at least {MIN_AREA_HA:g} ha from OpenStreetMap", fontsize=13)
    ax.set_axis_off()
    fig.text(
        0.01, 0.01,
        f"Lakes © OpenStreetMap contributors (ODbL), retrieved {datetime.now(timezone.utc):%Y-%m-%d}. "
        f"{basemap_note}. Display: Web Mercator; areas computed in EPSG:32643.",
        fontsize=7, color="#444444",
    )
    out = OUTPUT_DIR / "lakes_map.png"
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote %s", out.relative_to(ROOT))


def write_provenance(boundary: gpd.GeoDataFrame, gdf: gpd.GeoDataFrame) -> None:
    """Save query parameters, versions and per-step counts next to the data."""
    prov = {
        "script": "scripts/01_lakes.py",
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "OpenStreetMap via Overpass (osmnx), licence ODbL",
        "overpass_url": ox.settings.overpass_url,
        "boundary_query": BOUNDARY_QUERY,
        "boundary_osm": f"{boundary['osm_type'].iloc[0]}/{boundary['osm_id'].iloc[0]}",
        "boundary_display_name": boundary["display_name"].iloc[0],
        "osm_tags_downloaded": OSM_TAGS,
        "lake_water_values": sorted(LAKE_WATER_VALUES),
        "include_untagged_natural_water": INCLUDE_UNTAGGED_WATER,
        "analysis_crs": f"EPSG:{UTM_EPSG}",
        "min_area_ha": MIN_AREA_HA,
        "inner_buffer_m": INNER_BUFFER_M,
        "merge_overlap_frac": MERGE_OVERLAP_FRAC,
        "min_inner_area_frac": MIN_INNER_AREA_FRAC,
        "reference_lakes": {r: gdf.loc[gdf["ref_lake"] == r, "lake_id"].tolist() for r in REFERENCE_LAKES},
        "n_lakes": len(gdf),
        "step_counts": counts,
        "versions": {
            "python": sys.version.split()[0],
            "osmnx": ox.__version__,
            "geopandas": gpd.__version__,
            "shapely": shapely.__version__,
        },
    }
    path = DATA_DIR / "lakes_provenance.json"
    path.write_text(json.dumps(prov, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("Wrote %s", path.relative_to(ROOT))


def main() -> None:
    """Run the lake-building pipeline end to end."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    DATA_DIR.mkdir(exist_ok=True)
    OUTPUT_DIR.mkdir(exist_ok=True)
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(DATA_DIR / "osm_cache")
    ox.settings.requests_timeout = 60

    boundary = get_boundary()
    raw = download_water(boundary)
    record("download OSM features (bbox)", len(raw), len(raw), "all element types")
    lakes = filter_tags(raw)
    lakes = clean_and_project(lakes)
    lakes = keep_inside(lakes, boundary)
    lakes = merge_duplicates(lakes)
    lakes = filter_area(lakes)
    lakes = add_inner_buffer(lakes)
    lakes = flag_references(lakes)
    log.info(
        "Final: %d lakes, %d named, area_ha min %.1f / median %.1f / max %.1f, total %.0f ha",
        len(lakes), int(lakes["name"].notna().sum()),
        lakes["area_ha"].min(), lakes["area_ha"].median(), lakes["area_ha"].max(), lakes["area_ha"].sum(),
    )
    save(lakes)
    plot_map(lakes, boundary)
    write_provenance(boundary, lakes)


if __name__ == "__main__":
    main()
