"""Step 12: shared design system for the report figures and the website.

Writes
  design/tokens.json         colours (light + dark), ramps, pattern, type, spacing, strokes, sizes
  design/figures.mplstyle    matplotlib defaults derived from the tokens
  design/palette_check.md    colour-vision and contrast check of the palette (+ palette_check.png)

Palette from the subject: deep lake water (open water), water-hyacinth green (weed-covered),
laterite ochre (low water / dry bed), warm grey (not a lake / no data), one raspberry accent.
Colours were chosen with the dataviz validator (OKLCH lightness band, chroma floor, CVD
separation >= 8 dE for ALL pairs since maps compare any two classes, normal-vision floor >= 15,
contrast >= 3:1 on the surface). This script re-checks them two ways: the validator CLI (if
node and the validator are available) and an independent simulation here (Machado et al. 2009,
severity 1.0, applied in linear sRGB; distances in OKLab x 100).

Fonts (Google Fonts, SIL Open Font License; files in design/fonts/): Spectral (Production Type)
for titles, IBM Plex Sans for labels and numbers (digits are tabular by default: every digit
is 600 units wide, checked below).

Run from the project root:
    .venv\\Scripts\\python.exe scripts\\12_design_system.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date
from itertools import combinations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "design"
FONTS = DESIGN / "fonts"
VALIDATOR = Path(os.environ.get("DATAVIZ_VALIDATOR", "C:/Users/shrey/AppData/Local/Temp/claude/bundled-skills/2.1.288/"
                                "21f3e13eca7ca2199c4e3e7b53db08cf/dataviz/scripts/validate_palette.js"))

LIGHT = {"surface": "#faf8f3", "panel": "#f2efe7", "ink": "#1f1d1a", "ink_secondary": "#5c574f",
         "ink_muted": "#8a847a", "rule": "#ddd7cc", "grid": "#ebe6dc",
         "open_water": "#2a73a0", "weed_covered": "#28621a", "low_water": "#c48225",
         "no_data": "#b8b1a5", "accent": "#c2185b"}
DARK = {"surface": "#1b1a17", "panel": "#25231f", "ink": "#f2efe8", "ink_secondary": "#c4beb3",
        "ink_muted": "#8f897f", "rule": "#3d3a34", "grid": "#2c2a25",
        "open_water": "#2b88c0", "weed_covered": "#52a27a", "low_water": "#da720d",
        "no_data": "#48443e", "accent": "#a94268"}
RAMPS = {"light": {"water": ["#89b3d8", "#6198c6", "#377db4", "#176297", "#0d4972"],
                   "earth": ["#d6a67c", "#c18752", "#a86a2c", "#885219", "#663d12"]},
         "dark": {"water": ["#31597a", "#3d74a0", "#518fc2", "#73abda", "#9bc6ec"],
                  "earth": ["#714c2a", "#946233", "#b47b46", "#ce9869", "#e2b793"]}}
CLASS_KEYS = {"persistent open water": "open_water", "weed-covered water": "weed_covered",
              "low water / dry vegetated bed": "low_water"}
LOW_CONF_MIX = 0.45  # low-confidence lakes: class colour mixed 45 % with the surface
MOD_CONF_MIX = 0.70  # moderate confidence: 70 %

MACHADO = {  # severity 1.0, linear RGB
    "protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "tritan": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}


def hex_rgb(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)])


def rgb_hex(c: np.ndarray) -> str:
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in np.clip(c, 0, 1))


def to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)


def oklab(lin: np.ndarray) -> np.ndarray:
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    return m2 @ np.cbrt(m1 @ lin)


def simulate(h: str, kind: str | None) -> np.ndarray:
    lin = to_linear(hex_rgb(h))
    return lin if kind is None else np.clip(np.array(MACHADO[kind]) @ lin, 0, 1)


def delta_e(a: str, b: str, kind: str | None) -> float:
    return float(np.linalg.norm(oklab(simulate(a, kind)) - oklab(simulate(b, kind))) * 100)


def rel_lum(h: str) -> float:
    return float(np.array([0.2126, 0.7152, 0.0722]) @ to_linear(hex_rgb(h)))


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((rel_lum(a), rel_lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def mix(c: str, surface: str, share: float) -> str:
    return rgb_hex(share * hex_rgb(c) + (1 - share) * hex_rgb(surface))


def font_report() -> list[dict]:
    rows = []
    for p in sorted(FONTS.glob("*.ttf")):
        f = TTFont(p)
        cmap, hm = f.getBestCmap(), f["hmtx"]
        widths = sorted({hm[cmap[ord(d)]][0] for d in "0123456789"})
        rows.append({"file": p.name, "family": f["name"].getDebugName(1), "weight": f["OS/2"].usWeightClass,
                     "digit_advance_widths": widths, "tabular_default": len(widths) == 1})
    return rows


def tokens() -> dict:
    t = {
        "name": "Sewage Fingerprint design system", "version": "1.0", "date": date.today().isoformat(),
        "principles": ["One message per figure; the title states the finding (sentence case).",
                       "Real data only; every number traceable to outputs/.",
                       "No gradients, drop shadows, 3D or decoration; grids recessive; text in ink tokens, never series colours.",
                       "Class identity is never colour alone: direct labels, legends or patterns accompany it."],
        "color": {"light": dict(LIGHT), "dark": dict(DARK)},
        "class_order": list(CLASS_KEYS),
        "class_token": CLASS_KEYS,
        "class_labels": {"persistent open water": "Persistent open water", "weed-covered water": "Weed-covered water",
                         "low water / dry vegetated bed": "Low water / dry vegetated bed",
                         "not a lake (excluded)": "Not a lake (excluded)"},
        "low_confidence": {"mix_with_surface": LOW_CONF_MIX, "moderate_mix_with_surface": MOD_CONF_MIX,
                           "note": "Confidence = lightness: high solid, moderate 70 % and low 45 % class colour over the surface."},
        "ramp": RAMPS,
        "ramp_use": {"water": "sequential magnitude of wetness (dry-season wetness score, water fraction)",
                     "earth": "sequential magnitude of dryness / built-up share"},
        "pattern": {"intervention": {"matplotlib_hatch": "////", "angle_deg": 45, "line_width_pt": 0.6,
                                     "color": "ink_secondary", "fill": "none",
                                     "svg": "<pattern id='intervention' width='6' height='6' patternUnits='userSpaceOnUse' "
                                            "patternTransform='rotate(45)'><line x1='0' y1='0' x2='0' y2='6' "
                                            "stroke='currentColor' stroke-width='1'/></pattern>",
                                     "meaning": "documented intervention period (drained / inflow diverted)"}},
        "typography": {
            "title": {"family": "Spectral", "weight": 600, "fallback": "Georgia, 'Times New Roman', serif",
                      "role": "figure and section titles (editorial serif)"},
            "text": {"family": "IBM Plex Sans", "weights": [400, 500, 600], "fallback": "'Segoe UI', system-ui, sans-serif",
                     "role": "labels, numbers, body; digits tabular by default (font-variant-numeric: tabular-nums on web)"},
            "google_fonts_css": "https://fonts.googleapis.com/css2?family=Spectral:ital,wght@0,400;0,600;1,400"
                                "&family=IBM+Plex+Sans:wght@400;500;600&display=swap",
            "licence": "SIL Open Font License 1.1 (both families)",
            "size_pt_print": {"title": 12.5, "subtitle": 8.5, "panel_title": 9, "axis_label": 8, "tick": 7.5,
                              "legend": 7.5, "annotation": 7.5, "source": 6.5},
            "size_px_web": {"display": 40, "h1": 30, "h2": 22, "h3": 18, "body": 16, "label": 14, "small": 12.5},
            "line_height": {"title": 1.15, "body": 1.5},
            "fonts_checked": font_report(),
        },
        "space": {"unit_px": 4, "scale_px": [4, 8, 12, 16, 24, 32, 48, 64],
                  "figure_margin_in": {"left": 0.15, "right": 0.15, "top_title_band": 0.8, "bottom_source_band": 0.34},
                  "panel_gap_in": 0.35},
        "stroke": {"hairline_pt": 0.4, "grid_pt": 0.4, "axis_pt": 0.6, "polygon_outline_pt": 0.35, "data_line_pt": 1.5,
                   "emphasis_line_pt": 2.2, "marker_pt": 4.5},
        "figure": {"dpi_png": 300, "width_in": {"full": 7.0, "half": 3.4}, "formats": ["png", "svg"]},
        "map": {"basemap": "Esri World Light Gray Canvas (muted), attribution required",
                "crs_analysis": "EPSG:32643", "crs_display": "EPSG:3857 (web tiles) - city scale only"},
    }
    for mode, pal in (("light", LIGHT), ("dark", DARK)):
        t["color"][mode]["low_confidence"] = {k: mix(pal[k], pal["surface"], LOW_CONF_MIX)
                                              for k in ("open_water", "weed_covered", "low_water")}
        t["color"][mode]["moderate_confidence"] = {k: mix(pal[k], pal["surface"], MOD_CONF_MIX)
                                                   for k in ("open_water", "weed_covered", "low_water")}
    return t


def mplstyle(t: dict) -> str:
    # rc files treat '#' as a comment, so colours are written as bare hex
    c = {k: v.lstrip("#") for k, v in t["color"]["light"].items() if isinstance(v, str)}
    s, ty = t["stroke"], t["typography"]["size_pt_print"]
    cycle = ", ".join(f"'{c[k]}'" for k in ("open_water", "weed_covered", "low_water", "accent"))
    return f"""# Generated by scripts/12_design_system.py from design/tokens.json; do not edit by hand.
# Fonts are registered by scripts/figstyle.py (matplotlib styles cannot load font files).
font.family: sans-serif
font.sans-serif: IBM Plex Sans, DejaVu Sans
font.serif: Spectral, DejaVu Serif
font.size: {ty['tick']}
text.color: {c['ink']}
axes.facecolor: {c['surface']}
figure.facecolor: {c['surface']}
savefig.facecolor: {c['surface']}
axes.edgecolor: {c['rule']}
axes.linewidth: {s['axis_pt']}
axes.labelcolor: {c['ink_secondary']}
axes.labelsize: {ty['axis_label']}
axes.titlesize: {ty['panel_title']}
axes.titleweight: 600
axes.titlelocation: left
axes.titlepad: 6
axes.titlecolor: {c['ink']}
axes.spines.top: False
axes.spines.right: False
axes.grid: False
axes.axisbelow: True
axes.prop_cycle: cycler('color', [{cycle}])
grid.color: {c['grid']}
grid.linewidth: {s['grid_pt']}
xtick.color: {c['ink_secondary']}
ytick.color: {c['ink_secondary']}
xtick.labelcolor: {c['ink_secondary']}
ytick.labelcolor: {c['ink_secondary']}
xtick.labelsize: {ty['tick']}
ytick.labelsize: {ty['tick']}
xtick.major.width: {s['axis_pt']}
ytick.major.width: {s['axis_pt']}
xtick.major.size: 3
ytick.major.size: 3
legend.frameon: False
legend.fontsize: {ty['legend']}
legend.handlelength: 1.2
legend.borderaxespad: 0.2
lines.linewidth: {s['data_line_pt']}
lines.markersize: {s['marker_pt']}
patch.linewidth: {s['polygon_outline_pt']}
hatch.color: {c['ink_secondary']}
hatch.linewidth: 0.6
svg.fonttype: none
savefig.dpi: {t['figure']['dpi_png']}
"""


def palette_check(t: dict) -> str:
    lines = [f"# Palette check ({date.today().isoformat()})", "",
             "Generated by `scripts/12_design_system.py`. Two independent checks:", "",
             "1. **dataviz validator** (`validate_palette.js`, CVD model and thresholds of the dataviz skill): "
             "categorical classes + accent, `--pairs all` (maps compare any two classes).",
             "2. **Own simulation**: Machado et al. (2009) dichromacy matrices at severity 1.0 in linear sRGB; "
             "colour distance dE = OKLab Euclidean x 100. Target >= 8 for every pair under protanopia and "
             "deuteranopia (6-8 only with labels/patterns); normal vision >= 15.", ""]
    for mode, pal in (("light", LIGHT), ("dark", DARK)):
        keys = ["open_water", "weed_covered", "low_water", "accent"]
        lines += [f"## {mode.title()} mode (surface {pal['surface']})", "",
                  "| token | hex | contrast vs surface |", "|---|---|---|"]
        lines += [f"| {k} | `{pal[k]}` | {contrast(pal[k], pal['surface']):.2f}:1 |" for k in keys + ["no_data", "ink", "ink_secondary", "ink_muted"]]
        lines += ["", "| pair | normal | protan | deutan | tritan |", "|---|---|---|---|---|"]
        worst = 99.0
        for a, b in combinations(keys + ["no_data"], 2):
            d = {kind: delta_e(pal[a], pal[b], kind) for kind in (None, "protan", "deutan", "tritan")}
            if "no_data" not in (a, b):
                worst = min(worst, d["protan"], d["deutan"])
            lines.append(f"| {a} / {b} | {d[None]:.1f} | {d['protan']:.1f} | {d['deutan']:.1f} | {d['tritan']:.1f} |")
        lines += ["", f"Worst protan/deutan dE among classes + accent: **{worst:.1f}** "
                      f"({'PASS, >= 8' if worst >= 8 else 'floor band, needs labels' if worst >= 6 else 'FAIL'}). "
                      "No-data is a neutral grey (no chroma by design) and always carries its own legend label.", ""]
        if VALIDATOR.exists() and shutil.which("node"):
            out = subprocess.run(["node", str(VALIDATOR), ",".join(pal[k] for k in keys), "--mode", mode,
                                  "--surface", pal["surface"], "--pairs", "all"], capture_output=True, text=True,
                                 encoding="utf-8")
            lines += ["Validator output:", "", "```", out.stdout.strip(), "```", ""]
            for name, ramp in RAMPS[mode].items():
                out = subprocess.run(["node", str(VALIDATOR), ",".join(ramp), "--ordinal", "--mode", mode,
                                      "--surface", pal["surface"]], capture_output=True, text=True, encoding="utf-8")
                lines += [f"Ramp `{name}` ({mode}):", "", "```", out.stdout.strip(), "```", ""]
        else:
            lines += ["(dataviz validator not available on this machine; own simulation above only.)", ""]
    lines += ["## Fonts", "", "| file | family | weight | digit widths | tabular by default |", "|---|---|---|---|---|"]
    lines += [f"| {r['file']} | {r['family']} | {r['weight']} | {r['digit_advance_widths']} | {r['tabular_default']} |"
              for r in t["typography"]["fonts_checked"]]
    return "\n".join(lines) + "\n"


def palette_png(path: Path) -> None:
    keys = ["open_water", "weed_covered", "low_water", "no_data", "accent"]
    names = ["Open water", "Weed-covered", "Low water / dry bed", "Not a lake / no data", "Accent"]
    views = [(None, "Normal vision"), ("deutan", "Deuteranopia"), ("protan", "Protanopia"), ("tritan", "Tritanopia")]
    fig, axes = plt.subplots(2, 1, figsize=(7, 4.2))
    for ax, (mode, pal) in zip(axes, (("light", LIGHT), ("dark", DARK))):
        ax.set_facecolor(pal["surface"])
        for j, (kind, label) in enumerate(views):
            ax.text(j * 1.6 + 0.7, len(keys) + 0.1, label, ha="center", fontsize=8, color=pal["ink"])
            for i, k in enumerate(keys):
                col = rgb_hex(to_srgb(simulate(pal[k], kind)))
                ax.add_patch(plt.Rectangle((j * 1.6, len(keys) - 1 - i), 1.4, 0.85, color=col, lw=0))
        for i, n in enumerate(names):
            ax.text(-0.1, len(keys) - 1 - i + 0.42, n, ha="right", va="center", fontsize=7.5, color=pal["ink"])
        ax.set_xlim(-2.4, 6.4)
        ax.set_ylim(-0.2, len(keys) + 0.6)
        ax.axis("off")
        ax.set_title(f"{mode.title()} mode", fontsize=9, color=pal["ink"], loc="left")
        ax.add_patch(plt.Rectangle((-2.4, -0.2), 8.8, len(keys) + 0.8, color=pal["surface"], zorder=-1))
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor=LIGHT["surface"])
    plt.close(fig)


def main() -> None:
    DESIGN.mkdir(exist_ok=True)
    t = tokens()
    (DESIGN / "tokens.json").write_text(json.dumps(t, indent=2), encoding="utf-8")
    (DESIGN / "figures.mplstyle").write_text(mplstyle(t), encoding="utf-8")
    (DESIGN / "palette_check.md").write_text(palette_check(t), encoding="utf-8")
    palette_png(DESIGN / "palette_check.png")
    print((DESIGN / "palette_check.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
