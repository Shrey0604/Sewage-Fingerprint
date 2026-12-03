"""Step 10b: lake catchments and lake chains (exploratory, proposal RQ5). KSPCB not used.

Conditioning (WhiteboxTools 2.4, on the 30 m EPSG:32643 GLO-30 grid from step 10a):
  1. FillMissingData (filter 11 cells) for voids
  2. burn OSM waterway = drain / canal / stream: cells touched by a line lowered BURN_DEPTH_M
  3. BreachDepressionsLeastCost (dist = BREACH_DIST_CELLS, min_dist, no fill)
  4. FillDepressions (fix_flats) for what remains
  5. D8Pointer, D8FlowAccumulation (cells)
The same chain without step 2 ("unburned") is run only as an independent check of the
stream overlay, because burned streams follow OSM drains by construction.

Lakes (117, full OSM polygons) are rasterised as targets. Incremental catchment = Watershed
with every lake cell as an outlet carrying its lake number (cells stop at the first lake
downstream). Outlet = highest-accumulation cell of the lake; the chain follows D8 from it to
the next lake. Total catchment = incremental + all upstream lakes' incremental catchments.

Run from the project root (after step 10a):
    .venv\\Scripts\\python.exe scripts\\10b_catchments.py
Outputs: outputs/catchments/*, outputs/web/catchments.geojson, outputs/web/lake_chains.geojson
"""
from __future__ import annotations

import json
import logging
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import rasterio  # noqa: E402
import whitebox  # noqa: E402
from rasterio import features  # noqa: E402
from scipy import ndimage  # noqa: E402
from shapely.geometry import LineString, shape  # noqa: E402

from lake_meta import excluded_lakes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "catchments"
OUT = ROOT / "outputs" / "catchments"
WEB = ROOT / "outputs" / "web"
WORK = DATA / "work"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
UTM_EPSG = 32643

FILL_FILTER_CELLS = 11
BURN_DEPTH_M = 5.0
BREACH_DIST_CELLS = 100  # 3 km at 30 m
STREAM_KM2 = 1.0  # main stream threshold
STREAM_KM2_ALT = (0.5, 2.0)
OVERLAY_M = 60
SAMPLE_STEP_M = 15
TINY_RATIO = 5  # total catchment < 5 x lake area -> flag
WEB_MAX_BYTES = 2_000_000
# Whitebox D8 pointer (esri_pntr=False): value -> (row offset, col offset)
D8 = {1: (-1, 1), 2: (0, 1), 4: (1, 1), 8: (1, 0), 16: (1, -1), 32: (0, -1), 64: (-1, -1), 128: (-1, 0)}

log = logging.getLogger("10b_catchments")


def wbt_tools() -> whitebox.WhiteboxTools:
    """WhiteboxTools with quiet output and absolute paths."""
    wbt = whitebox.WhiteboxTools()
    wbt.set_verbose_mode(False)
    return wbt


def write_like(ref: Path, path: Path, data: np.ndarray, dtype: str, nodata: float) -> None:
    """Write an array on the reference grid."""
    with rasterio.open(ref) as src:
        profile = src.profile
    profile.update(driver="GTiff", dtype=dtype, nodata=nodata, compress="DEFLATE", count=1)
    profile.pop("blockxsize", None), profile.pop("blockysize", None), profile.pop("tiled", None)
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data.astype(dtype), 1)


def read(path: Path) -> np.ndarray:
    """First band as an array."""
    with rasterio.open(path) as src:
        return src.read(1)


def condition(wbt: whitebox.WhiteboxTools, dem: Path, burn: gpd.GeoDataFrame | None, tag: str) -> tuple[Path, Path]:
    """Fill voids -> (burn) -> breach (least cost) -> fill -> D8 pointer and accumulation."""
    voids = WORK / f"dem_voidfilled_{tag}.tif"
    wbt.fill_missing_data(str(dem), str(voids), filter=FILL_FILTER_CELLS)
    src_dem = voids
    if burn is not None:
        z = read(voids).astype("float32")
        with rasterio.open(voids) as src:
            mask = features.rasterize(((g, 1) for g in burn.geometry), out_shape=z.shape, transform=src.transform,
                                      all_touched=True, dtype="uint8")
        z[mask == 1] -= BURN_DEPTH_M
        src_dem = WORK / f"dem_burned_{tag}.tif"
        write_like(voids, src_dem, z, "float32", -9999.0)
        log.info("[%s] burned %d cells by %.1f m", tag, int(mask.sum()), BURN_DEPTH_M)
    breached = WORK / f"dem_breached_{tag}.tif"
    wbt.breach_depressions_least_cost(str(src_dem), str(breached), dist=BREACH_DIST_CELLS, min_dist=True, fill=False)
    filled = WORK / f"dem_conditioned_{tag}.tif"
    wbt.fill_depressions(str(breached), str(filled), fix_flats=True)
    pntr, acc = WORK / f"d8_pointer_{tag}.tif", WORK / f"d8_accum_{tag}.tif"
    wbt.d8_pointer(str(filled), str(pntr), esri_pntr=False)
    wbt.d8_flow_accumulation(str(filled), str(acc), out_type="cells")
    return pntr, acc


def check_pointer(pntr: np.ndarray, acc: np.ndarray) -> float:
    """Share of high-accumulation cells whose D8 downstream neighbour has >= accumulation (decoding check)."""
    rows, cols = np.nonzero(acc > 1000)
    ok = total = 0
    for r, c in zip(rows[::50], cols[::50]):
        d = D8.get(int(pntr[r, c]))
        if d is None:
            continue
        rr, cc = r + d[0], c + d[1]
        if 0 <= rr < acc.shape[0] and 0 <= cc < acc.shape[1]:
            total += 1
            ok += acc[rr, cc] >= acc[r, c]
    return ok / total if total else float("nan")


def stream_overlay(acc: np.ndarray, transform, ways: gpd.GeoDataFrame, km2: float) -> dict:
    """Share of OSM waterway length within OVERLAY_M of a modelled stream (acc >= km2)."""
    cells = km2 * 1e6 / (transform.a ** 2)
    dist = ndimage.distance_transform_edt(acc < cells, sampling=transform.a)
    out = {}
    for label, sub in (("drain", ways[ways["waterway"] == "drain"]), ("all", ways)):
        pts = []
        for g in sub.geometry:
            for line in getattr(g, "geoms", [g]):
                n = max(int(line.length // SAMPLE_STEP_M), 1)
                pts += [line.interpolate(i * line.length / n) for i in range(n + 1)]
        xs, ys = np.array([p.x for p in pts]), np.array([p.y for p in pts])
        r, c = rasterio.transform.rowcol(transform, xs, ys)
        r, c = np.asarray(r), np.asarray(c)
        inside = (r >= 0) & (r < acc.shape[0]) & (c >= 0) & (c < acc.shape[1])
        d = dist[r[inside], c[inside]]
        out[label] = {"km": float(sub.length.sum() / 1000), "share_within_m": float(np.mean(d <= OVERLAY_M))}
    return out


def trace(start: tuple[int, int], pntr: np.ndarray, lake_r: np.ndarray, own: int) -> tuple[int, int, float]:
    """Follow D8 from a lake outlet to the next lake; returns (downstream lake number or 0, steps, km)."""
    r, c = start
    steps, dist = 0, 0.0
    while True:
        d = D8.get(int(pntr[r, c]))
        if d is None:
            return 0, steps, dist
        r, c = r + d[0], c + d[1]
        steps += 1
        dist += 30 * (1.4142 if d[0] and d[1] else 1.0)
        if not (0 <= r < pntr.shape[0] and 0 <= c < pntr.shape[1]):
            return 0, steps, dist
        v = int(lake_r[r, c])
        if v and v != own:
            return v, steps, dist
        if steps > pntr.size:
            raise RuntimeError("D8 trace did not terminate (cycle)")


def upstream_sets(down: dict[int, int]) -> dict[int, set[int]]:
    """All lakes upstream of each lake (recursive over the chain graph)."""
    up = defaultdict(set)
    for u, d in down.items():
        if d:
            up[d].add(u)
    memo: dict[int, set[int]] = {}

    def collect(n: int) -> set[int]:
        if n not in memo:
            memo[n] = set()
            for u in up[n]:
                memo[n] |= {u} | collect(u)
        return memo[n]
    return {n: collect(n) for n in down}


def main() -> None:
    """Condition, delineate, chain, check, attribute, map and export."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    for d in (OUT, WEB, WORK):
        d.mkdir(parents=True, exist_ok=True)
    wbt = wbt_tools()
    dem_path = DATA / "dem_glo30_utm30.tif"
    with rasterio.open(dem_path) as src:
        transform, shape_ = src.transform, (src.height, src.width)
    ways = gpd.read_file(DATA / "osm_waterways.gpkg")
    excluded = excluded_lakes()
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes")
    lakes = lakes[~lakes["lake_id"].isin(excluded)].reset_index(drop=True)
    lakes["num"] = np.arange(1, len(lakes) + 1)
    num_to_id = dict(zip(lakes["num"], lakes["lake_id"]))

    pntr_p, acc_p = condition(wbt, dem_path, ways, "burned")
    pntr_u, acc_u = condition(wbt, dem_path, None, "unburned")
    pntr, acc = read(pntr_p), read(acc_p).astype("float64")
    decode_ok = check_pointer(pntr, acc)
    log.info("D8 decoding check: %.1f %% of sampled cells flow to >= accumulation", 100 * decode_ok)
    if decode_ok < 0.95:
        raise RuntimeError("D8 pointer encoding does not match the expected Whitebox convention")

    lake_r = features.rasterize(((g, n) for g, n in zip(lakes.geometry, lakes["num"])), out_shape=shape_,
                                transform=transform, dtype="int32")
    lake_tif = WORK / "lake_targets.tif"
    write_like(dem_path, lake_tif, lake_r, "int32", 0)
    ws_tif = WORK / "incremental_catchments.tif"
    wbt.watershed(str(pntr_p), str(lake_tif), str(ws_tif), esri_pntr=False)
    inc = read(ws_tif).astype("int64")
    inc[(inc < 0) | (inc > lakes["num"].max())] = 0
    built = read(DATA / "builtup_frac_utm30.tif").astype("float64")
    cell_km2 = transform.a ** 2 / 1e6

    # Chains.
    down, rec = {}, {}
    edge = np.zeros(shape_, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    for n in lakes["num"]:
        cells = np.argwhere(lake_r == n)
        if not len(cells):
            down[n] = 0
            rec[n] = {"outlet_row": None}
            continue
        k = int(np.argmax(acc[cells[:, 0], cells[:, 1]]))
        r, c = cells[k]
        dn, steps, km = trace((int(r), int(c)), pntr, lake_r, n)
        down[n] = dn
        x, y = rasterio.transform.xy(transform, int(r), int(c))
        rec[n] = {"outlet_row": int(r), "outlet_col": int(c), "outlet_x": x, "outlet_y": y,
                  "outlet_accum_km2": float(acc[r, c] * cell_km2), "path_to_next_km": km / 1000 if dn else np.nan}
    ups = upstream_sets(down)

    # Per-lake attributes from the incremental partition.
    land = lake_r == 0
    rows = []
    for _, lk in lakes.iterrows():
        n = lk["num"]
        inc_mask = inc == n
        tot_ids = {n} | ups[n]
        tot_mask = np.isin(inc, list(tot_ids))
        def share(mask: np.ndarray) -> float:
            m = mask & land & (built >= 0)
            return float(built[m].mean()) if m.any() else np.nan
        rows.append({"lake_id": lk["lake_id"], "name": lk["name"], "lake_area_km2": lk["area_ha"] / 100,
                     "downstream_lake_id": num_to_id.get(down[n]), "n_upstream_direct": sum(1 for u in ups[n] if down[u] == n),
                     "n_upstream_total": len(ups[n]), "upstream_lakes": ",".join(sorted(num_to_id[u] for u in ups[n])),
                     "inc_area_km2": float(inc_mask.sum() * cell_km2), "total_area_km2": float(tot_mask.sum() * cell_km2),
                     "built_share_inc": share(inc_mask), "built_share_total": share(tot_mask),
                     "touches_grid_edge": bool((tot_mask & edge).any()), **rec[n]})
    chains = pd.DataFrame(rows)
    chains["downstream_name"] = chains["downstream_lake_id"].map(dict(zip(lakes["lake_id"], lakes["name"])))
    chains["catchment_to_lake_ratio"] = chains["total_area_km2"] / chains["lake_area_km2"]
    chains["flag_tiny_catchment"] = chains["catchment_to_lake_ratio"] < TINY_RATIO

    # Wastewater plants.
    plants = gpd.read_file(DATA / "osm_wastewater_plants.gpkg")
    plants["geometry"] = plants.geometry.representative_point()
    pr, pc = rasterio.transform.rowcol(transform, plants.geometry.x.values, plants.geometry.y.values)
    pr, pc = np.asarray(pr), np.asarray(pc)
    ok = (pr >= 0) & (pr < shape_[0]) & (pc >= 0) & (pc < shape_[1])
    plants["inc_catchment_num"] = 0
    plants.loc[ok, "inc_catchment_num"] = inc[pr[ok], pc[ok]]
    per_inc = plants.groupby("inc_catchment_num").size()
    chains["nearest_stp_km"] = [float(plants.distance(g).min() / 1000) for g in lakes.geometry]
    chains["n_stp_total_catchment"] = [int(sum(per_inc.get(u, 0) for u in {n} | ups[n])) for n in lakes["num"]]
    chains["n_stp_inc_catchment"] = [int(per_inc.get(n, 0)) for n in lakes["num"]]
    chains.to_csv(OUT / "lake_chains.csv", index=False)

    # Polygons.
    polys = [(shape(g), int(v)) for g, v in features.shapes(inc.astype("int32"), mask=inc > 0, transform=transform)]
    incg = gpd.GeoDataFrame({"num": [v for _, v in polys]}, geometry=[g for g, _ in polys], crs=UTM_EPSG).dissolve("num").reset_index()
    incg["lake_id"] = incg["num"].map(num_to_id)
    incg = incg.merge(chains[["lake_id", "name", "inc_area_km2", "built_share_inc", "n_stp_inc_catchment"]], on="lake_id")
    tot = []
    for n in lakes["num"]:
        geom = incg[incg["num"].isin({n} | ups[n])].union_all()
        tot.append({"num": n, "lake_id": num_to_id[n], "geometry": geom})
    totg = gpd.GeoDataFrame(tot, crs=UTM_EPSG).merge(
        chains[["lake_id", "name", "total_area_km2", "built_share_total", "n_upstream_total", "n_stp_total_catchment"]], on="lake_id")
    gpkg = OUT / "catchments.gpkg"
    if gpkg.exists():
        gpkg.unlink()
    incg.to_file(gpkg, layer="incremental", driver="GPKG")
    totg.to_file(gpkg, layer="total", driver="GPKG")
    shutil.copy(WORK / "dem_conditioned_burned.tif", OUT / "dem_conditioned_burned.tif")

    # Checks.
    stream_checks = {f"{k} km2": {"burned (by construction)": stream_overlay(acc, transform, ways, k),
                                  "unburned (independent)": stream_overlay(read(acc_u).astype("float64"), transform, ways, k)}
                     for k in (STREAM_KM2, *STREAM_KM2_ALT)}
    bel = chains.set_index("lake_id").loc["L001"]
    checks = {"bellandur_flows_into": bel["downstream_lake_id"], "bellandur_into_varthur": bel["downstream_lake_id"] == "L002",
              "lakes_flowing_into_bellandur_direct": int(bel["n_upstream_direct"]),
              "lakes_upstream_of_bellandur_total": int(bel["n_upstream_total"]),
              "bellandur_upstream_lakes": bel["upstream_lakes"],
              "varthur_flows_into": chains.set_index("lake_id").loc["L002", "downstream_lake_id"],
              "stream_overlay_osm": stream_checks,
              "tiny_catchment_lakes": chains.loc[chains["flag_tiny_catchment"], ["lake_id", "name", "catchment_to_lake_ratio"]]
              .round(2).to_dict("records"),
              "lakes_with_no_downstream_lake": int(chains["downstream_lake_id"].isna().sum()),
              "catchments_touching_grid_edge": chains.loc[chains["touches_grid_edge"], "lake_id"].tolist(),
              "d8_decoding_check": decode_ok,
              "osm_wastewater_plants": {"features": len(plants), "inside_grid": int(ok.sum())},
              "cells_not_draining_to_any_lake_pct": float(100 * (inc == 0).mean())}
    plot_catchments(incg, lakes, chains)
    plot_plants(plants, lakes, chains)
    export_web(incg, lakes, chains)
    prov = {"script": "scripts/10b_catchments.py", "label": "exploratory (proposal RQ5)",
            "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "whitebox": wbt.version().splitlines()[0],
            "steps": [f"FillMissingData filter={FILL_FILTER_CELLS}",
                      f"burn OSM waterway drain/canal/stream: all-touched cells lowered {BURN_DEPTH_M} m",
                      f"BreachDepressionsLeastCost dist={BREACH_DIST_CELLS} cells, min_dist=True, fill=False",
                      "FillDepressions fix_flats=True", "D8Pointer (Whitebox encoding)", "D8FlowAccumulation (cells)",
                      "Watershed with all lake cells as numbered outlets -> incremental catchments"],
            "dem_limitation": "GLO-30 is a surface model (buildings, trees); routing in dense areas follows roofs/streets",
            "built_share": "mean WorldCover built-up fraction over non-lake cells of the catchment",
            "stream_threshold_km2": STREAM_KM2, "stream_threshold_alternatives_km2": list(STREAM_KM2_ALT),
            "overlay_m": OVERLAY_M, "tiny_ratio": TINY_RATIO, "excluded_lakes": sorted(excluded), "checks": checks}
    (OUT / "catchments_provenance.json").write_text(json.dumps(prov, indent=2, default=str), encoding="utf-8")
    print(json.dumps(checks, indent=1, default=str))


def plot_catchments(incg: gpd.GeoDataFrame, lakes: gpd.GeoDataFrame, chains: pd.DataFrame) -> None:
    """Incremental catchments coloured by built-up share, lakes, chain arrows."""
    g = incg.to_crs(3857)
    fig, ax = plt.subplots(figsize=(10, 10.5))
    g.plot(ax=ax, column="built_share_inc", cmap="Oranges", vmin=0, vmax=1, edgecolor="white", linewidth=0.3, alpha=0.85,
           legend=True, legend_kwds={"label": "Built-up share of incremental catchment (WorldCover 2021)", "shrink": 0.6})
    lakes.to_crs(3857).plot(ax=ax, color="#2a78d6", edgecolor="#1c5cab", linewidth=0.3)
    pts = lakes.set_index("lake_id").geometry.representative_point().to_crs(3857)
    for _, r in chains.dropna(subset=["downstream_lake_id"]).iterrows():
        a, b = pts[r["lake_id"]], pts[r["downstream_lake_id"]]
        ax.annotate("", xy=(b.x, b.y), xytext=(a.x, a.y), arrowprops={"arrowstyle": "->", "color": "#222222", "lw": 0.8})
    try:
        cx.add_basemap(ax, source=cx.providers.Esri.WorldGrayCanvas, crs="EPSG:3857", attribution=False, zorder=0)
    except Exception as exc:  # noqa: BLE001 - decoration only
        log.warning("Basemap unavailable: %s", exc)
    ax.set_axis_off()
    ax.set_title("Lake catchments (incremental) by built-up share, with modelled lake-to-lake chains\n"
                 "exploratory (proposal RQ5); GLO-30 DSM, D8 after breaching", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "catchments_builtup_chains.png", dpi=200)
    plt.close(fig)


def plot_plants(plants: gpd.GeoDataFrame, lakes: gpd.GeoDataFrame, chains: pd.DataFrame) -> None:
    """Wastewater plants (OSM) and lakes."""
    fig, ax = plt.subplots(figsize=(9, 9.5))
    lakes.to_crs(3857).plot(ax=ax, color="#2a78d6", edgecolor="#1c5cab", linewidth=0.3)
    plants.to_crs(3857).plot(ax=ax, color="#eb6834", markersize=30, edgecolor="#222222", linewidth=0.4, marker="^", zorder=3)
    try:
        cx.add_basemap(ax, source=cx.providers.Esri.WorldGrayCanvas, crs="EPSG:3857", attribution=False, zorder=0)
    except Exception as exc:  # noqa: BLE001
        log.warning("Basemap unavailable: %s", exc)
    ax.set_axis_off()
    ax.set_title(f"OSM wastewater treatment plants ({len(plants)}, triangles) and our {len(lakes)} lakes\n"
                 "OSM may be incomplete; exploratory (proposal RQ5)", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "wastewater_plants_lakes.png", dpi=200)
    plt.close(fig)


def export_web(incg: gpd.GeoDataFrame, lakes: gpd.GeoDataFrame, chains: pd.DataFrame) -> None:
    """Simplified catchments (< WEB_MAX_BYTES) and lake-to-lake arrows as GeoJSON in EPSG:4326."""
    cols = ["lake_id", "name", "inc_area_km2", "built_share_inc", "n_stp_inc_catchment", "geometry"]
    for tol in (30, 60, 90, 150, 250, 400):
        g = incg[cols].copy()
        g["geometry"] = g.geometry.simplify(tol, preserve_topology=True)
        path = WEB / "catchments.geojson"
        g.to_crs(4326).round({"inc_area_km2": 3, "built_share_inc": 3}).to_file(path, driver="GeoJSON", COORDINATE_PRECISION=5)
        if path.stat().st_size < WEB_MAX_BYTES:
            log.info("catchments.geojson: simplify %d m -> %.2f MB", tol, path.stat().st_size / 1e6)
            break
    pts = lakes.set_index("lake_id").geometry.representative_point()
    arrows = [{"from_lake": r["lake_id"], "to_lake": r["downstream_lake_id"], "path_km": round(r["path_to_next_km"], 2),
               "geometry": LineString([pts[r["lake_id"]], pts[r["downstream_lake_id"]]])}
              for _, r in chains.dropna(subset=["downstream_lake_id"]).iterrows()]
    gpd.GeoDataFrame(arrows, crs=UTM_EPSG).to_crs(4326).to_file(WEB / "lake_chains.geojson", driver="GeoJSON",
                                                                  COORDINATE_PRECISION=6)


if __name__ == "__main__":
    main()
