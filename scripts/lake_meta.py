"""Shared lake metadata: water years, documented interventions and source labels.

A water year Y runs from June Y to May Y+1. A water year is an intervention year
for a lake when it overlaps any documented intervention period in
data/interventions.csv (open-ended when `end` is blank). Intervention years are
kept and flagged in every output and plot, and excluded from training only.
Dryness alone never marks an intervention.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
INTERVENTIONS_CSV = ROOT / "data" / "interventions.csv"
LABELS_CSV = ROOT / "data" / "labels.csv"
LAKE_FLAGS_CSV = ROOT / "data" / "lake_flags.csv"


def excluded_lakes() -> set[str]:
    """lake_ids flagged as not a lake (data/lake_flags.csv); excluded from all statistics."""
    if not LAKE_FLAGS_CSV.exists():
        return set()
    flags = pd.read_csv(LAKE_FLAGS_CSV, dtype=str)
    return set(flags.loc[flags["flag"] == "not_a_lake", "lake_id"])
WATER_YEAR_START_MONTH = 6


def water_year(month: pd.Series) -> pd.Series:
    """'YYYY-MM' -> water year (June Y to May Y+1 is water year Y)."""
    period = pd.PeriodIndex(month, freq="M")
    return pd.Series(period.year - (period.month < WATER_YEAR_START_MONTH), index=month.index)


def _match_names(table: pd.DataFrame, lakes: pd.DataFrame, what: str) -> pd.DataFrame:
    """Attach lake_id by exact OSM name; every row must match exactly one lake."""
    counts = lakes["name"].value_counts()
    bad = [n for n in table["lake_name"] if counts.get(n, 0) != 1]
    if bad:
        raise ValueError(f"{what}: names not matching exactly one lake: {bad}")
    # Other lakes may share a name (e.g. two "Hosakere"); only the listed names must be unique.
    listed = lakes.loc[lakes["name"].isin(table["lake_name"]), ["lake_id", "name"]]
    return table.merge(listed, left_on="lake_name", right_on="name",
                       how="left", validate="many_to_one").drop(columns="name")


def load_interventions(lakes: pd.DataFrame) -> pd.DataFrame:
    """Documented interventions with lake_id, start and end (NaT = still open)."""
    table = pd.read_csv(INTERVENTIONS_CSV, dtype=str, keep_default_na=False)
    table = _match_names(table, lakes, INTERVENTIONS_CSV.name)
    table["start"] = pd.to_datetime(table["start"])
    table["end"] = pd.to_datetime(table["end"].replace("", None))
    return table


def load_labels(lakes: pd.DataFrame) -> pd.DataFrame:
    """Source labels with lake_id and the inclusive water-year range they are valid for."""
    table = pd.read_csv(LABELS_CSV, dtype=str, keep_default_na=False)
    table = _match_names(table, lakes, LABELS_CSV.name)
    for col in ("valid_from_wy", "valid_to_wy"):
        table[col] = pd.to_numeric(table[col].replace("", None)).astype("Int64")
    return table


def add_flags(series: pd.DataFrame, interventions: pd.DataFrame,
              window: tuple[str, str]) -> pd.DataFrame:
    """Add water_year, wy_complete, intervention_month and intervention_wy columns.

    Args:
        series: Monthly table with lake_id and month ('YYYY-MM').
        interventions: Output of load_interventions().
        window: First and last month of the data window, for wy_complete.
    """
    out = series.copy()
    out["water_year"] = water_year(out["month"])
    first, last = pd.Period(window[0], "M"), pd.Period(window[1], "M")
    wy_start = pd.PeriodIndex([pd.Period(f"{y}-06", "M") for y in out["water_year"]])
    out["wy_complete"] = (wy_start >= first) & (wy_start + 11 <= last)

    month_start = pd.PeriodIndex(out["month"], freq="M").to_timestamp()
    out["intervention_month"] = False
    out["intervention_wy"] = False
    for _, iv in interventions.iterrows():
        end = iv["end"] if pd.notna(iv["end"]) else pd.Timestamp.max
        lake = out["lake_id"] == iv["lake_id"]
        out.loc[lake & (month_start >= iv["start"]) & (month_start <= end), "intervention_month"] = True
        wy_first = pd.to_datetime([f"{y}-06-01" for y in out["water_year"]])
        wy_last = pd.to_datetime([f"{y + 1}-05-31" for y in out["water_year"]])
        overlaps = (wy_first <= end) & (wy_last >= iv["start"])
        out.loc[lake & overlaps, "intervention_wy"] = True
    return out
