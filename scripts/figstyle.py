"""Shared figure helpers built on design/tokens.json and design/figures.mplstyle.

Every figure: a fixed title band (serif finding-title + sans subtitle), a fixed source band,
equal side margins, 300 dpi PNG + SVG. Plotted values are recorded with `check()` and compared
with an independent read of the source file in scripts/13_figures.py.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyArrow, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "design"
FIG_DIR = ROOT / "outputs" / "figures"
TOKENS = json.loads((DESIGN / "tokens.json").read_text(encoding="utf-8"))
C = TOKENS["color"]["light"]
SIZE = TOKENS["typography"]["size_pt_print"]
STROKE = TOKENS["stroke"]
MARGIN = TOKENS["space"]["figure_margin_in"]
FULL_W = TOKENS["figure"]["width_in"]["full"]
CLASSES = TOKENS["class_order"]
LABELS = TOKENS["class_labels"]
SERIF = TOKENS["typography"]["title"]["family"]
SERIF_SEMIBOLD = f"{SERIF} SemiBold"  # matplotlib registers the 600 file under this family name
CHECKS: list[dict] = []


def setup() -> None:
    """Register the project fonts and apply the style."""
    for p in (DESIGN / "fonts").glob("*.ttf"):
        font_manager.fontManager.addfont(str(p))
    plt.style.use(str(DESIGN / "figures.mplstyle"))


def class_color(cls: str, low_confidence: bool = False, confidence: str | None = None) -> str:
    """Token colour of a lake class; tinted by confidence (high solid, moderate, low); grey for excluded / unknown."""
    key = TOKENS["class_token"].get(cls)
    if key is None:
        return C["no_data"]
    if low_confidence or confidence == "low":
        return C["low_confidence"][key]
    return C["moderate_confidence"][key] if confidence == "moderate" else C[key]


def figure(height: float, width: float = FULL_W, **grid) -> tuple[plt.Figure, matplotlib.gridspec.GridSpec]:
    """Figure with the title and source bands reserved; returns a GridSpec for the body."""
    fig = plt.figure(figsize=(width, height))
    gs = fig.add_gridspec(left=(MARGIN["left"] + grid.pop("pad_left", 0.0)) / width,  # pads in inches
                          right=1 - (MARGIN["right"] + grid.pop("pad_right", 0.0)) / width,
                          top=1 - (MARGIN["top_title_band"] + grid.pop("pad_top", 0.0)) / height,
                          bottom=(MARGIN["bottom_source_band"] + grid.pop("pad_bottom", 0.0)) / height, **grid)
    return fig, gs


def finish(fig: plt.Figure, stem: str, title: str, subtitle: str, source: str) -> list[Path]:
    """Title, subtitle and source line at fixed offsets; save PNG (300 dpi) and SVG."""
    w, h = fig.get_size_inches()
    x0 = MARGIN["left"] / w
    fig.text(x0, 1 - 0.13 / h, title, family=SERIF_SEMIBOLD, weight=600, fontsize=SIZE["title"], color=C["ink"],
             va="top", ha="left")
    fig.text(x0, 1 - 0.40 / h, subtitle, fontsize=SIZE["subtitle"], color=C["ink_secondary"], va="top", ha="left")
    fig.text(x0, 0.09 / h, source, fontsize=SIZE["source"], color=C["ink_muted"], va="bottom", ha="left", wrap=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    paths = [FIG_DIR / f"{stem}.png", FIG_DIR / f"{stem}.svg"]
    fig.savefig(paths[0], dpi=TOKENS["figure"]["dpi_png"])
    fig.savefig(paths[1])
    plt.close(fig)
    return paths


def panel_title(ax: plt.Axes, letter: str, text: str) -> None:
    """Bold panel letter + plain description, left aligned."""
    ax.set_title(f"$\\bf{{{letter}}}$  {text}", loc="left", fontsize=SIZE["panel_title"], color=C["ink"], weight=400)


def scale_bar(ax: plt.Axes, length_km: float, x: float = 0.05, y: float = 0.05) -> None:
    """Scale bar for an axis in metres (projected CRS only); two-segment bar."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    bx, by = x0 + x * (x1 - x0), y0 + y * (y1 - y0)
    seg = length_km * 1000 / 2
    hgt = (y1 - y0) * 0.008
    for i, fc in enumerate((C["ink"], C["surface"])):
        ax.add_patch(Rectangle((bx + i * seg, by), seg, hgt, facecolor=fc, edgecolor=C["ink"], lw=0.5, zorder=20))
    for xx, lab in ((bx, "0"), (bx + 2 * seg, f"{length_km:g} km")):
        ax.text(xx, by + hgt * 2.2, lab, ha="center", va="bottom", fontsize=SIZE["tick"] - 0.5, color=C["ink"], zorder=20,
                bbox={"boxstyle": "square,pad=0.1", "fc": C["surface"], "ec": "none", "alpha": 0.8})


def north_arrow(ax: plt.Axes, x: float = 0.95, y: float = 0.88) -> None:
    """Small north arrow (grid north of the projected axis)."""
    ax.annotate("", xy=(x, y + 0.07), xytext=(x, y), xycoords="axes fraction",
                arrowprops={"arrowstyle": "-|>", "color": C["ink"], "lw": 0.8, "mutation_scale": 9})
    ax.text(x, y + 0.08, "N", transform=ax.transAxes, ha="center", va="bottom", fontsize=SIZE["tick"], color=C["ink"],
            weight=600)


def check(fig_id: str, what: str, plotted: float | str, source_file: str, source_value: float | str) -> None:
    """Record a plotted value next to an independent read of the source file."""
    ok = (abs(float(plotted) - float(source_value)) <= 1e-6 * max(1.0, abs(float(source_value)))
          if isinstance(plotted, (int, float)) and isinstance(source_value, (int, float)) else str(plotted) == str(source_value))
    CHECKS.append({"figure": fig_id, "value": what, "plotted": plotted, "source_file": source_file,
                   "source_value": source_value, "match": bool(ok)})


__all__ = ["C", "CHECKS", "CLASSES", "FIG_DIR", "FULL_W", "LABELS", "ROOT", "SIZE", "STROKE", "TOKENS", "FancyArrow",
           "check", "class_color", "figure", "finish", "north_arrow", "panel_title", "scale_bar", "setup"]


def spread(values: list[float], min_gap: float, lo: float, hi: float) -> list[float]:
    """Nudge label positions apart (same order) so neighbours are at least min_gap apart, within [lo, hi]."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    pos = [values[i] for i in order]
    for i in range(1, len(pos)):
        pos[i] = max(pos[i], pos[i - 1] + min_gap)
    over = pos[-1] - hi if pos else 0
    if over > 0:
        pos = [p - over for p in pos]
        for i in range(len(pos) - 2, -1, -1):
            pos[i] = min(pos[i], pos[i + 1] - min_gap)
    pos = [max(p, lo) for p in pos]
    out = [0.0] * len(values)
    for k, i in enumerate(order):
        out[i] = pos[k]
    return out


def end_labels(ax: plt.Axes, x: float, items: list[tuple[str, float, str]], min_gap: float, x_text: float | None = None) -> None:
    """Direct labels at the right end of lines: (text, y, colour); short colour tick + ink text, no overlap."""
    y0, y1 = ax.get_ylim()
    ys = spread([y for _, y, _ in items], min_gap, y0, y1)
    xt = x_text if x_text is not None else x
    for (text, y, col), yl in zip(items, ys):
        ax.plot([x, xt], [y, yl], color=col, lw=0.8, clip_on=False)
        ax.text(xt, yl, "  " + text, va="center", ha="left", fontsize=SIZE["annotation"], color=C["ink"], clip_on=False)


def no_geo_labels(ax: plt.Axes) -> None:
    """Remove the Easting/Northing labels geopandas adds for projected data."""
    ax.set_xlabel("")
    ax.set_ylabel("")
