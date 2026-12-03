# Design brief: Sewage Fingerprint website

Built on `design/tokens.json` (the single source for colour, type and spacing; the report
figures use the same file). Values below that are not in tokens.json are marked **new** and
will be added through `scripts/12_design_system.py`, never by hand.

## Concept and tone

A field notebook about 117 Bengaluru lakes, read through ten years of radar and Landsat.
It speaks like a careful hydrologist presenting to a city: calm, exact, local, and plain
about what failed. The map of the lakes carries all the colour; everything around it stays
quiet so the water, the weeds and the dry beds are what people remember.

**Signature detail:** the *dry-season band*. Jan-Apr is the lens of the whole analysis, so
every time axis on the site carries a pale band over Jan-Apr (panel tone), and the
documented interventions carry the 45° hatch from the tokens. Nothing else is decorative.

## Type

| Role | Face | Size / line height (px) |
|---|---|---|
| Display (hero only) | Spectral 600 | clamp(44, 5.6vw, 72) / 1.08, tracking -0.01em |
| H1 (section headline = the finding) | Spectral 600 | clamp(30, 3.4vw, 44) / 1.15 |
| H2 | Spectral 600 | 28 / 1.2 |
| H3 / panel title | IBM Plex Sans 600 | 20 / 1.3 |
| Lede | Spectral 400 | 21 / 1.5 |
| Body | IBM Plex Sans 400 | 17 / 1.6, max 66ch |
| Label, axis, legend | IBM Plex Sans 500 | 14 / 1.4 |
| Caption, source line | IBM Plex Sans 400 | 13 / 1.45 (floor; 12.5 only for map attribution) |
| Big figure (one per section max) | Spectral 600, lining figures | 56-88 |

- Self-hosted WOFF2 (Latin subset) from `design/fonts/`, `font-display: swap`, metric-matched
  fallbacks (Georgia, Segoe UI) via `size-adjust` to avoid layout shift.
- All numbers: `font-variant-numeric: tabular-nums lining-nums`; one format site-wide
  (`0.62 mg/L`, `1,300`, `+0.0013 per 100 mm`, `p = 0.97`, months as `Feb 2026`).
- Sentence case everywhere. No all-caps labels, no tracked eyebrows, no italic emphasis.
  Weights: 400 and 500 for text, 600 only for Spectral headlines and panel titles.
- Web sizes in tokens.json (display 40 ... small 12.5) become the *minimum* of each step;
  the fluid scale above is **new**.

## Colour and roles

| Role | Light (default) | Projector mode (**new**) |
|---|---|---|
| Background | surface `#faf8f3` | `#ffffff` |
| Raised panel, dry-season band | panel `#f2efe7` | `#f2efe7` |
| Text | ink `#1f1d1a` (15.8:1) | `#0e0d0b` (19.4:1) |
| Secondary text | ink_secondary `#5c574f` (6.8:1) | `#3b3732` (11.8:1) |
| Muted | ink_muted `#8a847a`: **non-text or text ≥ 24 px only** (3.5:1) | replaced by secondary |
| Rules, axes | rule `#ddd7cc`, grid `#ebe6dc` | `#a8a196`, 1.5x stroke |
| Persistent open water | `#2a73a0` | same |
| Weed-covered water | `#28621a` | same |
| Low water / dry vegetated bed | `#c48225` | same |
| Not a lake / no data | `#b8b1a5` | same, with outline |
| Intervention | 45° hatch in ink_secondary | same, 1.5 px |
| Accent (raspberry) | `#c2185b` (5.5:1) | same |

- **WCAG AA, checked:** every text role above passes 4.5:1 on its background except
  ink_muted, which is restricted as stated. Class colours are *never* text: lake names
  and values sit in ink beside a colour swatch. Low-water ochre is 3.0:1 on the surface
  and 2.8:1 on the panel, so it is never placed on the panel without an ink outline.
- Class colours on white were re-run through the dataviz validator: all checks pass
  (worst CVD dE 10.6), so projector mode changes only neutrals, strokes and type size,
  not the validated class palette.
- **Confidence = lightness** (tokens: high solid, moderate 70 %, low 45 %), always with
  a text label in tooltips and the legend.
- **Accent rule:** raspberry marks only the thing the text is talking about right now
  (the selected lake, the switch being described, the one number that matters). Never
  buttons, never backgrounds, never a second series.
- Ramps: `water` for wetness score, `earth` for built-up share; no-data is grey with its
  own legend entry, never the low end of a ramp.
- Dark tokens exist; dark mode is deferred (demo is light + projector). Mode toggle is a
  quiet text control in the header; choice kept in `localStorage`.

## Layout

- 12-column grid, max content 1320 px, 24 px gutters, side margin clamp(16, 5vw, 72).
  4 px spacing unit; section rhythm 96 / 128 px desktop, 64 px mobile.
- Four layout families, none repeated back to back:
  1. **Map stage:** full-bleed sticky map, text column in cols 1-4 scrolling over the
     map's calm western margin (map padding pushes the city east).
  2. **Chart stage:** sticky chart in cols 6-12, prose steps in cols 1-4.
  3. **Wide band:** full-width visual (switch timeline), caption beneath in cols 2-8.
  4. **Reading column:** cols 3-9 prose for the KSPCB test and the limits section.
- Headlines left-aligned; numbers right-aligned in tables; no centred-everything blocks.
- Mobile (< 768 px): one column, sticky visuals become inline visuals placed after
  their step text; map height 70svh; no text under 13 px.

## Motion

- Transitions on `opacity`, `transform`, colour and MapLibre paint properties only.
  One easing `cubic-bezier(0.2, 0, 0, 1)`; durations 150 ms (feedback), 250 ms (enter),
  300 ms ceiling, including map camera moves and layer crossfades.
- One orchestrated moment: on load, the 117 lakes fade in by class (open water, then
  weeds, then dry beds), 250 ms total.
- Scroll steps swap map layers and chart states; they never hijack scroll or pin with
  scrub. `prefers-reduced-motion`: every transition is instant, camera jumps.

## Map style

- Self-hosted Protomaps PMTiles extract of Bengaluru, custom flavour from `@protomaps/basemaps`:
  land = surface, roads = rule colour hairlines (major roads only above z12), rail dashed,
  parks 3 % darker than land, buildings off, POIs off, a handful of locality labels in
  ink_secondary Plex 12-13 px. **Basemap water is drawn in warm grey, not blue**, so the
  only blue on screen is our classified open water.
- City boundary: 1 px dashed ink_secondary. Lakes: class fill, 0.75 px darker outline;
  lakes < 40 ha also get a 4 px dot below z12 so they stay visible (as in F1).
- Web Mercator is acceptable at city scale; areas quoted in text come from EPSG:32643.
- Legend always visible, with units; attribution: © OpenStreetMap contributors, Protomaps.

## Anti-slop rules (binding)

- No purple or blue gradients, no gradients of any kind on surfaces or text.
- No glassmorphism, blur panels, glows, glowing blobs, neon, coloured shadows.
- No grids of identical rounded icon cards; no icon-per-heading; no emoji anywhere.
- No stock photos or illustrations. The only images are real Landsat scenes from
  `outputs/`; every visual on the site plots real data from `outputs/`.
- No "revolutionising / unlock / seamless / empower / leverage / AI-powered" copy, no
  exclamation marks, no em-dashes in site copy, no trailing periods on labels.
- No default Tailwind/shadcn look: Tailwind v4 is restricted to the project tokens (default palette and
  fonts switched off), no shadcn, no pill-everything, one radius
  scale: 0 for data panels and images, 4 px for controls.
- No centred hero with two buttons; one quiet link to the explorer.
- No section-number eyebrows, no scroll cues, no decorative dots, no fake UI.
- Every number on screen traces to a file in `outputs/` (listed in `content.md`).
- Post-hoc and exploratory results carry a visible plain-text label where they appear.
- **Risk we accept knowingly:** a warm off-white with a serif headline face is a common
  generated look. It stays because it is the report's system; the identity comes instead
  from the map, the laterite / hyacinth / lake palette, the dry-season band and the copy.
