# Figure captions

Figures are made by `scripts/13_figures.py` in the shared design system (`design/tokens.json`,
`design/figures.mplstyle`). Each figure exists as a 300 dpi PNG and an SVG. Every number below
comes from the source files named with it. `outputs/figures/verification.csv` holds 36 checks:
each compares a plotted value with an independent re-read of its source file, and all 36 match.

**Figure 1. 117 lakes of at least 3 ha inside Bengaluru.**
- **What it shows:** the 117 OpenStreetMap lakes of at least 3 ha, at their true shape in UTM
  43N. Lakes under 40 ha are also marked with a dot so they stay visible.
- **Excluded:** two mapped water bodies are not lakes and are left out (L116, a sports ground;
  L019 Gunjuru, bare ground).
- **Reference lakes:** the four are labelled. Bellandur, the largest, covers 315 ha.
- **Sources:** `data/lakes.gpkg`, `outputs/classification/lake_classes.csv`, `data/lake_flags.csv`.
- **Inset:** Natural Earth 1:10m (India point of view), `data/basemap/`.

**Figure 2. Open-water lakes stay wet all year; the others barely rise in the monsoon.**
- **Panels a–c:** Landsat true colour, with the Jan–Apr shares for each scene:

  | Panel | Scene | Water | Wet green | Dry green | Bare |
  |---|---|---|---|---|---|
  | a | Bellandur before draining, 23 Mar 2017 | 23 % | 69 % | 7 % | 0 % |
  | b | Bellandur drained, 8 Mar 2023 | 16 % | 4 % | 54 % | 26 % |
  | c | Jakkur, 18 Mar 2024 | 93 % | 0 % | 5 % | 2 % |

- **Panel d:** the median open-water lake (n = 68) keeps about 0.6 of its area as radar-detected
  water in every month; April is 0.59. The median weed-covered lake (n = 7) and low-water lake
  (n = 42) stay between about 0.15 and 0.30.
- **Caveat:** green means NDVI > 0.3. It is split into wet and dry at NDMI 0.34, because NDVI
  alone cannot separate floating weeds from grass on a dry bed.
- **Sources:**
  - `outputs/figures/data/landsat_thumbnails_provenance.json`
  - `outputs/landsat_dry_season_yearly.csv`
  - `outputs/monthly_series.csv`
  - `outputs/classification/lake_classes.csv`

**Figure 3. Most lakes (68 of 117) hold open water; none of the 7 weed-covered lakes is certain.**
- **Classes:** final class from the dry-season rule, with lightness showing confidence:

  | Class | Lakes | High | Moderate | Low |
  |---|---|---|---|---|
  | Persistent open water | 68 | 61 | 6 | 1 |
  | Weed-covered water | 7 | 0 | 5 | 2 |
  | Low water / dry vegetated bed | 42 | 18 | 18 | 6 |

- **Confidence:** high means the rule and both balanced clusterings (k-means and GMM) agree;
  moderate means one of them agrees; low means neither does.
- **Caveat:** NDVI > 0.3 cannot separate floating weeds from dry-bed grass.
- **Sources:** `outputs/classification/lake_classes.csv`, `final_class_counts.csv`.

**Figure 4. Monsoon rain barely changes how wet a lake is in the dry season.**
- **Panel a:** each lake's Theil-Sen slope of Jan–Apr wetness (Landsat water plus wet green) on
  the preceding monsoon's rain.
  - The median slope is +0.0013 per 100 mm (middle half −0.005 to +0.017). Only 18 of 115 lakes
    exceed ±0.05.
  - Yet monsoon rain ranged from 509 to 1,225 mm across lake-years. The city mean ran from 620 mm
    (2018) to 1,138 mm (2021).
- **Panel b:** the resulting dry-season wetness score, read at a poor (P10, 638 mm) monsoon. It
  measures persistence, not water unexplained by rain.
  - **Score bands:** below 0.2: 20 lakes; 0.2–0.4: 10; 0.4–0.6: 14; 0.6–0.8: 38; 0.8 or more: 33.
  - **Not scored:** Bellandur and Varthur have too few non-intervention years; the 2 non-lakes
    are excluded.
- **Sources:**
  - `outputs/score/dry_season_wetness_scores.csv`
  - `dry_season_wetness_lake_years.csv`
  - `score_provenance.json`

**Figure 5. 82 of 117 lakes switched behaviour at least once since 2017.**
- **Panel a:** one row per lake, showing its class periods and the 125 agreed switches. An
  agreed switch is a Sentinel-1 break found by at least 2 of 3 methods within 6 months.
  Documented interventions are hatched and documented events are marked with diamonds.
- **Panels b–e:** the monthly radar water fraction of four example lakes. For instance, Nagawara
  falls to 0.00 in Feb 2026, the month it was drained.
- **Limitation:** on the two 2019 drains the agreed method was 10–13 months late
  (`outputs/switches/method_validation.csv`).
- **Sources:**
  - `outputs/switches/lake_periods.csv`
  - `switch_events.csv`
  - `outputs/monthly_series.csv`
  - `data/interventions.csv`
  - `data/documented_events.csv`

**Figure 6. Switches match 5 of 6 documented events; pollution data do not support H1.**
- **Panel a:** independent test on 6 events that were never used in design.

  | Setting | Hits |
  |---|---|
  | A, harmonic model (declared) | 5/6 |
  | B, PELT breaks (declared) | 5/6 |
  | C, 2-year states (declared) | 1/6 |
  | Agreed method (declared) | 5/6 |
  | Each post-hoc setting | 5/6 |

  Abbigere, with year precision only, is missed by every setting: its nearest switch is 16 months
  after mid-2023.
- **Panels b and c:** frozen hypothesis H1, using KSPCB data for validation only, with 68
  persistent-water and 27 low-water lake units. The prediction was persistent > low water; the
  observed direction is the reverse.

  | Parameter | Median, persistent | Median, low water | U | One-sided p | Cliff's δ (95 % CI) |
  |---|---|---|---|---|---|
  | Ammonical-N (mg/L) | 0.62 | 0.86 | 695.0 | 0.97 | −0.24 (−0.51 to +0.02) |
  | Fecal coliform (MPN/100 mL) | 480 | 1,300 | 659.5 | 0.98 | −0.28 (−0.54 to −0.01) |

- **Sources:**
  - `outputs/switches/independent_test.csv`
  - `outputs/validation/h1_results.csv`
  - `h1_units.csv`

**Figure 7. Weed-covered lakes lie beside large treatment plants; built-up share shows no link.**
- **Status:** exploratory (proposal RQ5).
- **Built-up share:** across incremental catchments, it does not differ by class (Kruskal-Wallis
  p = 0.49 for the total catchment, 0.60 for the incremental one).
- **Distance to plants:**

  | Plants used | Weed-covered | Open water | Low water | p |
  |---|---|---|---|---|
  | All 134 OSM plants | 0.11 km | 0.94 km | 1.11 km | 0.036 |
  | 62 plants ≥ 0.5 ha (post-hoc) | 0.02 km | 1.78 km | 1.72 km | 0.003 |

  The distances are medians to the nearest plant.
- **Caveats:** only 7 lakes are weed-covered, and this is an association, not a cause. Lake links
  are drawn as straight lines between a lake and the next lake downstream (86 links). The DEM is
  a surface model.
- **Sources:**
  - `outputs/catchments/catchments.gpkg`
  - `lake_chains.csv`
  - `rq5_lakes.csv`
  - `rq5_kruskal.csv`
  - `rq5_posthoc_large_plants.csv`
  - `rq5_posthoc_large_plant_distances.csv`
  - `data/catchments/osm_wastewater_plants.gpkg`

**Figure 8. Without the rain channel, the autoencoder separates open water from dry beds.**
- **Panel a (post-hoc):** the latent space of the rain-free version A. Latent PC1 runs from low
  water / dry bed to open water.
- **Panel b:** k-means results against the pass test fixed before the rerun:

  | Run | ARI with rule (lake level) | ARI with water year | Stability across seeds |
  |---|---|---|---|
  | With rain (step 11, declared) | 0.03 | 0.18 | 0.07 |
  | A: rain-free | 0.78 | 0.003 | 0.84 |
  | B: yearly mean removed | 0.015 | 0.005 | 0.72 |

- **Version A's limits:** it finds only 2 types, places 6 of the 7 weed-covered lakes with low
  water, and ties plain k-means on the fingerprint features (0.75).
- **Held-out error (CNN vs PCA):**
  - With rain: 0.0165 vs 0.0256
  - A: 0.0094 vs 0.0101
  - B: 0.0589 vs 0.1198
- **Sources:**
  - `outputs/cnn/run_meta.json`
  - `outputs/cnn_posthoc/comparison.csv`
  - `version_A/latent_2d.csv`
  - `version_A/lake_year_embedding.csv`
  - `version_B/run_meta.json`

**Figure 9. From six open data sources to lake classes, switches and scores.**
- **What it shows:** the pipeline from data, through features (1,053 classified lake-years) and
  analyses (125 agreed switches), to the report figures and the web viewer.
- **Validation sources** (dashed boxes): they only check results and never set thresholds,
  features or labels.
  - JRC surface water
  - 5 documented interventions and 6 test events
  - 39 KSPCB monthly reports, with the frozen hypotheses H1–H3
- **Sources:**
  - `outputs/classification/final_class_counts.csv`
  - `lake_year_classes.csv`
  - `outputs/switches/switch_events.csv`
  - `data/kspcb/reports.csv`
  - `data/interventions.csv`
  - `data/documented_events.csv`
