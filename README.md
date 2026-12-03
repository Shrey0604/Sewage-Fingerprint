# Sewage Fingerprint: How Bengaluru's Lakes Are Fed, Read from Satellite Time Series (2017–2026)

Sewage Fingerprint asks whether a lake's water source can be read from its seasonal behaviour. A
rain-fed tank fills in the monsoon and shrinks by summer. A lake that stays wet through the dry season
must have another inflow, such as sewage or treated wastewater. The project built monthly Sentinel-1,
Sentinel-2, Landsat and CHIRPS series for 117 OpenStreetMap lakes of at least 3 ha inside Bengaluru
(January 2017 to October 2026). It then classified each lake's dry-season behaviour, detected dates
when that behaviour changed, scored how wet each lake stays after a poor monsoon, and tested the
result against independent records. The main finding is narrower than the proposal hoped. The
satellite fingerprint separates lakes that are fed year-round from lakes that are not, but it does not
rank how polluted a lake is. Every number in the report and on the website comes from a file in
[`outputs/`](outputs/).

- **Team:** Shrey Modi (BT2024125), Dev Kumar Taggar (BT2024158)
- **Course:** DAS703, Geographical Information System
- **Website:** <https://sewage-fingerprint-9lzx.vercel.app> (story page, lake explorer and methods)
- **Report:** [`report/report.pdf`](report/report.pdf) (IEEE style; source [`report/report.md`](report/report.md), build with `python report/build_report.py`)

## Key findings

1. **Most lakes hold water all year.** Of 117 lakes, 68 are classed as persistent open water,
   7 as weed-covered water and 42 as low water / dry vegetated bed. None of the 7 weed-covered lakes
   is high confidence. Two mapped water bodies are excluded because they are not lakes.
   Source: [`outputs/classification/final_class_counts.csv`](outputs/classification/final_class_counts.csv).
2. **Dry-season wetness barely depends on monsoon rain.** The median Theil-Sen slope is +0.0013 per
   100 mm of rain (115 lakes), although monsoon rain ranged from 509 to 1,225 mm between lake-years.
   The "dry-season wetness score" therefore measures persistence (the inflow regime), not water
   unexplained by rain.
   Source: [`outputs/score/dry_season_wetness_scores.csv`](outputs/score/dry_season_wetness_scores.csv),
   [`outputs/score/dry_season_wetness_lake_years.csv`](outputs/score/dry_season_wetness_lake_years.csv).
3. **Behaviour changes are common and can be dated, but late.** 82 of 117 lakes have at least one
   agreed switch (125 events). The agreed method found 5 of 6 independent documented events. It was
   10 to 13 months late on the two 2019 drainages of Bellandur and Varthur.
   Source: [`outputs/switches/switch_events.csv`](outputs/switches/switch_events.csv),
   [`outputs/switches/independent_test.csv`](outputs/switches/independent_test.csv),
   [`outputs/switches/method_validation.csv`](outputs/switches/method_validation.csv).
4. **The pre-declared water-quality test did not support the hypothesis.** Hypothesis H1 was frozen
   before any comparison. It predicted that lakes with persistent water have higher ammonical-N and
   fecal coliform (KSPCB data). The observed direction is the reverse: ammonical-N medians 0.62 vs
   0.86 mg/L (one-sided p = 0.97), fecal coliform 480 vs 1,300 MPN/100 mL (p = 0.98). H2 could not
   be tested as specified. In a post-hoc check, dry-season wetness does not correlate with any KSPCB
   parameter (all 95 % CIs span zero). The fingerprint maps how lakes are fed, not how polluted they are.
   Source: [`outputs/validation/h1_results.csv`](outputs/validation/h1_results.csv),
   [`outputs/validation/exploratory_quality_results.csv`](outputs/validation/exploratory_quality_results.csv).
5. **Weed-covered lakes sit beside large treatment plants (exploratory, post-hoc).** The median
   distance to the nearest OpenStreetMap wastewater plant of at least 0.5 ha is 0.02 km for the 7
   weed-covered lakes, against 1.78 km (open water) and 1.72 km (low water); Kruskal-Wallis p = 0.003.
   Upstream built-up share shows no link to class (p = 0.49). With only 7 weed-covered lakes, this is
   an association, not a cause.
   Source: [`outputs/catchments/rq5_posthoc_large_plants.csv`](outputs/catchments/rq5_posthoc_large_plants.csv),
   [`outputs/catchments/rq5_kruskal.csv`](outputs/catchments/rq5_kruskal.csv).

## Screenshots and figures

The story page opens on a 3D Sentinel-2 view of the city with every lake coloured by class:

![Story page of the website: 3D satellite view of Bengaluru with lakes coloured by class](docs/img/web_story.jpg)

Story chapters are pinned cards over the map; this one gives the class counts and confidence:

![Story chapter showing the three lake classes and their confidence levels](docs/img/web_story_classes.jpg)

The explorer shows one lake at a time, with its class over time and its monthly radar water and rain
series (here Jakkur, a treated-wastewater reference lake):

![Lake explorer with Jakkur Lake selected, showing its class timeline and monthly series](docs/img/web_explorer.jpg)

Figure 3 of the report: final class of every lake, with lightness showing confidence:

![Figure 3: lake classes and confidence](docs/img/fig_lake_classes.png)

Figure 4 of the report: rain dependence of dry-season wetness, and the resulting score:

![Figure 4: rain dependence of dry-season wetness and the wetness score](docs/img/fig_rain_dependence.png)

All nine report figures (300 dpi PNG and SVG) and their captions are in
[`outputs/figures/`](outputs/figures/) and [`outputs/figures/captions.md`](outputs/figures/captions.md).

## Repository structure

```text
.
├── data/        inputs and intermediate files: lakes, labels, interventions, KSPCB PDFs, EE caches
├── scripts/     analysis code, numbered in run order (01 to 13) plus shared helper modules
├── tests/       pytest unit tests for the helper modules (water years, KSPCB parsing and matching)
├── outputs/     every result: CSV/JSON tables, provenance JSON, figures F1-F9, web exports
├── web/         the website (Vite + React + TypeScript + MapLibre); public/data is built from outputs/
├── report/      the written report (Markdown source, IEEE-style PDF) and its numbers audit
├── design/      colour tokens, fonts and matplotlib style shared by the figures and the website
└── docs/img/    screenshots and figures used in this README
```

## Reproduce it

### 1. Python environment

The analysis was run with Python 3.13.0 on Windows 11. Package versions are pinned in
[`requirements.txt`](requirements.txt). PyTorch is the CPU build, so pip needs the PyTorch index.

PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu
python -m pytest -q
```

Bash (Linux, macOS, Git Bash):

```bash
python3.13 -m venv .venv
source .venv/bin/activate        # Git Bash on Windows: source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu
python -m pytest -q
```

The commands below are written for an activated environment (`python` = the venv interpreter),
run from the repository root.

### 2. Google Earth Engine

1. Sign up for Earth Engine with a Google account at <https://earthengine.google.com/>. Register a
   Google Cloud project for noncommercial (research or education) use. Note the project ID.
2. Authenticate once on the machine. This opens a browser and stores a credential in your user
   profile, outside the repository:

   ```bash
   earthengine authenticate
   ```

3. Set the project ID. The scripts call `ee.Initialize(project=EE_PROJECT)`, with
   `EE_PROJECT = "sewage-fingerprint"` set near the top of each Earth Engine script. To use your own
   project, replace it in all of them at once:

   ```bash
   grep -l 'EE_PROJECT = "sewage-fingerprint"' scripts/*.py | xargs sed -i 's/EE_PROJECT = "sewage-fingerprint"/EE_PROJECT = "your-project-id"/'
   ```

4. Check that it works:

   ```bash
   python -c "import ee; ee.Initialize(project='your-project-id'); print(ee.Number(1).add(1).getInfo())"
   ```

Earth Engine results are cached per month in `data/ee_cache*/`, and those caches are committed. A rerun
reuses them, so most steps run without an Earth Engine connection. Delete a cache folder to force a
fresh download.

### 3. Run the analysis

Run the scripts from the repository root in this order. Steps marked EE need Earth Engine. Times are
rough estimates for a laptop, not benchmarks. The original full extraction (step 02, 118 months) wrote
its cache in about 6 minutes, and each validation pull took about 2-3 minutes. Earth Engine times
depend on server load and are much shorter when the cache is present.

| Step | Command | Produces | Time |
|---|---|---|---|
| 01 | `python scripts/01_lakes.py` | OSM lakes >= 3 ha with a 10 m inward footprint: `data/lakes.gpkg`, `data/lakes_4326.geojson` | 1-3 min |
| 02 (EE) | `python scripts/02_extract.py --mode test` | 2023 test of the 3 reference lakes, S1 threshold calibration: `outputs/test_2023.csv`, `outputs/s1_threshold.json` | 5 min |
| 02 (EE) | `python scripts/02_extract.py --mode all` | monthly S1, S2 and CHIRPS series per lake, Jan 2017 - Oct 2026: `outputs/monthly_series.csv` | 6-30 min |
| 02b (EE) | `python scripts/02b_thumbnails.py` | Sentinel-2 thumbnails of the reference lakes: `outputs/thumbnails/` | 3 min |
| 02c | `python scripts/02c_plot_reference_series.py` | reference-lake S1 plot | < 1 min |
| 02d (EE) | `python scripts/02d_landsat_check.py` | Landsat 8 check of the reference lakes 2017-2019: `outputs/landsat_check_*.csv` | 3 min |
| 03 (EE) | `python scripts/03_dry_season.py` | Jan-Apr Landsat shares (fingerprint) and S2 cross-check: `outputs/landsat_dry_season.csv`, `outputs/s2_dry_season.csv` | 5-10 min |
| 03a (EE) | `python scripts/03a_wet_green_calibration.py` | NDMI wet/dry-green threshold: `outputs/landsat_ndmi_threshold.json` | 3 min |
| 03b (EE) | `python scripts/03b_jrc_validation.py` | S1 vs JRC Global Surface Water: `outputs/validation/jrc_vs_s1_*` | 3-5 min |
| 03c | `python scripts/03c_dry_season_quality.py` | coverage, yearly Landsat table, S2 vs Landsat check: `outputs/landsat_dry_season_yearly.csv` | < 1 min |
| 04 | `python scripts/04_classify.py` | rule, k-means and GMM classes with confidence: `outputs/classification/` | 2-5 min |
| 04a (EE) | `python scripts/04a_class_thumbnails.py` | visual check of a sample of each class | 5 min |
| 05 | `python scripts/05_kspcb_extract.py` | parsed KSPCB PDFs: `data/kspcb/kspcb_long.csv`, `data/kspcb/reports.csv` | 1-3 min |
| 05b | `python scripts/05b_kspcb_match.py` | KSPCB stations matched to lakes: `data/kspcb/name_matches.csv`, `outputs/validation/kspcb_lake_summary.csv` | < 1 min |
| 06 | `python scripts/06_switch_detection.py` | switches, periods and event validation: `outputs/switches/` | 1-3 min |
| 07 | `python scripts/07_wetness_score.py` | dry-season wetness score: `outputs/score/` | 1-2 min |
| 08 | `python scripts/08_kspcb_validation.py` | frozen KSPCB hypotheses H1-H3: `outputs/validation/h1_*`, `h2_*` | 1 min |
| 09 | `python scripts/09_exploratory_quality.py` | post-hoc wetness vs KSPCB correlations: `outputs/validation/exploratory_quality_*` | 1 min |
| 10a (EE) | `python scripts/10a_catchment_data.py` | GLO-30 DEM, WorldCover built-up, OSM drains and plants on a 30 m grid: `data/catchments/` | 5-10 min |
| 10b | `python scripts/10b_catchments.py` | conditioned DEM, catchments and lake chains (WhiteboxTools): `outputs/catchments/` | 5-15 min |
| 10c | `python scripts/10c_rq5_analysis.py` | built-up share and plant distance vs class and score: `outputs/catchments/rq5_*` | 1-2 min |
| 10d | `python scripts/10d_rq5_posthoc_large_plants.py` | post-hoc rerun with plants >= 0.5 ha | < 1 min |
| 11 | `python scripts/11_cnn_autoencoder.py` | 1D-CNN autoencoder (5 seeds), PCA baseline, clusters: `outputs/cnn/` | 10-15 min |
| 11b | `python scripts/11b_cnn_no_rain.py A`, then `B`, then `summary` | post-hoc reruns without rain (A) and with the year mean removed (B): `outputs/cnn_posthoc/` | 10-15 min each |
| 12a (EE) | `python scripts/12a_figure_thumbnails.py` | Landsat scenes for figure F2: `outputs/figures/data/` | 2 min |
| 12 | `python scripts/12_design_system.py` | colour tokens and figure style: `design/` | < 1 min |
| 13 | `python scripts/13_figures.py` | figures F1-F9, `verification.csv`, contact sheet: `outputs/figures/` | 2-4 min |

Steps 02b, 02c, 02d, 04a and 12a are visual or diagnostic checks. Later numbered steps do not need
them, except 13, which reads the F2 scenes from 12a. WhiteboxTools (step 10b) is installed by the
`whitebox` package and downloads its binary on first use.

### 4. Website data and local site

The website reads only `web/public/data/` and `web/public/basemap/`, which are committed. To rebuild
them from `outputs/`:

```bash
python scripts/12_build_web_data.py          # web/public/data/ from outputs/ (strict JSON, nulls for missing)
python scripts/12c_web_basemap.py            # EE: S2 Jan-Apr 2026 quadrants and GLO-30 terrain tiles
python scripts/12d_web_hires_imagery.py      # EE: 10 m Sentinel-2 tiles z9-z14 and story scenes
python scripts/12e_web_regional_context.py   # EE: dimmed regional tiles and terrain around the city
```

Run the site locally (Node.js 20 or later; tested with Node 24):

```bash
cd web
npm ci
npm run dev                       # development server, http://localhost:5173
npm run build && npm run preview  # production build, http://localhost:4173
```

### 5. Deploy on Vercel

The site is static. [`web/vercel.json`](web/vercel.json) sets the build command, the output directory
(`dist`), clean URLs for `/explore` and `/methods`, and cache headers.

- **From the dashboard:** import the GitHub repository, set **Root Directory** to `web`, keep the
  detected Vite preset, and deploy.
- **From the command line:**

  ```bash
  cd web
  npx vercel login
  npx vercel          # preview deployment; link or create the project when asked
  npx vercel --prod   # production deployment
  ```

After deploying, check that `/explore` and `/methods` load and that the basemap tiles return
`206 Partial Content` for range requests:

```bash
curl -s -o /dev/null -w "%{http_code}\n" -H "Range: bytes=0-99" https://<your-deployment>/data/lakes.geojson
```

## Data sources and licences

| Dataset | Provider and access | Used for | Licence / terms |
|---|---|---|---|
| Sentinel-1 GRD (`COPERNICUS/S1_GRD`) | ESA Copernicus, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD) | monthly water fraction (VV < -15 dB), main water feature | [Copernicus Sentinel data terms](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) (free, attribution) |
| Sentinel-2 SR harmonized (`COPERNICUS/S2_SR_HARMONIZED`) + Cloud Score+ | ESA Copernicus and Google, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED), [Cloud Score+](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED) | MNDWI, NDVI, NDCI 2019-2026; dry-season cross-check; website imagery | Copernicus Sentinel data terms; Cloud Score+ CC BY 4.0 |
| Landsat 8 and 9 Collection 2 Level 2 | USGS, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC08_C02_T1_L2) | Jan-Apr water, wet/dry green and bare shares (the fingerprint feature) | [USGS public domain](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) |
| CHIRPS daily (`UCSB-CHG/CHIRPS/DAILY`) | Climate Hazards Center, UC Santa Barbara, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/UCSB-CHG_CHIRPS_DAILY) | monthly and monsoon rain per lake | [CC BY 4.0](https://www.chc.ucsb.edu/data/chirps) |
| Copernicus DEM GLO-30 | ESA / Airbus, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_DEM_GLO30) | catchments and flow routing; website terrain | Copernicus DEM licence (terms on the [catalog page](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_DEM_GLO30)) (free, attribution) |
| ESA WorldCover 10 m v200 | ESA, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/ESA_WorldCover_v200) | built-up share in catchments | [CC BY 4.0](https://esa-worldcover.org/en/data-access) |
| JRC Global Surface Water v1.4 monthly history | EC JRC / Google, via [Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/JRC_GSW1_4_MonthlyHistory) | independent check of the S1 water fraction (2017-2021) | [CC BY 4.0](https://global-surface-water.appspot.com/) |
| OpenStreetMap | [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), via Overpass and osmnx | lake polygons, city boundary, drains, wastewater plants | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/) |
| KSPCB lake water-quality reports | [Karnataka State Pollution Control Board](https://kspcb.karnataka.gov.in/), PDFs from [OpenCity](https://data.opencity.in/dataset/bengaluru-lake-monthly-water-quality-reports) | validation only (39 monthly reports, Jul 2023 - Oct 2026) | public government reports; see the OpenCity page for terms |
| Natural Earth 1:10m | [Natural Earth](https://www.naturalearthdata.com/) | figure F1 inset | public domain |
| Esri World Light Gray Canvas | Esri, via contextily | figure basemaps | attribution required: Esri, HERE, Garmin, (c) OpenStreetMap contributors |
| News reports of documented events | Deccan Herald, The New Indian Express, NewsKarnataka and others; URLs per row in [`data/interventions.csv`](data/interventions.csv) and [`data/documented_events.csv`](data/documented_events.csv) | dates of drainage, refilling and restoration events for validation | cited, not redistributed |

Reference-lake labels come from Bareuther et al. (2020) and Jamwal et al. (2023), with sources recorded
per row in [`data/labels.csv`](data/labels.csv).

## Methods in brief

- **Lakes.** OpenStreetMap water polygons inside the Bengaluru boundary, at least 3 ha (areas in
  EPSG:32643), with a 10 m inward footprint.
- **Monthly series.**
  - Sentinel-1 VV water fraction, using a threshold of -15 dB calibrated on Jakkur.
  - Sentinel-2 MNDWI, NDVI and NDCI, from 2019.
  - CHIRPS monthly rain.
- **Fingerprint feature.** Landsat 8/9 January-April shares of water, wet green, dry green and bare.
  Green is NDVI > 0.3, and NDMI 0.34 splits it into wet and dry.
- **Classes.** A dry-season rule, declared before any result, classifies each lake-year: water +
  wet green < 0.5 is low water; otherwise the lake is open water or weed-covered, whichever share is
  larger. A lake's class is the median of its non-intervention years. Confidence comes from agreement
  with k-means and a Gaussian mixture.
- **Switches.** Three detectors run on the Sentinel-1 series: a harmonic model, PELT and 2-year
  states. A switch counts when at least 2 of 3 agree within 6 months.
- **Wetness score.** A per-lake Theil-Sen fit of dry-season wetness on monsoon rain, read at a poor
  (10th percentile) monsoon.
- **Validation.**
  - Reference lakes and JRC surface water.
  - Six documented events never used in design.
  - KSPCB water quality, used only to test hypotheses frozen before any comparison.
- **Exploratory.** Catchments and treatment-plant distance (GLO-30, WhiteboxTools), and a 1D-CNN
  autoencoder compared with PCA and k-means.

## Results status

- **Declared and frozen:**
  - the dry-season rule, classes and confidence;
  - the switch methods, their parameters and the agreed-switch definition;
  - the wetness score;
  - KSPCB hypotheses H1-H3;
  - the step-11 CNN result.
  These are reported as they came out, including H1 failing and H2 being untestable as specified.
- **Exploratory:** the catchment and treatment-plant analysis (proposal RQ5) and the CNN autoencoder.
- **Post-hoc** (decided after seeing a result, and labelled wherever it appears):
  - the wetness vs KSPCB correlations;
  - the large-plant rerun;
  - the rain-free CNN rerun (version A, used by the website's "similar lakes");
  - two switch-window sensitivity checks.

## Limitations

- "Green" (NDVI > 0.3) cannot separate floating weeds from grass on a dry bed. The NDMI split was
  calibrated on Bellandur and Varthur only. It misreads weed mats with lower NDMI (Kaggadasapura) as
  dry vegetation.
- There are no rain-fed reference lakes and only 3 usable sewage-fed lake-years. A supervised
  classifier, and any accuracy claim, was not feasible.
- The agreed switch method is conservative. It was 10-13 months late on the 2019 drainages. Sentinel-1B
  stopped in December 2021, which changes scene counts; this is not corrected.
- GLO-30 is a surface model (buildings and trees), so catchments in dense areas follow roofs and
  streets. OSM treatment plants are incomplete and mix municipal plants with small private units.
- KSPCB data overlap the satellite classes for at most 3 water years per lake. One month (November
  2023) is missing, and two stations have wrong 2026 coordinates.
- JRC surface water under-reads several urban lakes, so it is not a clean truth set.

## Future work

- Field visits in the dry season to the lakes whose classes are uncertain, especially the 7
  weed-covered lakes, none of which is high confidence.
- A wet/dry vegetation split calibrated on more lakes, or radar-optical fusion, to read weed mats
  correctly.
- Official STP locations and capacities from BWSSB, to replace the OSM treatment plants.
- A water-quality model (for example chlorophyll-a retrieval) to address pollution level, which this
  fingerprint does not measure.
- Rerun the switch detection each dry season, to keep the change record current.

## AI use

The code in this repository was written with Claude Code (Anthropic), working under the authors'
direction. The authors made the analysis decisions: thresholds, the pre-declared hypotheses, and which
results count as post-hoc. All results were checked by the authors. Every figure value is re-read
from its source file ([`outputs/figures/verification.csv`](outputs/figures/verification.csv)), and every
number in the report is checked against `outputs/` (report Appendix A).

## How to cite

> Modi, S. and Taggar, D. K. (2026). *Sewage Fingerprint: How Bengaluru's Lakes Are Fed, Read from
> Satellite Time Series (2017–2026).* DAS703 course project. <https://github.com/Shrey0604/Sewage-Fingerprint>

```bibtex
@misc{modi_taggar_2026_sewage_fingerprint,
  author       = {Modi, Shrey and Taggar, Dev Kumar},
  title        = {Sewage Fingerprint: How {Bengaluru's} Lakes Are Fed, Read from Satellite Time Series (2017--2026)},
  year         = {2026},
  howpublished = {DAS703 course project},
  url          = {https://github.com/Shrey0604/Sewage-Fingerprint}
}
```

## Licence

No licence file has been added yet. The authors intend to release the code under the MIT licence; until
a `LICENSE` file is committed, all rights are reserved by default. The data are not covered by the code
licence: each dataset stays under its original licence (see the table above). Derived outputs from
OpenStreetMap (lake polygons, catchments, the website's GeoJSON) fall under the ODbL and must credit
OpenStreetMap contributors.
