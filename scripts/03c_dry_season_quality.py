"""Step 03c: quality checks for the dry-season (Jan-Apr) fingerprint feature.

Reads outputs/landsat_dry_season.csv and outputs/s2_dry_season.csv (step 03).

1. Coverage: usable dry-season months and years per lake; flags thin lakes.
2. Yearly Landsat feature table (fingerprint sensor), intervention-flagged.
3. Cross-check: S2 vs Landsat water-or-green and bare shares in the same lake-months.
4. Plot: dry-season bare share 2017-2026 for the reference lakes, interventions shaded.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\03c_dry_season_quality.py

Outputs:
    outputs/landsat_dry_season_yearly.csv
    outputs/validation/dry_season_coverage.csv
    outputs/validation/dry_season_s2_vs_landsat_pairs.csv, _metrics.json, _scatter.png
    outputs/reference_dry_season_bare_2017_2026.png
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from lake_meta import add_flags, excluded_lakes, load_interventions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "outputs"
VAL_DIR = OUTPUT_DIR / "validation"
LANDSAT_CSV = OUTPUT_DIR / "landsat_dry_season.csv"
S2_CSV = OUTPUT_DIR / "s2_dry_season.csv"

MIN_OK_MONTHS_PER_YEAR = 2  # of 4 dry-season months, for a usable lake-year
MIN_USABLE_YEARS = 8  # of 10 Landsat years, below which a lake is flagged as thin
FLAG_WINDOW = ("2017-01", "2026-10")
REF_ORDER = ("Bellandur", "Varthur", "Jakkur")
COLOR_LANDSAT, COLOR_S2, SHADE = "#2a78d6", "#eb6834", "#9a9a9a"
COMPARE_COLS = ("water_or_green_frac", "bare_frac")
CLASS_STACK = (("water_frac", "Water", "#2a78d6"), ("wet_green_frac", "Wet green", "#008300"),
               ("dry_green_frac", "Dry green", "#eda100"), ("bare_frac", "Bare", "#e87ba4"))

log = logging.getLogger("03c_quality")


def yearly(table: pd.DataFrame) -> pd.DataFrame:
    """Per lake and year: ok-month count and mean shares over ok months; usable flag."""
    ok = table[table["ok"]]
    g = ok.groupby(["lake_id", "year"])
    value_cols = [c for c in ["water_frac", "green_frac", "water_or_green_frac", "bare_frac", "ndvi_mean",
                              "wet_green_frac", "dry_green_frac", "ndmi_mean"] if c in table.columns]
    out = g[value_cols].mean()
    out = out.join(g.size().rename("ok_months"))
    base = table.groupby(["lake_id", "year"]).agg(name=("name", "first"), ref_lake=("ref_lake", "first"),
                                                  intervention=("intervention_month", "any"))
    out = base.join(out).reset_index()
    out["ok_months"] = out["ok_months"].fillna(0).astype(int)
    out["usable"] = out["ok_months"] >= MIN_OK_MONTHS_PER_YEAR
    out.loc[~out["usable"], value_cols] = np.nan
    return out


def plot_reference_classes(ls_year: pd.DataFrame) -> Path:
    """Stacked Jan-Apr class shares per year for the reference lakes; intervention years shaded."""
    fig, axes = plt.subplots(len(REF_ORDER), 1, figsize=(10, 8), sharex=True)
    years = sorted(ls_year["year"].unique())
    for ax, ref in zip(axes, REF_ORDER):
        lake = ls_year[ls_year["ref_lake"] == ref].set_index("year").reindex(years)
        for i, year in enumerate(years):
            if bool(lake.loc[year, "intervention"]):
                ax.axvspan(i - 0.5, i + 0.5, color=SHADE, alpha=0.25, linewidth=0)
        bottom = np.zeros(len(years))
        for col, label, color in CLASS_STACK:
            values = lake[col].fillna(0).to_numpy()
            ax.bar(range(len(years)), values, bottom=bottom, width=0.7, color=color, label=label,
                   edgecolor="white", linewidth=1)
            bottom += values
        for i, year in enumerate(years):
            if not bool(lake.loc[year, "usable"]):
                ax.text(i, 0.5, "no data", ha="center", fontsize=7, color="#444444")
        ax.set_ylim(0, 1.0)
        ax.set_ylabel("Share of lake")
        ax.set_title(f"{lake['name'].dropna().iloc[0]} ({lake['lake_id'].dropna().iloc[0]})", fontsize=10, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
    axes[-1].set_xticks(range(len(years)), [str(y) for y in years])
    handles = [Patch(color=c, label=lab) for _, lab, c in CLASS_STACK] + [
        Patch(color=SHADE, alpha=0.25, label="Documented intervention in Jan-Apr")]
    fig.legend(handles=handles, loc="upper center", ncol=5, fontsize=8, frameon=False, bbox_to_anchor=(0.5, 0.965))
    fig.suptitle("Dry-season (Jan-Apr) lake surface, Landsat 8/9, reference lakes 2017-2026", fontsize=11)
    fig.text(0.01, 0.005, "Water: MNDWI > 0. Green: NDVI > 0.3, split by NDMI (outputs/landsat_ndmi_threshold.json) "
             "into wet green (floating weeds) and dry green (grass, trees on dry ground).\nBare: neither. Mean of "
             f"months with >= 60% valid pixels; >= {MIN_OK_MONTHS_PER_YEAR} such months per year. "
             "Data: outputs/reference_dry_season_classes.csv.", fontsize=7, color="#444444")
    fig.tight_layout(rect=(0, 0.035, 1, 0.955))
    path = OUTPUT_DIR / "reference_dry_season_classes_2017_2026.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def coverage(ls_year: pd.DataFrame, s2_year: pd.DataFrame) -> pd.DataFrame:
    """Usable years per lake for both sensors; thin = Landsat usable years < MIN_USABLE_YEARS."""
    def per_lake(y: pd.DataFrame, prefix: str) -> pd.DataFrame:
        return y.groupby("lake_id").agg(**{f"{prefix}_ok_months": ("ok_months", "sum"),
                                           f"{prefix}_usable_years": ("usable", "sum"),
                                           f"{prefix}_years": ("year", "nunique")})
    names = ls_year.groupby("lake_id")[["name", "ref_lake"]].first()
    cov = names.join(per_lake(ls_year, "landsat")).join(per_lake(s2_year, "s2")).reset_index()
    cov["thin"] = cov["landsat_usable_years"] < MIN_USABLE_YEARS
    return cov.sort_values(["landsat_usable_years", "lake_id"])


def cross_check(ls: pd.DataFrame, s2: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """S2 vs Landsat in lake-months where both are ok."""
    pairs = ls[ls["ok"]].merge(s2[s2["ok"]], on=["lake_id", "month"], suffixes=("_landsat", "_s2"),
                               validate="one_to_one")
    result = {"n_pairs": int(len(pairs)), "n_lakes": int(pairs["lake_id"].nunique())}
    for col in COMPARE_COLS:
        a, b = pairs[f"{col}_s2"], pairs[f"{col}_landsat"]
        diff = a - b
        result[col] = {"pearson_r": float(a.corr(b)), "mean_diff_s2_minus_landsat": float(diff.mean()),
                       "mae": float(diff.abs().mean()), "landsat_mean": float(b.mean()), "s2_mean": float(a.mean())}
    return pairs, result


def plot_cross_check(pairs: pd.DataFrame, result: dict) -> None:
    """Hexbin of S2 vs Landsat water-or-green share."""
    col = "water_or_green_frac"
    fig, ax = plt.subplots(figsize=(6, 5.5))
    hb = ax.hexbin(pairs[f"{col}_landsat"], pairs[f"{col}_s2"], gridsize=30, bins="log", cmap="Blues",
                   mincnt=1, extent=(0, 1, 0, 1))
    ax.plot([0, 1], [0, 1], color="#333333", linewidth=1, linestyle="--", label="1:1")
    fig.colorbar(hb, ax=ax, label="Lake-months per cell (log)")
    r = result[col]
    ax.set_title(f"Dry-season water-or-green share, same lake-months (Jan-Apr 2019-2026)\n"
                 f"n = {result['n_pairs']:,}, r = {r['pearson_r']:.2f}, "
                 f"mean diff (S2 - Landsat) = {r['mean_diff_s2_minus_landsat']:+.3f}, MAE = {r['mae']:.3f}",
                 fontsize=9)
    ax.set_xlabel("Landsat 8/9 (30 m)")
    ax.set_ylabel("Sentinel-2 (10 m)")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.legend(loc="upper left", frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(VAL_DIR / "dry_season_s2_vs_landsat_scatter.png", dpi=200)
    plt.close(fig)


def plot_reference(ls: pd.DataFrame, ls_year: pd.DataFrame, s2_year: pd.DataFrame,
                   interventions: pd.DataFrame) -> Path:
    """Dry-season bare share per reference lake, Landsat monthly + yearly, S2 yearly, interventions shaded."""
    data_end = pd.Timestamp(f"{FLAG_WINDOW[1]}-01") + pd.offsets.MonthBegin(1)
    fig, axes = plt.subplots(len(REF_ORDER), 1, figsize=(10, 7.5), sharex=True)
    for ax, ref in zip(axes, REF_ORDER):
        months = ls[(ls["ref_lake"] == ref)]
        lake_id = months["lake_id"].iloc[0]
        for _, iv in interventions[interventions["lake_id"] == lake_id].iterrows():
            end = iv["end"] if pd.notna(iv["end"]) else data_end
            ax.axvspan(iv["start"], end, color=SHADE, alpha=0.25, linewidth=0)
        ok = months[months["ok"]]
        ax.scatter(pd.to_datetime(ok["month"]), ok["bare_frac"], s=10, color=COLOR_LANDSAT, alpha=0.35,
                   linewidths=0)
        for y_table, color, style in ((ls_year, COLOR_LANDSAT, "-"), (s2_year, COLOR_S2, "--")):
            yy = y_table[(y_table["lake_id"] == lake_id) & y_table["usable"]]
            ax.plot(pd.to_datetime(yy["year"].astype(str) + "-03-01"), yy["bare_frac"], style, color=color,
                    marker="o", markersize=5, linewidth=1.6)
        ax.set_ylim(-0.02, 1.02)
        ax.set_title(f"{months['name'].iloc[0]} ({lake_id})", fontsize=10, loc="left")
        ax.set_ylabel("Bare share")
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.6)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].legend(handles=[
        Line2D([], [], color=COLOR_LANDSAT, marker="o", linewidth=1.6, label="Landsat 8/9, Jan-Apr mean (fingerprint)"),
        Line2D([], [], color=COLOR_LANDSAT, marker="o", linestyle="", alpha=0.35, label="Landsat, single month"),
        Line2D([], [], color=COLOR_S2, marker="o", linestyle="--", label="Sentinel-2, Jan-Apr mean (cross-check)"),
        Patch(color=SHADE, alpha=0.25, label="Documented intervention (data/interventions.csv)"),
    ], fontsize=8, frameon=False, loc="upper left", ncol=2)
    axes[-1].xaxis.set_major_locator(mdates.YearLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    fig.suptitle("Dry-season bare share (neither MNDWI > 0 nor NDVI > 0.3), reference lakes, 2017-2026",
                 fontsize=11)
    fig.text(0.01, 0.005, f"Months with < 60% valid pixels skipped; yearly means need >= "
             f"{MIN_OK_MONTHS_PER_YEAR} valid months. NDVI > 0.3 cannot separate floating weeds from grass "
             "on a dry bed.\nSources: outputs/landsat_dry_season.csv, outputs/s2_dry_season.csv, "
             "data/interventions.csv.", fontsize=7, color="#444444")
    fig.tight_layout(rect=(0, 0.035, 1, 1))
    path = OUTPUT_DIR / "reference_dry_season_bare_2017_2026.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def main() -> None:
    """Run coverage, cross-check and reference plot."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    VAL_DIR.mkdir(parents=True, exist_ok=True)
    excluded = excluded_lakes()
    ls = pd.read_csv(LANDSAT_CSV)
    s2 = pd.read_csv(S2_CSV)
    ls, s2 = ls[~ls["lake_id"].isin(excluded)], s2[~s2["lake_id"].isin(excluded)]
    log.info("Excluded as not a lake: %s", sorted(excluded))
    lakes = ls[["lake_id", "name"]].drop_duplicates()
    interventions = load_interventions(lakes)
    ls = add_flags(ls, interventions, FLAG_WINDOW)
    s2 = add_flags(s2, interventions, FLAG_WINDOW)

    ls_year, s2_year = yearly(ls), yearly(s2)
    ls_year.to_csv(OUTPUT_DIR / "landsat_dry_season_yearly.csv", index=False)
    cov = coverage(ls_year, s2_year)
    cov.to_csv(VAL_DIR / "dry_season_coverage.csv", index=False)
    pairs, result = cross_check(ls, s2)
    pairs.to_csv(VAL_DIR / "dry_season_s2_vs_landsat_pairs.csv", index=False)
    result["thin_lakes"] = cov.loc[cov["thin"], ["lake_id", "name", "landsat_usable_years"]].to_dict("records")
    result["landsat_ok_month_share"] = float(ls["ok"].mean())
    result["s2_ok_month_share"] = float(s2["ok"].mean())
    result["landsat_ok_by_calendar_month"] = ls.groupby(ls["month"].str[5:7])["ok"].mean().round(3).to_dict()
    (VAL_DIR / "dry_season_s2_vs_landsat_metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    plot_cross_check(pairs, result)
    path = plot_reference(ls, ls_year, s2_year, interventions)
    log.info("Wrote %s", path.relative_to(ROOT))

    log.info("Landsat ok lake-months: %.1f%% | S2 ok lake-months: %.1f%%",
             100 * result["landsat_ok_month_share"], 100 * result["s2_ok_month_share"])
    log.info("Landsat ok share by calendar month: %s", result["landsat_ok_by_calendar_month"])
    log.info("Landsat usable years per lake: min %d, median %.0f, max %d (of %d)",
             cov["landsat_usable_years"].min(), cov["landsat_usable_years"].median(),
             cov["landsat_usable_years"].max(), int(cov["landsat_years"].max()))
    log.info("Thin lakes (< %d usable Landsat years): %d", MIN_USABLE_YEARS, int(cov["thin"].sum()))
    print(cov[cov["thin"]][["lake_id", "name", "landsat_ok_months", "landsat_usable_years",
                             "s2_usable_years"]].to_string(index=False))
    print(json.dumps({k: result[k] for k in ("n_pairs", "n_lakes", *COMPARE_COLS)}, indent=1))
    ref = ls_year[ls_year["ref_lake"].notna()][
        ["ref_lake", "year", "intervention", "ok_months", "water_frac", "wet_green_frac", "dry_green_frac",
         "bare_frac", "ndmi_mean"]].sort_values(["ref_lake", "year"])
    ref.to_csv(OUTPUT_DIR / "reference_dry_season_classes.csv", index=False)
    log.info("Wrote %s", plot_reference_classes(ls_year).relative_to(ROOT))
    print("Landsat Jan-Apr class shares, reference lakes:\n", ref.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
