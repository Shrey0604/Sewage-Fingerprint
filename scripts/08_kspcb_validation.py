"""Step 08: KSPCB validation, frozen hypotheses H1-H3 (CLAUDE.md), run before anything else.

Data: KSPCB high + medium station-lake matches only; lakes flagged "not a lake" removed.
H3 pairing: a KSPCB sample in water year Y (June Y - May Y+1) is paired only with the
satellite class (or score) of the same lake and water year Y; samples in intervention
water years, or in a water year without a satellite class, are not used.

H1  persistent water (open water or weed-covered) > low water / dry vegetated bed, for
    median ammonical-N and median fecal coliform. Unit = lake x class group (a lake's
    paired samples within one group), BDL ranked lowest. Mann-Whitney U one-sided;
    effect size Cliff's delta with a bootstrap 95 % CI.
H2  sewage score, now named dry-season wetness score (computed on the water years overlapping the KSPCB samples) vs median
    ammonical-N and median BOD; Spearman with a bootstrap 95 % CI over lakes. Run only if
    lakes have the score's minimum number of water years in the overlap.

ADDITIONAL robustness (not part of the frozen tests, labelled as such): spatial-block
permutation test for H1 (labels permuted within spatial blocks); H1 without the
reference lakes; Moran's I (k = 5 nearest neighbours, 999 permutations) on H2 residuals
when H2 is testable.

Run from the project root (after steps 04, 05b, 06, 07):
    .venv\\Scripts\\python.exe scripts\\08_kspcb_validation.py
Outputs (outputs/validation/): h1_results.csv, h1_units.csv, h1_boxplot.png, h2_results.csv,
    h2_overlap_years.csv, kspcb_pairing_accounting.csv, robustness_results.csv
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
from scipy.stats import mannwhitneyu  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402

from lake_meta import excluded_lakes, water_year  # noqa: E402

match05 = importlib.import_module("05b_kspcb_match")  # censored_median
classify = importlib.import_module("04_classify")  # class names
score07 = importlib.import_module("07_wetness_score")  # score definition (min years)

ROOT = Path(__file__).resolve().parents[1]
KS = ROOT / "data" / "kspcb"
VAL = ROOT / "outputs" / "validation"
YEAR_CLASSES_CSV = ROOT / "outputs" / "classification" / "lake_year_classes.csv"
SCORE_YEARS_CSV = ROOT / "outputs" / "score" / "dry_season_wetness_lake_years.csv"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
REF_LAKES = {"L001": "Bellandur", "L002": "Varthur", "L006": "Jakkur", "L114": "Nayandahalli"}
PERSISTENT = {classify.OPEN, classify.WEEDY}

log = logging.getLogger("08_validation")


@dataclass
class Config:
    seed: int = 42
    n_boot: int = 2000
    n_perm: int = 9999
    n_blocks: int = 10  # ADDITIONAL: spatial blocks for the restricted permutation test
    knn: int = 5  # ADDITIONAL: Moran's I weights (H2 residuals)
    moran_perm: int = 999


def paired_samples(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    """KSPCB samples of high/medium-matched lakes with their same-water-year satellite class (H3)."""
    long = pd.read_csv(KS / "kspcb_long.csv")
    matches = pd.read_csv(KS / "name_matches.csv")
    good = matches[matches["confidence"].isin(["high", "medium"])][["station_key", "matched_lake_id", "confidence"]]
    excluded = excluded_lakes()
    acct = [{"step": "all KSPCB station-months", "rows": len(long)}]
    s = long.merge(good, on="station_key", how="inner")
    acct.append({"step": "station matched high/medium", "rows": len(s)})
    s = s[~s["matched_lake_id"].isin(excluded)]
    acct.append({"step": "lake not flagged 'not a lake'", "rows": len(s)})
    s["water_year"] = water_year(s["ym"])
    yc = pd.read_csv(YEAR_CLASSES_CSV)[["lake_id", "water_year", "rule_class", "intervention_wy"]]
    s = s.merge(yc, left_on=["matched_lake_id", "water_year"], right_on=["lake_id", "water_year"], how="left")
    no_class = s["rule_class"].isna()
    acct.append({"step": "dropped: water year without a satellite class (H3)", "rows": int(no_class.sum())})
    s = s[~no_class]
    iv = s["intervention_wy"].astype(bool)
    acct.append({"step": "dropped: intervention water year", "rows": int(iv.sum())})
    s = s[~iv].copy()
    acct.append({"step": "paired samples used", "rows": len(s)})
    s["group"] = np.where(s["rule_class"].isin(PERSISTENT), "persistent", "low water")
    return s, pd.DataFrame(acct)


def unit_medians(s: pd.DataFrame) -> pd.DataFrame:
    """One unit per lake x class group: censored medians of ammonical-N, fecal coliform, BOD."""
    rows = []
    for (lid, grp), g in s.groupby(["matched_lake_id", "group"]):
        rec = {"lake_id": lid, "group": grp, "n_samples": len(g), "water_years": ",".join(map(str, sorted(g["water_year"].unique()))),
               "classes": ",".join(sorted(g["rule_class"].unique()))}
        for col in ("ammonical_n_mg_l", "fecal_coliform_mpn_100ml", "bod_mg_l"):
            med, note = match05.censored_median(g[col], g[f"{col}_flag"], g[f"{col}_limit"])
            rec[col], rec[f"{col}_note"] = med, note
        rows.append(rec)
    return pd.DataFrame(rows)


def rank_value(v: pd.Series, note: pd.Series) -> pd.Series:
    """Numeric value for rank tests: censored-low medians placed below every observed value."""
    floor = np.nanmin(v.to_numpy(float)) - 1 if v.notna().any() else -1.0
    return np.where(v.notna(), v, np.where(note.astype(str).str.startswith("<"), floor, np.nan))


def cliffs_delta(x: np.ndarray, y: np.ndarray) -> float:
    """P(X > Y) - P(X < Y)."""
    diff = x[:, None] - y[None, :]
    return float((np.sum(diff > 0) - np.sum(diff < 0)) / diff.size)


def h1_test(units: pd.DataFrame, cfg: Config, label: str) -> list[dict]:
    """Mann-Whitney U (one-sided, persistent > low water) and Cliff's delta with bootstrap CI."""
    rng = np.random.default_rng(cfg.seed)
    out = []
    for col in ("ammonical_n_mg_l", "fecal_coliform_mpn_100ml"):
        vals = units.assign(v=rank_value(units[col], units[f"{col}_note"])).dropna(subset=["v"])
        x = vals.loc[vals["group"] == "persistent", "v"].to_numpy(float)
        y = vals.loc[vals["group"] == "low water", "v"].to_numpy(float)
        rec = {"analysis": label, "parameter": col, "n_persistent": len(x), "n_low_water": len(y)}
        if len(x) and len(y):
            u = mannwhitneyu(x, y, alternative="greater")
            boots = [cliffs_delta(rng.choice(x, len(x)), rng.choice(y, len(y))) for _ in range(cfg.n_boot)]
            rec.update(U=float(u.statistic), p_one_sided=float(u.pvalue), cliffs_delta=cliffs_delta(x, y),
                       cliffs_delta_ci_lo=float(np.percentile(boots, 2.5)), cliffs_delta_ci_hi=float(np.percentile(boots, 97.5)),
                       median_persistent=float(np.median(x)), median_low_water=float(np.median(y)),
                       n_censored_units=int((vals["v"] < 0).sum()))
        out.append(rec)
    return out


def block_permutation(units: pd.DataFrame, cfg: Config) -> list[dict]:
    """ADDITIONAL: permute group labels within spatial blocks (k-means on lake centroids, UTM)."""
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").set_index("lake_id")
    xy = np.column_stack([lakes.loc[units["lake_id"]].geometry.centroid.x, lakes.loc[units["lake_id"]].geometry.centroid.y])
    all_xy = np.column_stack([lakes.geometry.centroid.x, lakes.geometry.centroid.y])
    km = KMeans(cfg.n_blocks, n_init=20, random_state=cfg.seed).fit(all_xy)
    blocks = km.predict(xy)
    rng = np.random.default_rng(cfg.seed)
    out = []
    for col in ("ammonical_n_mg_l", "fecal_coliform_mpn_100ml"):
        v = rank_value(units[col], units[f"{col}_note"])
        ok = ~np.isnan(v)
        v, g, b = v[ok], units["group"].to_numpy()[ok], blocks[ok]
        obs = cliffs_delta(v[g == "persistent"], v[g == "low water"])
        null = np.empty(cfg.n_perm)
        for i in range(cfg.n_perm):
            gp = g.copy()
            for blk in np.unique(b):
                idx = np.flatnonzero(b == blk)
                gp[idx] = rng.permutation(gp[idx])
            null[i] = cliffs_delta(v[gp == "persistent"], v[gp == "low water"])
        out.append({"analysis": f"ADDITIONAL spatial-block permutation ({cfg.n_blocks} k-means blocks, within-block)",
                    "parameter": col, "statistic": "Cliff's delta", "observed": obs,
                    "p_one_sided": float((1 + np.sum(null >= obs)) / (1 + cfg.n_perm)),
                    "blocks_with_both_groups": int(sum(len(set(g[b == blk])) == 2 for blk in np.unique(b)))})
    return out


def h2_feasibility(s: pd.DataFrame) -> pd.DataFrame:
    """Water years per matched lake that overlap the KSPCB samples and can enter the score."""
    ly = pd.read_csv(SCORE_YEARS_CSV)
    usable = ly[~ly["intervention_wy"] & ly["wet_landsat"].notna() & ly["rain_monsoon_mm"].notna()]
    rows = []
    for lid, g in s.groupby("matched_lake_id"):
        wys = set(g["water_year"])
        ok = usable[(usable["lake_id"] == lid) & usable["water_year"].isin(wys)]
        rows.append({"lake_id": lid, "kspcb_water_years": ",".join(map(str, sorted(wys))),
                     "overlap_years_usable_for_score": len(ok)})
    return pd.DataFrame(rows)


def plot_h1(units: pd.DataFrame) -> None:
    """Boxplots of lake-unit medians by group; reference lakes labelled."""
    fig, axes = plt.subplots(1, 2, figsize=(10, 5))
    rng = np.random.default_rng(0)
    for ax, (col, label, log_y) in zip(axes, (("ammonical_n_mg_l", "Ammonical-N (mg/L), lake median", False),
                                              ("fecal_coliform_mpn_100ml", "Fecal coliform (MPN/100 ml), lake median", True))):
        data = []
        for i, grp in enumerate(("persistent", "low water")):
            u = units[units["group"] == grp]
            v = u[col].to_numpy(float)
            data.append(v[~np.isnan(v)])
            xs = i + 1 + rng.uniform(-0.12, 0.12, len(u))
            ax.scatter(xs, v, s=14, color="#2a78d6" if grp == "persistent" else "#eda100", alpha=0.75, zorder=3)
            for xj, vj, lid in zip(xs, v, u["lake_id"]):
                if lid in REF_LAKES and not np.isnan(vj):
                    ax.annotate(REF_LAKES[lid], (xj, vj), xytext=(5, 2), textcoords="offset points", fontsize=7)
        ax.boxplot(data, widths=0.5, showfliers=False, medianprops={"color": "#222222"})
        ax.set_xticks([1, 2], [f"persistent water\n(n = {len(data[0])})", f"low water / dry bed\n(n = {len(data[1])})"])
        ax.set_ylabel(label)
        if log_y:
            ax.set_yscale("log")
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("H1 (frozen): KSPCB lake medians by same-water-year satellite class (high/medium matches)", fontsize=10)
    fig.tight_layout()
    fig.savefig(VAL / "h1_boxplot.png", dpi=180)
    plt.close(fig)


def main(cfg: Config) -> None:
    """H3 pairing -> H1 -> H2 (feasibility first) -> labelled additional robustness."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    s, acct = paired_samples(cfg)
    acct.to_csv(VAL / "kspcb_pairing_accounting.csv", index=False)
    units = unit_medians(s)
    units.to_csv(VAL / "h1_units.csv", index=False)
    h1 = pd.DataFrame(h1_test(units, cfg, "H1 (frozen)"))
    h1.to_csv(VAL / "h1_results.csv", index=False)
    plot_h1(units)

    feas = h2_feasibility(s)
    feas.to_csv(VAL / "h2_overlap_years.csv", index=False)
    min_years = score07.Config().min_years
    n_testable = int((feas["overlap_years_usable_for_score"] >= min_years).sum())
    h2 = pd.DataFrame([{
        "analysis": "H2 (frozen)", "parameter": p, "status": "not testable as specified" if n_testable < 3 else "testable",
        "lakes_with_kspcb": len(feas), "lakes_with_score_on_overlap_years": n_testable,
        "max_overlap_years": int(feas["overlap_years_usable_for_score"].max()), "score_min_years": min_years,
        "reason": (f"KSPCB covers water years 2023-2026; satellite classes exist up to WY2025, so at most "
                   f"{int(feas['overlap_years_usable_for_score'].max())} overlapping water years per lake, below the "
                   f"score's minimum of {min_years}") if n_testable < 3 else ""}
        for p in ("ammonical_n_mg_l", "bod_mg_l")])
    h2.to_csv(VAL / "h2_results.csv", index=False)

    # ADDITIONAL robustness (labelled; not part of the frozen tests).
    robust = block_permutation(units, cfg)
    no_ref = units[~units["lake_id"].isin(REF_LAKES)]
    robust += [{**r, "analysis": "ADDITIONAL H1 without reference lakes"} for r in h1_test(no_ref, cfg, "")]
    robust.append({"analysis": "ADDITIONAL Moran's I on H2 residuals", "parameter": "-",
                   "status": "not run: H2 not testable" if n_testable < 3 else "see moran"})
    pd.DataFrame(robust).to_csv(VAL / "robustness_results.csv", index=False)

    both = units.groupby("lake_id")["group"].nunique()
    meta = {"script": "scripts/08_kspcb_validation.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "config": asdict(cfg), "frozen_hypotheses": "CLAUDE.md, section 'Pre-declared KSPCB validation hypotheses'",
            "pairing_accounting": acct.to_dict("records"), "lakes_in_h1": int(units["lake_id"].nunique()),
            "lakes_contributing_to_both_groups": int((both == 2).sum()),
            "unit": "lake x class group (persistent / low water) within paired water years",
            "censoring": "BDL medians ranked below all observed values"}
    (VAL / "kspcb_validation_provenance.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print("\nPAIRING:\n", acct.to_string(index=False))
        print(f"\nLakes in H1: {units['lake_id'].nunique()} (contributing to both groups: {(both == 2).sum()})")
        print("\nH1:\n", h1.round(4).to_string(index=False))
        print("\nH2:\n", h2.to_string(index=False))
        print("\nH2 overlap years per lake:", feas["overlap_years_usable_for_score"].value_counts().sort_index().to_dict())
        print("\nADDITIONAL:\n", pd.DataFrame(robust).round(4).to_string(index=False))


if __name__ == "__main__":
    main(Config())
