"""Step 04: unsupervised classification of lake behaviour (rule, k-means, GMM).

Experiment: group Bengaluru lakes by their seasonal water/vegetation fingerprint.
Primary classification: Method A, the dry-season rule declared before any result.
k-means and GMM are run in two declared variants and used as corroboration:
  original  - the first feature set, standardised, every feature weighted equally
  balanced  - "months with water < 0.1" replaced by the continuous mean of the 3 lowest
              months; for k-means each sensor group (S1, Landsat dry season, timing) is
              scaled to equal total variance. A GMM (full or diagonal covariance) is
              invariant to per-feature rescaling except through its variance floor, so the
              balanced GMM differs from the original only by the feature swap; it is fit on
              standardised features so the floor keeps its meaning.
Final confidence: "high" only when the rule, balanced k-means and balanced GMM agree.

Leakage audit (no labels are used to fit anything):
- KSPCB water-quality data is not read anywhere in this step (CLAUDE.md rule 8).
- Reference lakes and thumbnails enter only after fitting, to check placement and names.
- Method A's thresholds and both variants were declared before seeing their results.
- Scaler, k-means and GMM are fit on non-intervention, complete lake-years only;
  intervention years are transformed with the same fitted objects for display.
- Model selection uses unsupervised criteria only (silhouette, BIC).

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\04_classify.py
Outputs: outputs/classification/*, outputs/web/lakes.geojson
"""
from __future__ import annotations

import json
import logging
import re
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
import sklearn  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.metrics import adjusted_rand_score, silhouette_score  # noqa: E402
from sklearn.mixture import GaussianMixture  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from lake_meta import LAKE_FLAGS_CSV, excluded_lakes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
LANDSAT_CSV = ROOT / "outputs" / "landsat_dry_season.csv"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
SENSOR_DIAG_JSON = ROOT / "outputs" / "validation" / "jrc_vs_s1_diagnostics.json"  # S1 vs Landsat MAE
OUT = ROOT / "outputs" / "classification"
WEB = ROOT / "outputs" / "web"

# Class names come from the thumbnail check (visual_check_descriptions.csv) and the centroids.
OPEN, WEEDY, LOW = "persistent open water", "weed-covered water", "low water / dry vegetated bed"
CLASS_ORDER = [OPEN, WEEDY, LOW]
CLASS_COLORS = {OPEN: "#2a78d6", WEEDY: "#008300", LOW: "#eda100"}
EXTRA_COLORS = ["#eb6834", "#e87ba4", "#1baf7a"]

# Candidates in preference order: of two features with |r| >= dup_r the later one is dropped.
VARIANTS = {
    "original": {
        "candidates": ["s1_dry_water", "s1_wet_water", "dry_monsoon_ratio", "s1_min_water", "months_water_below_0p1",
                       "lag_rain_to_water_months", "ls_wet_green", "ls_dry_green", "ls_bare", "ls_water"],
        "balanced_weights": False,
    },
    "balanced": {
        # s1_low3_mean (mean of the 3 lowest months) is preferred to the single-month minimum: less noisy.
        "candidates": ["s1_dry_water", "s1_wet_water", "dry_monsoon_ratio", "s1_low3_mean", "s1_min_water",
                       "lag_rain_to_water_months", "ls_wet_green", "ls_dry_green", "ls_bare", "ls_water"],
        "balanced_weights": True,
    },
}
GROUPS = {
    "sentinel1": ["s1_dry_water", "s1_wet_water", "dry_monsoon_ratio", "s1_low3_mean", "s1_min_water",
                  "months_water_below_0p1"],
    "landsat_dry_season": ["ls_wet_green", "ls_dry_green", "ls_bare", "ls_water"],
    "timing": ["lag_rain_to_water_months"],
}
LABELS = {
    "s1_dry_water": "S1 water Jan-Apr", "s1_wet_water": "S1 water Jun-Sep", "dry_monsoon_ratio": "Dry/monsoon ratio",
    "s1_min_water": "S1 min monthly water", "months_water_below_0p1": "Months S1 water < 0.1",
    "s1_low3_mean": "S1 mean of 3 lowest months", "lag_rain_to_water_months": "Lag rain->water peak (months)",
    "ls_water": "Landsat water Jan-Apr", "ls_wet_green": "Landsat wet green Jan-Apr",
    "ls_dry_green": "Landsat dry green Jan-Apr", "ls_bare": "Landsat bare Jan-Apr", "rain_monsoon_mm": "Rain Jun-Sep (mm)",
}
REF_CHECK = {"Jakkur": None, "Bellandur": [2017], "Varthur": [2017, 2018]}  # None = all fitted years


@dataclass
class Config:
    seed: int = 42
    ratio_eps: float = 0.05  # stabilises dry/monsoon ratio when monsoon water is near 0
    low_water: float = 0.1
    min_landsat_months: int = 2
    dup_r: float = 0.9
    year_variance_share_max: float = 0.5  # features mostly explained by year are excluded
    k_range: tuple[int, ...] = (2, 3, 4, 5, 6)
    k_parsimony_margin: float = 0.02
    gmm_range: tuple[int, ...] = tuple(range(1, 13))
    gmm_covariance: str = "full"
    # GMM variance floor in standardised units from measurement precision, not outcomes:
    # (S1-vs-Landsat water MAE / SD of s1_dry_water)^2. Without a floor BIC has no minimum.
    gmm_reg_covar: float | None = None
    gmm_floor_sensitivity: tuple[float, ...] = (0.01, 0.05)
    gmm_low_conf: float = 0.7
    rule_wet_min: float = 0.5  # Method A, fixed before results
    n_bootstrap: int = 100


log = logging.getLogger("04_classify")


# ---------------------------------------------------------------- features
def lake_year_features(cfg: Config) -> pd.DataFrame:
    """One row per lake and complete water year (June Y to May Y+1)."""
    s = pd.read_csv(SERIES_CSV)
    s = s[s["wy_complete"]].copy()
    s["m"] = s["month"].str[5:7].astype(int)
    rows = []
    for (lid, wy), g in s.groupby(["lake_id", "water_year"]):
        g = g.sort_values("month")
        if len(g) != 12:
            raise RuntimeError(f"{lid} WY{wy}: {len(g)} months")
        wet = g.loc[g["m"].between(6, 9), "s1_water_frac"].mean()
        dry = g.loc[g["m"].between(1, 4), "s1_water_frac"].mean()
        rain = g["rain_mm"].to_numpy()
        water = g["s1_water_frac"].to_numpy()
        rows.append({
            "lake_id": lid, "water_year": wy, "name": g["name"].iloc[0], "ref_lake": g["ref_lake"].iloc[0],
            "intervention_wy": bool(g["intervention_wy"].iloc[0]),
            "s1_wet_water": wet, "s1_dry_water": dry,
            "dry_monsoon_ratio": (dry + cfg.ratio_eps) / (wet + cfg.ratio_eps),
            "s1_min_water": water.min(),
            "s1_low3_mean": float(np.sort(water)[:3].mean()),
            "months_water_below_0p1": int((water < cfg.low_water).sum()),
            "lag_rain_to_water_months": (int(np.argmax(water)) - int(np.nanargmax(rain))
                                         if np.isfinite(rain).all() else np.nan),
            "rain_monsoon_mm": g.loc[g["m"].between(6, 9), "rain_mm"].sum(min_count=4),
        })
    feats = pd.DataFrame(rows)
    ls = pd.read_csv(LANDSAT_CSV)
    ls = ls[ls["ok"]]
    ls["water_year"] = ls["year"] - 1  # Jan-Apr of year Y+1 belongs to water year Y
    agg = ls.groupby(["lake_id", "water_year"]).agg(
        ls_months=("ok", "size"), ls_water=("water_frac", "mean"), ls_wet_green=("wet_green_frac", "mean"),
        ls_dry_green=("dry_green_frac", "mean"), ls_bare=("bare_frac", "mean")).reset_index()
    agg.loc[agg["ls_months"] < cfg.min_landsat_months, ["ls_water", "ls_wet_green", "ls_dry_green", "ls_bare"]] = np.nan
    feats = feats.merge(agg, on=["lake_id", "water_year"], how="left", validate="one_to_one")
    return feats.sort_values(["lake_id", "water_year"]).reset_index(drop=True)


def year_share(fit: pd.DataFrame, col: str) -> float:
    """Share of a feature's variance between water years (eta squared)."""
    x = fit[[col, "water_year"]].dropna()
    total = ((x[col] - x[col].mean()) ** 2).sum()
    between = x.groupby("water_year")[col].apply(lambda v: len(v) * (v.mean() - x[col].mean()) ** 2).sum()
    return float(between / total) if total > 0 else float("nan")


def select_features(feats: pd.DataFrame, candidates: list[str], cfg: Config) -> tuple[list[str], dict]:
    """Drop near duplicates (preference order) and features dominated by year-to-year variance."""
    fit = feats[~feats["intervention_wy"]]
    corr = fit[candidates].corr()
    dropped, reasons = [], {}
    for i, a in enumerate(candidates):
        if a in dropped:
            continue
        for b in candidates[i + 1:]:
            if b not in dropped and abs(corr.loc[a, b]) >= cfg.dup_r:
                dropped.append(b)
                reasons[b] = f"|r| = {abs(corr.loc[a, b]):.2f} with {a} (near duplicate; {a} preferred)"
    for c in candidates:
        share = year_share(fit, c)
        if c not in dropped and share > cfg.year_variance_share_max:
            dropped.append(c)
            reasons[c] = f"{share:.0%} of its variance is between years"
    return [c for c in candidates if c not in dropped], reasons


def eda(feats: pd.DataFrame, cfg: Config) -> dict:
    """Distributions, missingness, correlations and year-variance shares for all candidate features."""
    fit = feats[~feats["intervention_wy"]]
    cols = list(dict.fromkeys(VARIANTS["original"]["candidates"] + VARIANTS["balanced"]["candidates"]
                              + ["rain_monsoon_mm"]))
    report = {"n_lake_years": int(len(feats)), "n_fit_lake_years": int(len(fit)), "n_lakes": int(feats["lake_id"].nunique()),
              "missing": {c: int(feats[c].isna().sum()) for c in cols},
              "variance_share_explained_by_year": {c: round(year_share(fit, c), 3) for c in cols},
              "rain_monsoon_mm": "excluded from clustering: mostly between-year (city-wide) variance; kept for the sewage score",
              "describe": fit[cols].describe().round(4).to_dict()}
    feat_cols = [c for c in cols if c != "rain_monsoon_mm"]
    corr = fit[feat_cols].corr()
    report["correlation"] = corr.round(3).to_dict()

    fig, axes = plt.subplots(3, 4, figsize=(14, 9))
    for ax, c in zip(axes.ravel(), cols):
        ax.hist(fit[c].dropna(), bins=30, color="#2a78d6", edgecolor="white", linewidth=0.5)
        ax.set_title(LABELS[c], fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
    for ax in axes.ravel()[len(cols):]:
        ax.set_axis_off()
    fig.suptitle(f"Feature distributions, non-intervention lake-years (n = {len(fit)})", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "eda_distributions.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 8))
    im = ax.imshow(corr.to_numpy(), cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(feat_cols)), [LABELS[c] for c in feat_cols], rotation=60, ha="right", fontsize=8)
    ax.set_yticks(range(len(feat_cols)), [LABELS[c] for c in feat_cols], fontsize=8)
    for i in range(len(feat_cols)):
        for j in range(len(feat_cols)):
            ax.text(j, i, f"{corr.iloc[i, j]:.2f}", ha="center", va="center", fontsize=6.5,
                    color="white" if abs(corr.iloc[i, j]) > 0.6 else "#222222")
    fig.colorbar(im, ax=ax, label="Pearson r")
    ax.set_title("Feature correlations (non-intervention lake-years)", fontsize=10)
    fig.tight_layout()
    fig.savefig(OUT / "eda_correlation.png", dpi=150)
    plt.close(fig)
    return report


# ---------------------------------------------------------------- methods
def rule_class(water: float, wet_green: float, cfg: Config) -> str | None:
    """Method A (fixed in advance): open water / weed-covered water / low water."""
    if pd.isna(water) or pd.isna(wet_green):
        return None
    if water + wet_green < cfg.rule_wet_min:
        return LOW
    return OPEN if water >= wet_green else WEEDY


def base_name(name: str | None) -> str | None:
    """Cluster name without its distinguishing qualifier in parentheses."""
    return None if name is None or pd.isna(name) else re.sub(r" \(.*\)$", "", name)


def name_clusters(centroids_raw: pd.DataFrame, centroids_z: pd.DataFrame, chosen: list[str],
                  cfg: Config) -> dict[int, str]:
    """Rule applied to each centroid; clusters sharing a name get the centroid value of the
    feature separating them most. Names are unique."""
    base = {c: rule_class(r["ls_water"], r["ls_wet_green"], cfg) or "unnamed" for c, r in centroids_raw.iterrows()}
    names = {}
    for label in set(base.values()):
        members = [c for c, b in base.items() if b == label]
        if len(members) == 1:
            names[members[0]] = label
            continue
        z = centroids_z.loc[members, chosen]
        feat = (z.max() - z.min()).idxmax()
        for c in members:
            names[c] = f"{label} ({LABELS[feat].lower()} {centroids_raw.loc[c, feat]:.2f})"
    if len(set(names.values())) != len(names):
        raise RuntimeError(f"Cluster names not unique: {names}")
    return names


def choose_k(x: np.ndarray, cfg: Config) -> tuple[int, pd.DataFrame]:
    """Silhouette per k; the largest-silhouette k, or a smaller k within the parsimony margin."""
    tab = pd.DataFrame([{"k": k, "silhouette": silhouette_score(
        x, KMeans(k, n_init=50, random_state=cfg.seed).fit_predict(x))} for k in cfg.k_range])
    best = tab["silhouette"].max()
    return int(tab.loc[tab["silhouette"] >= best - cfg.k_parsimony_margin, "k"].min()), tab


def fit_gmm(x: np.ndarray, n: int, reg: float, cfg: Config, n_init: int = 10, seed: int | None = None) -> GaussianMixture:
    """GaussianMixture with the project settings."""
    return GaussianMixture(n, covariance_type=cfg.gmm_covariance, n_init=n_init, reg_covar=reg,
                           random_state=cfg.seed if seed is None else seed).fit(x)


def choose_gmm(x: np.ndarray, reg: float, cfg: Config) -> tuple[int, pd.DataFrame]:
    """BIC per number of components at a given variance floor; lowest BIC wins."""
    tab = pd.DataFrame([{"n_components": n, "bic": fit_gmm(x, n, reg, cfg).bic(x)} for n in cfg.gmm_range])
    n = int(tab.loc[tab["bic"].idxmin(), "n_components"])
    if n == max(cfg.gmm_range):
        log.warning("BIC minimum at the edge of the range (%d) for floor %.3f", n, reg)
    return n, tab


def summary(v: list[float]) -> dict:
    """Mean and 95 % percentile interval."""
    return {"mean": float(np.mean(v)), "p2.5": float(np.percentile(v, 2.5)), "p97.5": float(np.percentile(v, 97.5))}


def bootstrap_ari(lake_ids: np.ndarray, xk: np.ndarray, xg: np.ndarray, ref_km: np.ndarray, ref_gmm: np.ndarray,
                  k: int, n_gmm: int, cfg: Config) -> dict:
    """Resample lakes with replacement, refit, relabel all fit rows, ARI against the full fit."""
    rng = np.random.default_rng(cfg.seed)
    lakes = np.unique(lake_ids)
    idx_by_lake = {lid: np.flatnonzero(lake_ids == lid) for lid in lakes}
    km_ari, gmm_ari = [], []
    for b in range(cfg.n_bootstrap):
        idx = np.concatenate([idx_by_lake[lid] for lid in rng.choice(lakes, size=len(lakes), replace=True)])
        km_ari.append(adjusted_rand_score(ref_km, KMeans(k, n_init=10, random_state=cfg.seed + b).fit(xk[idx]).predict(xk)))
        gm = fit_gmm(xg[idx], n_gmm, cfg.gmm_reg_covar, cfg, n_init=3, seed=cfg.seed + b)
        gmm_ari.append(adjusted_rand_score(ref_gmm, gm.predict(xg)))
    return {"kmeans": summary(km_ari), "gmm": summary(gmm_ari), "n_bootstrap": cfg.n_bootstrap,
            "unit": "lakes resampled with replacement (all their non-intervention years)"}


def group_weights(chosen: list[str]) -> np.ndarray:
    """Per-feature multipliers giving each sensor group equal total variance (standardised inputs)."""
    w = np.ones(len(chosen))
    for members in GROUPS.values():
        idx = [i for i, c in enumerate(chosen) if c in members]
        if idx:
            w[idx] = 1 / np.sqrt(len(idx))
    if any(c not in sum(GROUPS.values(), []) for c in chosen):
        raise RuntimeError("Feature without a group")
    return w


def run_variant(name: str, feats: pd.DataFrame, cfg: Config) -> dict:
    """Select features, fit k-means and GMM on non-intervention lake-years, label years and lakes."""
    spec = VARIANTS[name]
    chosen, reasons = select_features(feats, spec["candidates"], cfg)
    complete = feats[chosen + ["ls_water", "ls_wet_green"]].notna().all(axis=1).to_numpy()
    fit_mask = ~feats["intervention_wy"].to_numpy() & complete
    scaler = StandardScaler().fit(feats.loc[fit_mask, chosen])
    z_all = np.full((len(feats), len(chosen)), np.nan)
    z_all[complete] = scaler.transform(feats.loc[complete, chosen])
    weights = group_weights(chosen) if spec["balanced_weights"] else np.ones(len(chosen))
    xk_all = z_all * weights  # k-means space
    xk, xg = xk_all[fit_mask], z_all[fit_mask]  # GMM on standardised features (rescaling-invariant)

    k, sil = choose_k(xk, cfg)
    n_gmm, bic = choose_gmm(xg, cfg.gmm_reg_covar, cfg)
    km = KMeans(k, n_init=50, random_state=cfg.seed).fit(xk)
    gmm = fit_gmm(xg, n_gmm, cfg.gmm_reg_covar, cfg)
    km_fit, gmm_fit = km.predict(xk), gmm.predict(xg)

    raw_cols = list(dict.fromkeys(chosen + ["ls_water", "ls_wet_green", "ls_dry_green", "ls_bare"]))
    fit_rows = feats[fit_mask].reset_index(drop=True)
    zdf = pd.DataFrame(xg, columns=chosen)
    km_names = name_clusters(fit_rows[raw_cols].groupby(km_fit).mean(), zdf.groupby(km_fit).mean(), chosen, cfg)
    gmm_names = name_clusters(fit_rows[raw_cols].groupby(gmm_fit).mean(), zdf.groupby(gmm_fit).mean(), chosen, cfg)
    centroids = pd.concat({"kmeans": fit_rows[raw_cols].groupby(km_fit).mean().rename(index=km_names),
                           "gmm": fit_rows[raw_cols].groupby(gmm_fit).mean().rename(index=gmm_names)},
                          names=["method", "cluster"])
    stability = bootstrap_ari(fit_rows["lake_id"].to_numpy(), xk, xg, km_fit, gmm_fit, k, n_gmm, cfg)

    year_km = pd.Series(index=feats.index, dtype=object)
    year_gmm = pd.Series(index=feats.index, dtype=object)
    year_km[complete] = [km_names[c] for c in km.predict(xk_all[complete])]
    year_gmm[complete] = [gmm_names[c] for c in gmm.predict(z_all[complete])]

    lake_med = feats[fit_mask].groupby("lake_id")[raw_cols].median()
    zl = scaler.transform(lake_med[chosen])
    probs = gmm.predict_proba(zl)
    lake = pd.DataFrame(index=lake_med.index)
    lake[f"kmeans_{name}"] = [km_names[c] for c in km.predict(zl * weights)]
    lake[f"gmm_{name}"] = [gmm_names[c] for c in probs.argmax(axis=1)]
    lake[f"gmm_{name}_top_prob"] = probs.max(axis=1)
    for c in range(n_gmm):
        lake[f"gmm_{name}_p[{gmm_names[c]}]"] = probs[:, c]
    log.info("[%s] features %s | k = %d | GMM %d components | bootstrap ARI k-means %.2f, GMM %.2f",
             name, chosen, k, n_gmm, stability["kmeans"]["mean"], stability["gmm"]["mean"])
    return {"chosen": chosen, "excluded": reasons, "weights": dict(zip(chosen, weights.round(4).tolist())),
            "k": k, "silhouette": sil, "n_gmm": n_gmm, "bic": bic, "km_names": km_names, "gmm_names": gmm_names,
            "centroids": centroids, "stability": stability, "year_km": year_km, "year_gmm": year_gmm,
            "lake": lake, "fit_mask": fit_mask, "xk_all": xk_all, "z_all": z_all, "scaler": scaler,
            "xg": xg, "lake_med": lake_med, "gmm_rows": fit_rows}


def floor_sensitivity(var: dict, cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    """BIC-chosen components and lake classes at each variance floor; changes vs the main floor."""
    xg, chosen, lake_med = var["xg"], var["chosen"], var["lake_med"]
    zl = var["scaler"].transform(lake_med[chosen])
    raw_cols = list(lake_med.columns)
    rows, lake_cls = [], {}
    for reg in sorted({*cfg.gmm_floor_sensitivity, cfg.gmm_reg_covar}):
        n, _ = choose_gmm(xg, reg, cfg)
        g = fit_gmm(xg, n, reg, cfg)
        lab = g.predict(xg)
        names = name_clusters(var["gmm_rows"][raw_cols].groupby(lab).mean(),
                              pd.DataFrame(xg, columns=chosen).groupby(lab).mean(), chosen, cfg)
        lake_cls[reg] = pd.Series([names[c] for c in g.predict(zl)], index=lake_med.index)
        rows.append({"reg_covar": round(reg, 4), "bic_components": n})
    main = lake_cls[cfg.gmm_reg_covar]
    table = pd.DataFrame(rows)
    table["lakes_changing_class_vs_main"] = [int((base_name_series(lake_cls[r]) != base_name_series(main)).sum())
                                             for r in sorted(lake_cls)]
    table["ari_vs_main"] = [adjusted_rand_score(main, lake_cls[r]) for r in sorted(lake_cls)]
    assignments = pd.DataFrame({f"gmm_floor_{r:.3f}": lake_cls[r] for r in sorted(lake_cls)})
    return table, assignments


def base_name_series(s: pd.Series) -> pd.Series:
    """Vectorised base_name."""
    return s.map(base_name)


# ---------------------------------------------------------------- figures
def plot_pca(var: dict, feats: pd.DataFrame, final_year: pd.Series) -> None:
    """PCA of the balanced k-means space; lake-years coloured by rule class; reference lakes marked."""
    fit_mask = var["fit_mask"]
    pca = PCA(2, random_state=0).fit(var["xk_all"][fit_mask])
    ok = ~np.isnan(var["xk_all"]).any(axis=1)
    xy = np.full((len(feats), 2), np.nan)
    xy[ok] = pca.transform(var["xk_all"][ok])
    fig, ax = plt.subplots(figsize=(8.5, 7))
    for cls in CLASS_ORDER:
        m = fit_mask & (final_year == cls).to_numpy()
        ax.scatter(xy[m, 0], xy[m, 1], s=10, alpha=0.45, color=CLASS_COLORS[cls], label=f"{cls} (rule)", linewidths=0)
    for ref, mk in {"Jakkur": "s", "Bellandur": "D", "Varthur": "^"}.items():
        sel = (feats["ref_lake"] == ref).to_numpy() & ok
        for filled, m in ((True, sel & fit_mask), (False, sel & ~fit_mask)):
            if m.any():
                ax.scatter(xy[m, 0], xy[m, 1], s=70, marker=mk, facecolors="#222222" if filled else "none",
                           edgecolors="#222222", linewidths=1.2,
                           label=f"{ref} ({'fitted years' if filled else 'intervention years, display only'})")
                for (px, py), wy in zip(xy[m], feats.loc[m, "water_year"]):
                    ax.annotate(f"{ref[:3]} {wy}", (px, py), xytext=(4, 3), textcoords="offset points", fontsize=6.5)
    ev = pca.explained_variance_ratio_
    ax.set_xlabel(f"PC1 ({ev[0]:.0%} of variance)")
    ax.set_ylabel(f"PC2 ({ev[1]:.0%} of variance)")
    ax.set_title("Lake-years in the balanced feature space (PCA), coloured by the rule class", fontsize=10)
    ax.legend(fontsize=7, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "pca_scatter.png", dpi=200)
    plt.close(fig)


def plot_curves(lake: pd.DataFrame, feats: pd.DataFrame) -> None:
    """Per method (rule, balanced k-means, balanced GMM): Jan-Dec S1 water per class + Landsat Jan-Apr shares."""
    s = pd.read_csv(SERIES_CSV)
    s = s[~s["intervention_month"]].copy()
    s["m"] = s["month"].str[5:7].astype(int)
    fit = feats[~feats["intervention_wy"]]
    methods = [("final_class", "Rule (final class)"), ("kmeans_balanced", "k-means, balanced"),
               ("gmm_balanced", "GMM, balanced")]
    fig, axes = plt.subplots(len(methods), 2, figsize=(12, 10), gridspec_kw={"width_ratios": [1.6, 1]})
    for row, (col, title) in enumerate(methods):
        classes = sorted(lake[col].dropna().unique(), key=lambda c: (CLASS_ORDER.index(base_name(c)), c))
        ax, bx = axes[row]
        extra = iter(EXTRA_COLORS)
        used: set[str] = set()
        for i, c in enumerate(classes):
            b = base_name(c)
            color = CLASS_COLORS[b] if b not in used else next(extra)
            used.add(b)
            ids = lake.index[lake[col] == c]
            curve = s[s["lake_id"].isin(ids)].groupby("m")["s1_water_frac"].mean()
            ax.plot(curve.index, curve.to_numpy(), marker="o", markersize=3, linewidth=2, color=color,
                    label=f"[{i + 1}] {c} (n = {len(ids)})")
            shares = fit[fit["lake_id"].isin(ids)][["ls_water", "ls_wet_green", "ls_dry_green", "ls_bare"]].mean()
            bottom = 0.0
            for key, shade in zip(shares.index, (1.0, 0.75, 0.5, 0.25)):
                bx.bar(i, shares[key], bottom=bottom, color=color, alpha=shade, edgecolor="white", linewidth=1)
                bottom += shares[key]
        ax.set_xticks(range(1, 13), list("JFMAMJJASOND"))
        ax.set_ylim(0, 1)
        ax.set_ylabel("S1 water fraction")
        ax.set_title(f"{title}: mean monthly S1 water (non-intervention months)", fontsize=9, loc="left")
        ax.legend(fontsize=7, frameon=False)
        bx.set_xticks(range(len(classes)), [f"[{i + 1}]" for i in range(len(classes))], fontsize=8)
        bx.set_ylim(0, 1)
        bx.set_title("Landsat Jan-Apr shares (dark to light: water, wet green, dry green, bare)", fontsize=8)
        for a in (ax, bx):
            a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "class_curves.png", dpi=180)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main(cfg: Config) -> None:
    """Features -> EDA -> rule + two variants of k-means/GMM -> sensitivity -> final class -> outputs."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    np.random.seed(cfg.seed)

    feats = lake_year_features(cfg)
    excluded = excluded_lakes()
    feats = feats[~feats["lake_id"].isin(excluded)].reset_index(drop=True)
    log.info("Excluded as not a lake (%s): %s", LAKE_FLAGS_CSV.name, sorted(excluded))
    feats.to_csv(OUT / "lake_year_features.csv", index=False)
    if cfg.gmm_reg_covar is None:
        mae = json.loads(SENSOR_DIAG_JSON.read_text(encoding="utf-8"))["three_way_jan_apr"]["s1_vs_our_landsat"]["mae"]
        sd = feats.loc[~feats["intervention_wy"], "s1_dry_water"].std()
        cfg.gmm_reg_covar = float((mae / sd) ** 2)
        log.info("GMM variance floor = (S1-Landsat MAE %.3f / SD %.3f)^2 = %.3f", mae, sd, cfg.gmm_reg_covar)
    eda_report = eda(feats, cfg)

    feats["rule_class"] = [rule_class(w, g, cfg) for w, g in zip(feats["ls_water"], feats["ls_wet_green"])]
    variants = {name: run_variant(name, feats, cfg) for name in VARIANTS}
    for name, var in variants.items():
        feats[f"kmeans_{name}"] = var["year_km"]
        feats[f"gmm_{name}"] = var["year_gmm"]
        var["silhouette"].to_csv(OUT / f"kmeans_silhouette_{name}.csv", index=False)
        var["bic"].to_csv(OUT / f"gmm_bic_{name}.csv", index=False)
    feats["fitted"] = variants["balanced"]["fit_mask"]
    feats.to_csv(OUT / "lake_year_classes.csv", index=False)
    pd.concat({n: v["centroids"] for n, v in variants.items()}, names=["variant"]).round(3).to_csv(
        OUT / "cluster_centroids.csv")

    sens_table, sens_assign = floor_sensitivity(variants["balanced"], cfg)
    sens_table.to_csv(OUT / "gmm_floor_sensitivity.csv", index=False)

    # Lake level: rule on the median of non-intervention years; methods from each variant.
    fit_mask = variants["balanced"]["fit_mask"]
    med = feats[fit_mask].groupby("lake_id")[["ls_water", "ls_wet_green", "ls_dry_green", "ls_bare",
                                              "s1_dry_water", "s1_wet_water", "s1_low3_mean"]].median()
    meta = feats.groupby("lake_id")[["name", "ref_lake"]].first()
    lake = meta.join(feats[fit_mask].groupby("lake_id").size().rename("n_years_used")).join(med)
    lake["final_class"] = [rule_class(w, g, cfg) for w, g in zip(lake["ls_water"], lake["ls_wet_green"])]
    for var in variants.values():
        lake = lake.join(var["lake"])
    lake = lake.join(sens_assign)
    agree_km = base_name_series(lake["kmeans_balanced"]) == lake["final_class"]
    agree_gmm = base_name_series(lake["gmm_balanced"]) == lake["final_class"]
    lake["methods_agreeing_with_rule"] = agree_km.astype(int) + agree_gmm.astype(int)
    lake["confidence"] = np.select([lake["methods_agreeing_with_rule"] == 2, lake["methods_agreeing_with_rule"] == 1],
                                   ["high", "moderate"], "low")
    lake["gmm_balanced_low_prob"] = lake["gmm_balanced_top_prob"] < cfg.gmm_low_conf
    # Post-hoc sensitivity check (requested after seeing the balanced result): same rule, ORIGINAL variants.
    agree_orig = ((base_name_series(lake["kmeans_original"]) == lake["final_class"]).astype(int)
                  + (base_name_series(lake["gmm_original"]) == lake["final_class"]).astype(int))
    lake["confidence_posthoc_original"] = np.select([agree_orig == 2, agree_orig == 1], ["high", "moderate"], "low")
    lake = lake.reset_index()
    if excluded:
        flagged = pd.DataFrame({"lake_id": sorted(excluded), "final_class": "not a lake (excluded)",
                                "confidence": "excluded", "confidence_posthoc_original": "excluded"})
        lake = pd.concat([lake, flagged], ignore_index=True)
    lake.to_csv(OUT / "lake_classes.csv", index=False)

    # Reference-lake placement, both variants.
    ref_rows = []
    for ref, years in REF_CHECK.items():
        sel = feats[(feats["ref_lake"] == ref) & (feats["fitted"] if years is None else feats["water_year"].isin(years))]
        for _, r in sel.iterrows():
            ref_rows.append({"ref_lake": ref, "water_year": int(r["water_year"]), "rule": r["rule_class"],
                             "kmeans_original": r["kmeans_original"], "gmm_original": r["gmm_original"],
                             "kmeans_balanced": r["kmeans_balanced"], "gmm_balanced": r["gmm_balanced"]})
    ref_table = pd.DataFrame(ref_rows)
    ref_table.to_csv(OUT / "reference_placement.csv", index=False)

    # Agreement between methods (ARI on full names; also base-name agreement with the rule).
    def ari(a: pd.Series, b: pd.Series) -> float:
        m = a.notna() & b.notna()
        return float(adjusted_rand_score(a[m], b[m]))
    pairs = [("final_class", "kmeans_original"), ("final_class", "gmm_original"), ("kmeans_original", "gmm_original"),
             ("final_class", "kmeans_balanced"), ("final_class", "gmm_balanced"), ("kmeans_balanced", "gmm_balanced"),
             ("kmeans_original", "kmeans_balanced"), ("gmm_original", "gmm_balanced")]
    agreement = {f"{a}_vs_{b}": round(ari(lake[a], lake[b]), 3) for a, b in pairs}
    with open(OUT / "method_crosstabs.txt", "w", encoding="utf-8") as f:
        for a, b in pairs[:6]:
            f.write(f"{a} vs {b} (lake level)\n{pd.crosstab(lake[a], lake[b]).to_string()}\n\n")

    plot_pca(variants["balanced"], feats, feats["rule_class"])
    plot_curves(lake[lake["confidence"] != "excluded"].set_index("lake_id"), feats)

    lakes_geo = gpd.read_file(LAKES_GPKG, layer="lakes")[["lake_id", "area_ha", "geometry"]]
    keep = ["lake_id", "name", "ref_lake", "n_years_used", "final_class", "confidence", "confidence_posthoc_original",
            "methods_agreeing_with_rule",
            "kmeans_balanced", "gmm_balanced", "gmm_balanced_top_prob", "gmm_balanced_low_prob",
            "ls_water", "ls_wet_green", "ls_dry_green", "ls_bare", "s1_dry_water", "s1_wet_water"]
    web = lakes_geo.merge(lake[keep], on="lake_id", how="left", validate="one_to_one").to_crs(4326)
    WEB.mkdir(parents=True, exist_ok=True)
    web.to_file(WEB / "lakes.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)

    stats_lakes = lake[lake["confidence"] != "excluded"]
    counts = pd.crosstab(stats_lakes["final_class"], stats_lakes["confidence"]).reindex(CLASS_ORDER).fillna(0).astype(int)
    counts["total"] = counts.sum(axis=1)
    counts.to_csv(OUT / "final_class_counts.csv")
    posthoc = pd.crosstab(stats_lakes["final_class"], stats_lakes["confidence_posthoc_original"]).reindex(
        CLASS_ORDER).fillna(0).astype(int)
    posthoc["total"] = posthoc.sum(axis=1)
    posthoc.to_csv(OUT / "final_class_counts_posthoc_original.csv")
    meta_out = {
        "config": asdict(cfg), "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "versions": {"python": sys.version.split()[0], "sklearn": sklearn.__version__, "numpy": np.__version__,
                     "pandas": pd.__version__},
        "eda": eda_report,
        "variants": {n: {"features": v["chosen"], "excluded": v["excluded"], "kmeans_weights": v["weights"],
                         "k": v["k"], "gmm_components": v["n_gmm"],
                         "kmeans_names": {int(a): b for a, b in v["km_names"].items()},
                         "gmm_names": {int(a): b for a, b in v["gmm_names"].items()},
                         "stability": v["stability"],
                         "lake_counts_kmeans": lake[f"kmeans_{n}"].value_counts().to_dict(),
                         "lake_counts_gmm": lake[f"gmm_{n}"].value_counts().to_dict()} for n, v in variants.items()},
        "gmm_floor_sensitivity": sens_table.to_dict("records"),
        "agreement_ari_lake_level": agreement,
        "final_class_counts": counts.to_dict(),
        "final_class_counts_posthoc_original": posthoc.to_dict(),
        "posthoc_note": "confidence_posthoc_original uses the ORIGINAL k-means and GMM; added after seeing the "
                        "balanced result, so it is a sensitivity check, not the declared confidence",
        "excluded_lakes": sorted(excluded),
        "rule_definition": f"{LOW} if Landsat Jan-Apr water + wet_green < {cfg.rule_wet_min}; else {OPEN} if "
                           f"water >= wet_green, else {WEEDY} (thresholds fixed before results; names from the "
                           "thumbnail check and centroids)",
        "confidence_definition": "high = rule, balanced k-means and balanced GMM base classes agree; moderate = one "
                                 "of the two agrees with the rule; low = neither",
        "lake_level": "median of non-intervention complete water years, then classified",
        "kspcb_used": False,
    }
    (OUT / "run_meta.json").write_text(json.dumps(meta_out, indent=2, default=str), encoding="utf-8")

    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 60):
        print("\nFINAL CLASS x CONFIDENCE (declared):\n", counts.to_string())
        print("\nFINAL CLASS x CONFIDENCE (post-hoc, original variants):\n", posthoc.to_string())
        for n, v in variants.items():
            print(f"\n[{n}] k = {v['k']}, GMM = {v['n_gmm']}; stability {json.dumps(v['stability'])}")
            print("  k-means:", lake[f"kmeans_{n}"].value_counts().to_dict())
            print("  GMM:", lake[f"gmm_{n}"].value_counts().to_dict())
        print("\nGMM FLOOR SENSITIVITY (balanced):\n", sens_table.round(3).to_string(index=False))
        print("\nAGREEMENT (lake-level ARI):", json.dumps(agreement, indent=1))
        print("\nREFERENCE PLACEMENT:\n", ref_table.to_string(index=False))


if __name__ == "__main__":
    main(Config())
