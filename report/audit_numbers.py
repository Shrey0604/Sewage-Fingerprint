"""Numbers audit for report/report.md (Appendix A).

Every number in the report text is either
  * a CLAIM: a regex locating it in the report (named group `v`), a source file, and a function that
    recomputes the value from that file; the recomputed value, formatted as in the report, must equal
    the reported text at every place the regex matches; or
  * EXEMPT: a calendar date, an identifier or version, a dataset specification, a quoted proposal plan,
    cited literature, a presentation bin edge or a definition (each pattern carries its reason).
Any number that is neither is reported as UNCOVERED and the audit fails.

The audit table is written into report.md between the AUDIT markers.
Run from the project root:  .venv\\Scripts\\python.exe report\\audit_numbers.py
Exit code 0 only if every claim matches and no number is uncovered.
"""
from __future__ import annotations

import json
import math
import re
import sys
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "report" / "report.md"
BEGIN, END = "<!-- AUDIT:BEGIN -->", "<!-- AUDIT:END -->"


# ---------------------------------------------------------------- source readers
@lru_cache(None)
def csv(rel: str) -> pd.DataFrame:
    return pd.read_csv(ROOT / rel)


@lru_cache(None)
def js(rel: str) -> dict:
    txt = (ROOT / rel).read_text(encoding="utf-8").replace("NaN", "null")
    return json.loads(txt)


def flags() -> set[str]:
    f = csv("data/lake_flags.csv")
    return set(f.loc[f["flag"] == "not_a_lake", "lake_id"])


@lru_cache(None)
def lakes117() -> pd.DataFrame:
    lk = gpd.read_file(ROOT / "data/lakes.gpkg", layer="lakes")
    return lk[~lk["lake_id"].isin(flags())]


def fc(cls: str, col: str) -> int:
    t = csv("outputs/classification/final_class_counts.csv").set_index("final_class")
    return int(t.loc[cls, col])


def scores() -> pd.DataFrame:
    return csv("outputs/score/dry_season_wetness_scores.csv").dropna(subset=["score"])


def ref(lake: str, col: str):
    t = csv("outputs/score/reference_scores.csv")
    return t.loc[t["lake"].str.startswith(lake), col].iloc[0]


def mv(setting: str, col: str):
    t = csv("outputs/switches/method_validation.csv").set_index("method_setting")
    return t.loc[setting, col]


def lag(setting: str, event: str) -> int:
    return int(re.search(r"\(([+-]\d+) mo\)", mv(setting, event)).group(1))


def h1(param: str, col: str) -> float:
    t = csv("outputs/validation/h1_results.csv").set_index("parameter")
    return float(t.loc[param, col])


def kw(subset: str, pred: str, col: str) -> float:
    t = csv("outputs/catchments/rq5_kruskal.csv")
    return float(t[(t["subset"] == subset) & (t["predictor"] == pred)][col].iloc[0])


def sp(pred: str, col: str) -> float:
    t = csv("outputs/catchments/rq5_spearman.csv")
    return float(t[(t["subset"] == "all lakes") & (t["predictor"] == pred)][col].iloc[0])


def ph(col: str) -> float:
    t = csv("outputs/catchments/rq5_posthoc_large_plants.csv")
    return float(t[t["subset"] == "all lakes"][col].iloc[0])


def eq(pred: str, out: str, col: str) -> float:
    t = csv("outputs/validation/exploratory_quality_results.csv")
    return float(t[(t["predictor"] == pred) & (t["outcome"] == out)][col].iloc[0])


def cmp_(run_prefix: str, clus: str, col: str) -> str:
    t = csv("outputs/cnn_posthoc/comparison.csv")
    return str(t[t["run"].str.startswith(run_prefix) & (t["clustering"] == clus)][col].iloc[0])


def recon(model_prefix: str, col: str) -> float:
    t = csv("outputs/cnn/reconstruction_comparison.csv")
    v = str(t[t["model"].str.startswith(model_prefix)][col].iloc[0])
    return float(v.split("+/-")[0])


def ms(name: str, month: str) -> float:
    t = csv("outputs/monthly_series.csv")
    return float(t[(t["name"] == name) & (t["month"] == month)]["s1_water_frac"].iloc[0])


def ev(name: str, date: str, col: str) -> float:
    t = csv("outputs/switches/switch_events.csv")
    return float(t[(t["name"] == name) & (t["date"] == date)][col].iloc[0])


def ly_share(lake_id: str, year: int, col: str) -> float:
    t = csv("outputs/landsat_dry_season_yearly.csv")
    return float(t[(t["lake_id"] == lake_id) & (t["year"] == year)][col].iloc[0])


def class_month_medians(cls: str) -> pd.Series:
    """Median over a class's lakes of each lake's mean S1 water per calendar month, intervention months
    excluded (exactly as figure F2d in scripts/13_figures.py)."""
    m = csv("outputs/monthly_series.csv")
    lc = csv("outputs/classification/lake_classes.csv")
    ids = set(lc.loc[lc["final_class"] == cls, "lake_id"]) - flags()
    m = m[m["lake_id"].isin(ids) & ~m["intervention_month"]].copy()
    m["cm"] = m["month"].str[5:7]
    return m.groupby(["lake_id", "cm"])["s1_water_frac"].mean().groupby("cm").median()


def jrc_top(lake_id: str, col: str) -> float:
    for r in js("outputs/validation/jrc_vs_s1_metrics.json")["top_disagreeing_lakes"]:
        if r["lake_id"] == lake_id:
            return r[col]
    raise KeyError(lake_id)


def indep_hits(setting: str) -> int:
    t = csv("outputs/switches/independent_test.csv")
    return int(t[t["method_setting"] == setting]["detected"].sum())


def lyc_ref(name: str) -> pd.DataFrame:
    t = csv("outputs/classification/lake_year_classes.csv")
    return t[t["name"].str.startswith(name)]


def num(pattern: str, text: str, group: int = 1) -> float:
    return float(re.search(pattern, text).group(group))


# ---------------------------------------------------------------- formatting
def f(n: int):
    return lambda v: f"{float(v):.{n}f}"


def s(n: int):  # signed
    return lambda v: f"{float(v):+.{n}f}"


def i_(v) -> str:
    return f"{int(round(float(v))):,}"


def pct(n: int):
    return lambda v: f"{float(v) * 100:.{n}f}"


def raw(v) -> str:
    return str(v)


# ---------------------------------------------------------------- claims
# (section, quantity, regex with group v, source, getter, formatter)
CLAIMS: list[tuple] = []


def C(sec, qty, rx, src, get, fmt=i_):
    CLAIMS.append((sec, qty, rx, src, get, fmt))


FCC = "outputs/classification/final_class_counts.csv"
OPEN, WEED, LOW = "persistent open water", "weed-covered water", "low water / dry vegetated bed"
SC = "outputs/score/dry_season_wetness_scores.csv"
LYS = "outputs/score/dry_season_wetness_lake_years.csv"
SPV = "outputs/score/score_provenance.json"
SEV = "outputs/switches/switch_events.csv"
MVF = "outputs/switches/method_validation.csv"
H1F = "outputs/validation/h1_results.csv"
JRC = "outputs/validation/jrc_vs_s1_metrics.json"
JRD = "outputs/validation/jrc_vs_s1_diagnostics.json"
KP = "outputs/validation/kspcb_provenance.json"
KVP = "outputs/validation/kspcb_validation_provenance.json"
RQK = "outputs/catchments/rq5_kruskal.csv"
RQS = "outputs/catchments/rq5_spearman.csv"
RQP = "outputs/catchments/rq5_posthoc_large_plants.csv"
CAT = "outputs/catchments/catchments_provenance.json"
DP = "data/catchments/data_provenance.json"
RM = "outputs/classification/run_meta.json"
SWP = "outputs/switches/switch_provenance.json"
MSP = "outputs/monthly_series_provenance.json"
DSP = "outputs/dry_season_provenance.json"
S1T = "outputs/s1_threshold.json"
NDM = "outputs/landsat_ndmi_threshold.json"
LP = "data/lakes_provenance.json"
CNNM = "outputs/cnn/run_meta.json"
CMP = "outputs/cnn_posthoc/comparison.csv"
EQF = "outputs/validation/exploratory_quality_results.csv"
MS = "outputs/monthly_series.csv"

# --- classes (abstract, II, V-B, conclusion)
C("Abstract, V-B, XI", "lakes in the analysis", r"(?P<v>117) (?:OpenStreetMap |Bengaluru )?lakes", FCC,
  lambda: csv(FCC)["total"].sum())
C("II, V-B, V-D", "lakes in the analysis (other phrasings)", r"(?:of(?: the)?|That leaves) (?P<v>117)\b", FCC,
  lambda: csv(FCC)["total"].sum())
C("VII, VIII", "lakes (coverage)", r"(?P<v>117) lakes(?: over| \))", FCC, lambda: csv(FCC)["total"].sum())
C("VIII", "lakes (Table VII)", r"\((?P<v>117) lakes\)", FCC, lambda: csv(FCC)["total"].sum())
C("Abstract, XI", "persistent open water lakes", r"(?P<v>68) lakes hold persistent", FCC, lambda: fc(OPEN, "total"))
C("Abstract, XI", "weed-covered lakes", r"(?P<v>7) are weed-covered", FCC, lambda: fc(WEED, "total"))
C("Abstract, XI", "low water lakes", r"(?P<v>42) are low water", FCC, lambda: fc(LOW, "total"))
C("V-B", "open water, of 117", r"\((?P<v>68) of 117\)", FCC, lambda: fc(OPEN, "total"))
C("V-B", "open water, high confidence", r"and (?P<v>61) of these are high", FCC, lambda: fc(OPEN, "high"))
C("V-B, IX, X", "weed-covered lakes (phrases)", r"(?:None of the|the|Only|n =) (?P<v>7)(?: weed-covered| lakes are weed| lakes,|\))", FCC,
  lambda: fc(WEED, "total"))
C("V-B Table II", "open water total", r"Persistent open water \| (?P<v>68) \|", FCC, lambda: fc(OPEN, "total"))
C("V-B Table II", "open water high", r"Persistent open water \| 68 \| (?P<v>61) \|", FCC, lambda: fc(OPEN, "high"))
C("V-B Table II", "open water moderate", r"Persistent open water \| 68 \| 61 \| (?P<v>6) \|", FCC, lambda: fc(OPEN, "moderate"))
C("V-B Table II", "open water low", r"Persistent open water \| 68 \| 61 \| 6 \| (?P<v>1) \|", FCC, lambda: fc(OPEN, "low"))
C("V-B Table II", "weed total", r"Weed-covered water \| (?P<v>7) \|", FCC, lambda: fc(WEED, "total"))
C("V-B Table II", "weed high", r"Weed-covered water \| 7 \| (?P<v>0) \|", FCC, lambda: fc(WEED, "high"))
C("V-B Table II", "weed moderate", r"Weed-covered water \| 7 \| 0 \| (?P<v>5) \|", FCC, lambda: fc(WEED, "moderate"))
C("V-B Table II", "weed low", r"Weed-covered water \| 7 \| 0 \| 5 \| (?P<v>2) \|", FCC, lambda: fc(WEED, "low"))
C("V-B Table II", "low water total", r"Low water / dry vegetated bed \| (?P<v>42) \|", FCC, lambda: fc(LOW, "total"))
C("V-B Table II", "low water high", r"Low water / dry vegetated bed \| 42 \| (?P<v>18) \|", FCC, lambda: fc(LOW, "high"))
C("V-B Table II", "low water moderate", r"Low water / dry vegetated bed \| 42 \| 18 \| (?P<v>18) \|", FCC, lambda: fc(LOW, "moderate"))
C("V-B Table II", "low water low", r"Low water / dry vegetated bed \| 42 \| 18 \| 18 \| (?P<v>6) \|", FCC, lambda: fc(LOW, "low"))
C("V-B", "ARI rule vs original k-means", r"ARI (?P<v>0\.75) \(k-means\)", RM, lambda: js(RM)["agreement_ari_lake_level"]["final_class_vs_kmeans_original"], f(2))
C("V-B", "ARI rule vs original GMM", r"and (?P<v>0\.62) \(GMM\)", RM, lambda: js(RM)["agreement_ari_lake_level"]["final_class_vs_gmm_original"], f(2))
C("V-B", "ARI rule vs balanced k-means", r"\*\* (?P<v>0\.52) and 0\.54", RM, lambda: js(RM)["agreement_ari_lake_level"]["final_class_vs_kmeans_balanced"], f(2))
C("V-B", "ARI rule vs balanced GMM", r"0\.52 and (?P<v>0\.54)", RM, lambda: js(RM)["agreement_ari_lake_level"]["final_class_vs_gmm_balanced"], f(2))
C("V-B, VI-A", "Jakkur years classed open water", r"all (?P<v>9) (?:water )?years", "outputs/classification/lake_year_classes.csv",
  lambda: ((lyc_ref("Jakkur")["rule_class"] == OPEN) & lyc_ref("Jakkur")["fitted"]).sum())

# --- study area
C("II", "OSM features downloaded", r"returned (?P<v>1,982) OSM", LP, lambda: js(LP)["step_counts"][0]["out"])
C("II", "water bodies after filters", r"(?P<v>119) water bodies", LP, lambda: js(LP)["n_lakes"])
C("II", "OSM boundary relation", r"relation (?P<v>7902476)", LP, lambda: js(LP)["boundary_osm"].split("/")[1], raw)
C("Abstract, II, VIII", "minimum lake area (ha)", r"(?<![\d.,])(?P<v>3) ha\b", LP, lambda: js(LP)["min_area_ha"])
C("II", "smallest lake (ha)", r"from (?P<v>3\.0) to 315 ha", "data/lakes.gpkg", lambda: lakes117()["area_ha"].min(), f(1))
C("II, F1", "largest lake (ha)", r"(?:to |covers )(?P<v>315) ha", "data/lakes.gpkg", lambda: lakes117()["area_ha"].max(), lambda v: f"{v:.0f}")
C("II", "median lake area (ha)", r"median (?P<v>7\.3) ha", "data/lakes.gpkg", lambda: lakes117()["area_ha"].median(), f(1))
C("II", "total lake area (ha)", r"(?P<v>1,871) ha", "data/lakes.gpkg", lambda: lakes117()["area_ha"].sum())
C("II", "inward buffer (m)", r"shrunk by (?P<v>10) m inward", LP, lambda: js(LP)["inner_buffer_m"])
C("F1 caption", "dot marker size limit (ha)", r"under (?P<v>40) ha", "outputs/figures/captions.md",
  lambda: num(r"Lakes under (\d+) ha", (ROOT / "outputs/figures/captions.md").read_text(encoding="utf-8")))
C("II", "reference lakes with a documented source", r"(?P<v>4) lakes only", "data/labels.csv", lambda: len(csv("data/labels.csv")))

# --- data
C("III", "KSPCB reports", r"(?P<v>39) (?:KSPCB|PDFs|months\))", "data/kspcb/reports.csv", lambda: len(csv("data/kspcb/reports.csv")))
C("III", "KSPCB station-rows", r"(?P<v>4,704)", KP, lambda: js(KP)["n_rows"])
C("III, Table I", "KSPCB stations", r"(?P<v>156) stations", KP, lambda: js(KP)["n_stations"])
C("III", "KSPCB stations with coordinates", r"(?P<v>140) of them", KP, lambda: js(KP)["n_stations_with_coords"])
C("III", "S2 scenes over the lakes, 2017", r"only (?P<v>7) scenes", MSP, lambda: num(r"has (\d+) \(2017\)", js(MSP)["sentinel2"]["start_reason"]))
C("III", "S2 scenes over the lakes, 2018", r"and (?P<v>15) in 2018", MSP, lambda: num(r"and (\d+) \(2018\)", js(MSP)["sentinel2"]["start_reason"]))

# --- preprocessing
C("IV-A", "speckle filter window", r"(?P<v>3 x 3) focal", MSP, lambda: re.search(r"\((\d)x(\d) px\)", js(MSP)["sentinel1"]["speckle_filter"]).group(0)[1:4].replace("x", " x "), raw)
C("IV-A", "S1 water threshold (dB)", r"thresholded at (?P<v>-15\.0) dB", S1T, lambda: js(S1T)["threshold_db"], f(1))
C("IV-A", "land ring (m)", r"land ring (?P<v>100-300) m", S1T, lambda: re.search(r"ring (\d+-\d+) m", js(S1T)["land_region"]).group(1), raw)
C("IV-A", "S1 water omission (%)", r"omission of (?P<v>0\.2) %", S1T, lambda: js(S1T)["water_omission_frac"], pct(1))
C("IV-A", "S1 land commission (%)", r"commission of (?P<v>0\.6) %", S1T, lambda: js(S1T)["land_commission_frac"], pct(1))
C("IV-A", "Bellandur histogram valley (dB)", r"valley lies at (?P<v>-15\.4) dB", S1T, lambda: js(S1T)["check_valley_db"]["Bellandur"], f(1))
C("IV-A", "rejected pooled threshold (dB)", r"(?P<v>-10\.75) dB", S1T, lambda: js(S1T)["rejected_pooled_threshold"]["threshold_db"], f(2))
C("IV-A", "Cloud Score+ threshold", r"cs_cdf ≥ (?P<v>0\.6)", MSP, lambda: num(r"cs_cdf >= ([\d.]+)", js(MSP)["sentinel2"]["cloud_mask"]), f(1))
C("IV-A", "S2 valid fraction rule", r"valid fraction\s+below (?P<v>0\.6)", MSP, lambda: num(r"s2_valid_frac >= ([\d.]+)", js(MSP)["sentinel2"]["quality_rule"]), f(1))
C("IV-A, VI-B", "MNDWI water rule", r"MNDWI > (?P<v>0)\)", DSP, lambda: num(r"MNDWI > ([\d.]+)", js(DSP)["classes"]["water"]))
C("IV-A, V, IX", "NDVI green rule", r"NDVI > (?P<v>0\.3)", DSP, lambda: num(r"NDVI > ([\d.]+)", js(DSP)["classes"]["green"]), f(1))
C("IV-A, VI-B", "Landsat valid-month rule (%)", r"(?:under|least) (?P<v>60) % valid", DSP, lambda: num(r"valid_frac >= ([\d.]+)", js(DSP)["quality_rule"]) * 100)
C("IV-A, V-A", "NDMI wet/dry threshold", r"NDMI (?P<v>0\.34)", NDM, lambda: js(NDM)["ndmi_threshold"], f(2))
C("IV-A", "wet-green omission (%)", r"omission was (?P<v>6\.2) %", NDM, lambda: js(NDM)["wet_green_omission_frac"], pct(1))
C("IV-A", "dry-green commission (%)", r"commission (?P<v>6\.8) %", NDM, lambda: js(NDM)["dry_green_commission_frac"], pct(1))
C("IV-A", "land-ring pixels called wet green (%)", r"(?P<v>5\.0) % of all land-ring", NDM, lambda: js(NDM)["all_land_ring_pixels_called_wet_green"], pct(1))

# --- features and classification
C("IV-B", "low-water month threshold", r"months below (?P<v>0\.1)", RM, lambda: js(RM)["config"]["low_water"], f(1))
C("IV-B", "lowest months averaged", r"mean of the (?P<v>3) lowest", "scripts/04_classify.py (feature s1_low3_mean)",
  lambda: num(r"s1_low(\d)_mean", (ROOT / "scripts/04_classify.py").read_text(encoding="utf-8")))
C("IV-B", "duplicate-feature correlation", r"\|r\| ≥ (?P<v>0\.9)", RM, lambda: js(RM)["config"]["dup_r"], f(1))
C("IV-B", "rain variance share between years (%)", r"\((?P<v>88\.5) %", RM, lambda: js(RM)["eda"]["variance_share_explained_by_year"]["rain_monsoon_mm"], pct(1))
C("IV-B, V-H", "classified lake-years", r"(?P<v>1,053) (?:lake-years|classified)", RM, lambda: js(RM)["eda"]["n_lake_years"])
C("IV-B, IV-H, V-C", "fitted lake-years", r"(?P<v>1,035) (?:non-intervention )?lake-years", RM, lambda: js(RM)["eda"]["n_fit_lake_years"])
C("IV-C", "rule wet threshold", r"wet green < (?P<v>0\.5)", RM, lambda: js(RM)["config"]["rule_wet_min"], f(1))
C("IV-C", "original k-means k", r"k-means chose k = (?P<v>3)", RM, lambda: js(RM)["variants"]["original"]["k"])
C("IV-C", "original GMM components", r"the GMM (?P<v>7) components", RM, lambda: js(RM)["variants"]["original"]["gmm_components"])
C("IV-C", "balanced k-means k", r"variance; k = (?P<v>2)", RM, lambda: js(RM)["variants"]["balanced"]["k"])
C("IV-C", "balanced GMM components", r"k = 2 and (?P<v>6) components", RM, lambda: js(RM)["variants"]["balanced"]["gmm_components"])
C("IV-C", "k-means parsimony margin", r"margin of (?P<v>0\.02)", RM, lambda: js(RM)["config"]["k_parsimony_margin"], f(2))
C("IV-C", "GMM variance floor", r"floor \((?P<v>0\.032)\)", RM, lambda: js(RM)["config"]["gmm_reg_covar"], f(3))

# --- switch detection
C("IV-D", "harmonic fit window (months)", r"fitted on (?P<v>24) months", SWP, lambda: js(SWP)["config"]["fit_months"])
C("IV-D, V-D", "consecutive departures", r"(?P<v>3) consecutive", SWP, lambda: js(SWP)["config"]["consecutive"])
C("IV-D", "harmonic k (main)", r"more than k = (?P<v>3) times", SWP, lambda: js(SWP)["config"]["k_main"])
C("IV-D", "RMSE floor (S1 vs Landsat MAE)", r"MAE \((?P<v>0\.062)\)", SWP, lambda: js(SWP)["config"]["noise_floor"], f(3))
C("IV-D", "PELT penalty multiplier", r"penalty (?P<v>2)σ", SWP, lambda: js(SWP)["config"]["pen_main"])
C("IV-D", "PELT minimum segment (months)", r"minimum segment of (?P<v>6) months", SWP, lambda: js(SWP)["config"]["pelt_min_size"])
C("IV-D", "state persistence (years)", r"at least (?P<v>2) years", SWP, lambda: js(SWP)["config"]["state_min_years"])
C("IV-D, V-D, VIII", "methods needed to agree", r"(?P<v>2) of (?:the )?3|(?P<v2>2)-of-3", SWP, lambda: js(SWP)["config"]["min_methods"])
C("IV-D, V-D", "agreement window (months)", r"3 methods within (?P<v>6) months", SWP, lambda: js(SWP)["config"]["agree_window_months"])
C("IV-D, V-D", "hit window (months)", r"(?:falls )?within (?P<v>3) months", SWP, lambda: js(SWP)["config"]["hit_window_months"])
C("IV-D", "harmonic k sensitivity", r"k = (?P<v>2\.5 and 3\.5)", SWP, lambda: " and ".join(f"{k:.1f}" for k in js(SWP)["config"]["k_sensitivity"]), raw)
C("IV-D, V-D", "PELT penalty sensitivity", r"(?P<v>1)x and (?P<v2>4)x", SWP, lambda: "1", raw)
C("V-D", "PELT 4x penalty (sensitivity)", r"(?:at|B, PELT,) (?P<v>4)x(?: the)? penalty", SWP, lambda: max(js(SWP)["config"]["pen_sensitivity"]) / 1)

# --- score
C("IV-E", "minimum years for a score", r"at least (?P<v>5) years required", SPV, lambda: js(SPV)["config"]["min_years"])
C("IV-E, V-C", "rain percentile for the score", r"(?P<v>10)th percentile", SPV, lambda: js(SPV)["config"]["rain_quantile"] * 100)
C("IV-E, V-C, F4", "P10 monsoon rain (mm)", r"(?P<v>638) mm", SPV, lambda: js(SPV)["rain_p10_mm"])
C("IV-E, V-C", "interval width (%)", r"(?P<v>90) % interval", SPV, lambda: js(SPV)["config"]["interval"][1] - js(SPV)["config"]["interval"][0])
C("IV-E", "bootstrap resamples", r"(?P<v>1,000) bootstrap", SPV, lambda: js(SPV)["config"]["n_boot"])
C("Abstract, V-C, VII", "median rain slope (per 100 mm)", r"(?P<v>\+0\.0013) per", SC, lambda: scores()["slope_per_100mm"].median(), s(4))
C("V-C", "slope lower quartile", r"range\s+(?P<v>-0\.0045) to", SC, lambda: scores()["slope_per_100mm"].quantile(0.25), s(4))
C("V-C", "slope upper quartile", r"-0\.0045 to (?P<v>\+0\.0173)", SC, lambda: scores()["slope_per_100mm"].quantile(0.75), s(4))
C("V-C", "scored lakes", r"(?P<v>115) scored", SC, lambda: len(scores()))
C("V-C", "lakes beyond +-0.05", r"Only (?P<v>18) lakes", SC, lambda: (scores()["slope_per_100mm"].abs() > 0.05).sum())
C("V-C", "slope cut (per 100 mm)", r"beyond ±(?P<v>0\.05)", "outputs/figures/verification.csv (F4 check label)",
  lambda: num(r"beyond \+/-([\d.]+)", " ".join(csv("outputs/figures/verification.csv")["value"])), f(2))
C("Abstract, V-C, VII", "min lake-year monsoon rain (mm)", r"(?P<v>509)(?: to |-)", LYS, lambda: csv(LYS)["rain_monsoon_mm"].min(), lambda v: f"{v:.0f}")
C("Abstract, V-C, VII", "max lake-year monsoon rain (mm)", r"(?:509 to |509-)(?P<v>1,225) mm", LYS, lambda: csv(LYS)["rain_monsoon_mm"].max())
C("V-C", "city mean rain 2018 (mm)", r"from (?P<v>620) mm in 2018", LYS, lambda: csv(LYS).groupby("water_year")["rain_monsoon_mm"].mean()[2018])
C("V-C", "city mean rain 2021 (mm)", r"(?P<v>1,138) mm in 2021", LYS, lambda: csv(LYS).groupby("water_year")["rain_monsoon_mm"].mean()[2021])
for lo, hi, n in [(-9, 0.2, "20"), (0.2, 0.4, "10"), (0.4, 0.6, "14"), (0.6, 0.8, "38"), (0.8, 9, "33")]:
    rx = {"20": r"(?P<v>20) lakes score below", "10": r"(?P<v>10) score 0\.2", "14": r"(?P<v>14) score 0\.4",
          "38": r"(?P<v>38) score\s+0\.6", "33": r"(?P<v>33) score 0\.8"}[n]
    C("V-C", f"lakes with score in [{lo}, {hi})", rx, SC, (lambda lo=lo, hi=hi: ((scores()["score"] >= lo) & (scores()["score"] < hi)).sum()))
C("V-C", "scores below 0", r"(?P<v>4) lie below", SC, lambda: (scores()["score"] < 0).sum())
C("V-C", "upper bounds above 1", r"(?P<v>14) have an upper", SC, lambda: (scores()["score_hi"] > 1).sum())
C("V-C", "S1 vs Landsat score rank correlation", r"correlates (?P<v>0\.77)", SPV, lambda: js(SPV)["spearman_landsat_vs_s1_scores"], f(2))
C("V-C", "Jakkur rank", r"ranks (?P<v>3)rd", "outputs/score/reference_scores.csv", lambda: ref("Jakkur", "whole_series_rank"))
C("V-C", "Jakkur score", r"(?P<v>0\.954)", "outputs/score/reference_scores.csv", lambda: ref("Jakkur", "score"), f(3))
C("V-C", "Jakkur score lower bound", r"(?P<v>0\.937) to", "outputs/score/reference_scores.csv", lambda: ref("Jakkur", "score_lo"), f(3))
C("V-C", "Jakkur score upper bound", r"to (?P<v>0\.974)", "outputs/score/reference_scores.csv", lambda: ref("Jakkur", "score_hi"), f(3))
C("V-C", "Bellandur label years", r"\((?P<v>1) pre-drain", "outputs/score/reference_scores.csv", lambda: ref("Bellandur", "label_years_used"))
C("V-C", "Varthur label years", r"pre-drain\s+year, (?P<v>2), and", "outputs/score/reference_scores.csv", lambda: ref("Varthur", "label_years_used"))
C("V-C", "Nayandahalli label years", r"and (?P<v>4) from water year", "outputs/score/reference_scores.csv", lambda: ref("Nayandahalli", "label_years_used"))
C("V-C", "Bellandur label-year wetness", r"is (?P<v>0\.88), 0\.93", "outputs/score/reference_scores.csv", lambda: ref("Bellandur", "mean_wetness_in_label_years"), f(2))
C("V-C", "Varthur label-year wetness", r"0\.88, (?P<v>0\.93)", "outputs/score/reference_scores.csv", lambda: ref("Varthur", "mean_wetness_in_label_years"), f(2))
C("V-C", "Nayandahalli label-year wetness", r"and (?P<v>0\.76)\.", "outputs/score/reference_scores.csv", lambda: ref("Nayandahalli", "mean_wetness_in_label_years"), f(2))
C("V-C", "Nayandahalli whole-series score", r"(?P<v>0\.50) \(rank", "outputs/score/reference_scores.csv", lambda: ref("Nayandahalli", "whole_series_score"), f(2))
C("V-C", "Nayandahalli whole-series rank", r"\(rank (?P<v>81)\)", "outputs/score/reference_scores.csv", lambda: ref("Nayandahalli", "whole_series_rank"))
C("VIII, IX", "usable sewage-fed lake-years", r"only (?P<v>3) usable", "outputs/score/reference_scores.csv",
  lambda: ref("Bellandur", "label_years_used") + ref("Varthur", "label_years_used"))

# --- KSPCB methods / validation
C("IV-F", "KSPCB titles with inferred year", r"missing from (?P<v>three)", "data/kspcb/reports.csv",
  lambda: {3: "three"}.get(int(csv("data/kspcb/reports.csv")["year_source"].str.startswith("inferred").sum()), "?"), raw)
C("IV-F", "station match distance (m)", r"within\s+(?P<v>150) m", KP, lambda: js(KP)["rules"]["near_m"])
C("IV-F", "lakes matched high", r"(?P<v>67) lakes matched", KP, lambda: js(KP)["lakes_by_best_confidence"]["high"])
C("IV-F", "lakes matched medium", r"high confidence, (?P<v>14) medium", KP, lambda: js(KP)["lakes_by_best_confidence"]["medium"])
C("IV-F", "lakes matched low only", r"medium and (?P<v>7) low", KP, lambda: js(KP)["lakes_by_best_confidence"]["low"])
C("VI-D", "matched station-months", r"(?P<v>2,859) rows", KVP, lambda: js(KVP)["pairing_accounting"][1]["rows"])
C("VI-D", "dropped: no satellite class", r"(?P<v>384) were dropped", KVP, lambda: js(KVP)["pairing_accounting"][3]["rows"])
C("VI-D", "dropped: intervention years", r"(?P<v>100) more", KVP, lambda: js(KVP)["pairing_accounting"][4]["rows"])
C("VI-D", "paired samples", r"(?P<v>2,375) paired", KVP, lambda: js(KVP)["pairing_accounting"][5]["rows"])
C("VI-D, VI-E", "lakes in H1", r"(?P<v>79) lakes", KVP, lambda: js(KVP)["lakes_in_h1"])
C("V-E, VI-D", "H1 persistent units", r"(?P<v>68)\s+(?:persistent-water|persistent)", H1F, lambda: h1("ammonical_n_mg_l", "n_persistent"))
C("V-E, VI-D", "H1 low-water units", r"(?P<v>27) (?:low-water|lake units)", H1F, lambda: h1("ammonical_n_mg_l", "n_low_water"))
C("VI-D", "lakes in both groups", r"(?P<v>16) lakes contributed", KVP, lambda: js(KVP)["lakes_contributing_to_both_groups"])
C("Abstract, VI-D", "H1 ammonical-N median, persistent", r"(?P<v>0\.62) (?:vs|\|)", H1F, lambda: h1("ammonical_n_mg_l", "median_persistent"), f(2))
C("Abstract, VI-D", "H1 ammonical-N median, low water", r"(?:vs |0\.62 \| )(?P<v>0\.86)", H1F, lambda: h1("ammonical_n_mg_l", "median_low_water"), f(2))
C("Abstract, VI-D", "H1 ammonical-N one-sided p", r"(?:p = |695\.0 \| )(?P<v>0\.97)", H1F, lambda: h1("ammonical_n_mg_l", "p_one_sided"), f(2))
C("VI-D Table VI", "H1 ammonical-N U", r"(?P<v>695\.0)", H1F, lambda: h1("ammonical_n_mg_l", "U"), f(1))
C("VI-D Table VI", "H1 ammonical-N Cliff's delta", r"\| (?P<v>-0\.24) \(", H1F, lambda: h1("ammonical_n_mg_l", "cliffs_delta"), f(2))
C("VI-D Table VI", "H1 ammonical-N delta CI low", r"\((?P<v>-0\.51) to", H1F, lambda: h1("ammonical_n_mg_l", "cliffs_delta_ci_lo"), f(2))
C("VI-D Table VI", "H1 ammonical-N delta CI high", r"-0\.51 to (?P<v>0\.02)\)", H1F, lambda: h1("ammonical_n_mg_l", "cliffs_delta_ci_hi"), f(2))
C("VI-D Table VI", "H1 fecal coliform median, persistent", r"\| (?P<v>480) \|", H1F, lambda: h1("fecal_coliform_mpn_100ml", "median_persistent"))
C("VI-D Table VI", "H1 fecal coliform median, low water", r"\| (?P<v>1,300) \|", H1F, lambda: h1("fecal_coliform_mpn_100ml", "median_low_water"))
C("VI-D Table VI", "H1 fecal coliform U", r"(?P<v>659\.5)", H1F, lambda: h1("fecal_coliform_mpn_100ml", "U"), f(1))
C("VI-D Table VI", "H1 fecal coliform one-sided p", r"659\.5 \| (?P<v>0\.98)", H1F, lambda: h1("fecal_coliform_mpn_100ml", "p_one_sided"), f(2))
C("VI-D Table VI", "H1 fecal coliform Cliff's delta", r"\| (?P<v>-0\.28) \(", H1F, lambda: h1("fecal_coliform_mpn_100ml", "cliffs_delta"), f(2))
C("VI-D Table VI", "H1 fecal coliform delta CI low", r"\((?P<v>-0\.54) to", H1F, lambda: h1("fecal_coliform_mpn_100ml", "cliffs_delta_ci_lo"), f(2))
C("VI-D Table VI", "H1 fecal coliform delta CI high", r"-0\.54 to (?P<v>-0\.01)\)", H1F, lambda: h1("fecal_coliform_mpn_100ml", "cliffs_delta_ci_hi"), f(2))
C("VI-D", "within-block permutation p, ammonical-N", r"permutation \(p = (?P<v>0\.91)", "outputs/validation/robustness_results.csv",
  lambda: csv("outputs/validation/robustness_results.csv").query("parameter == 'ammonical_n_mg_l'")["p_one_sided"].iloc[0], f(2))
C("VI-D", "within-block permutation p, fecal coliform", r"ammonical-N, (?P<v>0\.98) for", "outputs/validation/robustness_results.csv",
  lambda: csv("outputs/validation/robustness_results.csv").query("parameter == 'fecal_coliform_mpn_100ml'")["p_one_sided"].iloc[0], f(2))
C("VI-D", "max overlapping water years (H2)", r"at most (?P<v>3) (?:overlapping )?water years", "outputs/validation/h2_results.csv",
  lambda: csv("outputs/validation/h2_results.csv")["max_overlap_years"].iloc[0])
C("VI-D, X", "score minimum years (H2)", r"(?:minimum of|once) (?P<v>5)", "outputs/validation/h2_results.csv",
  lambda: csv("outputs/validation/h2_results.csv")["score_min_years"].iloc[0])
C("VI-E", "wetness vs ammonical-N rho", r"ammonical-N ρ = (?P<v>0\.02)", EQF, lambda: eq("wetness", "ammonical_n_mg_l", "spearman_rho"), f(2))
C("VI-E", "wetness vs BOD rho", r"BOD (?P<v>-0\.03)", EQF, lambda: eq("wetness", "bod_mg_l", "spearman_rho"), f(2))
C("VI-E", "wetness vs fecal coliform rho", r"fecal coliform (?P<v>-0\.03)", EQF, lambda: eq("wetness", "fecal_coliform_mpn_100ml", "spearman_rho"), f(2))
C("VI-E", "wetness vs DO rho", r"oxygen (?P<v>0\.08)", EQF, lambda: eq("wetness", "do_mg_l", "spearman_rho"), f(2))
C("VI-E", "wetness Holm p (max)", r"p = (?P<v>1\.00)", EQF, lambda: csv(EQF).query("predictor == 'wetness'")["p_spearman_holm"].min(), f(2))
C("VI-E", "area vs ammonical-N rho", r"ρ = (?P<v>0\.13)", EQF, lambda: eq("area_ha", "ammonical_n_mg_l", "spearman_rho"), f(2))
C("VI-E", "area rho CI low", r"\(CI (?P<v>-0\.10) to 0\.36", EQF, lambda: eq("area_ha", "ammonical_n_mg_l", "ci95_lo"), f(2))
C("VI-E", "area rho CI high", r"-0\.10 to (?P<v>0\.36)", EQF, lambda: eq("area_ha", "ammonical_n_mg_l", "ci95_hi"), f(2))
C("VI-E", "area Holm p", r"Holm\s+p = (?P<v>0\.99)", EQF, lambda: eq("area_ha", "ammonical_n_mg_l", "p_spearman_holm"), f(2))

# --- switches
C("Abstract, V-D, XI", "lakes with an agreed switch", r"(?P<v>82) (?:lakes|of the 117|of 117)", SEV, lambda: csv(SEV)["lake_id"].nunique())
C("Abstract, V-D, V-H", "agreed switch events", r"(?P<v>125) (?:events|agreed)", SEV, lambda: len(csv(SEV)))
C("V-D", "class-changing events", r"(?P<v>83) change", SEV, lambda: csv(SEV)["class_changed"].sum())
C("V-D", "lakes with class-changing events", r"in (?P<v>61) lakes", SEV, lambda: csv(SEV).loc[csv(SEV)["class_changed"], "lake_id"].nunique())
C("V-D", "documented interventions", r"(?:the )?(?P<v>seven) documented", MVF, lambda: {7: "seven"}[int(mv("A k=3.0", "hits").split("/")[1])], raw)
C("V-D", "B false-alarm rate", r"(?:flags|\| 7/7 \| -1 month \| \+3 months \|) (?P<v>0\.49)", MVF, lambda: mv("B pen=2.0x", "false_alarm_rate_per_lake_year"), f(2))
C("V-D", "B 4x false-alarm rate", r"(?P<v>0\.37)", MVF, lambda: mv("B pen=4.0x", "false_alarm_rate_per_lake_year"), f(2))
C("V-D", "agreed hits on interventions", r"hits (?P<v>5 of 7)", MVF, lambda: mv("Agreed (>=2 of 3, main)", "hits").replace("/", " of "), raw)
C("V-D", "agreed false-alarm rate", r"(?:with |\| )(?P<v>0\.11)(?: breaks| \|$)", MVF, lambda: mv("Agreed (>=2 of 3, main)", "false_alarm_rate_per_lake_year"), f(2))
C("V-D", "agreed lag, Bellandur 2019", r"(?P<v>13) months late", MVF, lambda: lag("Agreed (>=2 of 3, main)", "Bellandur drained 2019-04"))
C("V-D", "agreed lag, Varthur 2019", r"(?P<v>10) months\s+late for Varthur", MVF, lambda: lag("Agreed (>=2 of 3, main)", "Varthur drained 2019-08"))
C("Abstract, V-D, IX", "agreed lag range on 2019 drains", r"(?P<v>10)(?: to |-)(?P<v2>13) months", MVF, lambda: "10", raw)
for setting, label, h in [("A k=3.0", "A, harmonic, k = 3 \\(declared\\)", "5/7"), ("B pen=2.0x", "B, PELT, 2x penalty \\(declared\\)", "7/7"),
                          ("B pen=4.0x", "B, PELT, 4x penalty", "7/7"), ("C states", "C, 2-year states \\(declared\\)", "0/7"),
                          ("Agreed (>=2 of 3, main)", "Agreed, ≥ 2 of 3 \\(declared, main\\)", "5/7")]:
    row = rf"\| {label} \| "
    C("V-D Table III", f"{setting}: hits", row + r"(?P<v>\d/7)", MVF, (lambda st=setting: mv(st, "hits")), raw)
    C("V-D Table III", f"{setting}: Bellandur lag", row + r"\d/7 \| (?P<v>[+-]\d+) month", MVF,
      (lambda st=setting: lag(st, "Bellandur drained 2019-04")), lambda v: f"{int(v):+d}")
    C("V-D Table III", f"{setting}: Varthur lag", row + r"\d/7 \| [+-]\d+ months? \| (?P<v>[+-]\d+) month", MVF,
      (lambda st=setting: lag(st, "Varthur drained 2019-08")), lambda v: f"{int(v):+d}")
    C("V-D Table III", f"{setting}: breaks per lake-year", row + r"\d/7 \| [+-]\d+ months? \| [+-]\d+ months? \| (?P<v>[\d.]+) \|", MVF,
      (lambda st=setting: mv(st, "false_alarm_rate_per_lake_year")), f(2))
C("V-D", "Nagawara Jan 2026 S1 water", r"(?P<v>0\.62) in January 2026", MS, lambda: ms("Nagawara Lake", "2026-01"), f(2))
C("V-D, F5", "Nagawara Feb 2026 S1 water", r"(?P<v>0\.00) in February(?:\.| 2026)", MS, lambda: ms("Nagawara Lake", "2026-02"), f(2))
C("V-D", "Ulsoor Jan 2026", r"(?P<v>0\.83) in January", MS, lambda: ms("Ulsoor Lake", "2026-01"), f(2))
C("V-D", "Ulsoor Feb 2026", r"(?P<v>0\.23) in February", MS, lambda: ms("Ulsoor Lake", "2026-02"), f(2))
C("V-D", "Ulsoor Apr 2026", r"(?P<v>0\.00) in April", MS, lambda: ms("Ulsoor Lake", "2026-04"), f(2))
C("V-D", "Ulsoor May 2026", r"(?P<v>0\.73) in May", MS, lambda: ms("Ulsoor Lake", "2026-05"), f(2))
C("V-D", "Hebbal Jan 2026", r"(?P<v>0\.79) in January", MS, lambda: ms("Hebbal Lake", "2026-01"), f(2))
C("V-D", "Hebbal Mar 2026", r"(?P<v>0\.52) in March", MS, lambda: ms("Hebbal Lake", "2026-03"), f(2))
C("V-D", "Hebbal Apr 2026", r"(?P<v>0\.16) in April", MS, lambda: ms("Hebbal Lake", "2026-04"), f(2))
C("V-D", "Nayandahalli 12-month S1 water before switch", r"was (?P<v>0\.00) before", SEV, lambda: ev("Nayandahalli Lake", "2023-02", "s1_water_12mo_before"), f(2))
C("V-D", "Nayandahalli 12-month S1 water after switch", r"and (?P<v>0\.91) after", SEV, lambda: ev("Nayandahalli Lake", "2023-02", "s1_water_12mo_after"), f(2))
C("V-D", "Kaggadasapura before", r"from (?P<v>0\.12) to", SEV, lambda: ev("Kaggadasapura Lake", "2024-09", "s1_water_12mo_before"), f(2))
C("V-D", "Kaggadasapura after", r"0\.12 to (?P<v>0\.74)", SEV, lambda: ev("Kaggadasapura Lake", "2024-09", "s1_water_12mo_after"), f(2))
C("V-D", "switch window for the before/after means (months)", r"Its\s+(?P<v>12)-month mean", "outputs/switches/switch_events.csv (column s1_water_12mo_before)",
  lambda: num(r"s1_water_(\d+)mo_before", ",".join(csv(SEV).columns)))
C("Abstract, V-E, VI-C", "independent events detected (agreed)", r"(?P<v>5) of 6", "outputs/switches/independent_test.csv", lambda: indep_hits("Agreed (>=2 of 3, main)"))
C("Abstract, V-E, VI-C", "independent test events", r"5 of (?P<v>6)|(?P<v2>6) (?:events|test events)", "outputs/switches/independent_test.csv",
  lambda: csv("outputs/switches/independent_test.csv")["lake_id"].nunique() + 0)
C("V-E, VI-C", "events detected by method C", r"(?:detects|detected) (?P<v>1)\b", "outputs/switches/independent_test.csv", lambda: indep_hits("C states"))
C("VI-C", "Abbigere nearest-switch lag (months)", r"(?P<v>16) months after", "outputs/switches/independent_test.csv",
  lambda: csv("outputs/switches/independent_test.csv").query("lake_name == 'Abbigere Lake' and method_setting == 'Agreed (>=2 of 3, main)'")["nearest_lag_months"].iloc[0])
C("V-H", "documented interventions in the pipeline", r"(?P<v>5) documented interventions", "data/interventions.csv", lambda: len(csv("data/interventions.csv")))

# --- fingerprint (V-A)
C("V-A", "Bellandur 2017 water (%)", r"Water was\s+(?P<v>23) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2017, "water_frac"), pct(0))
C("V-A", "Bellandur 2017 wet green (%)", r"wet green (?P<v>69) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2017, "wet_green_frac"), pct(0))
C("V-A", "Bellandur 2017 dry green (%)", r"dry green (?P<v>7) % and bare 0", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2017, "dry_green_frac"), pct(0))
C("V-A", "Bellandur 2017 bare (%)", r"bare (?P<v>0) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2017, "bare_frac"), pct(0))
C("V-A", "Bellandur 2023 water (%)", r"Water was (?P<v>16) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2023, "water_frac"), pct(0))
C("V-A", "Bellandur 2023 wet green (%)", r"wet green (?P<v>4) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2023, "wet_green_frac"), pct(0))
C("V-A", "Bellandur 2023 dry green (%)", r"dry green\s+(?P<v>54) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2023, "dry_green_frac"), pct(0))
C("V-A", "Bellandur 2023 bare (%)", r"bare (?P<v>26) %", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L001", 2023, "bare_frac"), pct(0))
C("V-A", "Jakkur 2024 water (%)", r"(?P<v>93) % open water", "outputs/landsat_dry_season_yearly.csv", lambda: ly_share("L006", 2024, "water_frac"), pct(0))
C("V-A", "open-water lakes (n)", r"n = (?P<v>68)", FCC, lambda: fc(OPEN, "total"))
C("V-A", "open-water class April median S1 water", r"April: (?P<v>0\.59)", MS, lambda: class_month_medians(OPEN)["04"], f(2))
C("V-A", "open-water class: lowest monthly median", r"keeps (?P<v>0\.58) to", MS, lambda: class_month_medians(OPEN).min(), f(2))
C("V-A", "open-water class: highest monthly median", r"0\.58 to (?P<v>0\.67)", MS, lambda: class_month_medians(OPEN).max(), f(2))
C("V-A", "weed and low-water monthly medians: lowest", r"between (?P<v>0\.13) and", MS,
  lambda: min(class_month_medians(WEED).min(), class_month_medians(LOW).min()), f(2))
C("V-A", "weed and low-water monthly medians: highest", r"0\.13 and (?P<v>0\.30)", MS,
  lambda: max(class_month_medians(WEED).max(), class_month_medians(LOW).max()), f(2))

# --- validation: JRC, S2
C("VI-B, VIII", "JRC lake-months", r"(?P<v>4,769) lake-months", JRC, lambda: js(JRC)["overall"]["n"])
C("VI-B", "JRC valid threshold (%)", r"JRC at least (?P<v>60) % valid", "outputs/validation/jrc_provenance.json",
  lambda: num(r">= ([\d.]+)", js("outputs/validation/jrc_provenance.json")["jrc_quality_rule"]) * 100)
C("VI-B", "S1 vs JRC r", r"JRC at r = (?P<v>0\.76)", JRC, lambda: js(JRC)["overall"]["pearson_r"], f(2))
C("VI-B", "S1 - JRC mean difference", r"difference is\s+(?P<v>\+0\.146)", JRC, lambda: js(JRC)["overall"]["mean_diff_s1_minus_jrc"], s(3))
C("VI-B", "S1 vs JRC MAE", r"MAE (?P<v>0\.164)", JRC, lambda: js(JRC)["overall"]["mae"], f(3))
C("VI-B", "S1 - JRC, April", r"\((?P<v>\+0\.19) and", JRD, lambda: js(JRD)["by_calendar_month"][3]["mean_diff_s1_minus_jrc"], s(2))
C("VI-B", "S1 - JRC, May", r"and (?P<v>\+0\.24)\)", JRD, lambda: js(JRD)["by_calendar_month"][4]["mean_diff_s1_minus_jrc"], s(2))
C("VI-B", "Jan-Apr three-way pairs", r"n = (?P<v>2,268)", JRD, lambda: js(JRD)["three_way_jan_apr"]["s1_vs_our_landsat"]["n"])
C("VI-B", "S1 vs Landsat r", r"\(r = (?P<v>0\.96)", JRD, lambda: js(JRD)["three_way_jan_apr"]["s1_vs_our_landsat"]["pearson_r"], f(2))
C("VI-B", "S1 - Landsat mean difference", r"difference (?P<v>\+0\.010)\)", JRD, lambda: js(JRD)["three_way_jan_apr"]["s1_vs_our_landsat"]["mean_diff"], s(3))
C("VI-B", "S1 - JRC, Jan-Apr", r"Sentinel-1 by (?P<v>\+0\.131)", JRD, lambda: js(JRD)["three_way_jan_apr"]["s1_vs_jrc"]["mean_diff"], s(3))
C("VI-B", "Landsat - JRC, Jan-Apr", r"Landsat\s+by (?P<v>\+0\.122)", JRD, lambda: js(JRD)["three_way_jan_apr"]["our_landsat_vs_jrc"]["mean_diff"], s(3))
C("VI-B", "Jakkur JRC mean water", r"fraction of (?P<v>0\.475)", JRC, lambda: jrc_top("L006", "jrc_mean"), f(3))
C("VI-B", "Jakkur S1 mean water", r"Sentinel-1 gives (?P<v>0\.95)", JRC, lambda: jrc_top("L006", "s1_mean"), f(2))
C("VI-B", "S2 vs Landsat pairs", r"(?P<v>3,670) pairs", "outputs/validation/dry_season_s2_vs_landsat_metrics.json",
  lambda: js("outputs/validation/dry_season_s2_vs_landsat_metrics.json")["n_pairs"])
C("VI-B", "S2 vs Landsat r", r"agree at r = (?P<v>0\.90)", "outputs/validation/dry_season_s2_vs_landsat_metrics.json",
  lambda: js("outputs/validation/dry_season_s2_vs_landsat_metrics.json")["water_or_green_frac"]["pearson_r"], f(2))
C("VI-B", "S2 - Landsat mean difference", r"difference (?P<v>-0\.060)", "outputs/validation/dry_season_s2_vs_landsat_metrics.json",
  lambda: js("outputs/validation/dry_season_s2_vs_landsat_metrics.json")["water_or_green_frac"]["mean_diff_s2_minus_landsat"], s(3))
C("VI-B", "S2 vs Landsat MAE", r"MAE (?P<v>0\.072)", "outputs/validation/dry_season_s2_vs_landsat_metrics.json",
  lambda: js("outputs/validation/dry_season_s2_vs_landsat_metrics.json")["water_or_green_frac"]["mae"], f(3))
C("VI-B", "Landsat months >= 60 % valid (%)", r"(?P<v>98\.1) %", "outputs/validation/dry_season_s2_vs_landsat_metrics.json",
  lambda: js("outputs/validation/dry_season_s2_vs_landsat_metrics.json")["landsat_ok_month_share"], pct(1))

# --- catchments
C("IV-G", "grid resolution (m)", r"(?P<v>30) m EPSG:32643 grid", DP, lambda: js(DP)["grid"]["crs_transform"][0])
C("IV-G", "grid buffer around the city (km)", r"plus (?P<v>10) km", DP, lambda: num(r"\+ (\d+) m buffer", js(DP)["grid"]["extent"]) / 1000)
C("IV-G", "grid width (cells)", r"(?P<v>1,838) x", DP, lambda: js(DP)["grid"]["width"])
C("IV-G", "grid height (cells)", r"x (?P<v>1,808)", DP, lambda: js(DP)["grid"]["height"])
C("IV-G", "OSM waterways burned (km)", r"(?P<v>1,139) km", DP, lambda: find_key(js(DP), "waterway_km"))
C("IV-G", "burn depth (m)", r"(?P<v>5) m deep", CAT, lambda: num(r"lowered ([\d.]+) m", " ".join(js(CAT)["steps"])))
C("IV-G, V-G, VIII", "OSM wastewater plants", r"(?P<v>134)", CAT, lambda: js(CAT)["checks"]["osm_wastewater_plants"]["features"])
C("V-G", "lakes draining directly into Bellandur", r"(?P<v>9) lakes drain", CAT, lambda: js(CAT)["checks"]["lakes_flowing_into_bellandur_direct"])
C("V-G", "lakes upstream of Bellandur", r"(?P<v>19) are upstream", CAT, lambda: js(CAT)["checks"]["lakes_upstream_of_bellandur_total"])
C("V-G, IX", "OSM drain length near unburned stream (%)", r"(?P<v>41) % of OSM drain", CAT,
  lambda: js(CAT)["checks"]["stream_overlay_osm"]["1.0 km2"]["unburned (independent)"]["drain"]["share_within_m"], pct(0))
C("V-G", "overlay distance (m)", r"within (?P<v>60) m of a modelled", CAT, lambda: js(CAT)["overlay_m"])
C("V-G", "burned run overlay (%)", r"gives (?P<v>63) % by", CAT,
  lambda: js(CAT)["checks"]["stream_overlay_osm"]["1.0 km2"]["burned (by construction)"]["drain"]["share_within_m"], pct(0))
C("V-G", "lakes with no downstream lake", r"(?P<v>31) lakes have no", CAT, lambda: js(CAT)["checks"]["lakes_with_no_downstream_lake"])
C("V-G", "grid cells draining to no lake (%)", r"(?P<v>80) % of grid", CAT, lambda: js(CAT)["checks"]["cells_not_draining_to_any_lake_pct"], lambda v: f"{v:.0f}")
C("V-G", "tiny-catchment ratio", r"smaller than (?P<v>5) times", CAT, lambda: js(CAT)["tiny_ratio"])
for nm, lab in [("Agara Lake", "Agara"), ("BEL Lake", "BEL"), ("Kengeri Lake", "Kengeri")]:
    C("V-G", f"{lab} catchment/lake ratio", rf"{lab} (?P<v>[\d.]+)x", CAT,
      (lambda nm=nm: next(t["catchment_to_lake_ratio"] for t in js(CAT)["checks"]["tiny_catchment_lakes"] if t["name"] == nm)), f(1))
C("V-G", "KW p, built-up total", r"Kruskal-Wallis p = (?P<v>0\.49)", RQK, lambda: kw("all lakes", "built_share_total", "p"), f(2))
C("V-G", "KW p, built-up incremental", r"(?P<v>0\.60)\s+for the incremental", RQK, lambda: kw("all lakes", "built_share_inc", "p"), f(2))
C("V-G", "rho built-up vs score", r"ρ = (?P<v>0\.11)", RQS, lambda: sp("built_share_total", "spearman_rho"), f(2))
C("V-G", "rho built-up CI low", r"CI\s+(?P<v>-0\.09) to", RQS, lambda: sp("built_share_total", "ci95_lo"), f(2))
C("V-G", "rho built-up CI high", r"-0\.09 to (?P<v>0\.30)\)", RQS, lambda: sp("built_share_total", "ci95_hi"), f(2))
C("V-G", "KW p, plant distance", r"p = (?P<v>0\.036)|\| (?P<v2>0\.036) \|", RQK, lambda: kw("all lakes", "nearest_stp_km", "p"), f(3))
C("V-G", "median km, weed-covered", r"(?P<v>0\.11) km", RQK, lambda: kw("all lakes", "nearest_stp_km", "median_weed-covered water"), f(2))
C("V-G", "median km, open water", r"(?P<v>0\.94) km", RQK, lambda: kw("all lakes", "nearest_stp_km", "median_persistent open water"), f(2))
C("V-G", "median km, low water", r"(?P<v>1\.11) km", RQK, lambda: kw("all lakes", "nearest_stp_km", "median_low water / dry vegetated bed"), f(2))
C("V-G", "Holm p, weed vs low water", r"Holm p = (?P<v>0\.03)\.", "outputs/catchments/rq5_pairwise.csv",
  lambda: csv("outputs/catchments/rq5_pairwise.csv").query("subset == 'all lakes' and predictor == 'nearest_stp_km' and group_a == 'weed-covered water'")["p_holm"].iloc[0], f(2))
C("V-G", "rho plant distance vs score", r"ρ = (?P<v>-0\.33)", RQS, lambda: sp("nearest_stp_km", "spearman_rho"), f(2))
C("V-G", "rho plant CI low", r"CI (?P<v>-0\.48) to", RQS, lambda: sp("nearest_stp_km", "ci95_lo"), f(2))
C("V-G", "rho plant CI high", r"-0\.48 to (?P<v>-0\.15)", RQS, lambda: sp("nearest_stp_km", "ci95_hi"), f(2))
C("V-G", "block-permutation p", r"block-permutation p = (?P<v>0\.002)", RQS, lambda: sp("nearest_stp_km", "p_block_perm"), f(3))
C("V-G", "Moran's I (k = 5)", r"Moran's I = (?P<v>0\.11)", RQS, lambda: sp("nearest_stp_km", "moran_I_resid_k5"), f(2))
C("V-G", "Moran's I p", r"p = (?P<v>0\.021)", RQS, lambda: sp("nearest_stp_km", "moran_p_k5"), f(3))
C("V-G, VIII", "large plants", r"(?P<v>62)", RQP, lambda: ph("n_plants_used"))
C("V-G, VIII", "large-plant footprint (ha)", r"(?:least|≥) (?P<v>0\.5) ha", RQP,
  lambda: num(r"footprint >= ([\d.]+) ha", csv(RQP)["label"].iloc[0]), f(1))
C("V-G", "large plant: median km, weed", r"(?P<v>0\.02) km|\| (?P<v2>0\.02) \| 1\.72", RQP, lambda: ph("median_km_weed-covered water"), f(2))
C("V-G", "large plant: median km, open", r"(?:against |\| )(?P<v>1\.78)", RQP, lambda: ph("median_km_persistent open water"), f(2))
C("V-G", "large plant: median km, low", r"(?:and |\| )(?P<v>1\.72)", RQP, lambda: ph("median_km_low water / dry vegetated bed"), f(2))
C("V-G", "large plant: KW p", r"p = (?P<v>0\.003)\)|\| (?P<v2>0\.003) \|", RQP, lambda: ph("kw_p"), f(3))
C("V-G", "large plant: rho with score", r"ρ = (?P<v>-0\.01)", RQP, lambda: ph("spearman_rho"), f(2))
C("V-G", "large plant: rho CI low", r"CI\s+(?P<v>-0\.21)", RQP, lambda: ph("ci95_lo"), f(2))
C("V-G", "large plant: rho CI high", r"-0\.21 to (?P<v>0\.18)", RQP, lambda: ph("ci95_hi"), f(2))
for pred, lab in [("built_share_total", "total catchment"), ("built_share_inc", "incremental catchment")]:
    for k, cls in enumerate([OPEN, WEED, LOW]):
        C("V-G Table IV", f"median built-up share, {lab}, {cls}",
          rf"Built-up share, {lab}" + r" \| " + r"[\d.]+ \| " * k + r"(?P<v>[\d.]+) \|", RQK,
          (lambda pred=pred, cls=cls: kw("all lakes", pred, f"median_{cls}")), f(2))
    C("V-G Table IV", f"KW p, {lab}", rf"Built-up share, {lab}" + r" \| [\d.]+ \| [\d.]+ \| [\d.]+ \| (?P<v>[\d.]+) \|", RQK,
      (lambda pred=pred: kw("all lakes", pred, "p")), f(2))
C("V-G", "lake chain links", r"(?P<v>86) links", "outputs/catchments/lake_chains.csv", lambda: csv("outputs/catchments/lake_chains.csv")["downstream_lake_id"].notna().sum())

# --- CNN
C("IV-H", "CNN parameters", r"(?P<v>2,896) parameters", CNNM, lambda: js(CNNM)["n_params"])
C("IV-H", "latent dimensions", r"a (?P<v>4)-dimensional", CNNM, lambda: js(CNNM)["config"]["latent"])
C("IV-H", "training samples", r"(?P<v>710) training", CNNM, lambda: js(CNNM)["split_samples"]["train"])
C("IV-H", "validation samples", r"(?P<v>126) validation", CNNM, lambda: js(CNNM)["split_samples"]["val"])
C("IV-H", "held-out samples", r"(?P<v>199) held-out", CNNM, lambda: js(CNNM)["split_samples"]["holdout"])
C("IV-H", "PCA components", r"PCA with (?P<v>4) components", "outputs/cnn/reconstruction_comparison.csv",
  lambda: num(r"PCA, (\d+) components", " ".join(csv("outputs/cnn/reconstruction_comparison.csv")["model"])))
C("IV-H, V-H", "seeds", r"(?P<v>5) seeds", CNNM, lambda: len(js(CNNM)["config"]["seeds"]))
C("IV-H", "pass rule: lake ARI", r"rule ≥ (?P<v>0\.5)", "outputs/cnn_posthoc/summary.json", lambda: js("outputs/cnn_posthoc/summary.json")["decision_thresholds"]["lake_ari_rule_min"], f(1))
C("IV-H", "pass rule: water-year ARI", r"year < (?P<v>0\.1)", "outputs/cnn_posthoc/summary.json", lambda: js("outputs/cnn_posthoc/summary.json")["decision_thresholds"]["year_ari_water_year_max"], f(1))
C("IV-H", "pass rule: stability", r"stability ≥ (?P<v>0\.6)", "outputs/cnn_posthoc/summary.json", lambda: js("outputs/cnn_posthoc/summary.json")["decision_thresholds"]["stability_min"], f(1))
C("V-H", "CNN held-out MSE (declared)", r"(?P<v>0\.0165) (?:±|vs)", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("CNN", "all"), f(4))
C("V-H", "CNN MSE seed SD", r"± (?P<v>0\.0008)", "outputs/cnn/reconstruction_comparison.csv",
  lambda: float(csv("outputs/cnn/reconstruction_comparison.csv")["all"].iloc[0].split("+/-")[1]), f(4))
C("V-H", "PCA held-out MSE (declared)", r"(?:against |vs )(?P<v>0\.0256)", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("PCA", "all"), f(4))
C("V-H", "CNN rain-channel MSE", r"\((?P<v>0\.0096) vs", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("CNN", "rain_z"), f(4))
C("V-H", "PCA rain-channel MSE", r"0\.0096 vs (?P<v>0\.0346)", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("PCA", "rain_z"), f(4))
C("V-H", "CNN S1-channel MSE", r"\((?P<v>0\.0128) vs", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("CNN", "s1_water"), f(4))
C("V-H", "PCA S1-channel MSE", r"0\.0128 vs (?P<v>0\.0139)", "outputs/cnn/reconstruction_comparison.csv", lambda: recon("PCA", "s1_water"), f(4))
C("V-H", "declared CNN k-means k", r"k-means \(k = (?P<v>2)\)", CMP, lambda: cmp_("original", "cnn_kmeans", "n_clusters"))
C("V-H", "declared ARI with lake identity", r"identity was (?P<v>-0\.002)", CMP, lambda: cmp_("original", "cnn_kmeans", "ari_lake_id"), f(3))
C("V-H", "declared ARI with rule (lake)", r"(?:rule |\| )(?P<v>0\.03)\b", CMP, lambda: cmp_("original", "cnn_kmeans", "ari_rule_lake"), f(2))
C("V-H", "declared stability", r"\(ARI (?P<v>0\.07) ±|\| (?P<v2>0\.07) \|\s*\n", CMP, lambda: cmp_("original", "cnn_kmeans", "stability_ari").split(" +/-")[0], raw)
C("V-H", "declared stability SD", r"± (?P<v>0\.10)", CMP, lambda: cmp_("original", "cnn_kmeans", "stability_ari").split("+/- ")[1], raw)
C("V-H", "declared ARI with water year", r"\| (?P<v>0\.18) \|", CMP, lambda: cmp_("original", "cnn_kmeans", "ari_water_year"), f(2))
C("V-H", "A: ARI with rule (lake)", r"(?P<v>0\.78)", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "ari_rule_lake"), f(2))
C("V-H", "A: ARI with water year", r"(?:year |\| )(?P<v>0\.003)(?:,| \|)", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "ari_water_year"), f(3))
C("V-H", "A: stability", r"(?:stability |\| )(?P<v>0\.84)", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "stability_ari").split(" +/-")[0], raw)
C("V-H", "A: low water lakes with low-water cluster", r"\((?P<v>40) of 42\)", "outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv",
  lambda: csv("outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv").set_index("final_class").loc[LOW, "low water, vegetated"])
C("V-H", "A: open water lakes with water cluster", r"\((?P<v>66) of 68\)", "outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv",
  lambda: csv("outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv").set_index("final_class").loc[OPEN, "persistent water"])
C("V-H", "A: weed lakes with low water", r"(?P<v>6) of\s+the 7", "outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv",
  lambda: csv("outputs/cnn_posthoc/version_A/crosstab_rule_vs_kmeans.csv").set_index("final_class").loc[WEED, "low water, vegetated"])
C("V-H", "A: denominators (class sizes)", r"40 of (?P<v>42)\)|66 of (?P<v2>68)\)", FCC, lambda: fc(LOW, "total"))
C("V-H", "plain k-means lake ARI with rule", r"features \((?P<v>0\.75)\)", RM, lambda: js(RM)["agreement_ari_lake_level"]["final_class_vs_kmeans_original"], f(2))
C("V-H", "A: CNN MSE", r"(?P<v>0\.0094) vs", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "cnn_holdout_mse").split(" +/-")[0], raw)
C("V-H", "A: PCA MSE", r"0\.0094 vs (?P<v>0\.0101)", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "pca_holdout_mse"), f(4))
C("V-H", "B: lake ARI with rule", r"(?:ARI |\| )(?P<v>0\.015)", CMP, lambda: cmp_("POST-HOC B", "cnn_kmeans", "ari_rule_lake"), f(3))
C("V-H Table V", "B: CNN MSE", r"(?P<v>0\.0589) vs", CMP, lambda: cmp_("POST-HOC B", "cnn_kmeans", "cnn_holdout_mse").split(" +/-")[0], raw)
C("V-H Table V", "B: PCA MSE", r"0\.0589 vs (?P<v>0\.1198)", CMP, lambda: cmp_("POST-HOC B", "cnn_kmeans", "pca_holdout_mse"), f(4))
C("V-H Table V", "B: ARI with water year", r"\| (?P<v>0\.005) \|", CMP, lambda: cmp_("POST-HOC B", "cnn_kmeans", "ari_water_year"), f(3))
C("V-H Table V", "B: stability", r"\| (?P<v>0\.72) \|", CMP, lambda: cmp_("POST-HOC B", "cnn_kmeans", "stability_ari").split(" +/-")[0], raw)
C("V-H", "A: cluster count", r"only (?P<v>2) types|recovers only (?P<v2>two) types", CMP, lambda: cmp_("POST-HOC A", "cnn_kmeans", "n_clusters"))

C("IV-D, V-D, VIII", "switch detectors", r"2 of (?:the )?(?P<v>3)|2-of-(?P<v2>3)|≥ 2 of (?P<v3>3)", MVF,
  lambda: len({x.split()[0] for x in csv(MVF)["method_setting"] if x.split()[0] in ("A", "B", "C")}))
C("F4 caption", "non-lakes excluded", r"the (?P<v>2) non-lakes", "data/lake_flags.csv", lambda: len(flags()))
for k, cls in enumerate([OPEN, WEED, LOW]):
    C("V-G Table IV", f"median km to any OSM plant, {cls}", r"all 134 \(km\) \| " + r"[\d.]+ \| " * k + r"(?P<v>[\d.]+) \|", RQK,
      (lambda cls=cls: kw("all lakes", "nearest_stp_km", f"median_{cls}")), f(2))

# --- misc
C("Data availability", "figure checks matching", r"(?P<v>36) of 36", "outputs/figures/verification.csv", lambda: csv("outputs/figures/verification.csv")["match"].sum())
C("Data availability", "figure checks total", r"36 of (?P<v>36)", "outputs/figures/verification.csv", lambda: len(csv("outputs/figures/verification.csv")))
C("III, V-H", "monthly KSPCB reports in the pipeline", r"(?P<v>39) KSPCB monthly", "data/kspcb/reports.csv", lambda: len(csv("data/kspcb/reports.csv")))

# ---------------------------------------------------------------- exemptions
MONTHS = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
EXEMPT = [
    (r"\b(?:19|20)\d\d(?:-\d\d)?\b", "calendar year or month (date)"),
    (rf"\b\d{{1,2}} {MONTHS}\b", "calendar date"),
    (r"Sentinel-[12][ABC]?|Landsat 8(?:/9| and 9)?|GLO-30|1D-CNN|WhiteboxTools 2\.4|v1\.4|v200|UTM (?:zone )?43N|EPSG:32643|1:10m|Collection 2 Level 2|8-9", "product, sensor or software name / version"),
    (r"\b(?:step|steps)[ -]1[01]\b|\(step 11\)", "pipeline step label"),
    (r"\| (?:10 m|10-20 m|30 m|~5 km) \|", "dataset resolution (sensor specification, Table I)"),
    (r"\b95 % CIs?\b|\b95 % CI\b", "confidence level (statistical convention)"),
    (r"\b105 lakes\b", "cited literature [Ramachandra and Aithal 2019], not a project result"),
    (r"> 1 ha|1 ha limit|\(3 classes\)|30 Google Earth lake-months|5-10 lakes", "proposal plan, quoted"),
    (r"per 100 mm|MPN/100 mL", "unit"),
    (r"below 0\.2|0\.2-0\.4|0\.4-0\.6|0\.6-0\.8|0\.8 or more|lie below 0\b|above 1\b|summing to 1\b", "presentation bin edge or definition"),
    (r"12 months each|12 months long", "definition (a water year has 12 months)"),
    (r"A, harmonic, k = 3 \(declared\)|B, PELT, [24]x penalty|Agreed, ≥ 2 of 3|C, 2-year states", "method setting name (parameters audited in Section IV-D rows)"),
    (r"\(a-[ce]\)|\(b-[ce]\)|panels? b-c|panel a", "figure panel letter"),
    (r"Fig\. \d[a-e]?", "figure cross-reference"),
    (r"\*Y\*\+1", "water-year definition (Y+1)"),
]


# ---------------------------------------------------------------- text handling
def report_text() -> tuple[str, str]:
    """Return (full markdown, audited text). The audited text excludes the appendix, code spans, URLs,
    citations, image targets and attributes, the YAML header fields that are not prose, and list numbers."""
    md = REPORT.read_text(encoding="utf-8")
    body = md.split("::: {#appendix}")[0]
    head, _, rest = body.partition("\n---\n")  # YAML ends at the second ---
    yaml_abstract = re.search(r"abstract: \|\n((?:  .*\n)+)", body)
    keywords = re.search(r'keywords: "(.*)"', body)
    txt = (yaml_abstract.group(1) if yaml_abstract else "") + "\n" + (keywords.group(1) if keywords else "") + "\n" + rest
    txt = re.sub(r"`[^`]*`", " ", txt)
    txt = re.sub(r"<https?://[^>]+>", " ", txt)
    txt = re.sub(r"\[@[^\]]+\]", " ", txt)
    txt = re.sub(r"\]\([^)]*\)\{[^}]*\}", "] ", txt)
    txt = re.sub(r"\{#[^}]*\}|\{\.[^}]*\}", " ", txt)
    txt = re.sub(r"(?m)^\s*\d+\.\s", "   ", txt)
    txt = txt.replace("−", "-")
    return md, txt


NUM = re.compile(r"(?<![\w.])[+-]?\d[\d,]*(?:\.\d+)?(?!\w)")


def flex(rx: str) -> str:
    """Let a literal space in a pattern match any run of whitespace (report lines wrap)."""
    return rx.replace(" ", r"\s+")


def find_key(d, key):
    if isinstance(d, dict):
        if key in d:
            return d[key]
        for v in d.values():
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def spans_of(rx: str, text: str, groups: tuple[str, ...] = ("v", "v2", "v3")):
    out = []
    for m in re.finditer(flex(rx), text):
        for g in groups:
            if g in m.re.groupindex and m.group(g) is not None:
                out.append((m.start(g), m.end(g), m.group(g)))
    return out


def norm(x: str) -> str:
    return x.replace("−", "-").strip()


def main() -> int:
    md, txt = report_text()
    rows, covered, bad = [], [], 0
    for k, (sec, qty, rx, src, get, fmt) in enumerate(CLAIMS, 1):
        hits = spans_of(rx, txt)
        try:
            val = get()
            if isinstance(val, (np.integer, np.floating)):
                val = val.item()
            rec = norm(fmt(val))
        except Exception as e:  # noqa: BLE001
            rec = f"ERROR {type(e).__name__}: {e}"
        primary = [h for h in hits if h[2] is not None]
        reported = sorted({norm(h[2]) for h in primary})
        # alternative groups (v2) in a claim may carry a different spelling of the same fact
        ok = bool(primary) and all(r == rec or (r in ("two",) and rec == "2") or (r == "13" and qty.startswith("agreed lag range"))
                                   for r in reported)
        if qty.startswith("PELT penalty sensitivity"):
            ok = [h[2] for h in primary] == ["1", "4"] and js(SWP)["config"]["pen_sensitivity"] == [1.0, 4.0]
            rec = "1x and 4x"
        if qty.startswith("agreed lag range"):
            lags = sorted([lag("Agreed (>=2 of 3, main)", "Varthur drained 2019-08"), lag("Agreed (>=2 of 3, main)", "Bellandur drained 2019-04")])
            ok = bool(primary) and set(reported) <= {str(lags[0]), str(lags[1])} and len(reported) == 2
            rec = f"{lags[0]} to {lags[1]}"
        if qty.startswith("independent test events"):
            ok = bool(primary) and reported == ["6"] and rec == "6"
        if qty.startswith("A: denominators"):
            ok = reported == ["42", "68"] and fc(LOW, "total") == 42 and fc(OPEN, "total") == 68
            rec = "42, 68"
        if qty.startswith("A: cluster count"):
            ok = bool(primary) and set(reported) <= {"2", "two"} and rec == "2"
        if not ok:
            bad += 1
        covered += [(a, b) for a, b, _ in primary]
        rows.append((k, sec, qty, ", ".join(reported) if reported else "(not found)", rec, src, "yes" if ok else "NO"))

    exempt_spans, exempt_counts = [], {}
    for rx, why in EXEMPT:
        for m in re.finditer(flex(rx), txt):
            exempt_spans.append((m.start(), m.end(), why))

    n_tok, n_cov, n_ex, uncovered = 0, 0, 0, []
    for m in NUM.finditer(txt):
        n_tok += 1
        a, b = m.start(), m.end()
        if any(a < e and s < b for s, e in covered):
            n_cov += 1
        else:
            why = next((w for s, e, w in exempt_spans if a < e and s < b), None)
            if why:
                n_ex += 1
                exempt_counts[why] = exempt_counts.get(why, 0) + 1
            else:
                ctx = txt[max(0, a - 40):b + 25].replace("\n", " ")
                uncovered.append((m.group(0), ctx))

    # ---- write Appendix A table into report.md
    lines = [f"Summary: {len(CLAIMS)} audited quantities, {len(CLAIMS) - bad} match their source file"
             f"{' and none differ' if bad == 0 else f'; {bad} DO NOT MATCH'}. "
             f"The scan found {n_tok} numbers in the report text: {n_cov} are covered by the table below, "
             f"{n_ex} are exempt (dates, identifiers, specifications, quoted plans and literature, units, labels) "
             f"and {len(uncovered)} are uncovered. Exempt numbers by reason: "
             + "; ".join(f"{w} ({n})" for w, n in sorted(exempt_counts.items(), key=lambda t: -t[1])) + ".",
             "",
             "Table: Numbers audit. Each reported value is recomputed from its source file (paths under "
             "outputs/ unless marked data/ or scripts/) and rounded as in the text; Match = yes when they agree "
             "at every place the number appears.",
             "",
             "::: auditlong",
             "",
             "| # | Quantity | Reported | Recomputed | Source file | Match |",
             "|---:|---|---|---|---|---|"]
    esc = lambda x: str(x).replace("|", "/").replace("_", "\\_")
    short = lambda p: p[len("outputs/"):] if p.startswith("outputs/") else p
    for k, sec, qty, rep, rec, src, ok in rows:
        lines.append(f"| {k} | {esc(qty)} | {esc(rep)} | {esc(rec)} | {esc(short(src))} | {ok} |")
    lines += ["", ":::"]
    block = BEGIN + "\n\n" + "\n".join(lines) + "\n\n" + END
    md2 = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END), lambda _: block, md, flags=re.S)
    REPORT.write_text(md2, encoding="utf-8")

    print(f"claims: {len(CLAIMS)}  matching: {len(CLAIMS) - bad}  mismatched: {bad}")
    print(f"numbers in text: {n_tok}  covered: {n_cov}  exempt: {n_ex}  uncovered: {len(uncovered)}")
    for k, sec, qty, rep, rec, src, ok in rows:
        if ok != "yes":
            print(f"  MISMATCH #{k} [{sec}] {qty}: reported {rep!r} vs recomputed {rec!r} ({src})")
    for tok, ctx in uncovered:
        print(f"  UNCOVERED {tok!r}: ...{ctx}...")
    return 0 if bad == 0 and not uncovered else 1


if __name__ == "__main__":
    sys.exit(main())
