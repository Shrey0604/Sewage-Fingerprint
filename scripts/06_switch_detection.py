"""Step 06: switch detection on each lake's water series (KSPCB not used).

Series: monthly Sentinel-1 water fraction 2017-01..2026-10 (one sensor, one orbit
direction) for all lakes not flagged as "not a lake", plus the yearly Landsat
dry-season shares (Jan-Apr) for the state method.

Methods (all parameters declared before results; see Config):
  A  harmonic seasonal model (mean + annual sine/cosine) fit on 24 months; a break
     when 3 consecutive months depart by more than k x RMSE (RMSE floored at the S1
     measurement noise); refit from each break (Zhu & Woodcock 2014 style).
     k = 3 main; 2.5 and 3.5 for sensitivity.
  B  PELT (ruptures, l2 cost, min segment 6 months) on the deseasonalised series
     (monthly climatology removed); penalty 2 sigma^2 ln(n) main (BIC style),
     1x and 4x for sensitivity; sigma from first differences (MAD), floored.
  C  state changes: yearly rule class from Landsat Jan-Apr; a state is a class held
     for >= 2 consecutive years; a switch is a change between states (annual
     resolution, dated to September between the two dry seasons).
Agreed switch: >= 2 of the 3 methods (main settings) within 6 months.
Validation: documented events in data/interventions.csv; hit = detection within
3 months; false alarms = breaks per lake-year in lakes with no documented event.

Known impostors (change-detection skill): Sentinel-1B failed Dec 2021, so monthly
means average fewer scenes from 2022 (noisier); Sentinel-1C adds scenes from 2025.
Both can shift noise; they are reported, not corrected.

Run from the project root (after steps 02, 03c and 04):
    .venv\\Scripts\\python.exe scripts\\06_switch_detection.py
Outputs: outputs/switches/*, outputs/web/lake_periods.json, outputs/web/lakes.geojson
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
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import ruptures as rpt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from lake_meta import excluded_lakes, load_interventions  # noqa: E402

classify = importlib.import_module("04_classify")  # rule_class, class names and colours

ROOT = Path(__file__).resolve().parents[1]
SERIES_CSV = ROOT / "outputs" / "monthly_series.csv"
LS_YEARLY_CSV = ROOT / "outputs" / "landsat_dry_season_yearly.csv"
CLASSES_CSV = ROOT / "outputs" / "classification" / "lake_classes.csv"
SENSOR_DIAG_JSON = ROOT / "outputs" / "validation" / "jrc_vs_s1_diagnostics.json"
LAKES_GPKG = ROOT / "data" / "lakes.gpkg"
OUT = ROOT / "outputs" / "switches"
WEB = ROOT / "outputs" / "web"
PLOT_LAKES = {"L001": "Bellandur", "L002": "Varthur", "L006": "Jakkur", "L016": "Kogilu", "L017": "Attur",
              "L075": "Amruthalli", "L114": "Nayandahalli", "L091": "Parappana Agrahara"}
METHOD_STYLE = {"A": ("#2a78d6", "v"), "B": ("#eb6834", "^"), "C": ("#1baf7a", "s")}
MONTH_ZERO = pd.Period("1970-01", "M")  # monthly Period ordinal 0
DOCUMENTED_EVENTS_CSV = ROOT / "data" / "documented_events.csv"  # independent test set
HIT_WINDOW_BY_PRECISION = {"month": 3, "quarter": 6, "year": 12}
POSTHOC_WINDOW_MONTHS = 12

log = logging.getLogger("06_switch")


@dataclass
class Config:
    fit_months: int = 24
    consecutive: int = 3
    k_main: float = 3.0
    k_sensitivity: tuple[float, ...] = (2.5, 3.5)
    noise_floor: float | None = None  # = S1-vs-Landsat water MAE (read at run time)
    pelt_min_size: int = 6
    pen_main: float = 2.0  # x sigma^2 ln(n)
    pen_sensitivity: tuple[float, ...] = (1.0, 4.0)
    state_min_years: int = 2
    agree_window_months: int = 6
    min_methods: int = 2
    hit_window_months: int = 3
    period_high_years: int = 2
    period_high_agree: float = 0.75
    period_moderate_agree: float = 0.5


# ---------------------------------------------------------------- methods
def harmonic_design(t: np.ndarray) -> np.ndarray:
    """Columns: 1, cos, sin of the annual cycle (t in months)."""
    w = 2 * np.pi * t / 12
    return np.column_stack([np.ones_like(t, dtype=float), np.cos(w), np.sin(w)])


def method_a(y: np.ndarray, k: float, cfg: Config) -> list[int]:
    """Harmonic model breaks: indices of the first of `consecutive` exceeding months."""
    breaks, start, n = [], 0, len(y)
    t = np.arange(n, dtype=float)
    while start + cfg.fit_months < n:
        fit = slice(start, start + cfg.fit_months)
        coef, *_ = np.linalg.lstsq(harmonic_design(t[fit]), y[fit], rcond=None)
        rmse = max(float(np.sqrt(np.mean((y[fit] - harmonic_design(t[fit]) @ coef) ** 2))), cfg.noise_floor)
        resid = y[start + cfg.fit_months:] - harmonic_design(t[start + cfg.fit_months:]) @ coef
        exceed = np.abs(resid) > k * rmse
        run = np.convolve(exceed.astype(int), np.ones(cfg.consecutive, dtype=int), "valid")
        hits = np.flatnonzero(run == cfg.consecutive)
        if not len(hits):
            break
        brk = start + cfg.fit_months + int(hits[0])
        breaks.append(brk)
        start = brk
    return breaks


def deseasonalise(y: np.ndarray, months: np.ndarray) -> np.ndarray:
    """Remove the lake's mean annual cycle (calendar-month means)."""
    clim = pd.Series(y).groupby(months).transform("mean").to_numpy()
    return y - clim


def method_b(y: np.ndarray, months: np.ndarray, pen_mult: float, cfg: Config) -> list[int]:
    """PELT mean-shift breaks on the deseasonalised series; indices of first month of each new segment."""
    x = deseasonalise(y, months)
    sigma = max(float(np.median(np.abs(np.diff(x) - np.median(np.diff(x)))) / 0.6745 / np.sqrt(2)), cfg.noise_floor)
    pen = pen_mult * sigma ** 2 * np.log(len(x))
    bkps = rpt.Pelt(model="l2", min_size=cfg.pelt_min_size, jump=1).fit(x.reshape(-1, 1)).predict(pen=pen)
    return [b for b in bkps[:-1]]


def method_c(years: pd.DataFrame, cfg: Config) -> list[dict]:
    """State switches from yearly rule classes (runs of >= state_min_years)."""
    y = years.dropna(subset=["rule_class"]).sort_values("year")
    if y.empty:
        return []
    runs, cur = [], [y.iloc[0]]
    for _, r in y.iloc[1:].iterrows():
        if r["rule_class"] == cur[-1]["rule_class"] and r["year"] == cur[-1]["year"] + 1:
            cur.append(r)
        else:
            runs.append(cur)
            cur = [r]
    runs.append(cur)
    states = [(run[0]["year"], run[-1]["year"], run[0]["rule_class"]) for run in runs if len(run) >= cfg.state_min_years]
    out = []
    for (s0, e0, c0), (s1, e1, c1) in zip(states, states[1:]):
        if c0 != c1:
            out.append({"date": pd.Period(f"{int(s1) - 1}-09", "M"), "from": c0, "to": c1,
                        "last_old_dry_season": int(e0), "first_new_dry_season": int(s1)})
    return out


# ---------------------------------------------------------------- agreement, periods
def agree(dets: list[tuple[str, pd.Period]], cfg: Config) -> list[dict]:
    """Group detections within agree_window_months; keep groups with >= min_methods distinct methods."""
    dets = sorted(dets, key=lambda d: d[1])
    used, events = set(), []
    for i, (m, d) in enumerate(dets):
        if i in used:
            continue
        group = [(j, mj, dj) for j, (mj, dj) in enumerate(dets)
                 if j not in used and 0 <= (dj - d).n <= cfg.agree_window_months]
        methods = sorted({mj for _, mj, _ in group})
        if len(methods) >= cfg.min_methods:
            used.update(j for j, _, _ in group)
            ords = sorted(dj.ordinal for _, _, dj in group)
            events.append({"date": MONTH_ZERO + ords[len(ords) // 2],  # median detection month
                           "methods": ",".join(methods),
                           "dates_by_method": "; ".join(f"{mj}:{dj}" for _, mj, dj in group)})
    return events


def classify_period(yearly: pd.DataFrame, start: pd.Period, end: pd.Period, cfg: Config) -> tuple[str | None, str, int]:
    """Rule class of a period from the medians of its usable dry seasons; confidence and n years."""
    rows = yearly[(yearly["usable"]) & yearly["year"].apply(
        lambda y: start <= pd.Period(f"{y}-03", "M") <= end)]
    if rows.empty:
        return None, "no dry season in period", 0
    cls = classify.rule_class(rows["water_frac"].median(), rows["wet_green_frac"].median(), classify.Config())
    share = float((rows["rule_class"] == cls).mean())
    n = len(rows)
    if n >= cfg.period_high_years and share >= cfg.period_high_agree:
        conf = "high"
    elif share >= cfg.period_moderate_agree:
        conf = "moderate"
    else:
        conf = "low"
    return cls, conf, n


# ---------------------------------------------------------------- validation
def validate(dets: dict[str, dict[str, list[pd.Period]]], events: list[dict], lake_years: dict[str, float],
             cfg: Config) -> pd.DataFrame:
    """Hits/misses for documented events and false-alarm rate in lakes without events, per method setting."""
    rows = []
    documented = {e["lake_id"] for e in events}
    for setting, by_lake in dets.items():
        rec = {"method_setting": setting}
        hits = 0
        for e in events:
            ds = by_lake.get(e["lake_id"], [])
            off = [(d - e["date"]).n for d in ds]
            best = min(off, key=abs) if off else None
            hit = best is not None and abs(best) <= cfg.hit_window_months
            hits += hit
            rec[e["label"]] = ("HIT" if hit else "miss") + (f" ({best:+d} mo)" if best is not None else " (no break)")
        rec["hits"] = f"{hits}/{len(events)}"
        no_event = [lid for lid in lake_years if lid not in documented]
        n_breaks = sum(len(by_lake.get(lid, [])) for lid in no_event)
        rec["breaks_in_lakes_without_events"] = n_breaks
        rec["false_alarm_rate_per_lake_year"] = round(n_breaks / sum(lake_years[l] for l in no_event), 4)
        rec["lakes_without_events_with_any_break"] = sum(1 for l in no_event if by_lake.get(l))
        rec["jakkur_breaks"] = ", ".join(str(d) for d in by_lake.get("L006", [])) or "none"
        rows.append(rec)
    return pd.DataFrame(rows)


def independent_test(dets: dict[str, dict[str, list[pd.Period]]], lakes: pd.DataFrame) -> pd.DataFrame:
    """Score every method setting on data/documented_events.csv (never used to design the methods).

    Month precision: the stated month, hit within 3 months; quarter: the stated month, within 6;
    year: July of the year, within 12.
    """
    ev = pd.read_csv(DOCUMENTED_EVENTS_CSV, dtype=str, keep_default_na=False)
    name_to_id = lakes.dropna(subset=["name"]).drop_duplicates("name").set_index("name")["lake_id"]
    rows = []
    for _, e in ev.iterrows():
        lid = name_to_id.get(e["lake_name"])
        if lid is None:
            continue
        prec = e["date_precision"]
        date = pd.Period(f"{e['date']}-07" if prec == "year" else e["date"], "M")
        window = HIT_WINDOW_BY_PRECISION[prec]
        for setting, by_lake in dets.items():
            lags = [(d - date).n for d in by_lake.get(lid, [])]
            best = min(lags, key=abs) if lags else None
            rows.append({"lake_id": lid, "lake_name": e["lake_name"], "event": e["event"], "date": e["date"],
                         "precision": prec, "window_months": window, "date_note": e["date_note"],
                         "method_setting": setting, "nearest_lag_months": best,
                         "detected": best is not None and abs(best) <= window})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- plots
def plot_lakes(series: pd.DataFrame, dets_main: dict, agreed: pd.DataFrame, periods: pd.DataFrame,
               interventions: pd.DataFrame, names: dict) -> None:
    """Selected lakes: S1 water, method breaks, agreed switches, documented events, period classes."""
    fig, axes = plt.subplots(4, 2, figsize=(14, 12), sharex=True)
    end_all = series["date"].max() + pd.offsets.MonthBegin(1)
    for ax, (lid, label) in zip(axes.ravel(), PLOT_LAKES.items()):
        s = series[series["lake_id"] == lid]
        for _, iv in interventions[interventions["lake_id"] == lid].iterrows():
            ax.axvspan(iv["start"], iv["end"] if pd.notna(iv["end"]) else end_all, color="#9a9a9a", alpha=0.25, lw=0)
        for _, p in periods[periods["lake_id"] == lid].iterrows():
            color = classify.CLASS_COLORS.get(p["class"], "#dddddd")
            ax.axvspan(p["start"].to_timestamp(), (p["end"] + 1).to_timestamp(), ymin=0, ymax=0.05, color=color, lw=0)
        ax.plot(s["date"], s["s1_water_frac"], color="#333333", lw=1.2)
        for m, (color, marker) in METHOD_STYLE.items():
            ds = dets_main[m].get(lid, [])
            ax.scatter([d.to_timestamp() for d in ds], [1.0] * len(ds), color=color, marker=marker, s=40, zorder=4,
                       clip_on=False)
        for _, ev in agreed[agreed["lake_id"] == lid].iterrows():
            ax.axvline(ev["date"].to_timestamp(), color="#222222", lw=1.6, ls="--")
        ax.set_ylim(0, 1.05)
        ax.set_title(f"{label} ({lid}): {names.get(lid, '')}", fontsize=9, loc="left")
        ax.set_ylabel("S1 water")
        ax.spines[["top", "right"]].set_visible(False)
        ax.xaxis.set_major_locator(mdates.YearLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    handles = [Line2D([], [], color="#333333", lw=1.2, label="S1 water fraction (monthly)")]
    handles += [Line2D([], [], color=c, marker=mk, ls="", label=f"Method {m} break") for m, (c, mk) in METHOD_STYLE.items()]
    handles += [Line2D([], [], color="#222222", ls="--", label="Agreed switch (>= 2 methods)"),
                Patch(color="#9a9a9a", alpha=0.25, label="Documented intervention")]
    handles += [Patch(color=c, label=f"Period class: {k}") for k, c in classify.CLASS_COLORS.items()]
    fig.legend(handles=handles, loc="upper center", ncol=4, fontsize=8, frameon=False, bbox_to_anchor=(0.5, 0.965))
    fig.suptitle("Switch detection on selected lakes (main settings: A k = 3, B penalty 2 sigma^2 ln n, C 2-year states)",
                 fontsize=11, y=0.998)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(OUT / "switches_selected_lakes.png", dpi=170)
    plt.close(fig)


def plot_timeline(periods: pd.DataFrame, agreed: pd.DataFrame) -> None:
    """All lakes: period classes as bars, agreed switches as ticks; lakes with switches first."""
    first = agreed.groupby("lake_id")["date"].min()
    lakes = sorted(periods["lake_id"].unique(), key=lambda l: (l not in first.index, first.get(l, pd.Period("2100-01", "M")), l))
    fig, ax = plt.subplots(figsize=(11, max(6, 0.11 * len(lakes) + 1.5)))
    for i, lid in enumerate(lakes):
        for _, p in periods[periods["lake_id"] == lid].iterrows():
            ax.barh(i, (p["end"] - p["start"]).n + 1, left=p["start"].ordinal, height=0.8,
                    color=classify.CLASS_COLORS.get(p["class"], "#dddddd"), edgecolor="white", linewidth=0.3)
        for _, ev in agreed[agreed["lake_id"] == lid].iterrows():
            ax.plot([ev["date"].ordinal] * 2, [i - 0.45, i + 0.45], color="#222222", lw=1.2)
    years = range(2017, 2027)
    ax.set_xticks([pd.Period(f"{y}-01", "M").ordinal for y in years], [str(y) for y in years])
    ax.set_yticks(range(len(lakes)), lakes, fontsize=5)
    ax.invert_yaxis()
    ax.set_xlabel("Month")
    n_sw = agreed["lake_id"].nunique()
    ax.set_title(f"Lake periods by rule class and agreed switches (black ticks); {n_sw} of {len(lakes)} lakes switch",
                 fontsize=10)
    ax.legend(handles=[Patch(color=c, label=k) for k, c in classify.CLASS_COLORS.items()]
              + [Patch(color="#dddddd", label="period without a dry season")],
              loc="lower left", fontsize=7, frameon=True)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "switch_timeline_all_lakes.png", dpi=170)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main(cfg: Config) -> None:
    """Detect, agree, validate, split into periods, plot, write web outputs."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    if cfg.noise_floor is None:
        cfg.noise_floor = float(json.loads(SENSOR_DIAG_JSON.read_text(encoding="utf-8"))
                                ["three_way_jan_apr"]["s1_vs_our_landsat"]["mae"])
    excluded = excluded_lakes()
    series = pd.read_csv(SERIES_CSV)
    series = series[~series["lake_id"].isin(excluded)].sort_values(["lake_id", "month"])
    series["period"] = pd.PeriodIndex(series["month"], freq="M")
    series["date"] = series["period"].dt.to_timestamp()
    names = series.groupby("lake_id")["name"].first().fillna("").to_dict()
    yearly = pd.read_csv(LS_YEARLY_CSV)
    yearly = yearly[~yearly["lake_id"].isin(excluded)].copy()
    yearly["rule_class"] = [classify.rule_class(w, g, classify.Config()) if u else None
                            for w, g, u in zip(yearly["water_frac"], yearly["wet_green_frac"], yearly["usable"])]
    lakes = sorted(series["lake_id"].unique())
    log.info("Lakes: %d (excluded %s); noise floor %.3f", len(lakes), sorted(excluded), cfg.noise_floor)

    settings = {f"A k={k}": ("A", k) for k in (cfg.k_main, *cfg.k_sensitivity)}
    settings.update({f"B pen={p}x": ("B", p) for p in (cfg.pen_main, *cfg.pen_sensitivity)})
    settings["C states"] = ("C", None)
    dets = {s: {} for s in settings}
    c_detail = {}
    for lid in lakes:
        s = series[series["lake_id"] == lid]
        y, per, cal = s["s1_water_frac"].to_numpy(float), s["period"].to_numpy(), s["period"].dt.month.to_numpy()
        for name, (m, par) in settings.items():
            if m == "A":
                dets[name][lid] = [per[i] for i in method_a(y, par, cfg)]
            elif m == "B":
                dets[name][lid] = [per[i] for i in method_b(y, cal, par, cfg)]
        c_detail[lid] = method_c(yearly[yearly["lake_id"] == lid], cfg)
        dets["C states"][lid] = [e["date"] for e in c_detail[lid]]
    main = {"A": dets[f"A k={cfg.k_main}"], "B": dets[f"B pen={cfg.pen_main}x"], "C": dets["C states"]}

    # Agreed switches.
    agreed_rows = []
    for lid in lakes:
        flat = [(m, d) for m, by in main.items() for d in by.get(lid, [])]
        for ev in agree(flat, cfg):
            agreed_rows.append({"lake_id": lid, **ev})
    agreed = pd.DataFrame(agreed_rows, columns=["lake_id", "date", "methods", "dates_by_method"])
    dets["Agreed (>=2 of 3, main)"] = {lid: list(agreed.loc[agreed["lake_id"] == lid, "date"]) for lid in lakes}
    # POST-HOC sensitivity checks (requested after seeing the declared results; evaluation only,
    # they do not change lake_periods.csv, switch_events.csv or the web outputs).
    wide = Config(**{**asdict(cfg), "agree_window_months": POSTHOC_WINDOW_MONTHS})
    dets[f"POST-HOC agreed, {POSTHOC_WINDOW_MONTHS}-mo window"] = {
        lid: [e["date"] for e in agree([(m, d) for m, by in main.items() for d in by.get(lid, [])], wide)]
        for lid in lakes}
    dets[f"POST-HOC B dates, A or C within {POSTHOC_WINDOW_MONTHS} mo"] = {
        lid: [b for b in main["B"].get(lid, [])
              if any(abs((b - o).n) <= POSTHOC_WINDOW_MONTHS for m in ("A", "C") for o in main[m].get(lid, []))]
        for lid in lakes}

    # Validation against documented events.
    iv = load_interventions(series[["lake_id", "name"]].drop_duplicates())
    events = []
    for _, r in iv.iterrows():
        nm = names.get(r["lake_id"], r["lake_id"]).replace(" Lake", "")
        events.append({"lake_id": r["lake_id"], "date": pd.Period(r["start"], "M"), "label": f"{nm} drained {r['start']:%Y-%m}"})
        if pd.notna(r["end"]):
            events.append({"lake_id": r["lake_id"], "date": pd.Period(r["end"], "M"), "label": f"{nm} refilled {r['end']:%Y-%m}"})
    lake_years = {lid: len(series[series["lake_id"] == lid]) / 12 for lid in lakes}
    table = validate(dets, events, lake_years, cfg)
    table.to_csv(OUT / "method_validation.csv", index=False)
    independent = independent_test(dets, series[["lake_id", "name"]].drop_duplicates())
    independent.to_csv(OUT / "independent_test.csv", index=False)

    # Periods and switch events.
    period_rows, event_rows = [], []
    for lid in lakes:
        s = series[series["lake_id"] == lid]
        cuts = sorted(agreed.loc[agreed["lake_id"] == lid, "date"])
        bounds = [s["period"].min(), *cuts, s["period"].max() + 1]
        lake_periods = []
        for a, b in zip(bounds, bounds[1:]):
            cls, conf, n = classify_period(yearly[yearly["lake_id"] == lid], a, b - 1, cfg)
            mean_w = float(s[(s["period"] >= a) & (s["period"] < b)]["s1_water_frac"].mean())
            ivp = iv[iv["lake_id"] == lid]
            overlaps = any((pd.Period(r["start"], "M") <= b - 1) and
                           (pd.isna(r["end"]) or pd.Period(r["end"], "M") >= a) for _, r in ivp.iterrows())
            lake_periods.append({"lake_id": lid, "name": names.get(lid), "start": a, "end": b - 1, "class": cls,
                                 "confidence": conf, "n_dry_seasons": n, "mean_s1_water": round(mean_w, 3),
                                 "overlaps_documented_intervention": overlaps})
        period_rows += lake_periods
        for k, cut in enumerate(cuts):
            before, after = lake_periods[k], lake_periods[k + 1]
            w_before = s[(s["period"] >= cut - 12) & (s["period"] < cut)]["s1_water_frac"].mean()
            w_after = s[(s["period"] >= cut) & (s["period"] < cut + 12)]["s1_water_frac"].mean()
            ev = agreed[(agreed["lake_id"] == lid) & (agreed["date"] == cut)].iloc[0]
            event_rows.append({"lake_id": lid, "name": names.get(lid), "date": cut, "from_class": before["class"],
                               "to_class": after["class"], "class_changed": before["class"] != after["class"],
                               "methods_agreeing": ev["methods"], "dates_by_method": ev["dates_by_method"],
                               "s1_water_12mo_before": round(float(w_before), 3),
                               "s1_water_12mo_after": round(float(w_after), 3),
                               "delta_s1_water": round(float(w_after - w_before), 3),
                               "documented_event_within_3mo": any(e["lake_id"] == lid and abs((cut - e["date"]).n) <= 3
                                                                  for e in events)})
    periods = pd.DataFrame(period_rows)
    switch_events = pd.DataFrame(event_rows)
    periods.assign(start=periods["start"].astype(str), end=periods["end"].astype(str)).to_csv(
        OUT / "lake_periods.csv", index=False)
    if len(switch_events):
        switch_events.assign(date=switch_events["date"].astype(str)).to_csv(OUT / "switch_events.csv", index=False)
    pd.DataFrame([{"setting": s, "lake_id": lid, "date": str(d)} for s, by in dets.items() for lid, ds in by.items()
                  for d in ds]).to_csv(OUT / "all_detections.csv", index=False)

    iv_plot = iv.copy()
    plot_lakes(series, main, agreed, periods, iv_plot, names)
    plot_timeline(periods, agreed)

    # Web outputs: period history and current class per lake.
    current = periods.sort_values("end").groupby("lake_id").last()
    web = {"description": "Per-lake periods between agreed switches (>= 2 of 3 methods), classified with the "
                          "dry-season rule; see outputs/switches/switch_provenance.json", "lakes": {}}
    for lid in lakes:
        p = periods[periods["lake_id"] == lid]
        e = switch_events[switch_events["lake_id"] == lid] if len(switch_events) else pd.DataFrame()
        web["lakes"][lid] = {
            "current_class": current.loc[lid, "class"], "current_class_confidence": current.loc[lid, "confidence"],
            "periods": [{"start": str(r["start"]), "end": str(r["end"]), "class": r["class"],
                         "confidence": r["confidence"], "mean_s1_water": r["mean_s1_water"],
                         "intervention": bool(r["overlaps_documented_intervention"])} for _, r in p.iterrows()],
            "switches": [{"date": str(r["date"]), "from": r["from_class"], "to": r["to_class"],
                          "methods": r["methods_agreeing"]} for _, r in e.iterrows()],
        }
    WEB.mkdir(parents=True, exist_ok=True)
    (WEB / "lake_periods.json").write_text(json.dumps(web, separators=(",", ":"), default=str), encoding="utf-8")
    geo = gpd.read_file(WEB / "lakes.geojson")
    geo["current_class"] = geo["lake_id"].map(current["class"])
    geo["current_class_confidence"] = geo["lake_id"].map(current["confidence"])
    geo["n_switches"] = geo["lake_id"].map(switch_events.groupby("lake_id").size() if len(switch_events) else {}).fillna(0).astype(int)
    geo.loc[geo["lake_id"].isin(excluded), ["current_class", "current_class_confidence"]] = ["not a lake (excluded)", "excluded"]
    geo.to_file(WEB / "lakes.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)

    prov = {"script": "scripts/06_switch_detection.py", "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "config": asdict(cfg), "lakes": len(lakes), "excluded": sorted(excluded),
            "series": "S1 water fraction 2017-01..2026-10 (descending pass); Landsat 8/9 Jan-Apr yearly shares",
            "documented_events": [{**e, "date": str(e["date"])} for e in events],
            "impostors": "S1B lost Dec 2021 (fewer scenes per month from 2022); S1C from 2025; not corrected",
            "kspcb_used": False,
            "n_lakes_with_agreed_switch": int(agreed["lake_id"].nunique()), "n_agreed_switches": len(agreed)}
    (OUT / "switch_provenance.json").write_text(json.dumps(prov, indent=2, default=str), encoding="utf-8")

    with pd.option_context("display.width", 250, "display.max_columns", 20, "display.max_colwidth", 40):
        print("\nMETHOD VALIDATION:\n", table.to_string(index=False))
        print(f"\nLakes with agreed switches: {agreed['lake_id'].nunique()} of {len(lakes)}; events: {len(agreed)}")
        if len(switch_events):
            top = switch_events.reindex(switch_events["delta_s1_water"].abs().sort_values(ascending=False).index).head(10)
            print("\nTOP 10 by |change in S1 water|:\n",
                  top[["lake_id", "name", "date", "from_class", "to_class", "methods_agreeing", "s1_water_12mo_before",
                       "s1_water_12mo_after", "documented_event_within_3mo"]].to_string(index=False))
        print("\nCurrent class counts:", current["class"].value_counts(dropna=False).to_dict())


if __name__ == "__main__":
    main(Config())
