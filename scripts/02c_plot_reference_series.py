"""Step 02c: Sentinel-1 water fraction 2017-2026 for the reference lakes, interventions shaded.

Reads outputs/monthly_series.csv (step 02, --mode all) and data/interventions.csv.

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\02c_plot_reference_series.py

Output:
    outputs/reference_s1_water_2017_2026.png
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from lake_meta import load_interventions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
OUT_PNG = ROOT / "outputs" / "reference_s1_water_2017_2026.png"
REF_ORDER = ("Bellandur", "Varthur", "Jakkur")
S1_THRESHOLD_DB = -15.0
LINE_COLOR = "#2a78d6"
SHADE_COLOR = "#9a9a9a"

log = logging.getLogger("02c_plot")


def main() -> None:
    """Plot one panel per reference lake with documented interventions shaded."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    series = pd.read_csv(SERIES_CSV)
    lakes = series[["lake_id", "name"]].drop_duplicates()
    interventions = load_interventions(lakes)
    series["date"] = pd.PeriodIndex(series["month"], freq="M").to_timestamp()
    data_end = series["date"].max() + pd.offsets.MonthBegin(1)
    first, last = series["month"].min(), series["month"].max()

    fig, axes = plt.subplots(len(REF_ORDER), 1, figsize=(10, 7.5), sharex=True)
    for ax, ref in zip(axes, REF_ORDER):
        lake = series[series["ref_lake"] == ref]
        if lake.empty:
            raise ValueError(f"Reference lake {ref} missing from {SERIES_CSV.name}")
        lake_id = lake["lake_id"].iloc[0]
        handles = []
        for _, iv in interventions[interventions["lake_id"] == lake_id].iterrows():
            end = iv["end"] if pd.notna(iv["end"]) else data_end
            ax.axvspan(iv["start"], end, color=SHADE_COLOR, alpha=0.25, linewidth=0)
            end_text = f"{iv['end']:%Y-%m}" if pd.notna(iv["end"]) else "end not yet set"
            handles.append(Patch(color=SHADE_COLOR, alpha=0.25,
                                 label=f"Documented intervention: {iv['type']} (from {iv['start']:%Y-%m}, {end_text})"))
        ax.plot(lake["date"], lake["s1_water_frac"], color=LINE_COLOR, linewidth=1.6)
        ax.set_ylim(0, 1.02)
        ax.set_title(f"{lake['name'].iloc[0]} ({lake_id})", fontsize=10, loc="left")
        ax.set_ylabel("Water fraction")
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.6)
        ax.spines[["top", "right"]].set_visible(False)
        if handles:
            ax.legend(handles=handles, fontsize=8, frameon=False, loc="upper left")
        log.info("%-9s %s: %d months, %d with S1 data, %d intervention months",
                 ref, lake_id, len(lake), int(lake["s1_water_frac"].notna().sum()),
                 int(lake["intervention_month"].sum()))
    axes[-1].xaxis.set_major_locator(mdates.YearLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    fig.suptitle(f"Sentinel-1 monthly water fraction (VV < {S1_THRESHOLD_DB:g} dB), reference lakes, "
                 f"{first} to {last}", fontsize=11)
    fig.text(0.01, 0.005, "Share of lake pixels (10 m inward footprint) classed as water; descending pass, "
             "monthly mean of speckle-filtered VV. Source: outputs/monthly_series.csv; "
             "interventions: data/interventions.csv.", fontsize=7, color="#444444")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(OUT_PNG, dpi=200)
    plt.close(fig)
    log.info("Wrote %s", OUT_PNG.relative_to(ROOT))


if __name__ == "__main__":
    main()
