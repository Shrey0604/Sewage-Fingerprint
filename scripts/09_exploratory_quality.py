"""Step 09: EXPLORATORY, POST-HOC (after seeing H1). Not a test of the frozen hypotheses.

Question: across matched lakes, does dry-season wetness (or lake area, as a crude check
of the dilution idea) relate to KSPCB water quality?

Pairing exactly as H3 (step 08): same water years, no intervention water years, KSPCB
high + medium matches only, lakes flagged "not a lake" removed.
Per lake: mean Landsat dry-season wetness (water + wet_green) over its paired,
non-intervention water years (2023-2025); KSPCB medians (BDL ranked lowest) of
ammonical-N, BOD, fecal coliform and dissolved oxygen over its paired samples.
For each predictor (wetness; area in ha) and outcome: Spearman rho, 95 % bootstrap CI
over lakes, Holm-adjusted p across the 4 outcomes (analytical Spearman p), and a
spatial-block permutation p (predictor permuted within 10 k-means blocks, two-sided),
also Holm-adjusted.

Run from the project root (after steps 07 and 08):
    .venv\\Scripts\\python.exe scripts\\09_exploratory_quality.py
Outputs (outputs/validation/): exploratory_quality_results.csv, exploratory_quality_lakes.csv,
    exploratory_quality_scatter.png, exploratory_quality_provenance.json
"""
from __future__ import annotations

import importlib
import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import spearmanr  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402

val08 = importlib.import_module("08_kspcb_validation")  # identical H3 pairing and censoring rules
match05 = importlib.import_module("05b_kspcb_match")  # censored_median

ROOT = Path(__file__).resolve().parents[1]
VAL = ROOT / "outputs" / "validation"
WET_YEARS_CSV = ROOT / "outputs" / "score" / "dry_season_wetness_lake_years.csv"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
OUTCOMES = {"ammonical_n_mg_l": "Ammonical-N (mg/L)", "bod_mg_l": "BOD (mg/L)",
            "fecal_coliform_mpn_100ml": "Fecal coliform (MPN/100 ml)", "do_mg_l": "Dissolved O2 (mg/L)"}
PREDICTORS = {"wetness": "Dry-season wetness (Landsat water + wet green, mean 2023-2025)", "area_ha": "Lake area (ha)"}
REF_LAKES = {"L001": "Bellandur", "L002": "Varthur", "L006": "Jakkur", "L114": "Nayandahalli"}
LABEL = "EXPLORATORY, POST-HOC (after seeing H1)"

log = logging.getLogger("09_exploratory")


@dataclass
class Config:
    seed: int = 42
    n_boot: int = 2000
    n_perm: int = 9999
    n_blocks: int = 10


def holm(p: list[float]) -> list[float]:
    """Holm step-down adjusted p-values."""
    order = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p[i]))
        adj[i] = running
    return adj.tolist()


def lake_table(cfg: Config) -> pd.DataFrame:
    """One row per lake: wetness over paired water years, area, censored KSPCB medians."""
    samples, _ = val08.paired_samples(val08.Config())
    wet = pd.read_csv(WET_YEARS_CSV)
    wet = wet[~wet["intervention_wy"] & wet["wet_landsat"].notna()]
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id")
    rows = []
    for lid, g in samples.groupby("matched_lake_id"):
        w = wet[(wet["lake_id"] == lid) & wet["water_year"].isin(g["water_year"].unique())]
        rec = {"lake_id": lid, "name": lakes.loc[lid, "name"], "area_ha": float(lakes.loc[lid, "area_ha"]),
               "n_samples": len(g), "water_years": ",".join(map(str, sorted(g["water_year"].unique()))),
               "n_wetness_years": len(w), "wetness": float(w["wet_landsat"].mean()) if len(w) else np.nan}
        for col in OUTCOMES:
            med, note = match05.censored_median(g[col], g[f"{col}_flag"], g[f"{col}_limit"])
            rec[col], rec[f"{col}_note"] = med, note
        rows.append(rec)
    df = pd.DataFrame(rows)
    xy = np.column_stack([lakes.loc[df["lake_id"]].geometry.centroid.x, lakes.loc[df["lake_id"]].geometry.centroid.y])
    all_xy = np.column_stack([lakes.geometry.centroid.x, lakes.geometry.centroid.y])
    df["block"] = KMeans(cfg.n_blocks, n_init=20, random_state=cfg.seed).fit(all_xy).predict(xy)
    return df


def analyse(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Spearman, bootstrap CI, block-permutation p, Holm across outcomes, per predictor."""
    rng = np.random.default_rng(cfg.seed)
    rows = []
    for pred in PREDICTORS:
        block_rows = []
        for col in OUTCOMES:
            y_all = val08.rank_value(df[col], df[f"{col}_note"])
            ok = ~np.isnan(y_all) & df[pred].notna().to_numpy()
            x, y, b = df[pred].to_numpy(float)[ok], y_all[ok], df["block"].to_numpy()[ok]
            rho, p = spearmanr(x, y)
            boots = []
            for _ in range(cfg.n_boot):
                idx = rng.integers(0, len(x), len(x))
                if np.unique(x[idx]).size > 1 and np.unique(y[idx]).size > 1:
                    boots.append(spearmanr(x[idx], y[idx])[0])
            null = np.empty(cfg.n_perm)
            for i in range(cfg.n_perm):
                xp = x.copy()
                for blk in np.unique(b):
                    idx = np.flatnonzero(b == blk)
                    xp[idx] = rng.permutation(xp[idx])
                null[i] = spearmanr(xp, y)[0]
            block_rows.append({"label": LABEL, "predictor": pred, "outcome": col, "n_lakes": int(ok.sum()),
                               "spearman_rho": float(rho), "ci95_lo": float(np.percentile(boots, 2.5)),
                               "ci95_hi": float(np.percentile(boots, 97.5)), "p_spearman": float(p),
                               "p_block_perm": float((1 + np.sum(np.abs(null) >= abs(rho))) / (1 + cfg.n_perm)),
                               "n_censored_medians": int((y < 0).sum())})
        for key in ("p_spearman", "p_block_perm"):
            for r, adj in zip(block_rows, holm([r[key] for r in block_rows])):
                r[f"{key}_holm"] = adj
        rows += block_rows
    return pd.DataFrame(rows)


def plot(df: pd.DataFrame, res: pd.DataFrame) -> None:
    """Wetness vs ammonical-N and area vs ammonical-N; reference lakes labelled where present."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8))
    col = "ammonical_n_mg_l"
    for ax, pred in zip(axes, PREDICTORS):
        ax.scatter(df[pred], df[col], s=18, color="#2a78d6", alpha=0.75)
        for _, r in df[df["lake_id"].isin(REF_LAKES)].iterrows():
            ax.annotate(REF_LAKES[r["lake_id"]], (r[pred], r[col]), xytext=(5, 3), textcoords="offset points", fontsize=8)
        rr = res[(res["predictor"] == pred) & (res["outcome"] == col)].iloc[0]
        ax.set_title(f"rho = {rr['spearman_rho']:.2f} (95 % CI {rr['ci95_lo']:.2f} to {rr['ci95_hi']:.2f}), "
                     f"Holm p = {rr['p_spearman_holm']:.3f}, block-perm Holm p = {rr['p_block_perm_holm']:.3f}", fontsize=8)
        ax.set_xlabel(PREDICTORS[pred])
        ax.set_ylabel("KSPCB median ammonical-N (mg/L)")
        if pred == "area_ha":
            ax.set_xscale("log")
        ax.spines[["top", "right"]].set_visible(False)
    missing = [n for lid, n in REF_LAKES.items() if lid not in set(df["lake_id"])]
    fig.suptitle(f"{LABEL}: {len(df)} lakes, H3 pairing" +
                 (f"; not in the paired set (all KSPCB years are intervention years): {', '.join(missing)}" if missing else ""),
                 fontsize=9)
    fig.tight_layout()
    fig.savefig(VAL / "exploratory_quality_scatter.png", dpi=180)
    plt.close(fig)


def main(cfg: Config) -> None:
    """Lake table -> correlations with corrections -> plot -> provenance."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    df = lake_table(cfg)
    df.to_csv(VAL / "exploratory_quality_lakes.csv", index=False)
    res = analyse(df, cfg)
    res.to_csv(VAL / "exploratory_quality_results.csv", index=False)
    plot(df, res)
    prov = {"script": "scripts/09_exploratory_quality.py", "label": LABEL,
            "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config": asdict(cfg),
            "pairing": "identical to step 08 (H3): same water years, no intervention years, high/medium matches",
            "censoring": "BDL medians ranked below all observed values",
            "corrections": "Holm across the 4 outcomes, separately per predictor and per p-value type",
            "n_lakes": len(df), "lakes_without_wetness_years": int(df["wetness"].isna().sum())}
    (VAL / "exploratory_quality_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 220, "display.max_columns", 20):
        print(res.drop(columns=["label"]).round(4).to_string(index=False))
        print(f"\nLakes: {len(df)}; wetness years per lake: {df['n_wetness_years'].value_counts().sort_index().to_dict()}")
        print(df[df["lake_id"].isin(REF_LAKES)][["lake_id", "name", "wetness", "area_ha", "ammonical_n_mg_l"]].round(3)
              .to_string(index=False))


if __name__ == "__main__":
    main(Config())
