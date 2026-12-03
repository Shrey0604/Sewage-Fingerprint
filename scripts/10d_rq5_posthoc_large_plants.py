"""Step 10d: POST-HOC SENSITIVITY for RQ5 (requested after seeing the step 10c result).

Re-runs the plant-distance analysis with only OSM wastewater plants whose mapped footprint
is at least MIN_FOOTPRINT_HA (more likely municipal sewage treatment plants). Point features
have no footprint and are dropped. Distances are measured from each lake polygon to the
nearest remaining plant polygon in EPSG:32643. Tests as declared in step 10c.

Run from the project root (after step 10c):
    .venv\\Scripts\\python.exe scripts\\10d_rq5_posthoc_large_plants.py
Outputs: outputs/catchments/rq5_posthoc_large_plants.csv, rq5_posthoc_large_plants.json
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.stats import kruskal, mannwhitneyu, rankdata, spearmanr

rq5 = importlib.import_module("10c_rq5_analysis")  # holm, moran, Config, CLASSES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "catchments"
PLANTS_GPKG = ROOT / "data" / "catchments" / "osm_wastewater_plants.gpkg"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
MIN_FOOTPRINT_HA = 0.5
LABEL = "POST-HOC SENSITIVITY (RQ5): plants with footprint >= 0.5 ha"

log = logging.getLogger("10d_posthoc")


def main() -> None:
    """Filter plants by footprint, recompute distances, rerun the declared tests."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    cfg = rq5.Config()
    rng = np.random.default_rng(cfg.seed)
    plants = gpd.read_file(PLANTS_GPKG).to_crs(32643)
    plants["area_ha"] = np.where(plants.geom_type.isin(["Polygon", "MultiPolygon"]), plants.area / 1e4, 0.0)
    large = plants[plants["area_ha"] >= MIN_FOOTPRINT_HA]
    log.info("Plants: %d total, %d polygons, %d with footprint >= %.1f ha", len(plants),
             int(plants.geom_type.isin(["Polygon", "MultiPolygon"]).sum()), len(large), MIN_FOOTPRINT_HA)

    df = pd.read_csv(OUT / "rq5_lakes.csv")
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id").to_crs(32643)
    large_union = large.geometry.union_all()
    df["nearest_large_stp_km"] = [float(lakes.loc[lid].geometry.distance(large_union) / 1000) for lid in df["lake_id"]]
    pred = "nearest_large_stp_km"
    rows = []
    for subset, data in (("all lakes", df), ("without tiny/edge-flagged catchments", df[~df["flagged"]])):
        groups = [data.loc[data["final_class"] == c, pred].to_numpy() for c in rq5.CLASSES]
        h, p_kw = kruskal(*groups)
        pairs = list(combinations(range(3), 2))
        mw = [mannwhitneyu(groups[a], groups[b], alternative="two-sided") for a, b in pairs]
        adj = rq5.holm([r.pvalue for r in mw])
        d = data.dropna(subset=["score"])
        x, y, b = d[pred].to_numpy(float), d["score"].to_numpy(float), d["block"].to_numpy()
        rho, p_sp = spearmanr(x, y)
        boots = [spearmanr(x[i], y[i])[0] for i in (rng.integers(0, len(x), len(x)) for _ in range(cfg.n_boot))]
        null = np.empty(cfg.n_perm)
        for i in range(cfg.n_perm):
            xp = x.copy()
            for blk in np.unique(b):
                j = np.flatnonzero(b == blk)
                xp[j] = rng.permutation(xp[j])
            null[i] = spearmanr(xp, y)[0]
        rx, ry = rankdata(x), rankdata(y)
        slope, intercept = np.polyfit(rx, ry, 1)
        i5, p5 = rq5.moran(ry - (intercept + slope * rx), d[["x", "y"]].to_numpy(), cfg.knn, cfg.moran_perm, rng)
        rows.append({"label": LABEL, "subset": subset, "n_plants_used": len(large), "kw_H": float(h), "kw_p": float(p_kw),
                     **{f"median_km_{c}": float(np.median(g)) for c, g in zip(rq5.CLASSES, groups)},
                     **{f"holm_p_{rq5.CLASSES[a][:10]}_vs_{rq5.CLASSES[b_][:10]}": q for (a, b_), q in zip(pairs, adj)},
                     "spearman_rho": float(rho), "ci95_lo": float(np.percentile(boots, 2.5)),
                     "ci95_hi": float(np.percentile(boots, 97.5)), "p_spearman": float(p_sp),
                     "p_block_perm": float((1 + np.sum(np.abs(null) >= abs(rho))) / (1 + cfg.n_perm)),
                     "moran_I_resid_k5": i5, "moran_p_k5": p5})
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "rq5_posthoc_large_plants.csv", index=False)
    df[["lake_id", "name", "final_class", "nearest_stp_km", pred]].to_csv(OUT / "rq5_posthoc_large_plant_distances.csv", index=False)
    (OUT / "rq5_posthoc_large_plants.json").write_text(json.dumps({
        "label": LABEL, "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_plants_total": len(plants), "n_polygons": int(plants.geom_type.isin(["Polygon", "MultiPolygon"]).sum()),
        "n_plants_footprint_ge_0p5ha": len(large), "footprint_ha_of_kept": sorted(large["area_ha"].round(2).tolist()),
        "names_of_kept": large["name"].dropna().tolist()}, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(res.drop(columns="label").round(4).T.to_string())


if __name__ == "__main__":
    main()
