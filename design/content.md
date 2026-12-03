# Content plan: story page

Every number below is copied from the file named next to it (rule 1). Site copy uses no
em-dashes and no hype words. "Web file" = the trimmed copy in `web/public/data/` that the
visual loads. Post-hoc or exploratory content carries a visible plain label.

---

## 1. Opening

- **Headline:** Most of Bengaluru's lakes stay wet through the dry season, whatever the monsoon brings
- **Subhead:** We read 117 lakes from space, 2017–2026, to see which are fed by something other
  than rain, and when that changes.
- **Check:** 75 of 117 lakes are persistent (68 open water + 7 weed-covered); median rain slope
  +0.0013 per 100 mm, 18 of 115 beyond ±0.05 (`stats.json`).
- **Link:** Explore the lakes (to `/explore`)
- **Numbers:** 117 lakes ≥ 3 ha; 2 mapped non-lakes excluded
  (`outputs/classification/lake_classes.csv`, `data/lake_flags.csv`).
- **Visual:** full-bleed live MapLibre map, lakes filled by final class with confidence as
  lightness; legend bottom-left; headline on the calm western margin.
  Web file: `lakes.geojson`.

## 2. A lake built for rain

- **Headline:** Jakkur stays full in every month, wet or dry
- **Copy:** A lake fed only by rain should swell after the monsoon and shrink by April.
  Jakkur, which receives treated wastewater, barely moves: its radar water share sits near
  0.96 in every calendar month.
- **Numbers** (Jakkur L006):
  - Median S1 water fraction by month 0.950 to 0.969; lowest single month 0.75 (Feb 2021)
    (`outputs/monthly_series.csv`).
  - Median monthly rain at the lake 0 mm (Jan) to 198 mm (Sep), same file (CHIRPS).
  - Dry-season wetness score 0.954 (90 % CI 0.937-0.970), rank 3 of 115
    (`outputs/score/dry_season_wetness_scores.csv`).
  - Label: treated-wastewater-fed, Jamwal et al. 2023 (`data/labels.csv`).
- **Visual:** chart stage. Monthly rain as thin bars (ink_muted) under Jakkur's S1 water
  line (open-water blue), 2017-2026, dry-season band on. No invented "rain-fed" curve: the
  expectation is stated in words only, because the project has 0 rain-fed labels.
  Web files: `monthly_series.json` (L006).

## 3. What satellites see

- **Headline:** Radar finds open water through cloud; Landsat finds the weeds radar misses
- **Copy:** Sentinel-1 radar sees the water surface every month, monsoon included. In the
  dry season Landsat adds what radar cannot: floating weed mats that cover a lake whose
  water is still there.
- **Numbers** (Jan-Apr shares, F2 panels; `outputs/figures/captions.md`,
  `outputs/landsat_dry_season_yearly.csv`):
  - Bellandur 23 Mar 2017: water 23 %, wet green 69 %, dry green 7 %, bare 0 %.
  - Bellandur 8 Mar 2023 (drained): water 16 %, wet green 4 %, dry green 54 %, bare 26 %.
  - Wet vs dry green split at NDMI 0.34 (`outputs/landsat_ndmi_threshold.json`).
- **Caveat on screen:** green means NDVI > 0.3; NDVI alone cannot separate floating weeds
  from grass on a dry bed, so it is split by NDMI, which is tuned on these two lakes.
- **Visual:** two Landsat true-colour scenes side by side (rendered to WebP from
  `outputs/figures/data/landsat_Bellandur_2017-03.tif` and `_2023-03.tif`), each with one
  100 % stacked bar beneath (water, wet green, dry green, bare). Year labels in ink.

## 4. 117 lakes, three behaviours

- **Headline:** Most lakes hold open water; none of the weed-covered ones is certain
- **Copy:** A single dry-season rule, declared before results, sorts each lake by its
  median non-intervention year. Two clusterings check it; where they disagree, the lake is
  drawn paler.
- **Numbers** (`outputs/classification/final_class_counts.csv`):
  - Persistent open water 68 (61 high, 6 moderate, 1 low).
  - Weed-covered water 7 (0 high, 5 moderate, 2 low).
  - Low water / dry vegetated bed 42 (18 high, 18 moderate, 6 low).
- **Visual:** map stage (same map, class layer emphasised) plus a compact count table in
  the text column, one row per class with a colour swatch and the three confidence
  counts. Web file: `lakes.geojson`.

## 5. Rain no longer decides

- **Headline:** A wet monsoon or a dry one, the lakes look the same by April
- **Copy:** For each lake we fitted dry-season wetness against the previous monsoon's rain.
  The slopes cluster at zero, although monsoon rain ranged from 509 to 1,225 mm. The wetness score
  therefore measures persistence, not pollution.
- **Numbers** (`outputs/score/dry_season_wetness_scores.csv`, `score_provenance.json`,
  F4 caption):
  - Median Theil-Sen slope +0.0013 per 100 mm (middle half -0.005 to +0.017); 18 of 115
    lakes beyond ±0.05.
  - Monsoon rain 509-1,225 mm across lake-years; city mean 620 mm (2018) to 1,138 mm (2021).
  - Score read at P10 rain (638 mm); 115 of 117 lakes scored.
- **Big figure:** +0.0013 (per 100 mm of rain).
- **Visual:** chart stage. Dot strip of the 115 slopes on a symmetric axis with a zero
  rule and the ±0.05 band shaded; the city's yearly monsoon totals as a small bar row
  above for scale. Web file: `lakes.geojson` (`rain_slope_per_100mm`).

## 6. We caught lakes changing

- **Headline:** Satellites caught documented lake changes, Nayandahalli to the month
- **Copy:** Breaks in each lake's monthly radar series, agreed by at least two of three
  methods, mark when a lake filled, dried or was drained. Checked against news reports the
  method never saw.
- **Numbers:**
  - Body text only: 83 class-changing switches in 61 lakes, against a background of 0.11
    agreed breaks per lake-year in lakes with no documented event (upper bound)
    (`switch_events.csv`, `method_validation.csv`).
  - Independent test: 5 of 6 documented events found; Abbigere missed
    (`outputs/switches/independent_test.csv`).
  - Nayandahalli (L114): S1 water 0.00 every month Jun 2022-Jan 2023, 0.74 in Feb 2023,
    0.94 in Mar 2023; 12-month mean radar water 0.00 before, 0.91 after (`switch_events.csv`,
    the measure used everywhere); switch detected in Feb 2023, 0 months from BWSSB's release of treated
    water (`outputs/monthly_series.csv`, `independent_test.csv`; source: Deccan Herald,
    URL in `data/documented_events.csv`).
  - Feb 2026 drains (`outputs/monthly_series.csv`; GBA reports, URLs in
    `data/interventions.csv`): Nagawara 0.62 (Jan) to 0.00 (Feb); Ulsoor 0.83 (Jan), 0.23
    (Feb), 0.00 (Apr), refilled 0.73 (May); Hebbal 0.79 (Jan), 0.52 (Mar), 0.16 (Apr).
  - Limitation, shown in the same section: on the 2019 Bellandur and Varthur drains the
    agreed method was 10-13 months late (`outputs/switches/method_validation.csv`).
- **Visual:** wide band. Full-width timeline, one row per lake that switched (82 rows,
  sorted by first switch), class periods as colour runs, interventions hatched, documented
  events as ink diamonds linked to their news source. Below it, three small S1 line
  panels (Nayandahalli, Nagawara, Ulsoor) sharing one y-axis, the event month in accent.
  Web files: `lake_periods.json`, `monthly_series.json`, `events.json`.

## 7. Does a wet lake mean a dirty lake?

- **Headline:** Wetter lakes were not dirtier: our pre-declared test failed
- **Copy:** Before looking, we wrote down that lakes holding water all year would show more
  ammonia and fecal bacteria in KSPCB's monthly samples. The data say the opposite
  direction. The satellite signal tells how a lake is fed, not how clean it is.
- **Numbers** (`outputs/validation/h1_results.csv`, `kspcb_validation_summary.md`):
  - 79 matched lakes, 2,375 paired samples; 68 persistent vs 27 low-water lake units.
  - Ammonical-N median 0.62 vs 0.86 mg/L, one-sided p = 0.97, Cliff's δ -0.24
    (95 % CI -0.51 to +0.02).
  - Fecal coliform median 480 vs 1,300 MPN/100 mL, p = 0.98, δ -0.28 (-0.54 to -0.01).
  - H2 untestable as specified (at most 3 overlapping water years vs a 5-year minimum).
  - KSPCB coverage Jul 2023-Oct 2026, 39 monthly reports, Nov 2023 missing.
- **Label on screen:** "Measured by KSPCB. Used only to check results, never to set them."
- **Visual:** reading column with two paired dot-and-median plots (persistent vs low
  water, log scale, one per parameter), the predicted direction drawn as a faint arrow and
  the observed medians in ink. Web file: `kspcb_h1.json`.

## 8. Where the water comes from

- **Headline:** Seven weed-covered lakes sit beside large sewage plants
- **Next to the number, not in a footnote:** "post-hoc, n = 7"
- **Copy:** Tracing flow over a 30 m surface model links lakes into chains; 19 lakes drain
  towards Bellandur. The 7 weed-covered lakes lie a median 17 m from a large treatment
  plant, against about 1.7-1.8 km for the other classes. An association from 7 lakes, found
  after the fact.
- **Numbers:**
  - Bellandur: 9 lakes upstream directly, 19 in total; Bellandur drains to Varthur
    (`outputs/catchments/lake_chains.csv`).
  - Large plants (OSM footprint ≥ 0.5 ha): 62 of 134; median distance weed-covered
    0.017 km, open water 1.78 km, low water 1.72 km; Kruskal-Wallis p = 0.003
    (`outputs/catchments/rq5_posthoc_large_plants.csv`).
  - Built-up share shows no link: KW p = 0.49 (total catchment), 0.60 (incremental)
    (`outputs/catchments/rq5_kruskal.csv`).
- **Labels on screen:** "Exploratory (post-hoc)"; "Surface model includes buildings, so
  flow paths are approximate".
- **Visual:** map stage zoomed to the Bellandur basin: catchments as hairlines, chain links
  as thin straight ink lines with direction ticks, large plants as small ink squares, the
  7 weed-covered lakes in class colour, others greyed. Web files: `catchments.geojson`,
  `lake_chains.geojson`, `plants_large.geojson`.

## 9. What this means and its limits

- **Headline:** A map of how lakes are fed, not how clean they are
- **Copy (reading column, short paragraphs):**
  - What holds: lake classes, the near-zero rain dependence, switches matching 5 of 6
    documented events.
  - What does not: no pollution ranking (H1 reversed); the CNN autoencoder clustered rain
    years, and its rain-free rerun (post-hoc) only ties plain k-means (ARI 0.78 vs 0.75,
    `outputs/cnn_posthoc/comparison.csv`).
  - Known limits: NDVI cannot separate weeds from dry grass (Kaggadasapura is misread);
    switches lag drains by up to 13 months; Sentinel-1B lost from Dec 2021; the DEM is a
    surface model; October 2026 rain missing; the 2019 drain start dates are approximate.
  - No supervised accuracy is claimed: 0 rain-fed labels, 3 usable sewage-fed years.
- **Visual:** none besides a two-column "holds / does not hold" list in text. Link to
  `/methods`.

## 10. Explore

- **Headline:** Look up any of the 117 lakes
- **Copy:** Class, confidence, every switch, the monthly radar series, the dry-season
  shares and, where matched, KSPCB measurements.
- **Visual:** a static preview is not used; one link to `/explore` and a search field that
  opens the explorer on the chosen lake (`/explore#L006`).

---

## Explorer (`/explore`) in one paragraph

Map in cols 1-8, lake panel in cols 9-12. Controls in one row above the map: search by
name, colour by (final class, current class, wetness score, number of switches), class
filter. The panel shows name, area, class and confidence, current class, a period strip
with switches, the S1 monthly line with the dry-season band and intervention hatch, the
Jan-Apr Landsat shares as yearly stacked bars, the wetness score with its 90 % interval
(or "not scored" with the reason), a "Measured by KSPCB" block if matched (high or medium
only), upstream and downstream lakes, and "similar lakes (post-hoc CNN, weak evidence)".
State lives in the URL hash so a lake can be opened directly during the demo.

## Methods (`/methods`)

F9 pipeline figure, data sources and dates, thresholds with their files, the frozen
hypotheses verbatim, the post-hoc register, and all source URLs.
