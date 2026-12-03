"""Step 13: publication figures F1-F9 (300 dpi PNG + SVG) from outputs/ only, in the shared design system.

Every figure records at least 3 plotted values with figstyle.check(); each check re-reads the source
file independently, and all checks are written to outputs/figures/verification.csv. A contact sheet
of all figures is written to outputs/figures/contact_sheet.png.

Run from the project root (after steps 01-12a):
    .venv\\Scripts\\python.exe scripts\\13_figures.py            (all figures)
    .venv\\Scripts\\python.exe scripts\\13_figures.py F1 F3      (selected figures)
"""
from __future__ import annotations

import json
import matplotlib
import matplotlib.dates
import sys
import warnings

import contextily as cx
import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import osmnx as ox
import pandas as pd
import rasterio
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle
from sklearn.metrics import adjusted_rand_score

import figstyle as fs
from figstyle import C, ROOT, SIZE, check, class_color

warnings.filterwarnings("ignore", category=UserWarning)
OUT = ROOT / "outputs"
UTM = 32643
BASEMAP = cx.providers.Esri.WorldGrayCanvas
BASEMAP_CREDIT = "Basemap: Esri World Light Gray Canvas (Esri, HERE, Garmin, (c) OpenStreetMap contributors)"
REF = {"L001": "Bellandur", "L002": "Varthur", "L006": "Jakkur", "L114": "Nayandahalli"}


# ---------------------------------------------------------------- shared data
def lakes_utm() -> gpd.GeoDataFrame:
    """All 119 OSM lakes in EPSG:32643 with the final class and confidence."""
    g = gpd.read_file(ROOT / "data" / "lakes.gpkg", layer="lakes").to_crs(UTM)
    cls = pd.read_csv(OUT / "classification" / "lake_classes.csv")[["lake_id", "final_class", "confidence"]]
    return g.merge(cls, on="lake_id", how="left")


def city_boundary() -> gpd.GeoDataFrame:
    """Bengaluru boundary from OSM (cached by osmnx, same query as step 01)."""
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(ROOT / "data" / "osm_cache")
    return ox.geocode_to_gdf("Bengaluru, Karnataka, India").to_crs(UTM)


def map_axes(ax: plt.Axes, bounds: tuple, basemap: bool = True, pad: float = 1500) -> None:
    """Set map extent in metres, add the muted basemap, hide axes."""
    minx, miny, maxx, maxy = bounds
    ax.set_xlim(minx - pad, maxx + pad)
    ax.set_ylim(miny - pad, maxy + pad)
    ax.set_aspect("equal")
    if basemap:
        cx.add_basemap(ax, crs=f"EPSG:{UTM}", source=BASEMAP, attribution=False, zoom=11, alpha=0.9)
    ax.set_axis_off()
    fs.no_geo_labels(ax)


def lake_marks(ax: plt.Axes, g: gpd.GeoDataFrame, color, edge=None, small_ha: float = 40, dot: float = 11,
               zorder: int = 5) -> None:
    """True lake polygons, plus a dot at the centroid of lakes too small to see at city scale."""
    colors = color if isinstance(color, pd.Series) else pd.Series(color, index=g.index)
    g.plot(ax=ax, color=colors.tolist(), edgecolor=colors.tolist() if edge is None else edge, lw=0.5, zorder=zorder)
    small = (g.geometry.area / 1e4 < small_ha).to_numpy()
    cent = g[small].geometry.centroid
    ax.scatter(cent.x, cent.y, s=dot, c=colors[small].tolist(), edgecolors=C["surface"] if edge is None else edge,
               linewidths=0.4, zorder=zorder + 1)


def india_inset(ax: plt.Axes, city: gpd.GeoDataFrame) -> None:
    """India (Natural Earth, India point of view) with Karnataka and a Bengaluru dot, EPSG:7755."""
    india = gpd.read_file(ROOT / "data" / "basemap" / "ne_countries_ind_pov.gpkg")
    india = india[india["ADM0_A3"] == "IND"].to_crs(7755)
    states = gpd.read_file(ROOT / "data" / "basemap" / "ne_india_states.gpkg").to_crs(7755)
    india.plot(ax=ax, color=C["panel"], edgecolor=C["ink_muted"], lw=0.4)
    kar = states[states["name"] == "Karnataka"]
    kar.plot(ax=ax, color=C["no_data"], edgecolor=C["ink_secondary"], lw=0.4)
    pt = city.to_crs(7755).geometry.centroid.iloc[0]
    ax.scatter([pt.x], [pt.y], s=20, color=C["accent"], edgecolors=C["surface"], linewidths=0.6, zorder=5)
    ax.annotate("Bengaluru", (pt.x, pt.y), xytext=(7, -3), textcoords="offset points", fontsize=SIZE["tick"] - 0.5,
                color=C["ink"], va="top")
    kc = kar.geometry.iloc[0].representative_point()
    ax.annotate("Karnataka", (kc.x, kc.y), xytext=(-24, 16), textcoords="offset points", fontsize=SIZE["tick"] - 0.5,
                color=C["ink_secondary"], ha="right", arrowprops={"arrowstyle": "-", "color": C["ink_muted"], "lw": 0.5})
    ax.set_title("India", loc="left", fontsize=SIZE["tick"], color=C["ink_secondary"], weight=400)
    ax.set_aspect("equal")
    ax.set_axis_off()


# ---------------------------------------------------------------- F1 study area
def f1() -> None:
    lakes = lakes_utm()
    city = city_boundary()
    excluded = lakes["final_class"].eq("not a lake (excluded)")
    fig, gs = fs.figure(6.4, ncols=2, width_ratios=[3.7, 1.25], wspace=0.04)
    ax = fig.add_subplot(gs[0])
    map_axes(ax, city.total_bounds, pad=900)
    city.boundary.plot(ax=ax, color=C["ink_secondary"], lw=0.8, zorder=3)
    water = fs.TOKENS["ramp"]["light"]["water"][3]
    lake_marks(ax, lakes[~excluded], water)
    lake_marks(ax, lakes[excluded], C["no_data"], edge=C["ink_muted"])
    offsets = {"L001": (-5500, -2600), "L002": (3000, -3400), "L006": (4300, 1600), "L114": (-600, -4300)}
    for lid, (dx, dy) in offsets.items():
        c = lakes.loc[lakes["lake_id"] == lid].geometry.centroid.iloc[0]
        ax.annotate(REF[lid], (c.x, c.y), xytext=(c.x + dx, c.y + dy), fontsize=SIZE["annotation"], color=C["ink"],
                    weight=500, ha="center", va="center", zorder=12,
                    bbox={"boxstyle": "square,pad=0.15", "fc": C["surface"], "ec": "none", "alpha": 0.85},
                    arrowprops={"arrowstyle": "-", "color": C["ink_secondary"], "lw": 0.6, "shrinkA": 0, "shrinkB": 2})
    fs.scale_bar(ax, 10, x=0.04, y=0.035)
    fs.north_arrow(ax, x=0.94, y=0.88)

    side = gs[1].subgridspec(2, 1, height_ratios=[1.35, 1], hspace=0.08)
    india_inset(fig.add_subplot(side[0]), city)
    leg = fig.add_subplot(side[1])
    leg.set_axis_off()
    handles = [Patch(facecolor=water, edgecolor=water, label=f"Lake, area >= 3 ha\n(n = {(~excluded).sum()})"),
               Line2D([], [], marker="o", ls="", color=water, markeredgecolor=C["surface"], markersize=4.5,
                      label="Dot: lake under 40 ha,\nmarked at its centre"),
               Patch(facecolor=C["no_data"], edgecolor=C["ink_muted"],
                     label=f"Mapped as water, not a\nlake; excluded (n = {excluded.sum()})"),
               Line2D([], [], color=C["ink_secondary"], lw=0.8, label="Bengaluru boundary")]
    leg.legend(handles=handles, loc="upper left", fontsize=SIZE["legend"], labelspacing=1.0, handlelength=1.4)

    lc = pd.read_csv(OUT / "classification" / "lake_classes.csv")
    check("F1", "lakes plotted (not excluded)", int((~excluded).sum()), "outputs/classification/lake_classes.csv",
          int((lc["final_class"] != "not a lake (excluded)").sum()))
    check("F1", "lakes excluded (not a lake)", int(excluded.sum()), "data/lake_flags.csv",
          int(pd.read_csv(ROOT / "data" / "lake_flags.csv")["flag"].eq("not_a_lake").sum()))
    bel = float(lakes.loc[lakes["lake_id"] == "L001"].geometry.area.iloc[0] / 1e4)
    check("F1", "Bellandur polygon area, ha (EPSG:32643)", round(bel, 2), "data/lakes.gpkg (area_ha)",
          round(float(gpd.read_file(ROOT / "data" / "lakes.gpkg", layer="lakes").set_index("lake_id").loc["L001", "area_ha"]), 2))
    fs.finish(fig, "F1_study_area", "117 lakes of at least 3 ha inside Bengaluru",
              "OpenStreetMap water polygons at true size and shape (UTM 43N). Labelled: the four reference lakes.",
              f"Sources: lakes and city boundary (c) OpenStreetMap contributors (ODbL); India (India point of view) and "
              f"Karnataka: Natural Earth 1:10m. {BASEMAP_CREDIT}. Map: UTM 43N (EPSG:32643); inset: EPSG:7755.")


# ---------------------------------------------------------------- F2 fingerprint
MONTHS_JD = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def class_month_curves() -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Per-lake mean S1 water by calendar month (non-intervention months), the lake classes, city rain by month."""
    s = pd.read_csv(OUT / "monthly_series.csv", usecols=["lake_id", "month", "s1_water_frac", "rain_mm", "intervention_month"])
    s["m"] = s["month"].str[5:7].astype(int)
    cls = pd.read_csv(OUT / "classification" / "lake_classes.csv").set_index("lake_id")["final_class"]
    keep = s[~s["intervention_month"] & s["lake_id"].map(cls).isin(fs.CLASSES)]
    per_lake = keep.groupby(["lake_id", "m"])["s1_water_frac"].mean().unstack()
    rain = s.dropna(subset=["rain_mm"]).groupby(["month", "m"])["rain_mm"].mean().groupby("m").mean()
    return per_lake, cls, rain


def thumbnail(ax: plt.Axes, name: str, ym: str, lid: str, lakes: gpd.GeoDataFrame) -> dict:
    """Landsat true-colour GeoTIFF from step 12a with the OSM shoreline, a 1 km bar and the scene date."""
    prov = json.loads((OUT / "figures" / "data" / "landsat_thumbnails_provenance.json").read_text(encoding="utf-8"))
    rec = next(r for r in prov["scenes"] if r["lake"] == name and r["month"] == ym)
    with rasterio.open(ROOT / rec["file"]) as src:
        img = np.moveaxis(src.read([1, 2, 3]), 0, -1)
        l, b, r, t = src.bounds
    ax.imshow(img, extent=(l, r, b, t), interpolation="nearest")
    lakes[lakes["lake_id"] == lid].boundary.plot(ax=ax, color=C["surface"], lw=0.7, ls=(0, (3, 1.5)))
    ax.set_xlim(l, r); ax.set_ylim(b, t)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    x0, y0 = l + 0.06 * (r - l), b + 0.06 * (t - b)
    ax.add_patch(Rectangle((x0, y0), 1000, (t - b) * 0.012, color=C["surface"], zorder=5))
    ax.text(x0 + 500, y0 + (t - b) * 0.03, "1 km", color=C["surface"], ha="center", va="bottom",
            fontsize=SIZE["tick"] - 0.5, weight=600)
    return rec


def f2() -> None:
    lakes = lakes_utm()
    per_lake, cls, rain = class_month_curves()
    dry = pd.read_csv(OUT / "landsat_dry_season_yearly.csv").set_index(["lake_id", "year"])
    fig, gs = fs.figure(6.3, nrows=2, height_ratios=[0.72, 1.45], hspace=0.36, pad_left=0.5, pad_bottom=0.3, pad_top=0.1)
    top = gs[0].subgridspec(1, 3, wspace=0.1)
    scenes = [("Bellandur", "2017-03", "L001", 2017, "Bellandur, weed mats (2017)"),
              ("Bellandur", "2023-03", "L001", 2023, "Bellandur, drained (2023)"),
              ("Jakkur", "2024-03", "L006", 2024, "Jakkur, open water (2024)")]
    for i, (name, ym, lid, yr, label) in enumerate(scenes):
        ax = fig.add_subplot(top[i])
        rec = thumbnail(ax, name, ym, lid, lakes)
        fs.no_geo_labels(ax)
        d = dry.loc[(lid, yr)]
        fs.panel_title(ax, "abc"[i], label)
        ax.text(0.0, -0.05, f"Landsat {pd.Timestamp(rec['scene_date']):%d %b %Y}. Jan-Apr {yr} shares:\nwater "
                f"{d['water_frac']:.0%}, wet green {d['wet_green_frac']:.0%}, dry green {d['dry_green_frac']:.0%}, "
                f"bare {d['bare_frac']:.0%}", transform=ax.transAxes, va="top", fontsize=SIZE["tick"] - 1,
                color=C["ink_secondary"], linespacing=1.35)
        check("F2", f"{name} Jan-Apr {yr} wet green share", round(float(d["wet_green_frac"]), 4),
              "outputs/landsat_dry_season_yearly.csv",
              round(float(pd.read_csv(OUT / "landsat_dry_season_yearly.csv").query("lake_id == @lid and year == @yr")["wet_green_frac"].iloc[0]), 4))

    bottom = gs[1].subgridspec(2, 2, height_ratios=[3.2, 1], width_ratios=[1, 0.42], hspace=0.16, wspace=0.0)
    ax = fig.add_subplot(bottom[0, 0])
    x = np.arange(1, 13)
    ends = []
    for c in fs.CLASSES:
        sub = per_lake[per_lake.index.map(cls) == c]
        med, q1, q3 = sub.median(), sub.quantile(0.25), sub.quantile(0.75)
        col = class_color(c)
        ax.fill_between(x, q1, q3, color=col, alpha=0.13, lw=0)
        ax.plot(x, med, color=col, lw=fs.STROKE["data_line_pt"], marker="o", ms=3)
        ends.append((f"{fs.LABELS[c]} (n = {len(sub)})", float(med.iloc[-1]), col))
    ax.set_xlim(0.7, 12.3)
    ax.set_ylim(0, 1)
    ax.set_ylabel("Sentinel-1 water\n(share of lake area)")
    ax.set_xticks(x)
    ax.tick_params(axis="x", labelbottom=False)
    ax.grid(axis="y")
    fs.end_labels(ax, 12.3, ends, min_gap=0.085, x_text=12.7)
    fs.panel_title(ax, "d", "Median lake per class, line; middle half of lakes, band")
    rax = fig.add_subplot(bottom[1, 0], sharex=ax)
    rax.bar(x, rain.reindex(x), color=C["no_data"], width=0.62)
    rax.set_ylabel("Rain (mm)")
    rax.set_xticks(x, MONTHS_JD)
    rax.set_ylim(0, rain.max() * 1.1)
    rax.yaxis.set_major_locator(plt.MaxNLocator(2))
    rax.text(12.7, rain.max() * 0.55, "  Monthly rain, CHIRPS\n  (mean of lakes, 2017-2026)", fontsize=SIZE["annotation"],
             color=C["ink_secondary"], va="center", clip_on=False)
    sub = per_lake[per_lake.index.map(cls) == "persistent open water"]
    s = pd.read_csv(OUT / "monthly_series.csv")
    s = s[~s["intervention_month"] & s["lake_id"].isin(sub.index) & s["month"].str.endswith("-04")]
    check("F2", "open water class, April median of lake means", round(float(sub[4].median()), 4),
          "outputs/monthly_series.csv (independent groupby)", round(float(s.groupby("lake_id")["s1_water_frac"].mean().median()), 4))
    check("F2", "open water class n lakes", len(sub), "outputs/classification/lake_classes.csv",
          int((pd.read_csv(OUT / "classification" / "lake_classes.csv")["final_class"] == "persistent open water").sum()))
    fs.finish(fig, "F2_fingerprint", "Open-water lakes stay wet all year; the others barely rise in the monsoon",
              "Landsat true colour with the OSM shoreline (dashed), and the average year of Sentinel-1 water by lake class.",
              "Sources: Landsat 8/9 C2 L2 (USGS, Earth Engine); outputs/landsat_dry_season_yearly.csv, outputs/monthly_series.csv, "
              "outputs/classification/lake_classes.csv. Green = NDVI > 0.3 split at NDMI 0.34; NDVI alone cannot tell floating weeds from dry-bed grass.")


# ---------------------------------------------------------------- F3 class map
CONF = ["high", "moderate", "low"]


def f3() -> None:
    lakes = lakes_utm()
    city = city_boundary()
    classed = lakes[lakes["final_class"].isin(fs.CLASSES)]
    excluded = lakes[lakes["final_class"].eq("not a lake (excluded)")]
    fig, gs = fs.figure(6.2, ncols=2, width_ratios=[3.3, 1.65], wspace=0.08)
    ax = fig.add_subplot(gs[0])
    map_axes(ax, city.total_bounds, pad=900)
    city.boundary.plot(ax=ax, color=C["ink_muted"], lw=0.7, zorder=3)
    order = classed.assign(o=classed["confidence"].map({"low": 0, "moderate": 1, "high": 2})).sort_values("o")
    cols = pd.Series([class_color(c, confidence=k) for c, k in zip(order["final_class"], order["confidence"])], index=order.index)
    lake_marks(ax, order, cols, dot=14)
    lake_marks(ax, excluded, C["no_data"], edge=C["ink_muted"], dot=14)
    fs.scale_bar(ax, 10, x=0.04, y=0.035)
    fs.north_arrow(ax, x=0.94, y=0.88)

    side = gs[1].subgridspec(3, 1, height_ratios=[0.22, 1.0, 1.0], hspace=0.1)
    bx = fig.add_subplot(side[1])
    counts = pd.read_csv(OUT / "classification" / "final_class_counts.csv").set_index("final_class")
    step = 1.5  # vertical spacing per class: label, bar, breakdown
    for i, c in enumerate(fs.CLASSES):
        y, left = i * step, 0
        for k in CONF:
            n = int(counts.loc[c, k])
            if n:
                bx.barh(y, n, left=left, height=0.4, color=class_color(c, confidence=k), edgecolor=C["surface"], lw=1)
            left += n
        bx.text(-1.5, y - 0.32, fs.LABELS[c], fontsize=SIZE["annotation"], color=C["ink"], va="bottom", ha="left")
        bx.text(left + 1.5, y, f"{left}", fontsize=SIZE["annotation"], color=C["ink"], va="center", weight=600)
        detail = ", ".join(f"{int(counts.loc[c, k])} {k}" for k in CONF)
        bx.text(-1.5, y + 0.3, detail, fontsize=SIZE["tick"] - 1, color=C["ink_secondary"], va="top")
    bx.set_ylim((len(fs.CLASSES) - 1) * step + 0.75, -0.75)
    bx.set_xlim(-1.5, 80)
    bx.set_axis_off()
    fs.panel_title(bx, "b", "Lakes per class and confidence")
    fs.panel_title(ax, "a", "Final class (dry-season rule, median of non-intervention years)")
    lx = fig.add_subplot(side[2])
    lx.set_axis_off()
    handles = []
    for k, lab in zip(CONF, ["High: rule, k-means and GMM agree", "Moderate: one of the two agrees", "Low: neither agrees"]):
        handles.append(tuple(Patch(facecolor=class_color(c, confidence=k), edgecolor="none") for c in fs.CLASSES))
    from matplotlib.legend_handler import HandlerTuple
    lx.legend(handles + [Patch(facecolor=C["no_data"], edgecolor=C["ink_muted"])],
              ["High: rule, k-means and GMM agree", "Moderate: one of them agrees", "Low: neither agrees",
               f"Not a lake, excluded (n = {len(excluded)})"],
              handler_map={tuple: HandlerTuple(ndivide=None, pad=0)}, loc="upper left", fontsize=SIZE["legend"],
              handlelength=3.2, labelspacing=0.9, title="Confidence (lighter = less sure)", title_fontsize=SIZE["legend"],
              alignment="left")
    raw = pd.read_csv(OUT / "classification" / "lake_classes.csv")
    for c, k in [("persistent open water", "high"), ("weed-covered water", "high"), ("low water / dry vegetated bed", "low")]:
        check("F3", f"{c} / {k} confidence count", int(counts.loc[c, k]), "outputs/classification/lake_classes.csv",
              int(((raw["final_class"] == c) & (raw["confidence"] == k)).sum()))
    check("F3", "lakes drawn with a class", len(classed), "outputs/classification/lake_classes.csv",
          int(raw["final_class"].isin(fs.CLASSES).sum()))
    fs.finish(fig, "F3_lake_classes", "Most lakes (68 of 117) hold open water; none of the 7 weed-covered lakes is certain",
              "Dry-season rule on Landsat Jan-Apr water and wet green; confidence = agreement with k-means and GMM.",
              f"Sources: outputs/classification/lake_classes.csv, final_class_counts.csv; lakes (c) OpenStreetMap contributors. "
              f"{BASEMAP_CREDIT}. UTM 43N. Green shares: NDVI > 0.3 cannot separate floating weeds from dry-bed grass.")


# ---------------------------------------------------------------- F4 rain dependence
SCORE_BREAKS = [0.2, 0.4, 0.6, 0.8]


def f4() -> None:
    sc = pd.read_csv(OUT / "score" / "dry_season_wetness_scores.csv")
    ly = pd.read_csv(OUT / "score" / "dry_season_wetness_lake_years.csv")
    lakes = lakes_utm().merge(sc[["lake_id", "score", "slope_per_100mm"]], on="lake_id", how="left")
    city = city_boundary()
    fig, gs = fs.figure(5.3, ncols=2, width_ratios=[1.1, 1.0], wspace=0.1, pad_left=0.45, pad_bottom=0.42)
    ax = fig.add_subplot(gs[0])
    slope = sc["slope_per_100mm"].dropna()
    bins = np.arange(-0.15, 0.1501, 0.01)
    ax.hist(slope.clip(-0.149, 0.149), bins=bins, color=C["no_data"], edgecolor=C["surface"], lw=0.8)
    ax.axvline(0, color=C["ink"], lw=0.8)
    for v in (-0.05, 0.05):
        ax.axvline(v, color=C["ink_muted"], lw=0.6, ls=(0, (2, 2)))
    med, q1, q3 = slope.median(), slope.quantile(0.25), slope.quantile(0.75)
    beyond = int((slope.abs() > 0.05).sum())
    ax.set_ylim(0, ax.get_ylim()[1] * 1.25)
    ymax = ax.get_ylim()[1]
    ax.annotate(f"Median {med:+.4f}\nmiddle half {q1:+.3f} to {q3:+.3f}", (med, ymax * 0.76), xytext=(-0.145, ymax * 0.97),
                fontsize=SIZE["annotation"], color=C["ink"], va="top",
                arrowprops={"arrowstyle": "-", "color": C["ink_secondary"], "lw": 0.6})
    ax.text(0.148, ymax * 0.97, f"{beyond} of {len(slope)} lakes\nbeyond +/-0.05", fontsize=SIZE["annotation"],
            color=C["ink_secondary"], va="top", ha="right")
    rain = ly["rain_monsoon_mm"]
    city_mean = ly.groupby("water_year")["rain_monsoon_mm"].mean()
    ax.text(0.148, ymax * 0.72, f"Monsoon rain, Jun-Nov:\n{rain.min():,.0f}-{rain.max():,.0f} mm\nacross lake-years;\n"
            f"city mean {city_mean.min():,.0f} mm\n({city_mean.idxmin()}) to {city_mean.max():,.0f} mm\n({city_mean.idxmax()})",
            fontsize=SIZE["tick"] - 0.5, color=C["ink_secondary"], va="top", ha="right", linespacing=1.35)
    ax.set_xlabel("Change in dry-season wetness per 100 mm more monsoon rain")
    ax.set_ylabel("Lakes")
    ax.set_xlim(-0.15, 0.15)
    ax.grid(axis="y")
    fs.panel_title(ax, "a", "Rain dependence of each lake (Theil-Sen slope)")

    right = gs[1].subgridspec(2, 1, height_ratios=[4.2, 1], hspace=0.02)
    mx = fig.add_subplot(right[0])
    map_axes(mx, city.total_bounds, pad=900)
    city.boundary.plot(ax=mx, color=C["ink_muted"], lw=0.7, zorder=3)
    ramp = fs.TOKENS["ramp"]["light"]["water"]
    labels = ["below 0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", "0.8 or more"]
    scored = lakes[lakes["score"].notna()].copy()
    scored["bin"] = np.digitize(scored["score"], SCORE_BREAKS)
    scored = scored.sort_values("score")
    lake_marks(mx, scored, pd.Series([ramp[b] for b in scored["bin"]], index=scored.index), dot=12)
    excluded = lakes["final_class"].eq("not a lake (excluded)")
    unscored = lakes[lakes["score"].isna() & ~excluded]
    lake_marks(mx, unscored, C["surface"], edge=C["ink_secondary"], dot=12)
    lake_marks(mx, lakes[excluded], C["no_data"], edge=C["ink_muted"], dot=12)
    fs.scale_bar(mx, 10, x=0.04, y=0.035)
    fs.panel_title(mx, "b", "Dry-season wetness score per lake")
    lx = fig.add_subplot(right[1])
    lx.set_axis_off()
    handles = [Patch(facecolor=ramp[i], label=f"{labels[i]} ({(scored['bin'] == i).sum()})") for i in range(5)]
    handles += [Patch(facecolor=C["surface"], edgecolor=C["ink_secondary"], label=f"too few years ({len(unscored)})"),
                Patch(facecolor=C["no_data"], edgecolor=C["ink_muted"], label=f"not a lake ({int(excluded.sum())})")]
    lx.legend(handles=handles, loc="upper left", ncol=3, fontsize=SIZE["legend"] - 0.5, columnspacing=1.0,
              handlelength=1.0, title="Score = predicted Jan-Apr wetness after a 638 mm monsoon (lakes)",
              title_fontsize=SIZE["legend"] - 0.5, alignment="left")
    check("F4", "median rain slope", round(float(med), 6), "outputs/score/dry_season_wetness_scores.csv",
          round(float(pd.read_csv(OUT / "score" / "dry_season_wetness_scores.csv")["slope_per_100mm"].median()), 6))
    check("F4", "lakes beyond +/-0.05", beyond, "outputs/score/dry_season_wetness_scores.csv",
          int((pd.read_csv(OUT / "score" / "dry_season_wetness_scores.csv")["slope_per_100mm"].abs() > 0.05).sum()))
    check("F4", "max lake-year monsoon rain (mm)", round(float(rain.max()), 1), "outputs/score/dry_season_wetness_lake_years.csv",
          round(float(pd.read_csv(OUT / "score" / "dry_season_wetness_lake_years.csv")["rain_monsoon_mm"].max()), 1))
    check("F4", "lakes scored", len(scored), "outputs/score/dry_season_wetness_scores.csv",
          int(pd.read_csv(OUT / "score" / "dry_season_wetness_scores.csv")["score"].notna().sum()))
    check("F4", "P10 monsoon rain used for the score (mm)", 638, "outputs/score/score_provenance.json (rain_p10_mm)",
          int(round(json.loads((OUT / "score" / "score_provenance.json").read_text(encoding="utf-8"))["rain_p10_mm"])))
    fs.finish(fig, "F4_rain_dependence", "Monsoon rain barely changes how wet a lake is in the dry season",
              "Jan-Apr wetness = Landsat water + wet green. The score therefore measures persistence, not water left "
              "unexplained by rain.",
              "Sources: outputs/score/dry_season_wetness_scores.csv, dry_season_wetness_lake_years.csv (Landsat 8/9, CHIRPS); "
              f"lakes (c) OpenStreetMap contributors. {BASEMAP_CREDIT}. Wet green: NDVI > 0.3 and NDMI > 0.34.")


# ---------------------------------------------------------------- F5 switches
T0, T1 = pd.Timestamp("2017-01-01"), pd.Timestamp("2026-11-01")


def month_ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(str(s)[:7] + "-01")


def documented() -> pd.DataFrame:
    """Documented events for the figure: intervention starts/ends + the independent-test events, with lake ids."""
    lakes = gpd.read_file(ROOT / "data" / "lakes.gpkg", layer="lakes")[["lake_id", "name"]]
    iv = pd.read_csv(ROOT / "data" / "interventions.csv")
    rows = [{"name": r.lake_name, "date": month_ts(r.start), "what": r.type.split(" /")[0]} for r in iv.itertuples()]
    ev = pd.read_csv(ROOT / "data" / "documented_events.csv")
    rows += [{"name": r.lake_name, "date": pd.Timestamp(f"{r.date}-07-01") if len(str(r.date)) == 4 else month_ts(r.date),
              "what": r.event, "precision": r.date_precision} for r in ev.itertuples()]
    d = pd.DataFrame(rows).merge(lakes, on="name", how="left")
    return d.drop_duplicates(["lake_id", "date"])


def interventions() -> pd.DataFrame:
    lakes = gpd.read_file(ROOT / "data" / "lakes.gpkg", layer="lakes")[["lake_id", "name"]]
    iv = pd.read_csv(ROOT / "data" / "interventions.csv").merge(lakes, left_on="lake_name", right_on="name")
    iv["t0"] = pd.to_datetime(iv["start"])
    iv["t1"] = pd.to_datetime(iv["end"]).fillna(T1)
    return iv


def f5() -> None:
    per = pd.read_csv(OUT / "switches" / "lake_periods.csv")
    ev = pd.read_csv(OUT / "switches" / "switch_events.csv")
    doc, iv = documented(), interventions()
    s = pd.read_csv(OUT / "monthly_series.csv", usecols=["lake_id", "month", "s1_water_frac"])
    first = per.groupby("lake_id").first()
    first_switch = ev.groupby("lake_id")["date"].min()
    order = first.assign(o=first["class"].map({c: i for i, c in enumerate(fs.CLASSES)}),
                         fsw=first_switch.reindex(first.index).fillna("9999")).sort_values(["o", "fsw"]).index.tolist()
    row = {lid: i for i, lid in enumerate(order)}
    fig, gs = fs.figure(8.8, nrows=2, height_ratios=[3.1, 1.6], hspace=0.32, pad_left=1.15, pad_bottom=0.3)
    ax = fig.add_subplot(gs[0])
    for r in per.itertuples():
        t0, t1 = month_ts(r.start), month_ts(r.end) + pd.offsets.MonthBegin(1)
        ax.barh(row[r.lake_id], (t1 - t0).days, left=t0, height=0.86, color=class_color(r._5, confidence=r.confidence), lw=0)
    for r in iv.itertuples():
        if r.lake_id in row:
            ax.barh(row[r.lake_id], (r.t1 - r.t0).days, left=r.t0, height=0.86, facecolor="none", hatch="//////",
                    edgecolor=C["ink"], lw=0)
    ax.scatter([month_ts(d) + pd.Timedelta(days=14) for d in ev["date"]], [row[l] for l in ev["lake_id"]], marker="|",
               s=22, color=C["ink"], lw=1.0, zorder=4)
    d_in = doc[doc["lake_id"].isin(row)]
    ax.scatter(d_in["date"] + pd.Timedelta(days=14), [row[l] for l in d_in["lake_id"]], marker="D", s=16, color=C["accent"],
               edgecolors=C["surface"], linewidths=0.5, zorder=5)
    labelled = sorted(set(d_in["lake_id"]) | set(REF), key=lambda l: row[l])
    groups: list[list[str]] = []
    for l in labelled:  # neighbouring rows share one label so names never overlap
        if groups and row[l] - row[groups[-1][-1]] <= 2:
            groups[-1].append(l)
        else:
            groups.append([l])
    nm = lambda l: per.loc[per["lake_id"] == l, "name"].iloc[0].replace(" Lake", "")  # noqa: E731
    ax.set_yticks([np.mean([row[l] for l in g]) for g in groups], [" / ".join(nm(l) for l in g) for g in groups],
                  fontsize=SIZE["tick"] - 0.5)
    ax.set_ylim(len(order) - 0.5, -0.5)
    ax.set_xlim(T0, T1)
    ax.xaxis.set_major_locator(matplotlib.dates.YearLocator())
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%Y"))
    ax.grid(axis="x")
    ax.tick_params(axis="y", length=2)
    bounds = [first["class"].map({c: i for i, c in enumerate(fs.CLASSES)}).reindex(order).tolist().index(i) for i in (1, 2)]
    for b in bounds:
        ax.axhline(b - 0.5, color=C["ink_secondary"], lw=0.5)
    fs.panel_title(ax, "a", f"All {len(order)} lakes, one row each, grouped by class at the start of the record")
    handles = [Patch(color=class_color(c), label=fs.LABELS[c]) for c in fs.CLASSES]
    handles += [Patch(color=C["no_data"], label="No dry season in period"),
                Patch(facecolor="none", hatch="//////", edgecolor=C["ink"], lw=0, label="Documented intervention"),
                Line2D([], [], marker="|", ls="", color=C["ink"], markersize=7, label=f"Agreed switch (n = {len(ev)})"),
                Line2D([], [], marker="D", ls="", color=C["accent"], markersize=4.5, label="Documented event")]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.42, -0.035), ncol=4, fontsize=SIZE["legend"] - 0.5,
              handlelength=1.2, columnspacing=1.0)

    small = gs[1].subgridspec(2, 2, hspace=0.62, wspace=0.12)
    ex = [("L001", "Bellandur: drained Apr 2019"), ("L114", "Nayandahalli: treated water from Feb 2023"),
          ("L037", "Kaggadasapura: restoration 2024"), ("L014", "Nagawara: drained Feb 2026")]
    for k, (lid, title) in enumerate(ex):
        a = fig.add_subplot(small[k // 2, k % 2])
        ts = s[s["lake_id"] == lid].assign(t=lambda d: pd.to_datetime(d["month"] + "-15"))
        for r in iv[iv["lake_id"] == lid].itertuples():
            a.axvspan(r.t0, r.t1, facecolor="none", hatch="//////", edgecolor=C["rule"], lw=0)
        for r in per[per["lake_id"] == lid].itertuples():
            a.fill_between([month_ts(r.start), month_ts(r.end) + pd.offsets.MonthBegin(1)], -0.13, -0.05,
                           color=class_color(r._5, confidence=r.confidence), lw=0)
        a.plot(ts["t"], ts["s1_water_frac"], color=C["ink"], lw=1.0)
        for dte in ev.loc[ev["lake_id"] == lid, "date"]:
            a.axvline(month_ts(dte) + pd.Timedelta(days=14), color=C["ink_secondary"], lw=0.8, ls=(0, (3, 2)))
        for dte in doc.loc[doc["lake_id"] == lid, "date"]:
            a.scatter([dte + pd.Timedelta(days=14)], [1.04], marker="D", s=16, color=C["accent"], clip_on=False, zorder=5)
        a.set_xlim(T0, T1)
        a.set_ylim(-0.14, 1)
        a.spines["bottom"].set_visible(False)
        a.xaxis.set_major_locator(matplotlib.dates.YearLocator(2))
        a.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%Y"))
        a.set_yticks([0, 0.5, 1])
        if k % 2:
            a.set_yticklabels([])
        else:
            a.set_ylabel("S1 water", fontsize=SIZE["tick"])
        fs.panel_title(a, "bcde"[k], title)
    check("F5", "agreed switch events plotted", len(ev), "outputs/switches/switch_events.csv",
          len(pd.read_csv(OUT / "switches" / "switch_events.csv")))
    check("F5", "lakes in timeline", len(order), "outputs/switches/lake_periods.csv",
          pd.read_csv(OUT / "switches" / "lake_periods.csv")["lake_id"].nunique())
    check("F5", "Bellandur first switch date", ev.loc[ev["lake_id"] == "L001", "date"].min(), "outputs/switches/switch_events.csv",
          pd.read_csv(OUT / "switches" / "switch_events.csv").query("lake_id == 'L001'")["date"].min())
    check("F5", "Nagawara Feb 2026 S1 water", round(float(s.query("lake_id == 'L014' and month == '2026-02'")["s1_water_frac"].iloc[0]), 3),
          "outputs/monthly_series.csv", 0.0 if False else round(float(pd.read_csv(OUT / "monthly_series.csv").query(
              "lake_id == 'L014' and month == '2026-02'")["s1_water_frac"].iloc[0]), 3))
    fs.finish(fig, "F5_switches", f"{ev['lake_id'].nunique()} of {len(order)} lakes switched behaviour at least once since 2017",
              "Agreed switch: a Sentinel-1 break found by 2 of 3 methods. b-e: monthly water (line), switches (dashed), period class (strip).",
              "Sources: outputs/switches/lake_periods.csv, switch_events.csv; outputs/monthly_series.csv; documented dates: "
              "data/interventions.csv, data/documented_events.csv (news reports, dates supplied by the user).")


# ---------------------------------------------------------------- F6 validation
SETTINGS = [("A k=3.0", "A  harmonic model (declared)"), ("B pen=2.0x", "B  PELT breaks (declared)"),
            ("C states", "C  2-year states (declared)"), ("Agreed (>=2 of 3, main)", "Agreed, 2 of 3 (declared)"),
            ("POST-HOC agreed, 12-mo window", "POST-HOC: agreed, 12-month window"),
            ("POST-HOC B dates, A or C within 12 mo", "POST-HOC: B dates, A or C in 12 months")]


def f6() -> None:
    t = pd.read_csv(OUT / "switches" / "independent_test.csv")
    units = pd.read_csv(OUT / "validation" / "h1_units.csv")
    h1 = pd.read_csv(OUT / "validation" / "h1_results.csv").set_index("parameter")
    fig, gs = fs.figure(7.6, nrows=3, height_ratios=[1.0, 0.2, 1.1], hspace=0.42, pad_left=0.4, pad_bottom=0.62)
    head = fig.add_subplot(gs[0])
    head.set_axis_off()
    head.set_title(r"$\bf{a}$  Independent test, events never used in design. Filled = detected in window; "
                   "number = lag (months)", loc="left", fontsize=SIZE["panel_title"] - 0.5,
                   color=C["ink"], weight=400, x=-0.04)
    ax = fig.add_subplot(gs[0].subgridspec(1, 2, width_ratios=[0.36, 1], wspace=0)[1])
    events = t[["lake_name", "date", "precision", "window_months"]].drop_duplicates().reset_index(drop=True)
    for j, (key, label) in enumerate(SETTINGS):
        sub = t[t["method_setting"] == key].set_index(["lake_name", "date"])
        hits = 0
        for i, e in events.iterrows():
            r = sub.loc[(e["lake_name"], e["date"])]
            lag, hit = r["nearest_lag_months"], bool(r["detected"])
            hits += hit
            ax.scatter(i, j, s=60, marker="o", facecolor=C["ink"] if hit else C["surface"], edgecolor=C["ink"], lw=0.9, zorder=3)
            ax.text(i + 0.17, j, "none" if pd.isna(lag) else f"{lag:+.0f}", va="center", fontsize=SIZE["annotation"] - 0.5,
                    color=C["ink"] if hit else C["ink_secondary"])
        ax.text(len(events) - 0.15, j, f"{hits}/{len(events)}", va="center", ha="left", fontsize=SIZE["annotation"],
                weight=600, color=C["ink"])
        if key == "Agreed (>=2 of 3, main)":
            check("F6", "agreed method hits on independent test", hits, "outputs/switches/independent_test.csv",
                  int(t.loc[t["method_setting"] == key, "detected"].sum()))
    ax.axhline(3.5, color=C["ink_secondary"], lw=0.6, ls=(0, (2, 2)))
    ax.set_yticks(range(len(SETTINGS)), [lab for _, lab in SETTINGS])
    ax.set_xticks(range(len(events)), [f"{e.lake_name.replace(' Lake', '')}\n{e.date}\n±{e.window_months} mo"
                                       for e in events.itertuples()], fontsize=SIZE["tick"] - 0.5)
    ax.tick_params(axis="both", length=0)
    ax.set_xlim(-0.5, len(events) + 0.3)
    ax.set_ylim(len(SETTINGS) - 0.5, -0.75)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.text(len(events) - 0.15, -0.7, "hits", fontsize=SIZE["tick"] - 0.5, color=C["ink_secondary"], ha="left")

    tx = fig.add_subplot(gs[1])
    tx.set_axis_off()
    tx.text(0.0, 0.5, "FROZEN hypothesis H1 (declared 2026-12-03, before any comparison): lakes with persistent water have "
            "HIGHER ammonical-N and fecal\ncoliform than low-water lakes. Result: not supported; the direction is reversed. "
            "Unit = one lake and class period;\nKSPCB samples paired with the satellite class of the same water year.",
            fontsize=SIZE["annotation"] - 0.5, color=C["ink"], va="center", linespacing=1.4, transform=tx.transAxes)
    params = [("ammonical_n_mg_l", "Ammonical nitrogen (mg/L)", False), ("fecal_coliform_mpn_100ml", "Fecal coliform (MPN/100 mL)", True)]
    bottom = gs[2].subgridspec(1, 2, wspace=0.32)
    groups = [("persistent", "Persistent water\n(open or weed-covered)", C["open_water"]),
              ("low water", "Low water /\ndry vegetated bed", C["low_water"])]
    rng = np.random.default_rng(0)
    for k, (col, lab, logy) in enumerate(params):
        bx = fig.add_subplot(bottom[k])
        data = [units.loc[units["group"] == g, col].dropna() for g, _, _ in groups]
        bp = bx.boxplot(data, widths=0.42, showfliers=False, patch_artist=True, medianprops={"color": C["ink"], "lw": 1.4},
                        whiskerprops={"color": C["ink_secondary"], "lw": 0.7}, capprops={"color": C["ink_secondary"], "lw": 0.7})
        for patch, (_, _, colr) in zip(bp["boxes"], groups):
            patch.set_facecolor(C["surface"]); patch.set_edgecolor(colr); patch.set_linewidth(1.2)
        for i, ((_, _, colr), d) in enumerate(zip(groups, data)):
            bx.scatter(i + 1 + rng.uniform(-0.17, 0.17, len(d)), d, s=9, color=colr, alpha=0.75, lw=0, zorder=3)
        if logy:
            bx.set_yscale("log")
        bx.set_xticks([1, 2], [f"{l}\nn = {len(d)} lake units" for (_, l, _), d in zip(groups, data)], fontsize=SIZE["tick"] - 0.5)
        bx.set_ylabel(lab)
        bx.grid(axis="y", which="major")
        top = bx.get_ylim()[1]
        bx.set_ylim(top=top * (6 if logy else 1.45))
        r = h1.loc[col]
        fmt = ",.0f" if logy else ".2f"
        bx.text(0.03, 0.97, f"Medians {r['median_persistent']:{fmt}} vs {r['median_low_water']:{fmt}}\n"
                f"U = {r['U']:,.1f}, one-sided p = {r['p_one_sided']:.2f}\nCliff's delta {r['cliffs_delta']:+.2f} "
                f"(95% CI {r['cliffs_delta_ci_lo']:+.2f} to {r['cliffs_delta_ci_hi']:+.2f})",
                transform=bx.transAxes, va="top", fontsize=SIZE["annotation"] - 0.5, color=C["ink"])
        fs.panel_title(bx, "bc"[k], lab.split(" (")[0] + " (FROZEN H1)")
        check("F6", f"H1 {col} median, persistent", round(float(np.median(data[0])), 4), "outputs/validation/h1_results.csv",
              round(float(r["median_persistent"]), 4))
    check("F6", "H1 units, persistent", int((units["group"] == "persistent").sum()), "outputs/validation/h1_results.csv",
          int(h1.loc["ammonical_n_mg_l", "n_persistent"]))
    fs.finish(fig, "F6_validation", "Switches match 5 of 6 documented events; pollution data do not support H1",
              "a: above the dashed line, settings declared before testing; below, post-hoc checks. "
              "b, c: KSPCB data, used for validation only.",
              "Sources: outputs/switches/independent_test.csv; outputs/validation/h1_results.csv, h1_units.csv (KSPCB monthly "
              "lake reports, Jul 2023 - Oct 2026, high + medium station matches); data/documented_events.csv.")


# ---------------------------------------------------------------- F7 catchments
BUILT_BREAKS = [0.2, 0.4, 0.6, 0.8]
LARGE_PLANT_HA = 0.5


def distance_strip(ax: plt.Axes, df: pd.DataFrame, col: str, rng: np.random.Generator) -> None:
    """Distance (km, log axis) per lake by class: dots + median bar + median label."""
    for i, c in enumerate(fs.CLASSES):
        v = df.loc[df["final_class"] == c, col].clip(lower=0.005)
        ax.scatter(v, i + rng.uniform(-0.18, 0.18, len(v)), s=10, color=class_color(c), alpha=0.75, lw=0)
        m = float(v.median())
        ax.plot([m, m], [i - 0.32, i + 0.32], color=C["ink"], lw=1.6)
        ax.text(m, i - 0.36, f"median {m:.2f} km", fontsize=SIZE["tick"] - 1, color=C["ink"], ha="center", va="bottom")
    ax.set_xscale("log")
    ax.set_xlim(0.004, 15)
    ax.set_xticks([0.01, 0.1, 1, 10], ["0.01", "0.1", "1", "10"])
    ax.set_yticks(range(3), [f"{fs.LABELS[c]}\n(n = {(df['final_class'] == c).sum()})" for c in fs.CLASSES],
                  fontsize=SIZE["tick"] - 0.5)
    ax.set_ylim(2.6, -0.7)
    ax.grid(axis="x")
    ax.set_xlabel("Distance from lake to nearest plant (km, log scale)")


def f7() -> None:
    inc = gpd.read_file(OUT / "catchments" / "catchments.gpkg", layer="incremental")
    chains = gpd.read_file(OUT / "web" / "lake_chains.geojson").to_crs(UTM)
    plants = gpd.read_file(ROOT / "data" / "catchments" / "osm_wastewater_plants.gpkg").to_crs(UTM)
    n_all = len(plants)
    plants = plants[plants.geom_type.isin(["Polygon", "MultiPolygon"])]
    large = plants[plants.area / 1e4 >= LARGE_PLANT_HA]
    lakes = lakes_utm()
    lakes = lakes[lakes["final_class"].isin(fs.CLASSES)]
    rq = pd.read_csv(OUT / "catchments" / "rq5_lakes.csv")
    ph = pd.read_csv(OUT / "catchments" / "rq5_posthoc_large_plant_distances.csv")
    kw = pd.read_csv(OUT / "catchments" / "rq5_kruskal.csv").set_index(["subset", "predictor"])
    phr = pd.read_csv(OUT / "catchments" / "rq5_posthoc_large_plants.csv").iloc[0]
    fig, gs = fs.figure(7.0, ncols=2, width_ratios=[1.3, 1], wspace=0.5, pad_left=0.05, pad_bottom=0.42)
    left = gs[0].subgridspec(2, 1, height_ratios=[3.6, 1], hspace=0.04)
    mx = fig.add_subplot(left[0])
    map_axes(mx, inc.total_bounds, basemap=False, pad=500)
    ramp = fs.TOKENS["ramp"]["light"]["earth"]
    inc["bin"] = np.digitize(inc["built_share_inc"], BUILT_BREAKS)
    inc.plot(ax=mx, color=[ramp[i] for i in inc["bin"]], edgecolor=C["surface"], lw=0.35, alpha=0.5, zorder=1)
    chains.plot(ax=mx, color=C["ink"], lw=0.6, zorder=3)
    lake_marks(mx, lakes, pd.Series([class_color(c) for c in lakes["final_class"]], index=lakes.index), dot=10, zorder=4)
    cen = large.geometry.centroid
    mx.scatter(cen.x, cen.y, marker="s", s=13, facecolor=C["accent"], edgecolor=C["surface"], lw=0.5, zorder=6)
    fs.scale_bar(mx, 10, x=0.04, y=0.03)
    fs.north_arrow(mx, x=0.94, y=0.86)
    fs.panel_title(mx, "a", "Incremental catchments, lake links and large plants")
    lg = fig.add_subplot(left[1])
    lg.set_axis_off()
    built = [Patch(facecolor=ramp[i], alpha=0.5, label=lab) for i, lab in
             enumerate(["built-up < 20 %", "20-40 %", "40-60 %", "60-80 %", ">= 80 %"])]
    other = [Patch(color=class_color(c), label=fs.LABELS[c]) for c in fs.CLASSES]
    other += [Line2D([], [], color=C["ink"], lw=0.8, label="Drains to next lake (straight link)"),
              Line2D([], [], marker="s", ls="", markerfacecolor=C["accent"], markeredgecolor=C["surface"], markersize=5,
                     label=f"Plant, footprint >= {LARGE_PLANT_HA} ha (n = {len(large)})"),
              Patch(facecolor=C["surface"], edgecolor=C["rule"], label="White: drains to no lake")]
    lg.legend(handles=built + other, loc="upper left", ncol=2, fontsize=SIZE["legend"] - 1.2, handlelength=1.0,
              columnspacing=0.8, labelspacing=0.35, borderaxespad=0)

    right = gs[1].subgridspec(2, 1, hspace=0.7)
    rng = np.random.default_rng(1)
    a1 = fig.add_subplot(right[0])
    distance_strip(a1, rq, "nearest_stp_km", rng)
    p_all = kw.loc[("all lakes", "nearest_stp_km"), "p"]
    fs.panel_title(a1, "b", f"All {n_all} OSM plants: p = {p_all:.3f}")
    a2 = fig.add_subplot(right[1])
    distance_strip(a2, ph, "nearest_large_stp_km", rng)
    fs.panel_title(a2, "c", f"POST-HOC, plants >= {LARGE_PLANT_HA} ha: p = {phr['kw_p']:.3f}")
    check("F7", "OSM plants (all)", n_all, "data/catchments/data_provenance.json (n_stp_features)",
          json.loads((ROOT / "data" / "catchments" / "data_provenance.json").read_text(encoding="utf-8"))["osm"]["n_stp_features"])
    check("F7", "large plants (>= 0.5 ha)", len(large), "outputs/catchments/rq5_posthoc_large_plants.csv",
          int(phr["n_plants_used"]))
    check("F7", "weed-covered median km to large plant", round(float(ph.loc[ph["final_class"] == "weed-covered water",
          "nearest_large_stp_km"].clip(lower=0.005).median()), 4), "outputs/catchments/rq5_posthoc_large_plants.csv",
          round(float(phr["median_km_weed-covered water"]), 4))
    check("F7", "lake chains drawn", len(chains), "outputs/catchments/lake_chains.csv (lakes with a downstream lake)",
          int(pd.read_csv(OUT / "catchments" / "lake_chains.csv")["downstream_lake_id"].notna().sum()))
    fs.finish(fig, "F7_catchments", "Weed-covered lakes lie beside large treatment plants; built-up share shows no link",
              "Exploratory (RQ5); p = Kruskal-Wallis across classes. Built-up share: p = 0.49 total, 0.60 incremental. "
              "7 weed-covered lakes.",
              "Sources: outputs/catchments/catchments.gpkg, lake_chains.csv, rq5_lakes.csv, rq5_kruskal.csv, rq5_posthoc_large_plant*; "
              "Copernicus GLO-30 (a surface model) and ESA WorldCover v200; plants (c) OpenStreetMap contributors. UTM 43N.")


# ---------------------------------------------------------------- F8 CNN
def f8() -> None:
    d = OUT / "cnn_posthoc" / "version_A"
    xy = pd.read_csv(d / "latent_2d.csv")
    emb = pd.read_csv(d / "lake_year_embedding.csv")
    xy = xy.merge(emb[["lake_id", "water_year", "rule_class"]], on=["lake_id", "water_year"])
    comp = pd.read_csv(OUT / "cnn_posthoc" / "comparison.csv")
    km = comp[comp["clustering"] == "cnn_kmeans"].reset_index(drop=True)
    metas = [json.loads((OUT / "cnn" / "run_meta.json").read_text(encoding="utf-8"))] + \
            [json.loads((OUT / "cnn_posthoc" / f"version_{v}" / "run_meta.json").read_text(encoding="utf-8")) for v in "AB"]
    stab = [metas[0]["stability_ari_kmeans"]["mean"]] + [m["metrics"]["cnn_kmeans"]["stability_ari"]["mean"] for m in metas[1:]]
    runs = [("With rain (step 11, declared)", C["ink"], "o"), ("POST-HOC A: rain channel dropped", C["accent"], "s"),
            ("POST-HOC B: yearly city mean removed", C["ink_muted"], "^")]
    fig, gs = fs.figure(5.9, nrows=2, ncols=2, width_ratios=[1, 1.05], height_ratios=[1, 0.27], wspace=0.55,
                        hspace=0.32, pad_left=0.45, pad_bottom=0.05)
    ax = fig.add_subplot(gs[0, 0])
    for c in fs.CLASSES:
        sel = xy["rule_class"] == c
        ax.scatter(xy.loc[sel, "x2"], xy.loc[sel, "y2"], s=7, color=class_color(c), alpha=0.6, lw=0,
                   label=f"{fs.LABELS[c]} ({sel.sum()})")
    for lid, nm in REF.items():
        sel = xy["lake_id"] == lid
        if lid == "L114":
            sel &= xy["water_year"] >= 2022
        ax.scatter(xy.loc[sel, "x2"], xy.loc[sel, "y2"], s=26, facecolor="none", edgecolor=C["ink"], lw=0.8, zorder=4)
        m = xy[sel][["x2", "y2"]].mean()
        ax.annotate(nm, (m["x2"], m["y2"]), xytext=(4, 6), textcoords="offset points", fontsize=SIZE["tick"] - 0.5,
                    color=C["ink"], weight=500)
    ax.set_xlabel("Latent PC1")
    ax.set_ylabel("Latent PC2")
    l1 = fig.add_subplot(gs[1, 0])
    l1.set_axis_off()
    l1.legend(*ax.get_legend_handles_labels(), title="Lake-year, by yearly rule class (n)", loc="upper left", ncol=1,
              fontsize=SIZE["legend"] - 1, title_fontsize=SIZE["legend"] - 1, markerscale=1.8, alignment="left")
    fs.panel_title(ax, "a", "POST-HOC A latent space (2-D view)")

    bx = fig.add_subplot(gs[0, 1])
    rows = [("ari_rule_lake", "Agreement with rule\n(lake level ARI)", ">= 0.5", 0.5),
            ("ari_water_year", "Agreement with water year\n(lake-year ARI)", "< 0.1", 0.1),
            ("stability", "Stability across 5 seeds\n(ARI)", ">= 0.6", 0.6)]
    for j, (key, lab, rule, thr) in enumerate(rows):
        bx.plot([thr, thr], [j - 0.3, j + 0.3], color=C["ink_secondary"], lw=1.0, ls=(0, (2, 1.5)))
        bx.text(thr, j - 0.34, f"pass {rule}", fontsize=SIZE["tick"] - 1.5, color=C["ink_secondary"], ha="center", va="bottom")
        for k, (name, col, mk) in enumerate(runs):
            v = stab[k] if key == "stability" else float(km.loc[k, key])
            bx.scatter(v, j + (k - 1) * 0.16, marker=mk, s=34, color=col, zorder=3, edgecolor=C["surface"], lw=0.5)
    bx.set_yticks(range(3), [r[1] for r in rows], fontsize=SIZE["tick"] - 0.5)
    bx.set_ylim(2.6, -0.65)
    bx.set_xlim(-0.05, 1.0)
    bx.set_xlabel("Adjusted Rand index (k-means clusters)")
    bx.grid(axis="x")
    handles = [Line2D([], [], marker=mk, ls="", color=col, markersize=5.5, label=name) for name, col, mk in runs]
    err = [f"{r['cnn_holdout_mse']} vs PCA {r['pca_holdout_mse']:.4f}" for _, r in km.iterrows()]
    l2 = fig.add_subplot(gs[1, 1])
    l2.set_axis_off()
    l2.legend(handles=handles, labels=[f"{n}; held-out error\nCNN {e}" for (n, _, _), e in zip(runs, err)],
              loc="upper left", bbox_to_anchor=(-0.35, 1.0), fontsize=SIZE["legend"] - 1, labelspacing=0.6)
    fs.panel_title(bx, "b", "Pass test fixed before the rerun")
    a_row = km.loc[1]
    check("F8", "A: lake-level ARI with rule", float(a_row["ari_rule_lake"]), "outputs/cnn_posthoc/version_A/run_meta.json",
          round(metas[1]["metrics"]["cnn_kmeans"]["lake_ari_final_class"], 3))
    check("F8", "A: stability ARI", round(stab[1], 2), "outputs/cnn_posthoc/comparison.csv",
          float(a_row["stability_ari"].split(" ")[0]))
    check("F8", "declared: ARI with water year (k-means)", float(km.loc[0, "ari_water_year"]), "outputs/cnn/lake_year_embedding.csv",
          round(float(adjusted_rand_score(pd.read_csv(OUT / "cnn" / "lake_year_embedding.csv")["cnn_kmeans"],
                                          pd.read_csv(OUT / "cnn" / "lake_year_embedding.csv")["water_year"].astype(str))), 3))
    check("F8", "lake-years in latent view", len(xy), "outputs/cnn/run_meta.json (n_samples)", metas[0]["n_samples"])
    fs.finish(fig, "F8_cnn", "Without the rain channel, the autoencoder separates open water from dry beds",
              "The declared model (with rain) clustered rain years. The post-hoc rain-free version passes the pre-set test "
              "but finds 2 types only.",
              "Sources: outputs/cnn/run_meta.json, outputs/cnn_posthoc/comparison.csv, version_A/latent_2d.csv, "
              "version_A/lake_year_embedding.csv, version_B/run_meta.json. ARI = adjusted Rand index; error = held-out masked MSE.")


# ---------------------------------------------------------------- F9 method overview
def box(ax: plt.Axes, x: float, y: float, w: float, h: float, title: str, body: str, edge: str | None = None,
        dashed: bool = False) -> tuple[float, float, float, float]:
    """Flat rounded box: bold title + body text; returns its (x, y, w, h)."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012", facecolor=C["surface"],
                                edgecolor=edge or C["rule"], lw=0.9, ls=(0, (3, 2)) if dashed else "-"))
    ax.text(x + 0.012, y + h - 0.014, title, fontsize=SIZE["annotation"], weight=600, color=C["ink"], va="top")
    ax.text(x + 0.012, y + h - 0.05, body, fontsize=SIZE["tick"] - 1, color=C["ink_secondary"], va="top", linespacing=1.3)
    return x, y, w, h


def arrow(ax: plt.Axes, x0: float, y0: float, x1: float, y1: float, dashed: bool = False, color: str | None = None) -> None:
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops={"arrowstyle": "-|>", "color": color or C["ink_secondary"],
                "lw": 0.8, "mutation_scale": 8, "ls": (0, (3, 2)) if dashed else "-", "shrinkA": 0, "shrinkB": 0})


def f9() -> None:
    lc = pd.read_csv(OUT / "classification" / "lake_classes.csv")
    n_lakes = int(lc["final_class"].isin(fs.CLASSES).sum())
    n_ly = len(pd.read_csv(OUT / "classification" / "lake_year_classes.csv"))
    n_pdf = len(list((ROOT / "data" / "kspcb" / "raw").glob("*.pdf")))
    n_sw = len(pd.read_csv(OUT / "switches" / "switch_events.csv"))
    n_te, n_iv = len(pd.read_csv(ROOT / "data" / "documented_events.csv")), len(pd.read_csv(ROOT / "data" / "interventions.csv"))
    fig, gs = fs.figure(6.4, pad_bottom=0.0)
    ax = fig.add_subplot(gs[0])
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.set_axis_off()
    cols = [(0.0, "1  Data"), (0.255, "2  Features"), (0.505, "3  Analyses"), (0.79, "4  Outputs")]
    for x, lab in cols:
        ax.text(x, 0.995, lab, fontsize=SIZE["panel_title"], weight=600, color=C["ink"], va="top")
    W, H, G = 0.215, 0.105, 0.017
    data = [("OpenStreetMap lakes", f"{n_lakes} lakes >= 3 ha, UTM 43N"),
            ("Sentinel-1 radar", "VV water, 2017-2026"),
            ("Sentinel-2 optical", "Cloud Score+, 2019-2026"),
            ("Landsat 8/9", "Jan-Apr, 2017-2026"),
            ("CHIRPS rain", "monthly, at each lake"),
            ("Terrain and land cover", "GLO-30 DEM, WorldCover,\nOSM drains and plants")]
    feats = [("Monthly series", "water, NDVI, rain per lake\n(Earth Engine, fixed scale)"),
             ("Dry-season shares", "water, wet green, dry green,\nbare (Landsat, Jan-Apr)"),
             ("Water-year fingerprints", f"{n_ly:,} lake-years,\nJune-May")]
    anas = [("Lake class", "dry-season rule; k-means\nand GMM for confidence"),
            ("Switch detection", f"3 methods, 2 must agree;\n{n_sw} agreed switches"),
            ("Dry-season wetness score", "Theil-Sen of wetness\non monsoon rain"),
            ("Catchments (exploratory)", "built-up share, plant\ndistance (RQ5)"),
            ("CNN autoencoder", "exploratory, vs PCA;\nrain-free rerun post-hoc")]
    outs = [("Report figures", "F1-F9, each value\nchecked against outputs/"),
            ("Web viewer", "GeoJSON / JSON in\noutputs/web/")]
    top = 0.93
    pos = {}
    for k, items in enumerate((data, feats, anas, outs)):
        x = cols[k][0]
        for i, (t, b) in enumerate(items):
            y = top - (i + 1) * H - i * G
            pos[(k, i)] = box(ax, x, y, W - 0.02 if k == 3 else W, H, t, b)
    for k in range(3):
        n_from = len((data, feats, anas)[k])
        mid_from = top - (n_from * (H + G) - G) / 2
        arrow(ax, cols[k][0] + W + 0.004, mid_from, cols[k + 1][0] - 0.006, mid_from)
    vy, vh = 0.03, 0.105
    vals = [("JRC surface water", "checks the radar water\nfraction (2017-2021)"),
            ("Documented events", f"{n_iv} interventions, {n_te} test\nevents (news reports)"),
            ("KSPCB water quality", f"{n_pdf} monthly reports; frozen\nH1-H3; validation only")]
    ax.text(0.255, vy + vh + 0.03, "5  Validation (never used to tune anything)", fontsize=SIZE["panel_title"], weight=600,
            color=C["ink"], va="bottom")
    for i, (t, b) in enumerate(vals):
        x = 0.255 + i * (W + 0.03)
        box(ax, x, vy, W, vh, t, b, edge=C["accent"] if i == 2 else C["ink_muted"], dashed=True)
    check("F9", "lakes in the data box", n_lakes, "outputs/classification/final_class_counts.csv",
          int(pd.read_csv(OUT / "classification" / "final_class_counts.csv")["total"].sum()))
    check("F9", "agreed switches", n_sw, "outputs/switches/switch_events.csv (re-read)",
          int(pd.read_csv(OUT / "switches" / "switch_events.csv").shape[0]))
    check("F9", "KSPCB monthly reports", n_pdf, "data/kspcb/reports.csv (one row per report)",
          len(pd.read_csv(ROOT / "data" / "kspcb" / "reports.csv")))
    fs.finish(fig, "F9_method", "From six open data sources to lake classes, switches and scores",
              "Every step is a script in scripts/; validation data (dashed) only check results, they never set thresholds "
              "or labels.",
              "Sources: scripts/01-13; counts from outputs/classification/, outputs/switches/switch_events.csv, data/kspcb/. "
              "All Earth Engine extractions carry a provenance JSON.")


FIGURES = {"F1": f1, "F2": f2, "F3": f3, "F4": f4, "F5": f5, "F6": f6, "F7": f7, "F8": f8, "F9": f9}


def contact_sheet() -> None:
    """All figure PNGs on one page for review."""
    pngs = sorted(fs.FIG_DIR.glob("F*_*.png"))
    if not pngs:
        return
    n = len(pngs)
    cols = 3
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 5.2, rows * 4.6))
    for ax in np.ravel(axes):
        ax.set_axis_off()
    for ax, p in zip(np.ravel(axes), pngs):
        ax.imshow(plt.imread(p))
        ax.set_title(p.stem.replace("_", " "), fontsize=10, color=C["ink"], loc="left")
    fig.tight_layout()
    fig.savefig(fs.FIG_DIR / "contact_sheet.png", dpi=110)
    plt.close(fig)


def main(selected: list[str]) -> None:
    fs.setup()
    for key in selected or list(FIGURES):
        FIGURES[key]()
        print("wrote", key)
    ver = fs.FIG_DIR / "verification.csv"
    new = pd.DataFrame(fs.CHECKS)
    if ver.exists() and selected:
        old = pd.read_csv(ver)
        new = pd.concat([old[~old["figure"].isin(selected)], new], ignore_index=True)
    new.sort_values("figure", kind="stable").to_csv(ver, index=False)
    print(pd.DataFrame(fs.CHECKS).to_string(index=False))
    contact_sheet()


if __name__ == "__main__":
    main(sys.argv[1:])
