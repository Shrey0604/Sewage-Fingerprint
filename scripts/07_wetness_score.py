"""Step 07: dry-season wetness score = how wet a lake stays in the dry season after a poor monsoon.

(Called the "sewage score" in the proposal and in the frozen H2 text; renamed because it measures
wetness persistence, not sewage: rain dependence is near zero and KSPCB H1 was reversed.)

KSPCB is not used here (CLAUDE.md rule 8).

Per lake and water year Y (June Y to May Y+1):
  wetness   Landsat Jan-Apr (Y+1) water + wet_green share (one sensor; sees weeds).
            Sensitivity version: Sentinel-1 Jan-Apr (Y+1) water fraction.
  rain      CHIRPS total Jun-Nov of Y at the lake centroid (the preceding monsoon).
Per lake, over its non-intervention water years with both values:
  Theil-Sen line wetness ~ rain; score = predicted wetness at P10 of monsoon rain
  (10th percentile over all lake-years used); slope = rain dependence (per 100 mm).
  At least MIN_YEARS years, else no score. 90 % interval: 1000 bootstrap resamples of years.
Limitation (rule 2 of the score): the rain-free baseline that defines "unexplained"
wetness is implicit in the line, not a rain-fed reference set; see CLAUDE.md.

Run from the project root (after steps 02, 03c, 04):
    .venv\\Scripts\\python.exe scripts\\07_wetness_score.py
Outputs: outputs/score/dry_season_wetness_scores.csv, dry_season_wetness_lake_years.csv, ranked bar chart, map,
         score_provenance.json; adds the score to outputs/web/lakes.geojson.
"""
from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import theilslopes  # noqa: E402

from lake_meta import excluded_lakes, load_labels  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
LS_YEARLY_CSV = ROOT / "outputs" / "landsat_dry_season_yearly.csv"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
WEB_GEOJSON = ROOT / "outputs" / "web" / "lakes.geojson"
OUT = ROOT / "outputs" / "score"
REF_LAKES = {"L006": "Jakkur", "L114": "Nayandahalli", "L001": "Bellandur", "L002": "Varthur"}

log = logging.getLogger("07_score")


@dataclass
class Config:
    seed: int = 42
    min_years: int = 5
    rain_quantile: float = 0.10
    n_boot: int = 1000
    interval: tuple[float, float] = (5.0, 95.0)  # 90 % interval
    monsoon_months: tuple[int, ...] = (6, 7, 8, 9, 10, 11)


def lake_years(cfg: Config) -> pd.DataFrame:
    """Wetness (Landsat and S1), monsoon rain and intervention flag per lake and water year."""
    s = pd.read_csv(SERIES_CSV)
    s["m"] = s["month"].str[5:7].astype(int)
    s["y"] = s["month"].str[:4].astype(int)
    mon = s[s["m"].isin(cfg.monsoon_months)].groupby(["lake_id", "y"]).agg(
        rain_monsoon_mm=("rain_mm", lambda v: v.sum(min_count=len(cfg.monsoon_months))))
    mon.index = mon.index.set_names(["lake_id", "water_year"])
    dry_s1 = s[s["m"].between(1, 4)].groupby(["lake_id", "y"])["s1_water_frac"].mean()
    dry_s1.index = pd.MultiIndex.from_arrays([dry_s1.index.get_level_values(0),
                                              dry_s1.index.get_level_values(1) - 1], names=["lake_id", "water_year"])
    iv = s.groupby(["lake_id", "water_year"])["intervention_wy"].max()
    ls = pd.read_csv(LS_YEARLY_CSV)
    ls = ls[ls["usable"]].assign(water_year=lambda d: d["year"] - 1)
    ls["wet_landsat"] = ls["water_frac"] + ls["wet_green_frac"]
    ly = ls.set_index(["lake_id", "water_year"])[["wet_landsat"]]
    out = mon.join(dry_s1.rename("wet_s1"), how="outer").join(ly, how="outer").join(iv, how="left").reset_index()
    out["intervention_wy"] = out["intervention_wy"].fillna(False).astype(bool)
    names = s.groupby("lake_id")["name"].first()
    out["name"] = out["lake_id"].map(names)
    return out


def score_lake(x: np.ndarray, y: np.ndarray, rain_p: float, cfg: Config, rng: np.random.Generator) -> dict:
    """Theil-Sen score at rain_p with a bootstrap interval over years."""
    slope, intercept, _, _ = theilslopes(y, x)
    score = intercept + slope * rain_p
    boots = []
    for _ in range(cfg.n_boot):
        idx = rng.integers(0, len(x), len(x))
        if np.unique(x[idx]).size < 2:
            continue
        b, a, _, _ = theilslopes(y[idx], x[idx])
        boots.append(a + b * rain_p)
    lo, hi = np.percentile(boots, cfg.interval) if boots else (np.nan, np.nan)
    return {"score": float(score), "score_lo": float(lo), "score_hi": float(hi),
            "slope_per_100mm": float(slope * 100), "n_boot_used": len(boots)}


def compute(ly: pd.DataFrame, wet_col: str, rain_p: float, cfg: Config) -> pd.DataFrame:
    """Scores for every lake from one wetness column."""
    rng = np.random.default_rng(cfg.seed)
    rows = []
    for lid, g in ly.groupby("lake_id"):
        use = g[~g["intervention_wy"] & g[wet_col].notna() & g["rain_monsoon_mm"].notna()]
        rec = {"lake_id": lid, "name": g["name"].iloc[0], "n_years": len(use),
               "years": ",".join(str(int(v)) for v in sorted(use["water_year"]))}
        if len(use) >= cfg.min_years:
            rec.update(score_lake(use["rain_monsoon_mm"].to_numpy(float), use[wet_col].to_numpy(float), rain_p, cfg, rng))
        rows.append(rec)
    return pd.DataFrame(rows)


def plot_bars(scores: pd.DataFrame, rain_p: float) -> None:
    """Ranked horizontal bars with 90 % intervals; reference lakes highlighted."""
    s = scores.dropna(subset=["score"]).sort_values("score")
    fig, ax = plt.subplots(figsize=(8, max(6, 0.12 * len(s) + 1.5)))
    colors = ["#eb6834" if lid in REF_LAKES else "#2a78d6" for lid in s["lake_id"]]
    ax.barh(range(len(s)), s["score"], color=colors, height=0.75)
    ax.errorbar(s["score"], range(len(s)), xerr=[s["score"] - s["score_lo"], s["score_hi"] - s["score"]],
                fmt="none", ecolor="#444444", elinewidth=0.6, capsize=0)
    labels = [f"{lid} {str(n)[:24]}" if isinstance(n, str) else lid for lid, n in zip(s["lake_id"], s["name"])]
    ax.set_yticks(range(len(s)), labels, fontsize=5)
    ax.set_xlabel(f"Dry-season wetness score: predicted dry-season wetness (Landsat water + wet green) after a "
                  f"{rain_p:.0f} mm monsoon (P10)", fontsize=8)
    ax.axvline(0, color="#999999", lw=0.6)
    ax.set_title(f"Dry-season wetness score with 90 % bootstrap interval ({len(s)} lakes with >= 5 water years); "
                 "orange = reference lake", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "dry_season_wetness_score_ranked.png", dpi=180)
    plt.close(fig)


def plot_map(scores: pd.DataFrame) -> None:
    """Lake polygons coloured by score (sequential), no-score lakes grey."""
    lakes = gpd.read_file(LAKES_GPKG, layer="lakes").merge(scores[["lake_id", "score"]], on="lake_id", how="left")
    excluded = excluded_lakes()
    lakes = lakes[~lakes["lake_id"].isin(excluded)].to_crs(3857)
    fig, ax = plt.subplots(figsize=(9, 9.5))
    lakes[lakes["score"].isna()].plot(ax=ax, color="#bdbdbd", edgecolor="#777777", linewidth=0.3)
    has = lakes[lakes["score"].notna()]
    has.plot(ax=ax, column=has["score"].clip(0, 1), cmap="Blues", vmin=0, vmax=1, edgecolor="#1c5cab", linewidth=0.3,
             legend=True, legend_kwds={"label": "Dry-season wetness score (predicted, clipped to 0-1)",
                                       "shrink": 0.6})
    for _, r in lakes[lakes["lake_id"].isin(REF_LAKES)].iterrows():
        pt = r.geometry.representative_point()
        ax.annotate(REF_LAKES[r["lake_id"]], (pt.x, pt.y), xytext=(5, 5), textcoords="offset points", fontsize=8)
    try:
        cx.add_basemap(ax, source=cx.providers.Esri.WorldGrayCanvas, crs="EPSG:3857", attribution=False)
    except Exception as exc:  # noqa: BLE001 - basemap is decoration only
        log.warning("Basemap unavailable: %s", exc)
    ax.set_axis_off()
    ax.set_title("Dry-season wetness score per lake (grey: fewer than 5 non-intervention water years)", fontsize=11)
    fig.text(0.01, 0.01, "Lakes: OSM. Wetness: Landsat 8/9 Jan-Apr; rain: CHIRPS Jun-Nov. Basemap: Esri.", fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "dry_season_wetness_score_map.png", dpi=200)
    plt.close(fig)


def main(cfg: Config) -> None:
    """Lake-years -> Theil-Sen scores (Landsat main, S1 sensitivity) -> reference check -> outputs."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    excluded = excluded_lakes()
    ly = lake_years(cfg)
    ly = ly[~ly["lake_id"].isin(excluded) & ly["water_year"].between(2017, 2025)]
    ly.to_csv(OUT / "dry_season_wetness_lake_years.csv", index=False)
    used = ly[~ly["intervention_wy"] & ly["wet_landsat"].notna() & ly["rain_monsoon_mm"].notna()]
    rain_p = float(np.quantile(used["rain_monsoon_mm"], cfg.rain_quantile))
    log.info("Monsoon (Jun-Nov) rain over %d lake-years: P10 = %.0f mm (min %.0f, median %.0f, max %.0f)",
             len(used), rain_p, used["rain_monsoon_mm"].min(), used["rain_monsoon_mm"].median(),
             used["rain_monsoon_mm"].max())

    main_s = compute(ly, "wet_landsat", rain_p, cfg)
    sens = compute(ly, "wet_s1", rain_p, cfg).add_suffix("_s1").rename(columns={"lake_id_s1": "lake_id"})
    scores = main_s.merge(sens[["lake_id", "score_s1", "score_lo_s1", "score_hi_s1", "slope_per_100mm_s1"]],
                          on="lake_id", how="left")
    scores["rank"] = scores["score"].rank(ascending=False, method="min")
    scores = scores.sort_values(["rank", "lake_id"])
    scores.to_csv(OUT / "dry_season_wetness_scores.csv", index=False)

    # Reference check, including Nayandahalli from WY2022 (its label period) and pre-drain years.
    labels = load_labels(ly[["lake_id", "name"]].drop_duplicates())
    ref_rows = []
    rng = np.random.default_rng(cfg.seed + 1)
    for _, lab in labels.iterrows():
        g = ly[(ly["lake_id"] == lab["lake_id"]) & ~ly["intervention_wy"] & ly["wet_landsat"].notna()
               & ly["rain_monsoon_mm"].notna()]
        if pd.notna(lab["valid_from_wy"]):
            g = g[g["water_year"] >= lab["valid_from_wy"]]
        if pd.notna(lab["valid_to_wy"]):
            g = g[g["water_year"] <= lab["valid_to_wy"]]
        rec = {"lake_id": lab["lake_id"], "lake": lab["lake_name"], "label": lab["label"], "label_years_used": len(g),
               "years": ",".join(str(int(v)) for v in g["water_year"]),
               "mean_wetness_in_label_years": round(float(g["wet_landsat"].mean()), 3) if len(g) else np.nan}
        if len(g) >= cfg.min_years:
            rec.update(score_lake(g["rain_monsoon_mm"].to_numpy(float), g["wet_landsat"].to_numpy(float), rain_p, cfg, rng))
        else:
            rec["note"] = f"fewer than {cfg.min_years} label years: no score for the label period"
        whole = scores[scores["lake_id"] == lab["lake_id"]].iloc[0]
        rec.update(whole_series_score=whole.get("score"), whole_series_rank=whole.get("rank"),
                   whole_series_years=whole["n_years"], whole_series_slope=whole.get("slope_per_100mm"))
        ref_rows.append(rec)
    ref = pd.DataFrame(ref_rows)
    ref.to_csv(OUT / "reference_scores.csv", index=False)

    plot_bars(scores, rain_p)
    plot_map(scores)
    geo = gpd.read_file(WEB_GEOJSON)
    for col in ("sewage_score", "sewage_score_lo", "sewage_score_hi", "wetness_score", "wetness_score_lo",
                "wetness_score_hi", "rain_slope_per_100mm", "score_n_years"):
        if col in geo.columns:
            geo = geo.drop(columns=col)
    geo = geo.merge(scores[["lake_id", "score", "score_lo", "score_hi", "slope_per_100mm", "n_years"]].rename(columns={
        "score": "wetness_score", "score_lo": "wetness_score_lo", "score_hi": "wetness_score_hi",
        "slope_per_100mm": "rain_slope_per_100mm", "n_years": "score_n_years"}), on="lake_id", how="left")
    geo.to_file(WEB_GEOJSON, driver="GeoJSON", COORDINATE_PRECISION=6)

    n_scored = int(scores["score"].notna().sum())
    prov = {"script": "scripts/07_wetness_score.py", "name": "dry-season wetness score (formerly sewage score)", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "config": asdict(cfg), "rain_p10_mm": rain_p, "n_lake_years_used": len(used), "n_lakes_scored": n_scored,
            "wetness": "Landsat 8/9 Jan-Apr (water + wet_green), water year Y = dry season of Y+1",
            "wetness_sensitivity": "Sentinel-1 Jan-Apr water fraction", "rain": "CHIRPS Jun-Nov of Y at the lake centroid",
            "excluded_lakes": sorted(excluded), "kspcb_used": False,
            "spearman_landsat_vs_s1_scores": float(scores[["score", "score_s1"]].corr(method="spearman").iloc[0, 1])}
    (OUT / "score_provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 220, "display.max_colwidth", 30):
        print(f"\nScored lakes: {n_scored} of {scores['lake_id'].nunique()}; P10 monsoon rain {rain_p:.0f} mm; "
              f"Spearman(Landsat score, S1 score) = {prov['spearman_landsat_vs_s1_scores']:.2f}")
        print("\nTOP 10:\n", scores.head(10)[["rank", "lake_id", "name", "score", "score_lo", "score_hi",
                                              "slope_per_100mm", "n_years", "score_s1"]].round(3).to_string(index=False))
        print("\nREFERENCE LAKES:\n", ref.round(3).to_string(index=False))


if __name__ == "__main__":
    main(Config())
