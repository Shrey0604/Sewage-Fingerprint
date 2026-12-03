# Sewage Fingerprint — reduced build

GIS course project (DAS703): identify sewage-fed lakes in Bengaluru from satellite
time series. The full proposal is
`Sewage Fingerprint Identifying Sewage-Fed Lakes in Bengaluru from Satellite Time.pdf`.
This repo builds a smaller version of it that is real end to end.

## Status / handoff (2026-12-03)

**Finished:**
- All analysis, steps 01-11b:
  - Lakes and the monthly series.
  - Dry-season shares, the classification and switch detection.
  - The wetness score and the KSPCB validation (frozen H1-H3).
  - The catchments (RQ5) and the CNN autoencoder, plus its post-hoc rain-free rerun.
- Report figures F1-F9 with captions and value checks (`outputs/figures/`).

**Key results:**
1. **Classes:** 117 lakes. 68 persistent open water (61 high confidence), 7 weed-covered
   (none high confidence), 42 low water / dry vegetated bed; 2 non-lakes excluded.
2. **Rain dependence:** dry-season wetness barely depends on monsoon rain. The median slope is
   +0.0013 per 100 mm, although rain ranged 509-1,225 mm. The "wetness score" therefore
   measures persistence (inflow regime), never pollution.
3. **Switches:** 82 of 117 lakes have at least one agreed switch (125 events). The agreed method
   finds 5 of 6 independent documented events, but it was 10-13 months late on the 2019 drains.
4. **KSPCB:** H1 is not supported (direction reversed) and H2 is untestable as specified. The
   satellite signal does not rank water quality.
5. **Exploratory results:**
   - **Plants (RQ5):** weed-covered lakes lie very close to large treatment plants (median
     0.02 km, p = 0.003, post-hoc). Built-up share shows no link.
   - **CNN:** the declared CNN with rain clustered rain years. The post-hoc rain-free CNN
     recovers only open water vs dry bed, and ties plain k-means.

**Files the website needs:**
- `outputs/web/` (EPSG:4326; missing values are `null`):
  - `lakes.geojson` (119 lakes): class, confidence, `current_class`, `n_switches`,
    `wetness_score*`, dry-season shares.
  - `monthly_series.json`
  - `lake_periods.json`
  - `catchments.geojson`
  - `lake_chains.geojson`: straight links between lakes.
  - `lake_embedding.json`: post-hoc version A; keep its caveat.
- `outputs/figures/captions.md`, plus the F1-F9 PNG/SVG files for the story page.

**Website (2026-12-04, `web/`):** Vite + React + TypeScript + Tailwind v4 (restricted to the tokens),
Motion, MapLibre 6, D3. Three pages: `/` story (pinned 3D satellite map, 10 steps), `/explore`, `/methods`.
Dark theme from the DARK tokens. Glass only on small floating chrome (nav, map controls, tooltips);
panels and story cards are solid surfaces (user found the all-glass version too glassy, and blur over
the live map made scrolling heavy). Explorer layouts: wide >= 1280, compact 768-1279 (lake sheet
replaces the sidebar), stacked below 768.
- Imagery: `scripts/12d_web_hires_imagery.py` -> 10 m Sentinel-2 WebP tiles z9-z14
  (`web/public/basemap/s2tiles/`, mosaic cached in `data/ee_cache/`) and 10 m lake scenes for the story
  (`web/public/data/scenes_s2/`). Display only. City tiles fade to transparent over the outer ~3 km.
- Regional context (2026-12-04, trial the user may revert): `scripts/12e_web_regional_context.py` -> dimmed
  ~60 m Sentinel-2 tiles around the city (`basemap/s2wide/`, key `satellite_regional` in `basemap.json`) and
  terrain z7-12 over the wider area (regional GLO-30 120 m + city 30 m). To revert: delete the
  `satellite_regional` key and restore `data/ee_cache/terrain_before_regional` +
  `basemap_before_regional.json` terrain block.
  The story does NOT use it (user disliked it there): `LakeMap` option `context: false` skips the regional
  imagery and the hillshade, so the feathered city floats on the page background. The explorer keeps it.
- Team roll numbers: Shrey Modi BT2024125, Dev Kumar Taggar BT2024158.
- Data: `scripts/12_build_web_data.py` -> `web/public/data/` (strict JSON, no NaN, `manifest.json`,
  `stats.json` holds every on-screen number with its source). Basemap: `scripts/12c_web_basemap.py`
  -> `web/public/basemap/` (Sentinel-2 Jan-Apr 2026 median, 4 JPEG quadrants in EPSG:3857; GLO-30
  terrain-RGB tiles z8-12). No runtime CDN calls.
- Run: `cd web; npm run dev` (or `npm run build; npm run preview`). `/explore` and `/methods` work
  without trailing slash via a Vite middleware and `vercel.json` cleanUrls.
- Design rules (user, 2026-12-04): no pill/badge labels anywhere; status such as "post-hoc" is written as a
  plain sentence. Story chapters are pinned cards, one visible at a time, all built from the same parts
  (`Chapter`, `Head`, `Visual`, `Stat`, `Foot` in `src/story/Story.tsx`). Side panels use `Section`/`Rows`/`Key`
  from `src/components/ui.tsx`. The AI-use block on `/methods` was removed at the user's request.

**Unfinished:**
- Deploy to Vercel and check range requests there (local preview returns 206).
- The written report: `report/` is empty.
- Small open items:
  - The CHIRPS rain for Oct 2026 is missing.
  - The Bellandur/Varthur intervention start dates are approximate and still need checking
    against the article dates.
  - The 2026 drain dates came from the user (pages could not be fetched).

## Scope

In scope:

- **Lakes:** OpenStreetMap water polygons inside Bengaluru, area ≥ 3 ha
  (area measured in EPSG:32643).
- **Monthly series**, per lake, via the Earth Engine Python API:
  - Sentinel-1 water fraction (VV threshold), VV, VH and VH/VV: **Jan 2017 – Oct 2026**.
    **S1 water fraction is the main water feature.**
  - CHIRPS rainfall: **Jan 2017 – Oct 2026**.
  - Sentinel-2 MNDWI water fraction, wet fraction, NDVI, NDMI, NDCI: **Jan 2019 – Oct 2026**
    only (S2 SR has 7 scenes in 2017 and 15 in 2018 over the lakes, none in Jun–Sep).
  - `s2_wet_frac` is a **rough wet-surface indicator only** (weak NDMI calibration).
- **Fingerprint features** per lake and water year (e.g. dry-to-monsoon water
  ratio, dry months per year, rain-to-water lag, mean dry-season NDVI).
- **Dry-season surface feature (one sensor for the whole period):** Landsat 8 + 9
  C2 L2, Jan–Apr of 2017–2026, monthly shares of lake pixels that are water
  (MNDWI > 0), green (NDVI > 0.3), water-or-green and bare (neither); months under
  60 % valid skipped. Sentinel-2 computes the same shares from 2019 as a
  **cross-check only**, never mixed into the feature.
- **Switch detection** (simple): flag changes in a lake's behaviour from its
  series, and **validate the detected dates against `data/interventions.csv`**.
- **JRC water validation:** S1 water fraction vs `JRC/GSW1_4/MonthlyHistory`
  for all lakes and months where both exist (2017–2021).
- **Built-up share around each lake:** share of built-up land in a buffer
  around each lake (buffer in EPSG:32643).
- **Catchments and upstream built-up share** from Copernicus GLO-30 DEM
  (flow routing on a projected grid; built-up share inside each catchment).
- **Distance to sewage treatment plants** from OpenStreetMap
  (`man_made=wastewater_plant`), measured in EPSG:32643.
- **Unsupervised 1D-CNN autoencoder** on lake-year series, compared against
  k-means and a Gaussian mixture model (GMM). Comparison uses unsupervised
  criteria and the validation sources below, never a supervised accuracy.
- **External validation against KSPCB lake water-quality data** (OpenCity
  "Bengaluru Lake Monthly Water Quality Reports"), see rule 8.
- **Dry-season wet/dry vegetation split:** Landsat NDMI separates wet green
  (floating weeds on water) from dry green (grass on a dry bed); shares water,
  wet_green, dry_green, bare.
- **Two-part website:** a story page and an explorer, loading the GeoJSON/JSON
  in `outputs/web/`.
- **Main results:** a single dry-season rule, k-means clustering of the
  fingerprint features, and the sewage score. **The Random Forest is not
  feasible** and is reported as such: 0 rain-fed labels and only 3 usable
  sewage-fed water years (Bellandur WY2017; Varthur WY2017, WY2018) after
  intervention exclusions. Do not train or report an RF accuracy.
- **Dry-season wetness score** (formerly "sewage score"): per-lake Theil-Sen
  regression of dry-season wetness on monsoon rain, read at a poor monsoon. As built
  it uses no rain-fed reference set (the earlier clustering-based design was not
  used). Because rain dependence is near zero, it measures wetness persistence, not
  sewage; never present it as a pollution or sewage measure.
- **Deliverables:** lake source map, fingerprint curves per class, sewage score
  table, report, and an **interactive web viewer as the final deliverable**.
  Save every result a viewer needs in web-loadable formats under `outputs/web/`:
  lakes with classes and scores as GeoJSON (EPSG:4326), monthly series and
  per-lake scores as JSON. Missing values are `null`, never filled.

Out of scope (do not build): **any supervised classifier accuracy claim**
(the Random Forest is reported as not feasible), the LSTM, and field work.

## Rules

1. **Never invent numbers, labels or results.** Every figure, table value and
   claim in `report/` must come from a file in `outputs/`. Labels come only from
   cited published sources, and each label row records its source.
2. **Areas and buffers in EPSG:32643 (UTM 43N), never in degrees.** Reproject
   before any area, buffer or distance; name columns with units (`area_ha`,
   `buffer_m`).
3. **Sentinel-2 = `COPERNICUS/S2_SR_HARMONIZED` with Cloud Score+ masking**
   (`GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED`). The collection is already
   harmonized across the January 2022 processing-baseline change: **never apply
   the 2022 offset again.**
4. **Always set `scale` explicitly in Earth Engine reducers.** Save a provenance
   JSON next to every export (collection IDs, date range, filters, mask method and
   threshold, reducer, scale, tileScale, run date, `ee.__version__`).
5. **Samples are water years (June to May).** Cross-validation is grouped by lake
   (all years of a lake in the same fold), never random.
6. **When a result is weak, say so plainly.** Report small sample sizes, failed
   checks and baselines that tie or beat the model as they are.
7. **Caveat for every "green" number: NDVI > 0.3 cannot separate floating weeds
   from grass on a dry lakebed.** "Green" and "water-or-green" mean vegetated, not
   necessarily wet; state this wherever these shares are reported.
8. **KSPCB water-quality data is used ONLY for validation.** Never use it to choose
   thresholds, features, clusters, model settings or lake labels. Any match of a
   KSPCB lake to an OSM lake keeps its confidence level; matches are never forced.

## Project facts

- Earth Engine project ID: `sewage-fingerprint` — use `ee.Initialize(project="sewage-fingerprint")`.
- Python venv: `.venv` (Python 3.13). Activate in PowerShell with
  `.\.venv\Scripts\Activate.ps1`. Pinned packages are in `requirements.txt`.
- Folders: `data/` inputs and intermediate files, `scripts/` code, `outputs/`
  results (the only source for report numbers), `report/` the write-up.
- Water years: water year *Y* runs from June *Y* to May *Y*+1. The S1/CHIRPS window
  gives complete water years 2017–2025 (Jun 2017 – May 2026); Jan–May 2017 (WY2016)
  and Jun–Oct 2026 (WY2026) are partial and flagged by `wy_complete`, never padded.
  S2 features exist only from WY2019 (Jan–May 2019 is partial WY2018).
- Shared helpers for water years, labels and interventions: `scripts/lake_meta.py`
  (tests: `.venv\Scripts\python.exe -m pytest -q`).
- Reference lakes named in the proposal: Bellandur and Varthur (sewage-fed,
  Bareuther et al. 2020), Jakkur (treated wastewater, Jamwal et al. 2023).

## Decisions and findings from the 2023 test (3 reference lakes)

- **S1 water threshold: VV < −15.0 dB** (confirmed by the user). Fitted on Jakkur
  interior vs the land ring (omission 0.2 %, commission 0.6 %); Bellandur's own
  histogram valley is −15.4 dB. Pooling Bellandur gave −10.75 dB and was rejected.
  Details: `outputs/s1_threshold.json`.
- **Wet area:** `s2_wet_frac` = MNDWI > 0 OR NDMI > threshold
  (`outputs/s2_ndmi_threshold.json`). The NDMI calibration is weak: Bellandur's
  non-water surface in March 2023 looks like bare lakebed, not wet vegetation,
  so the threshold mostly reflects the land ring (about 9–10 % of land counted wet).
- **Thumbnails** (`outputs/thumbnails/`) show Varthur and western Bellandur largely
  bare/tan in Jan and Apr 2023 and wet in Oct. Dry-season "no water" at these lakes
  may be drainage or works, not a rain-fed regime; the cause is not verified.
- **NDCI** is kept as a column (`s2_ndci_water_mean`) but **did not separate the
  reference lakes in the 2023 test** (Jakkur's mean was higher than Bellandur's and
  Varthur's). Do not present it as a sewage indicator.
- **S2 quality rule:** where `s2_valid_frac` < 0.6, S2 values are missing and
  `s2_ok` is False. Gaps are never filled.
- **CHIRPS** ends 2026-09-30 at the time of the test; October 2026 rain is missing.

- **Landsat 8 check, 2017–2019** (`outputs/landsat_check_seasonal.csv`,
  `outputs/thumbnails/landsat/`): in Jan–Apr 2017, 2018 and 2019, Bellandur and
  Varthur were **green, not bare** (NDVI 0.54–0.71; 73–90 % of pixels NDVI > 0.3;
  0 % neither water nor green). So before the drainage they were vegetation-covered,
  and S1 open-water fraction understates how wet they were. NDVI > 0.3 cannot tell
  floating weeds from grass on a dry bed. Landsat monsoon months are almost all
  cloudy (0–1 usable months per lake-year), so no monsoon comparison.

## Validation findings (all lakes)

- **JRC vs S1** (`outputs/validation/jrc_vs_s1_*`): 4,856 lake-months (2017–2021,
  JRC ≥ 60 % valid): r = 0.77, S1 − JRC = +0.144, MAE 0.162. The gap is largest in
  Apr–May (+0.19, +0.23). In the same Jan–Apr lake-months, S1 agrees with our own
  Landsat MNDWI (r = 0.96, +0.01) while both sit above JRC (+0.13, +0.12), so the
  offset comes from JRC's classification of these lakes, not from the radar.
  Example: JRC gives Jakkur 0.00–0.31 water in Mar–May while our Landsat and the
  thumbnails show open water. JRC is not a clean truth for these urban lakes.
- **Dry-season feature coverage:** Landsat 98.1 % of lake-months ≥ 60 % valid; every
  lake has 10/10 usable dry seasons (≥ 2 valid months). `valid_frac` only means at
  least one clear look in the month, so it is a lenient check.
- **S2 vs Landsat water-or-green** (same lake-months, Jan–Apr 2019–2026):
  r = 0.90, S2 − Landsat = −0.060, MAE 0.073 (S2 sees more bare).

- **Wet vs dry green (Landsat NDMI):** threshold **NDMI 0.34**
  (`outputs/landsat_ndmi_threshold.json`), fitted on green non-water pixels of
  Bellandur and Varthur in Jan–Apr 2017–18 vs the land ring in April 2017–18:
  wet-green omission 6.2 %, dry-green commission 6.8 %, 5.0 % of all land-ring
  pixels called wet green. **Caveat:** the threshold is tuned on the two sewage
  lakes themselves, so their 2017–18 wet-green shares are in-sample; the
  independent support is that dry green and bare dominate their documented
  drainage years. Dry-season classes now partition each lake:
  water + wet_green + dry_green + bare = 1 (`outputs/reference_dry_season_classes.csv`).
- **KSPCB (validation only, rule 8):** 39 PDFs downloaded by hand into
  `data/kspcb/raw/` (OpenCity is behind a Cloudflare check). Parsed by
  `scripts/05_kspcb_extract.py` (pdfplumber tables; word positions for the one file
  without tables) and matched by `scripts/05b_kspcb_match.py`.
  - Coverage **Jul 2023 - Oct 2026, 39 months; Nov 2023 is missing** (Dec 2025 is
    present). 4,704 station-rows, 156 stations (140 with 2026 coordinates).
  - Years inferred from PDF dates (lag 1-2 months in all 36 dated files): Jul 2023
    (`eeb2287e`), Aug 2023 (`296b2e95`), Feb 2024 (`1d5fbdde`). Oct 2023 (`f725397f`)
    is read from the title by character position. Evidence per file: `reports.csv`.
  - "3(BDL)"-style values are below detection limit: value missing, `_flag` = BDL,
    `_limit` = 3. Medians rank BDL lowest and report "<limit" when the median is censored.
  - Matching is location first (inside a lake polygon or within 150 m), then name.
    67 of our lakes match high, 14 medium, 7 low only; summaries use high + medium
    (81 lakes, `outputs/validation/kspcb_lake_summary.csv`).
  - Coordinate errors to check: STN5568 "Ulsoor Lake Near Kalyani" and STN5569
    "Byrasandra Upper Lake" have 2026 coordinates ~45 km SW of the city. Stations
    outside the Bengaluru box appear from 2023, not only from Aug 2026.
  - No NWMP annual reports among the files; the "NWMP" titles are monthly reports.
- **KSPCB decisions (user, 2026-12-03):** STN5568 and STN5569 stay unmatched (wrong
  2026 coordinates recorded), never placed by name; low-confidence candidates stay
  out; validation uses high + medium matches only.
- **Lake flags:** `data/lake_flags.csv`; L116 (sports ground) and L019 Gunjuru (bare
  ground with vehicle tracks) are "not a lake" and excluded from all statistics.
  L065, L083 and L087 stay lakes ("low water / dry vegetated bed"). Lakes with S1 water never > 0.1 (L065, L083, L087)
  and near misses (L044, L019) are listed in
  `outputs/classification/visual_check_low_s1_descriptions.csv` for a human decision.

## Classification (step 04, `outputs/classification/`)

- **Class names** (from the thumbnail check `visual_check_descriptions.csv` and the
  centroids; used in every output): **persistent open water**, **weed-covered water**,
  **low water / dry vegetated bed** (formerly "seasonal": S1 water ~0.1-0.2 all year,
  no monsoon rise, dry vegetation in the dry season; only 1 of 12 sampled lakes, BEL
  Lake, looked like a true seasonal fill on a dry bed).
- **Final class = the dry-season rule** (declared before results) on the median of a
  lake's non-intervention years (1,056 lake-years, WY2017-2025).
  **Confidence:** high = rule, balanced k-means and balanced GMM agree; moderate = one
  of them agrees; low = neither. Final (declared confidence, `final_class_counts.csv`):
  open water 68 (61 high, 6 moderate, 1 low), weed-covered 7 (0 high, 5 moderate, 2 low),
  low water 42 (18 high, 18 moderate, 6 low). (Corrected 2026-12-03: this line earlier
  quoted the post-hoc confidence, 64 high, and "44" low-water lakes.)
- **Two declared variants.** Original: 9 features, equal weights (k-means k = 3, GMM 7).
  Balanced: "months < 0.1" replaced by the mean of the 3 lowest months, but that
  feature was dropped by the duplicate rule (r = 0.93 with S1 dry water); k-means groups
  scaled to equal variance (S1, Landsat, timing = lag only); k = 2, GMM 6. The balanced
  versions agree LESS with the rule (ARI 0.52 / 0.53 vs 0.75 / 0.61) and have no
  weed-covered cluster; the timing group is one noisy feature carrying a third of the
  k-means weight. A GMM is invariant to per-feature rescaling (except the floor), so
  group weights cannot change it.
- **GMM variance floor** 0.031 = (S1-Landsat MAE / SD)^2. Balanced GMM at floors
  0.01 / 0.031 / 0.05: 8 / 6 / 6 components; 20 / 0 / 2 lakes change class.
- **Lake behaviour changes over the period** (e.g. Attur, Kogilu, Nayandahalli move
  from low water to open water from about 2021-23; Parappana Agrahara becomes
  weed-covered in 2024-25), so a nine-year median hides switches; switch detection
  is needed.
- One GMM component in the original variant (34 lake-years) has dry-season water
  0.55 but S1 monsoon water ~0.08: likely a monsoon radar artefact, unverified.

## Switch detection (step 06, `outputs/switches/`; KSPCB not used)

- Series: S1 monthly water 2017-01..2026-10 (117 lakes) + Landsat Jan-Apr yearly rule
  classes. Parameters declared before results (`switch_provenance.json`).
- Validation vs documented events (hit = within 3 months): Method A (harmonic, k = 3)
  1/3 (misses both drains by +10 to +12 months: the drains start just before a
  monsoon refill, so 3 consecutive exceedances come late); Method B (PELT) 3/3 but
  0.49 breaks per lake-year in lakes without documented events (over-segments;
  still 0.36 at 4x penalty); Method C (2-year states) 0/3 (annual resolution, and
  Varthur's 2026 refill has only one dry season). Agreed (>= 2 of 3) 1/3, 0.11 breaks
  per lake-year; Jakkur has no agreed switch. "False alarm" counts are upper bounds:
  lakes without documented events can have real undocumented changes.
- Every agreed switch includes Method B; agreement is "B confirmed by A or C".
- 82 of 117 lakes have >= 1 agreed switch (125 events; 83 change the period class,
  in 61 lakes). Periods and events: `lake_periods.csv`, `switch_events.csv`; web:
  `outputs/web/lake_periods.json` and `current_class` in `outputs/web/lakes.geojson`.
- Known impostors: S1B lost Dec 2021 (fewer scenes per month from 2022), S1C from
  2025; not corrected.
- **Declared results are final; lateness is a documented limitation** (agreed method
  is 10-13 months late on the two 2019 drains). Two POST-HOC sensitivity checks are
  reported in `method_validation.csv` and `independent_test.csv` only (12-month
  agreement window; "B dates, A or C within 12 months"); they never feed periods,
  events or web outputs.
- **Independent test set** `data/documented_events.csv` (not used to design anything;
  Kembathalli is not among our 117 lakes and is left out; Halasuru = Ulsoor L010).
  A, B, the agreed method and both post-hoc checks detect 5 of 6 events; C detects 1.
  Abbigere (rejuvenation "about 2023") is missed by all: the nearest switch is
  Nov 2024 (+16 months from mid-2023). Chance baseline from each setting's background
  break rate: agreed method 6 % (+-3 mo) to 20 % (+-12 mo) per event; B 25-64 %, so
  B's hits carry little information on their own.
- **2026 drains (year confirmed by the user: GBA reports late Feb - 1 Mar 2026; now in `data/interventions.csv`, Ulsoor end satellite-observed 2026-05):** S1 shows Nagawara
  0.62 -> 0.00 in Feb 2026, Ulsoor 0.83 -> 0.23 (Feb) -> 0.00 (Apr) -> 0.73 (May,
  refilled), Hebbal 0.79 -> 0.52 (Mar) -> 0.16 (Apr); March 2026 Sentinel-2 shows bare
  beds.
- **Kaggadasapura limitation (rule unchanged):** before restoration its surface is
  green (NDVI 0.59-0.69) with NDMI 0.25-0.35, right at the wet/dry-green threshold
  (0.34, calibrated on Bellandur/Varthur mats at NDMI ~0.5), so its green splits about
  half wet / half dry and water + wet_green hovers at 0.48-0.54 around the 0.5 rule
  cut; the lake median falls just below and is classed "low water / dry vegetated
  bed" although news describes it as weed- and hyacinth-covered. Weed mats with lower
  NDMI than the calibration lakes are misread as dry vegetation.
- **Labels:** Nayandahalli (L114) added as treated-wastewater-fed from WY2022 (BWSSB
  released treated water Feb 2023); second treated-wastewater reference lake.

## Pre-declared KSPCB validation hypotheses (FROZEN 2026-12-03, before any comparison)

These were written before any KSPCB value was compared with any satellite result.
Do not edit the hypotheses, tests or rules below; report each result as it comes out,
including failures. Additional analyses must be labelled post-hoc.

- **Data used:** KSPCB high and medium station-lake matches only
  (`data/kspcb/name_matches.csv`); low-confidence candidates (incl. Basavanapura,
  Parappana Agrahara Chikka Kere, Mahadevapura Lake-2) and unmatched stations
  (incl. STN5568, STN5569 with wrong coordinates) are excluded. Lakes flagged not a
  lake (`data/lake_flags.csv`) are excluded.
- **H1:** Lakes with persistent water in a period (class "persistent open water" or
  "weed-covered water") have higher median ammonical-N and higher median fecal
  coliform than "low water / dry vegetated bed" lakes in the same period.
  **Test:** Mann-Whitney U, one-sided (persistent > low water), one test per
  parameter, lake-period medians as the unit; BDL values ranked lowest.
- **H2:** The sewage score (built later) correlates positively with median
  ammonical-N and with median BOD across matched lakes.
  **Test:** Spearman rank correlation, one per parameter, with a bootstrap 95 % CI
  (lakes resampled with replacement).
- **H3 (pairing rule):** Within a lake, KSPCB samples are compared only with the
  satellite class of the same water year (June to May); a sample in a water year
  with no satellite class for that lake is not used.

## Dry-season wetness score (step 07, `outputs/score/`; KSPCB not used)

- **Renamed from "sewage score"** (user decision 2026-12-03) in every file, figure and
  web field (`outputs/score/dry_season_wetness_*`, `wetness_score*` in
  `outputs/web/lakes.geojson`; script `scripts/07_wetness_score.py`). The frozen H2 text
  keeps the old name; it refers to this score.
- Wetness = Landsat Jan-Apr (water + wet_green) of water year Y; rain = CHIRPS Jun-Nov
  of Y; per-lake Theil-Sen over non-intervention WY2017-2025 (>= 5 years); score =
  predicted wetness at P10 monsoon rain (638 mm); 90 % interval from 1,000 bootstrap
  resamples. 115 of 117 lakes scored (1,035 lake-years). S1-based sensitivity score
  rank-correlates 0.77 with the main score.
- **Finding: dry-season wetness barely depends on monsoon rain.** Rain dependence
  (Theil-Sen slope) median +0.0013 per 100 mm, IQR -0.0045 to +0.0173, only 18 of 115
  lakes beyond +-0.05 per 100 mm, although monsoon rain ranged 509-1,225 mm between
  lake-years (city means from 620 mm in 2018 to 1,138 mm in 2021). The score is
  therefore close to mean dry-season wetness (Spearman 0.935); it measures persistence,
  not water "unexplained by rain". Scores are not clipped (4 below 0; 14 upper bounds
  above 1).
- Reference lakes: Jakkur rank 3 (0.954, 90 % CI 0.937-0.970, flat slope). Bellandur
  (1 pre-drain year), Varthur (2) and Nayandahalli from WY2022 (4) have too few years
  for a label-period score; their label-year mean wetness is 0.88, 0.93 and 0.76.
  Nayandahalli's whole-series score is 0.50 (rank 81) because it mixes the dry
  pre-2023 years with the filled lake.

## KSPCB validation results (step 08, `outputs/validation/`)

- **H1 not supported; the direction is reversed.** 79 lakes, 2,375 paired samples
  (68 persistent vs 27 low-water lake units; 16 lakes in both groups). Ammonical-N
  medians 0.62 vs 0.86 mg/L, U = 695, p = 0.97, Cliff's delta -0.24 (CI -0.51 to 0.02);
  fecal coliform 480 vs 1,300, U = 659.5, p = 0.98, delta -0.28 (CI -0.54 to -0.01).
  Additional (not frozen): within-block permutation p = 0.91 / 0.98; same without
  reference lakes.
- **H2 reported as "untestable as specified"** (user decision, final): at most 3
  overlapping water years per lake vs the score's 5-year minimum; Moran's I on
  residuals not run. No substitute H2 test.
- **Exploratory, post-hoc (after seeing H1; `scripts/09_exploratory_quality.py`):**
  same H3 pairing, 79 lakes. Mean dry-season wetness 2023-2025 vs KSPCB medians:
  rho = 0.02 (ammonical-N), -0.03 (BOD), -0.03 (fecal coliform), 0.08 (DO); all 95 %
  CIs span zero; Holm p = 1.00 (also with within-block permutation). Dilution check,
  area vs ammonical-N: rho = 0.13 (CI -0.10 to 0.36, Holm p = 0.99), wrong sign for
  dilution. Interpretation: the satellite signal identifies inflow regime (whether a
  lake is fed year-round), not pollution level; never present it as a water-quality
  ranking. Summary: `outputs/validation/kspcb_validation_summary.md`.
- Bellandur and Varthur are absent from H1: all their KSPCB water years are
  intervention years.

## Catchments and upstream analysis (steps 10a-10c, `outputs/catchments/`; exploratory, proposal RQ5)

- **DEM limitation:** Copernicus GLO-30 is a digital SURFACE model (buildings and trees
  included); in a dense city routing follows roofs and streets. Grid: 30 m EPSG:32643,
  OSM city boundary + 10 km (1,838 x 1,808 cells), bilinear; WorldCover v200 built-up
  fraction on the same grid (10 m class 50 averaged to 30 m).
- **Conditioning (WhiteboxTools 2.4):** FillMissingData (11 cells) -> burn OSM
  waterway drain/canal/stream (1,139 km; all-touched cells lowered 5 m) ->
  BreachDepressionsLeastCost (dist 100 cells, min_dist) -> FillDepressions (fix flats)
  -> D8 pointer + accumulation. Incremental catchments = Watershed with all lake cells
  as numbered outlets; outlet = highest-accumulation lake cell; chain = D8 trace to the
  next lake; total = incremental + all upstream lakes. Built-up share over non-lake cells.
- **Checks:** Bellandur -> Varthur reproduced; 9 lakes flow directly into Bellandur, 19
  upstream in total (incl. Madiwala, Agara, Ulsoor, Lalbagh). Jakkur -> Rachenahalli ->
  L079 -> Kalkere. Stream overlay (share of OSM drain length within 60 m of a modelled
  stream, 1 km2 threshold): 63 % burned (by construction, not independent), **41 %
  unburned (independent)**; 0.5 / 2 km2: 51 % / 31 % unburned. Tiny catchments (< 5 x
  lake area, likely routing errors): Agara (2.5 x), BEL (2.8 x), Kengeri (4.7 x).
  31 lakes have no downstream lake (flow leaves the lake set); 80 % of grid cells
  drain to no lake; no catchment touches the grid edge.
- **Treatment plants:** 134 OSM `man_made=wastewater_plant` features (many likely
  small apartment / industrial units; OSM incomplete for municipal STPs is possible).
- **Results (exploratory, proposal RQ5; `rq5_*.csv`):** built-up share (total or
  incremental catchment) does not differ by class (Kruskal-Wallis p = 0.49 / 0.60) and
  does not correlate with the wetness score (rho = 0.11, CI -0.09 to 0.30). Distance
  to the nearest OSM plant differs by class (KW p = 0.036): weed-covered lakes median
  0.11 km vs 0.94 (open water) and 1.11 (low water); weed vs low water Holm p = 0.03
  (only 7 weed-covered lakes). Wetter lakes are closer to plants: rho = -0.33 (CI -0.48
  to -0.15), block-permutation p = 0.002, but residual Moran's I = 0.11 (p = 0.02, k = 5;
  0.11, p = 0.009, k = 8), so independence is violated and p-values are optimistic.
  Same direction without the 3 tiny-catchment lakes. Consistent with the inflow-regime
  reading (plants release treated water into nearby lakes), not a causal claim.

- **POST-HOC SENSITIVITY (RQ5, `scripts/10d_*`, `rq5_posthoc_large_plants.*`):** only OSM
  plants with a mapped footprint >= 0.5 ha (62 of 134; mostly named municipal STPs such
  as Hebbal 60 MLD, Bellandur Amani 90 MLD, K&C Valley). The class difference holds and
  strengthens: KW p = 0.003; weed-covered lakes median 0.017 km to a large plant vs
  1.78 (open water) and 1.72 (low water); weed vs open water Holm p = 0.0005, weed vs low
  water p = 0.003. The correlation with the wetness score vanishes: rho = -0.01 (CI -0.21
  to 0.18); the earlier rho = -0.33 came from the small plants. Weed-covered n = 7.

## CNN autoencoder (step 11, `outputs/cnn/`; EXPLORATORY, label-free, KSPCB not used)

- 1,035 lake-years (117 lakes, WY2017-2025, non-intervention); channels S1 water, rain
  (log1p, standardised on training lakes), S2 water, S2 NDVI + S2 mask (S2 observed in 72 %
  of months). 1D-CNN 2,896 parameters, latent 4, masked MSE. Split by lake: 710 train /
  126 validation / 199 held-out samples. Seed 3 stopped at the 1,000-epoch cap.
- **Reconstruction (held-out lakes, masked MSE):** CNN 0.0165 +/- 0.0008 (5 seeds) vs PCA
  (4 components, EM-PCA + masked projection) 0.0256. The gain is mostly in the rain
  channel (0.0096 vs 0.0346); for S1 water it is small (0.0128 vs 0.0139), S2 water
  0.0246 vs 0.0270, NDVI 0.0233 vs 0.0279.
- **Clusters do not recover lake types:** CNN k-means (k = 2) splits exactly by rain year
  (2018, 2020, 2023 vs the rest; ARI with lake identity -0.002), unstable across seeds
  (ARI 0.07 +/- 0.10); lake-level ARI with the rule 0.03. CNN GMM: BIC at the range edge
  (8 components), largely year-driven (ARI with water year 0.63), lake-level ARI with the
  rule 0.39. All reference lake-years land in "partial water" clusters. The latent space
  does carry lake type (latent PC2 separates open water from low water) but the
  city-wide rain channel dominates. **This step-11 result stays the main declared result.**
  `outputs/cnn/` is unchanged (step 11 was refactored only to take channel counts as
  parameters; retraining seed 4 reproduced held-out MSE 0.0170946903526783 exactly).

### POST-HOC rerun without the rain signal (step 11b, `outputs/cnn_posthoc/`)

- Requested after seeing step 11. Same samples, lake split, seeds, architecture (channel
  count aside), early stopping, EM-PCA baseline, k-means/GMM selection, naming and
  figures. **A:** rain channel dropped (S1 water, S2 water, NDVI + mask; 2,799 params).
  **B:** all 4 channels, each water year's city-wide mean curve (per channel and month,
  training lakes only, observed S2 only) subtracted first.
- **Decision rule declared before running:** "clearly recovers lake types" = k-means
  lake-level ARI with the rule >= 0.5 AND lake-year ARI with water year < 0.1 AND
  stability ARI across seeds >= 0.6. Within-lake consistency (share of a lake's years in
  its most common cluster) reported against a label-permutation null (200 shuffles),
  because ARI with lake identity is ~0 whenever clusters << lakes.
- Results (`comparison.csv`, held-out masked MSE; ARIs for k-means / GMM):
  | run | CNN vs PCA MSE | ARI lake id | ARI water year | ARI rule (year / lake) | stability |
  |---|---|---|---|---|---|
  | step 11 declared | 0.0165 +/- 0.0008 vs 0.0256 | -0.002 / -0.006 | 0.18 / 0.63 | 0.03 / 0.06; 0.03 / 0.39 | 0.07 / 0.45 |
  | A no rain | 0.0094 +/- 0.0001 vs 0.0101 | 0.007 / 0.021 | 0.003 / 0.008 | 0.62 / 0.20; **0.78** / 0.14 | **0.84** / 0.47 |
  | B year mean removed | 0.0589 +/- 0.0040 vs 0.1198 | 0.001 / 0.012 | 0.005 / 0.11 | 0.03 / 0.09; 0.015 / 0.11 | 0.72 / 0.40 |
  (MSEs are not comparable across runs: different channels and scales.)
- **A recovers lake types, B does not.** A's k-means (k = 2: "persistent water" vs
  "low water, vegetated") passes all three checks; lake level vs the rule: low water
  40/42, open water 66/68, but **weed-covered 6 of 7 fall with low water**, so only the
  two-way split is recovered. Its lake-level ARI (0.78) is about the same as plain
  k-means on the fingerprint features (0.75): the CNN adds no clustering gain. CNN beats
  PCA only narrowly (0.0094 vs 0.0101). Within-lake consistency 0.84 vs null 95th pct
  0.67. A's GMM (6 components) is weak (lake ARI 0.14, stability 0.47).
  B: k-means separates a small group of 120 lake-years (2 lakes as lake types) and puts
  115 of 117 lakes in one cluster (lake ARI 0.015); removing the year mean also removes
  most of the shared lake signal, and the rain-deviation channel dominates its error.
- Reference placement, A: Jakkur all 9 years and Nayandahalli WY2023-25 "persistent
  water"; Nayandahalli WY2022 (before treated water) "low water, vegetated"; Bellandur
  WY2017 "persistent water"; Varthur WY2017-18 "low water, vegetated". B and step 11 put
  every reference lake-year in "partial water".
- **`outputs/web/lake_embedding.json` now uses version A** (`summary.json`: web_version A),
  with a caveat that it is post-hoc, k = 2 only, does not separate weed-covered lakes,
  ties plain k-means, and that "similar lakes" is weak evidence. Step-11 originals kept in
  `outputs/cnn/`.

## Figures (steps 12a, 13)

- **No design rules.** Colours, fonts, layout and visual style of the website, report and
  figures are free choices. The existing `design/` folder (tokens, palette, fonts) is an
  optional reference only, not binding.
- **Figures:** `outputs/figures/F1-F9` (300 dpi PNG + SVG). They are built by
  `scripts/13_figures.py` (helpers in `scripts/figstyle.py`). F2 scenes come from
  `scripts/12a_figure_thumbnails.py` (provenance in `outputs/figures/data/`).
- **Content checks** (rules 1 and 6, not design): post-hoc and frozen content is labelled;
  each figure records >= 3 plotted values in `outputs/figures/verification.csv` (currently
  36/36 match an independent re-read of the source file).
- **Captions:** `outputs/figures/captions.md`; contact sheet `outputs/figures/contact_sheet.png`.
- **Basemap data:** inset boundaries from Natural Earth 10m `admin_0_countries_ind` (India
  point of view) and Karnataka from admin-1 (`data/basemap/`); Esri World Light Gray Canvas
  needs attribution wherever it is used.

## Labels and interventions

- **Labels** live in `data/labels.csv` with source and valid water-year range.
  Bellandur and Varthur `sewage-fed` are valid only for water years **before 2020**
  (`valid_to_wy` = 2019). Jakkur `treated-wastewater-fed` is valid for all years.
- **Interventions** live in `data/interventions.csv` (lake_name, start, end, type,
  source_url). Drained / inflow diverted for desilting:
  - **Bellandur: start 2019-04, end open** (Deccan Herald: BDA began draining
    before a 9 May 2019 desilting meeting; later reported 70 % drained).
  - **Varthur: start 2019-08, end 2025-06** (diversion channels just starting when
    Bellandur was 70 % drained; end from the S1 refill in June 2025 and a Deccan
    Herald report that BDA completed Varthur's desilting).
  - **Both start dates are approximate** and must be checked against the article
    publication dates. All dates and URLs were supplied by the user; the pages
    could not be read from this machine (IISc: TLS certificate error; Deccan
    Herald: HTTP 403).
- An intervention is marked **only from a documented source, never from dryness**
  (rain-fed lakes are dry too, so dryness would be circular).
- A water year overlapping an intervention (`intervention_wy`) is **excluded from
  training** but **kept and flagged in every output and plot**.
  A training sample needs both a valid label for that water year and
  `intervention_wy` False.
