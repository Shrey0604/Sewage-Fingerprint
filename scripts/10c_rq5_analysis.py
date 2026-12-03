"""Step 10c: EXPLORATORY (proposal RQ5): upstream built-up share and treatment-plant distance
vs the lake classes and the dry-season wetness score. KSPCB not used.

Declared before results:
  predictors  built_share_total (primary), built_share_inc (secondary), nearest_stp_km
  classes     Kruskal-Wallis across the 3 final classes, then pairwise two-sided Mann-Whitney
              with Holm correction (3 pairs per predictor)
  score       Spearman of each predictor with the dry-season wetness score, 95 % bootstrap CI
              over lakes; spatial-block permutation p (10 k-means blocks); Moran's I on the
              residuals of the rank regression rank(score) ~ rank(predictor), k = 5 nearest
              neighbours (row-standardised), 999 permutations; k = 8 as weights sensitivity
  sensitivity (labelled) the same without lakes flagged for tiny or grid-edge catchments

Run from the project root (after steps 04, 07 and 10b):
    .venv\\Scripts\\python.exe scripts\\10c_rq5_analysis.py
Outputs: outputs/catchments/rq5_kruskal.csv, rq5_pairwise.csv, rq5_spearman.csv, rq5_lakes.csv,
         rq5_plots.png, rq5_provenance.json
"""
from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import kruskal, mannwhitneyu, rankdata, spearmanr  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.neighbors import NearestNeighbors  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "catchments"
CHAINS_CSV = OUT / "lake_chains.csv"
CLASSES_CSV = ROOT / "outputs" / "classification" / "lake_classes.csv"
SCORES_CSV = ROOT / "outputs" / "score" / "dry_season_wetness_scores.csv"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
LABEL = "exploratory (proposal RQ5)"
PREDICTORS = {"built_share_total": "Built-up share, total catchment", "built_share_inc": "Built-up share, incremental catchment",
              "nearest_stp_km": "Distance to nearest OSM treatment plant (km)"}
CLASSES = ["persistent open water", "weed-covered water", "low water / dry vegetated bed"]

log = logging.getLogger("10c_rq5")


@dataclass
class Config:
    seed: int = 42
    n_boot: int = 2000
    n_perm: int = 9999
    n_blocks: int = 10
    knn: int = 5
    knn_alt: int = 8
    moran_perm: int = 999


def holm(p: list[float]) -> list[float]:
    """Holm step-down adjusted p-values."""
    order, m, running = np.argsort(p), len(p), 0.0
    adj = np.empty(m)
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p[i]))
        adj[i] = running
    return adj.tolist()


def moran(resid: np.ndarray, xy: np.ndarray, k: int, n_perm: int, rng: np.random.Generator) -> tuple[float, float]:
    """Global Moran's I with row-standardised kNN weights and a one-sided permutation p (I > expected)."""
    nn = NearestNeighbors(n_neighbors=k + 1).fit(xy)
    idx = nn.kneighbors(xy, return_distance=False)[:, 1:]
    z = resid - resid.mean()

    def stat(v: np.ndarray) -> float:
        return float(len(v) * np.sum(v * v[idx].mean(axis=1)) / len(v) / np.sum(v * v))
    obs = stat(z)
    null = np.array([stat(rng.permutation(z)) for _ in range(n_perm)])
    return obs, float((1 + np.sum(null >= obs)) / (1 + n_perm))


def main(cfg: Config) -> None:
    """Assemble the lake table, run the declared tests, sensitivity, plots and provenance."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    rng = np.random.default_rng(cfg.seed)
    chains = pd.read_csv(CHAINS_CSV)
    classes = pd.read_csv(CLASSES_CSV)[["lake_id", "final_class"]]
    scores = pd.read_csv(SCORES_CSV)[["lake_id", "score"]]
    df = chains.merge(classes, on="lake_id", how="left").merge(scores, on="lake_id", how="left")
    df = df[df["final_class"].isin(CLASSES)].reset_index(drop=True)
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id")
    cent = lakes.loc[df["lake_id"]].geometry.centroid
    df["x"], df["y"] = cent.x.values, cent.y.values
    all_xy = np.column_stack([lakes.geometry.centroid.x, lakes.geometry.centroid.y])
    df["block"] = KMeans(cfg.n_blocks, n_init=20, random_state=cfg.seed).fit(all_xy).predict(df[["x", "y"]].to_numpy())
    df["flagged"] = df["flag_tiny_catchment"] | df["touches_grid_edge"]
    df.to_csv(OUT / "rq5_lakes.csv", index=False)

    kw_rows, pw_rows, sp_rows = [], [], []
    for subset, data in (("all lakes", df), ("SENSITIVITY: without tiny/edge-flagged catchments", df[~df["flagged"]])):
        for pred in PREDICTORS:
            groups = [data.loc[data["final_class"] == c, pred].dropna().to_numpy() for c in CLASSES]
            h, p = kruskal(*groups)
            kw_rows.append({"label": LABEL, "subset": subset, "predictor": pred, "H": float(h), "p": float(p),
                            **{f"n_{c}": len(g) for c, g in zip(CLASSES, groups)},
                            **{f"median_{c}": float(np.median(g)) for c, g in zip(CLASSES, groups)}})
            pairs = list(combinations(range(len(CLASSES)), 2))
            ps = [mannwhitneyu(groups[a], groups[b], alternative="two-sided") for a, b in pairs]
            for (a, b), r, adj in zip(pairs, ps, holm([r.pvalue for r in ps])):
                pw_rows.append({"label": LABEL, "subset": subset, "predictor": pred, "group_a": CLASSES[a],
                                "group_b": CLASSES[b], "U": float(r.statistic), "p": float(r.pvalue), "p_holm": adj})
            d = data.dropna(subset=[pred, "score"])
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
            resid = ry - (intercept + slope * rx)
            xy = d[["x", "y"]].to_numpy()
            i5, p5 = moran(resid, xy, cfg.knn, cfg.moran_perm, rng)
            i8, p8 = moran(resid, xy, cfg.knn_alt, cfg.moran_perm, rng)
            sp_rows.append({"label": LABEL, "subset": subset, "predictor": pred, "n_lakes": len(d), "spearman_rho": float(rho),
                            "ci95_lo": float(np.nanpercentile(boots, 2.5)), "ci95_hi": float(np.nanpercentile(boots, 97.5)),
                            "p_spearman": float(p_sp),
                            "p_block_perm": float((1 + np.sum(np.abs(null) >= abs(rho))) / (1 + cfg.n_perm)),
                            f"moran_I_resid_k{cfg.knn}": i5, f"moran_p_k{cfg.knn}": p5,
                            f"moran_I_resid_k{cfg.knn_alt}": i8, f"moran_p_k{cfg.knn_alt}": p8})
    kw, pw, sp = pd.DataFrame(kw_rows), pd.DataFrame(pw_rows), pd.DataFrame(sp_rows)
    kw.to_csv(OUT / "rq5_kruskal.csv", index=False)
    pw.to_csv(OUT / "rq5_pairwise.csv", index=False)
    sp.to_csv(OUT / "rq5_spearman.csv", index=False)

    colors = {"persistent open water": "#2a78d6", "weed-covered water": "#008300", "low water / dry vegetated bed": "#eda100"}
    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    for j, pred in enumerate(PREDICTORS):
        ax = axes[0, j]
        data = [df.loc[df["final_class"] == c, pred].dropna() for c in CLASSES]
        ax.boxplot(data, widths=0.5, showfliers=False, medianprops={"color": "#222222"})
        for i, (c, v) in enumerate(zip(CLASSES, data)):
            ax.scatter(i + 1 + rng.uniform(-0.12, 0.12, len(v)), v, s=12, color=colors[c], alpha=0.75, zorder=3)
        ax.set_xticks([1, 2, 3], [f"{c}\n(n = {len(v)})" for c, v in zip(CLASSES, data)], fontsize=7)
        r = kw[(kw["subset"] == "all lakes") & (kw["predictor"] == pred)].iloc[0]
        ax.set_title(f"{PREDICTORS[pred]}\nKruskal-Wallis H = {r['H']:.2f}, p = {r['p']:.3f}", fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
        ax2 = axes[1, j]
        for c in CLASSES:
            m = df["final_class"] == c
            ax2.scatter(df.loc[m, pred], df.loc[m, "score"], s=12, color=colors[c], alpha=0.75, label=c)
        for lid, nm in {"L006": "Jakkur", "L114": "Nayandahalli", "L001": "Bellandur", "L002": "Varthur"}.items():
            rr = df[df["lake_id"] == lid]
            if len(rr) and pd.notna(rr[pred].iloc[0]) and pd.notna(rr["score"].iloc[0]):
                ax2.annotate(nm, (rr[pred].iloc[0], rr["score"].iloc[0]), xytext=(4, 3), textcoords="offset points", fontsize=7)
        s = sp[(sp["subset"] == "all lakes") & (sp["predictor"] == pred)].iloc[0]
        ax2.set_title(f"rho = {s['spearman_rho']:.2f} (CI {s['ci95_lo']:.2f} to {s['ci95_hi']:.2f}), "
                      f"block p = {s['p_block_perm']:.3f}", fontsize=8)
        ax2.set_xlabel(PREDICTORS[pred], fontsize=8)
        ax2.set_ylabel("Dry-season wetness score")
        ax2.spines[["top", "right"]].set_visible(False)
    axes[1, 0].legend(fontsize=7, frameon=False)
    fig.suptitle(f"{LABEL}: upstream built-up share and treatment-plant distance vs lake class and wetness score",
                 fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "rq5_plots.png", dpi=170)
    plt.close(fig)
    (OUT / "rq5_provenance.json").write_text(json.dumps({
        "script": "scripts/10c_rq5_analysis.py", "label": LABEL, "config": asdict(cfg),
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "n_lakes": len(df),
        "n_flagged": int(df["flagged"].sum()), "kspcb_used": False}, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 260, "display.max_columns", 30, "display.max_colwidth", 50):
        print("KRUSKAL-WALLIS:\n", kw.drop(columns="label").round(4).to_string(index=False))
        print("\nPAIRWISE (Holm):\n", pw.drop(columns="label").round(4).to_string(index=False))
        print("\nSPEARMAN vs wetness score:\n", sp.drop(columns="label").round(4).to_string(index=False))


if __name__ == "__main__":
    main(Config())
