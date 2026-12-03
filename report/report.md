---
title: "Sewage Fingerprint: How Bengaluru's Lakes Are Fed, Read from Satellite Time Series (2017–2026)"
authors:
  - name: "Shrey Modi"
    roll: "BT2024125"
  - name: "Dev Kumar Taggar"
    roll: "BT2024158"
course: "DAS703 Geographical Information System"
bibfile: "../references"
keywords: "Urban lakes, sewage inflow, satellite image time series, Sentinel-1, Landsat, change detection, Google Earth Engine, Bengaluru"
abstract: |
  Most of Bengaluru's lakes are rain-fed tanks, but field surveys report that many now receive sewage.
  No citywide, repeatable record says which lakes are fed year-round, or since when. We built monthly
  Sentinel-1, Sentinel-2, Landsat 8/9 and CHIRPS series (January 2017 to October 2026) for 117
  OpenStreetMap lakes of at least 3 ha. Each lake was classified with a dry-season rule declared
  before any result: 68 lakes hold persistent open water, 7 are weed-covered and 42 are low water or
  dry vegetated beds. Dry-season wetness barely depends on monsoon rain. The median Theil-Sen slope
  is +0.0013 per 100 mm, although monsoon rain ranged from 509 to 1,225 mm. The planned "sewage score"
  therefore measures persistence, and it was renamed the dry-season wetness score. 82 lakes have at
  least one agreed behaviour switch (125 events). The agreed method detected 5 of 6 independent
  documented events, but it was 10 to 13 months late on the 2019 drainages. A pre-declared test
  against KSPCB water-quality data was not supported: lakes with persistent water had lower median
  ammonical-N (0.62 vs 0.86 mg/L, one-sided p = 0.97). The satellite fingerprint identifies how a
  lake is fed, not how polluted it is. Exploratory catchment and CNN-autoencoder analyses are reported
  separately from the frozen results.
---

# Introduction

## Problem

Bengaluru's lakes are man-made tanks built to store monsoon runoff. A rain-fed tank fills in the
monsoon and shrinks through the dry months. Urban growth has changed both the number of lakes and
their water source [@ramachandra2015; @citizenmatters]. A field survey of 105 lakes found most of
them sewage-fed [@ramachandra2019]. Bellandur and Varthur, the two largest lakes, receive large
volumes of untreated and partly treated sewage [@bareuther2020]. Jakkur Lake is fed by treated
wastewater through a constructed wetland [@jamwal2023]. Water quality has stayed poor in many
restored lakes [@ramachandra2020].

## Gap

Every one of these findings comes from field work. Field sampling is slow, covers few lakes and is
rarely repeated, so it cannot show when a lake started or stopped receiving an inflow. Existing
satellite studies of the city map lake-area loss, or the surface cover of individual lakes
[@bareuther2020]. None of them classifies lakes by water source across the city. The physical basis
for a satellite approach is simple. A lake that stays wet through the dry months must have an inflow
other than rain, usually sewage or treated wastewater. The task is to turn that seasonal
"fingerprint" into a tested, citywide classification.

## Research questions

The proposal set five research questions:

- **RQ1:** Can a lake's water source be identified from the seasonal pattern of its water area and
  greenness alone?
- **RQ2:** Does a temporal neural network classify lakes more accurately than a Random Forest or a
  single dry-season rule?
- **RQ3:** How much of each lake's dry-season water cannot be explained by rainfall?
- **RQ4:** Which lakes changed behaviour between 2017 and 2026, and when?
- **RQ5:** Is sewage-fed behaviour related to upstream built-up area and distance from sewage
  treatment plants?

Section VIII describes how the questions were adapted when the data could not support them as
written. Most importantly, there were too few labelled lakes for RQ2 as a supervised accuracy
comparison.

# Study area

The study covers every OpenStreetMap (OSM) lake of at least 3 ha inside the Bengaluru city boundary
(OSM relation 7902476) [@osm; @boeing2017]. Areas were measured in UTM zone 43N (EPSG:32643). The
proposal's 1 ha limit was raised to 3 ha to keep enough clean Landsat pixels per lake. The query
returned 1,982 OSM features. After the tag filter, the boundary test, the merge of duplicate mappings
and the area limit, 119 water bodies remained.

A visual check showed that two of these are not lakes: L116 is a sports ground and L019 Gunjuru is
bare ground with vehicle tracks. They were excluded from every statistic. That leaves 117 lakes, from
3.0 to 315 ha (median 7.3 ha), with a total area of 1,871 ha (Fig. 1). Every lake was shrunk by 10 m
inward before any pixel was read, so that shoreline pixels do not mix land into the lake signal.

The city drains through three valleys (Hebbal, Koramangala-Challaghatta and Vrishabhavathi). Lakes in
each valley form chains, in which one lake's overflow feeds the next. Four reference lakes have a
documented source:

- **Bellandur and Varthur:** sewage-fed [@bareuther2020]. The label is valid only for water years
  before 2020, because both lakes were drained for desilting from 2019.
- **Jakkur:** treated-wastewater-fed [@jamwal2023].
- **Nayandahalli:** treated-wastewater-fed from water year 2022. Treated water was released into it
  in February 2023 [@news_events].

Water years run from June of year *Y* to May of *Y*+1. The radar and rain series give complete water
years 2017 to 2025 (June 2017 to May 2026). January to May 2017 and June to October 2026 are partial
water years; they are flagged in the outputs and never padded.

![117 lakes of at least 3 ha inside Bengaluru. OSM lakes at true shape in UTM 43N. Lakes under 40 ha
are also marked with a dot so they stay visible. The two mapped water bodies that are not lakes (L116
and L019) are excluded. The four reference lakes are labelled; Bellandur, the largest, covers 315 ha.
Inset boundaries: Natural Earth 1:10m (India point of view). Sources: `data/lakes.gpkg`,
`outputs/classification/lake_classes.csv`,
`data/lake_flags.csv`.](../outputs/figures/F1_study_area.png){#fig:f1 width=78%}

# Data

Table I lists every dataset. All satellite data were processed in Google Earth Engine
[@gorelick2017]. Every reducer had an explicit scale, and every export has a provenance JSON beside
it (collection IDs, filters, mask, threshold, scale and run date).

::: wide

Table: Datasets used, with source, resolution, period and use. EE = Google Earth Engine. KSPCB data
were used for validation only.

| Dataset | Source | Resolution | Period | Use |
|---|---|---|---|---|
| Sentinel-1 GRD, IW, VV, descending | ESA Copernicus, EE `COPERNICUS/S1_GRD` [@esa_sentinel] | 10 m | Jan 2017 - Oct 2026 | monthly water fraction (main water feature); switch detection |
| Sentinel-2 SR harmonized with Cloud Score+ | ESA Copernicus, EE `COPERNICUS/S2_SR_HARMONIZED` [@esa_sentinel; @pasquarella2023] | 10-20 m | Jan 2019 - Oct 2026 | MNDWI, NDVI, NDCI; dry-season cross-check |
| Landsat 8 and 9 Collection 2 Level 2 | USGS, EE `LANDSAT/LC08`, `LC09/C02/T1_L2` [@usgs_landsat] | 30 m | Jan-Apr 2017-2026 | dry-season water, wet green, dry green and bare (fingerprint feature) |
| CHIRPS daily | Climate Hazards Center, EE `UCSB-CHG/CHIRPS/DAILY` [@funk2015] | ~5 km | Jan 2017 - Sep 2026 | monthly and monsoon rain at each lake |
| JRC Global Surface Water v1.4, monthly history | EC JRC, EE `JRC/GSW1_4/MonthlyHistory` [@pekel2016] | 30 m | 2017-2021 | independent check of the S1 water fraction |
| Copernicus DEM GLO-30 | ESA, EE `COPERNICUS/DEM/GLO30` [@esa2022dem] | 30 m | static | flow routing and catchments |
| ESA WorldCover v200 | ESA [@zanaga2022] | 10 m | 2021 | built-up share in catchments |
| OpenStreetMap | OSM contributors, via Overpass and OSMnx [@osm; @boeing2017] | vector | 2026 extract | lakes, city boundary, drains, wastewater plants |
| KSPCB monthly lake water-quality reports | KSPCB, PDFs via OpenCity [@kspcb] | 156 stations | Jul 2023 - Oct 2026 (39 months) | validation only (frozen hypotheses) |
| Documented events and interventions | news reports, URLs per row in `data/` [@news_events] | lake, month | 2019-2026 | intervention flags; independent test of switch dates |
| Reference-lake labels | [@bareuther2020; @jamwal2023]; a news report for Nayandahalli | lake, water year | 2017-2025 | reference placement only |

:::

Three data facts shaped the design:

- **Sentinel-2 coverage.** Sentinel-2 SR has only 7 scenes over the lakes in 2017 and 15 in 2018,
  and none from June to September. Sentinel-2 series therefore start in January 2019. The dry-season
  feature uses Landsat 8/9 throughout, so one sensor covers the whole period, and Sentinel-2 serves
  as a cross-check only.
- **Missing rain.** CHIRPS ended on 30 September 2026 when the data were extracted, so October 2026
  rain is missing.
- **KSPCB coverage.** The 39 KSPCB reports cover July 2023 to October 2026, with November 2023
  missing. They hold 4,704 station-rows from 156 stations, 140 of them with coordinates.

# Methods

All analyses use the same monthly series, extracted once per lake. Fig. 9 summarises the pipeline.
Thresholds, features, rules and test plans were written down before the results they govern. Analyses
added after seeing a result are labelled post-hoc wherever they appear.

## Preprocessing and calibration

**Sentinel-1 water fraction.** Each scene received a 3 x 3 focal-median speckle filter. Same-day
slices were mosaicked, and the monthly mean VV (dB) was thresholded at −15.0 dB. The threshold was
fitted on Jakkur's interior against a land ring 100-300 m outside the shore in 2023 (see [@twele2016]
for the general approach). It gave a water omission of 0.2 % and a land commission of 0.6 %.
Bellandur's own histogram valley lies at −15.4 dB. A threshold pooled over Bellandur and Jakkur gave
−10.75 dB, but it was rejected because Bellandur's bimodal interior overlaps land.

**Sentinel-2.** Cloud Score+ masking (cs_cdf ≥ 0.6) was applied [@pasquarella2023]. The harmonized
collection already corrects the January 2022 processing-baseline offset, so no further offset was
applied. The indices were MNDWI [@xu2006], NDVI and NDCI [@mishra2012]. Months with a valid fraction
below 0.6 are missing and never filled. NDCI did not separate the reference lakes in a 2023 test, so
it is kept as a column but never used as a sewage indicator.

**Landsat dry-season shares.** For each lake and month from January to April, every valid pixel was
classed as water (MNDWI > 0), green (NDVI > 0.3) or bare (neither). Months under 60 % valid were
skipped. NDVI > 0.3 cannot separate floating weeds from grass on a dry bed, so green non-water pixels
were split at NDMI 0.34. That threshold was fitted on the green surfaces of Bellandur and Varthur in
January-April 2017-2018, against the land ring in April 2017-2018. Wet-green omission was 6.2 % and
dry-green commission 6.8 %, and 5.0 % of all land-ring pixels were called wet green. The split is
tuned on the two sewage lakes themselves, so their 2017-2018 wet-green shares are in-sample. Each
lake-month is partitioned into water, wet green, dry green and bare, summing to 1.

**Interventions.** Documented drainage or desilting periods were marked from news sources only, never
inferred from dryness [@news_events]: Bellandur from April 2019; Varthur from August 2019 to June
2025; Nagawara, Hebbal and Ulsoor from February 2026. Water years overlapping an intervention were
excluded from fitting, but kept and flagged in every output.

## Fingerprint features

For each lake and complete water year, the candidate features were:

- **Sentinel-1:** dry-season (January-April) and monsoon water fraction, their ratio, the minimum
  monthly water, the number of months below 0.1, and the mean of the 3 lowest months.
- **Timing:** the lag from peak rain to peak water.
- **Landsat:** the January-April water, wet-green, dry-green and bare shares.

Of two features correlated at |r| ≥ 0.9, the later one in a declared preference order was dropped.
Features with more than half their variance explained by the water year were excluded as city-wide
signals. Monsoon rain was excluded for this reason (88.5 % of its variance is between years). The
features cover 1,053 lake-years, of which the 1,035 non-intervention lake-years were used for fitting.

## Classification

**The rule.** The primary classification is a dry-season rule declared before any result. A lake-year
with Landsat January-April water + wet green < 0.5 is *low water / dry vegetated bed*. Otherwise it is
*persistent open water* if water ≥ wet green, and *weed-covered water* if not. A lake's final class is
the rule applied to the median of its non-intervention water years. The class names come from a
thumbnail check of sampled lakes.

**Clustering.** k-means and a Gaussian mixture model (GMM) [@pedregosa2011] were fitted to the
standardised features in two declared variants:

- **Original:** equal weights; k-means chose k = 3 and the GMM 7 components.
- **Balanced:** each sensor group scaled to equal variance; k = 2 and 6 components.

k was chosen by silhouette with a parsimony margin of 0.02, and the number of GMM components by BIC.
The GMM variance floor (0.032) is the squared ratio of the Sentinel-1 vs Landsat MAE to the feature
standard deviation.

**Confidence.** *High* means the rule, balanced k-means and balanced GMM agree. *Moderate* means one of
the two agrees with the rule, and *low* means neither does. No supervised model was trained (Section
VIII).

## Switch detection

Three detectors ran on each lake's monthly Sentinel-1 water fraction from January 2017 to October
2026. All parameters were declared before results.

- **Method A:** an annual harmonic model fitted on 24 months, in the style of [@zhu2014]. A break is
  flagged when 3 consecutive months depart by more than k = 3 times the RMSE, which is floored at the
  Sentinel-1 vs Landsat MAE (0.062). The model is refitted after each break.
- **Method B:** PELT change points [@killick2012; @truong2020] on the deseasonalised series, with
  penalty 2σ² ln n and a minimum segment of 6 months.
- **Method C:** changes in the yearly Landsat rule class that persist for at least 2 years.

An *agreed* switch is a break found by at least 2 of the 3 methods within 6 months. A detection is a
*hit* on a documented event if it falls within 3 months. Sensitivity settings were k = 2.5 and 3.5
for Method A, and 1x and 4x the penalty for Method B. Between switches, each lake's periods receive a
class from the rule.

## Dry-season wetness score

The proposal's "sewage score" was meant to be the water a lake holds beyond what rain alone predicts.
For each lake, a Theil-Sen line [@sen1968] was fitted to the lake's non-intervention water years
2017-2025, with at least 5 years required:

- **Response:** dry-season wetness in water year *Y*, the Landsat January-April water + wet green of
  *Y*+1.
- **Predictor:** the CHIRPS June-November rain of *Y*, the preceding monsoon.

The score is the predicted wetness at the 10th percentile of monsoon rain (638 mm), with a 90 %
interval from 1,000 bootstrap resamples. The slope measures rain dependence. As built, the score uses
no rain-fed reference set. Section V-C explains why it was renamed the *dry-season wetness score*. A
Sentinel-1 version was computed as a sensitivity check.

## KSPCB validation with pre-declared hypotheses

KSPCB data [@kspcb] were used only for validation, never to choose thresholds, features, clusters or
labels.

**Parsing.** The 39 PDFs were parsed with pdfplumber. The year was missing from three report titles
and was inferred from the PDF dates. Values below the detection limit were kept as censored and ranked
lowest.

**Matching.** Stations were matched to lakes by location first (inside a lake polygon or within
150 m), then by name, and never forced. 67 lakes matched with high confidence, 14 medium and 7 low
only. Validation used the high and medium matches.

**Frozen hypotheses.** Three hypotheses were written down on 3 December 2026, before any KSPCB value
was compared with any satellite result:

- **H1:** lakes with persistent water in a period (open water or weed-covered) have higher median
  ammonical-N and higher median fecal coliform than low-water lakes in the same period. Test: a
  one-sided Mann-Whitney U [@mann1947] per parameter on lake-period medians, with Cliff's delta
  [@cliff1993] and a bootstrap CI.
- **H2:** the score correlates positively with median ammonical-N and median BOD. Test: Spearman
  correlation with a bootstrap 95 % CI.
- **H3 (pairing rule):** a KSPCB sample is compared only with the same lake's satellite class in the
  same water year.

## Catchments and treatment plants (exploratory, RQ5)

**Grid and conditioning.** Copernicus GLO-30 [@esa2022dem] was resampled to a 30 m EPSG:32643 grid
covering the city plus 10 km (1,838 x 1,808 cells). It was conditioned with WhiteboxTools 2.4
[@lindsay2016gat] in five steps:

1. Fill voids.
2. Burn the 1,139 km of OSM drains, canals and streams 5 m deep.
3. Breach depressions by least cost [@lindsay2016breach].
4. Fill the remaining depressions.
5. Compute D8 flow directions and flow accumulation.

**Catchments and chains.** Incremental catchments were delineated with every lake cell as a numbered
outlet. A D8 trace from each lake's outlet to the next lake gave the lake chains.

**Predictors.** Built-up share is the mean WorldCover [@zanaga2022] built-up fraction over non-lake
cells. Distance to the nearest of 134 OSM `man_made=wastewater_plant` features was measured in
EPSG:32643.

**Tests.** Kruskal-Wallis across classes with Holm-corrected pairwise tests, and Spearman correlation with the score. Spatial dependence was checked with a block
permutation and with Moran's I on the residuals. The analysis is exploratory: it was not
part of the frozen hypotheses.

## CNN autoencoder (exploratory)

The proposal's supervised temporal CNN was replaced by a label-free 1D-CNN
autoencoder.

**Samples and model.** The autoencoder was trained on 1,035 lake-years of 12 months each, with five
input channels:

- Sentinel-1 water;
- rain, log-transformed and standardised on the training lakes;
- Sentinel-2 water and NDVI;
- a mask marking the months with Sentinel-2 observations.

The model has 2,896 parameters, a 4-dimensional latent space and a masked MSE loss. Data were split by
lake: 710 training, 126 validation and 199 held-out samples.

**Comparisons.**

- Reconstruction error against PCA with 4 components.
- Latent clusters (k-means and GMM) against the rule, the water year and lake identity, using the
  adjusted Rand index (ARI).
- Stability across 5 seeds.

**Post-hoc rerun.** After seeing the declared result, the model was rerun in two versions: without
the rain channel (version A), and with each water year's city-wide mean removed (version B). The
rerun had a pass rule declared before running: lake-level ARI with the rule ≥ 0.5, ARI with the water
year < 0.1, and stability ≥ 0.6.

# Results

## The dry-season fingerprint

Fig. 2 shows the signal the method relies on. The January-April shares give three contrasting
surfaces:

- **Bellandur before draining (2017):** mostly wet green, that is, floating weed on water. Water was
  23 %, wet green 69 %, dry green 7 % and bare 0 %.
- **Bellandur drained (2023):** mostly dry green and bare. Water was 16 %, wet green 4 %, dry green
  54 % and bare 26 %.
- **Jakkur (2024):** 93 % open water.

In the radar series, the median open-water lake (n = 68) keeps 0.58 to 0.67 of its area as water in
every month (April: 0.59). The median weed-covered and low-water lakes stay between 0.13 and 0.30 all
year, with only a small monsoon rise.

![Open-water lakes stay wet all year; the others barely rise in the monsoon. (a-c) Landsat true
colour with that year's January-April shares of water, wet green, dry green and bare: Bellandur
before draining (23 Mar 2017), Bellandur drained (8 Mar 2023) and Jakkur (18 Mar 2024). (d) Median
monthly Sentinel-1 water fraction per class. Green means NDVI > 0.3; it is split into wet and dry at
NDMI 0.34, because NDVI alone cannot separate floating weeds from grass on a dry bed. Sources:
`outputs/landsat_dry_season_yearly.csv`, `outputs/monthly_series.csv`,
`outputs/classification/lake_classes.csv`.](../outputs/figures/F2_fingerprint.png){#fig:f2 width=80%}

## Lake classes (declared)

Table II and Fig. 3 give the final classes. Most lakes (68 of 117) hold persistent open water, and 61
of these are high confidence. None of the 7 weed-covered lakes is high confidence, because the
balanced clusterings have no weed-covered cluster.

The declared balanced variants agreed less with the rule than the original variants did:

- **Original variants:** lake-level ARI 0.75 (k-means) and 0.62 (GMM).
- **Balanced variants:** 0.52 and 0.54.

Agreement is high for open water and dry beds, and weak at the boundary between weeds and dry
vegetation.

Table: Final class counts with declared confidence. Source:
`outputs/classification/final_class_counts.csv`.

| Class | Lakes | High | Mod. | Low |
|---|---:|---:|---:|---:|
| Persistent open water | 68 | 61 | 6 | 1 |
| Weed-covered water | 7 | 0 | 5 | 2 |
| Low water / dry vegetated bed | 42 | 18 | 18 | 6 |

The reference lakes were placed as expected. Jakkur is open water in all 9 water years. Bellandur and
Varthur are weed-covered in their label years (Bellandur 2017; Varthur 2017 and 2018). A nine-year
median hides change, however. Attur, Kogilu and Nayandahalli move from low water to open water during
the period, which is why switch detection was needed (Section V-D).

![Most lakes (68 of 117) hold open water; none of the 7 weed-covered lakes is certain. Final class
from the dry-season rule, with lightness showing confidence (high: the rule and both balanced
clusterings agree; moderate: one agrees; low: neither). NDVI > 0.3 cannot separate floating weeds
from dry-bed grass. Sources: `outputs/classification/lake_classes.csv`,
`final_class_counts.csv`.](../outputs/figures/F3_lake_classes.png){#fig:f3 width=80%}

## Rain dependence and the wetness score (declared)

Dry-season wetness barely depends on the preceding monsoon (Fig. 4a). Across the 115 scored lakes
(1,035 lake-years), the median Theil-Sen slope is +0.0013 per 100 mm of rain (interquartile range
−0.0045 to +0.0173). Only 18 lakes have a slope beyond ±0.05 per 100 mm. Yet monsoon rain varied from
509 to 1,225 mm between lake-years, and the city mean ranged from 620 mm in 2018 to 1,138 mm in 2021.

A lake's dry-season state is therefore set by something other than the last monsoon. The score, read
at a poor monsoon (10th percentile, 638 mm), is close to the lake's mean dry-season wetness. It
measures persistence, not water "unexplained by rain". It was renamed the *dry-season wetness score*
so that it is never read as a sewage or pollution measure.

- **Distribution (Fig. 4b):** 20 lakes score below 0.2, 10 score 0.2-0.4, 14 score 0.4-0.6, 38 score
  0.6-0.8 and 33 score 0.8 or more.
- **Unclipped values:** scores were not clipped; 4 lie below 0 and 14 have an upper bound above 1.
- **Sensitivity:** the Sentinel-1 version rank-correlates 0.77 with the main score.

The reference lakes score as follows:

- **Jakkur:** ranks 3rd with 0.954 (90 % interval 0.937 to 0.974) and a flat slope.
- **Bellandur, Varthur and Nayandahalli:** too few label years for a label-period score (1 pre-drain
  year, 2, and 4 from water year 2022). Their mean wetness in the label years is 0.88, 0.93 and 0.76.
- **Nayandahalli, whole series:** 0.50 (rank 81), because the series mixes the dry years before 2023
  with the filled lake after it.

![Monsoon rain barely changes how wet a lake is in the dry season. (a) Each lake's Theil-Sen slope of
January-April wetness (Landsat water plus wet green) on the preceding monsoon's rain; the median is
+0.0013 per 100 mm. (b) The dry-season wetness score at a poor (P10, 638 mm) monsoon. Bellandur and
Varthur are not scored (too few non-intervention years); the 2 non-lakes are excluded. Sources:
`outputs/score/dry_season_wetness_scores.csv`, `dry_season_wetness_lake_years.csv`,
`score_provenance.json`.](../outputs/figures/F4_rain_dependence.png){#fig:f4 width=80%}

## Behaviour switches (declared)

82 of the 117 lakes have at least one agreed switch (125 events, Fig. 5). Of these events, 83 change
the period class, in 61 lakes. Table III compares the methods on the seven documented interventions:

- **Method B** catches all seven, but it flags 0.49 breaks per lake-year in lakes without documented
  events, and still 0.37 at 4x the penalty. It over-segments.
- **The agreed method** hits 5 of 7, with 0.11 breaks per lake-year.
- **The two 2019 drainages** are missed by the agreed method, 13 months late for Bellandur and 10
  months late for Varthur. The drainages began just before a monsoon refill, so the 3 consecutive
  departures that Method A needs came late. The declared result stands; the lateness is reported as a
  limitation.

The break rates are upper bounds on false alarms, because lakes without documented events can have
real, undocumented changes.

::: wide

Table: Switch methods against the seven documented interventions. Hit = within 3 months. The
last column is the number of breaks per lake-year in lakes without documented events, an upper bound
on false alarms. Source: `outputs/switches/method_validation.csv`.

| Setting | Hits | Bellandur drained 2019-04 | Varthur drained 2019-08 | Breaks per lake-year, other lakes |
|---|---|---|---|---:|
| A, harmonic, k = 3 (declared) | 5/7 | +12 months | +10 months | 0.08 |
| B, PELT, 2x penalty (declared) | 7/7 | −1 month | +3 months | 0.49 |
| B, PELT, 4x penalty | 7/7 | −1 month | +3 months | 0.37 |
| C, 2-year states (declared) | 0/7 | +17 months | +13 months | 0.07 |
| Agreed, ≥ 2 of 3 (declared, main) | 5/7 | +13 months | +10 months | 0.11 |

:::

The 2026 drainages show clearly in the radar series:

- **Nagawara:** 0.62 in January 2026, 0.00 in February.
- **Ulsoor:** 0.83 in January, 0.23 in February and 0.00 in April, then 0.73 in May after refilling.
- **Hebbal:** 0.79 in January, 0.52 in March and 0.16 in April.

Restorations show as rises:

- **Nayandahalli:** an agreed switch in February 2023, the month treated water was released. Its
  12-month mean Sentinel-1 water was 0.00 before the switch and 0.91 after it.
- **Kaggadasapura:** a switch in September 2024, rising from 0.12 to 0.74.

![82 of 117 lakes switched behaviour at least once since 2017. (a) One row per lake: class periods and
the 125 agreed switches (a Sentinel-1 break found by at least 2 of 3 methods within 6 months).
Documented interventions are hatched and documented events are marked with diamonds. (b-e) Monthly
radar water fraction of four example lakes; Nagawara falls to 0.00 in February 2026, the month it was
drained. On the two 2019 drainages the agreed method was 10-13 months late. Sources:
`outputs/switches/lake_periods.csv`, `switch_events.csv`, `outputs/monthly_series.csv`,
`data/interventions.csv`,
`data/documented_events.csv`.](../outputs/figures/F5_switches.png){#fig:f5 width=68%}

## Switch dates and the frozen KSPCB test

Fig. 6 brings together the two independent checks of the satellite results: the six documented
events never used in design (panel a), and the frozen KSPCB hypothesis H1 (panels b-c). Section VI
reports both in full.

![Switches match 5 of 6 documented events; pollution data do not support H1. (a) Independent test on
6 events never used in design: methods A, B, the agreed method and each post-hoc setting detect 5 of
6; method C detects 1. Abbigere (year precision only) is missed by every setting. (b-c) Frozen
hypothesis H1 (KSPCB, validation only; 68 persistent-water and 27 low-water lake units). The
prediction was persistent > low water; the observed direction is the reverse. Sources:
`outputs/switches/independent_test.csv`, `outputs/validation/h1_results.csv`,
`h1_units.csv`.](../outputs/figures/F6_validation.png){#fig:f6 width=72%}

## Catchments and treatment plants (exploratory, RQ5)

The routing reproduced the known Bellandur-to-Varthur link:

- **Upstream of Bellandur:** 9 lakes drain directly into Bellandur, and 19 are upstream in total
  (including Madiwala, Agara, Ulsoor and Lalbagh).
- **Jakkur's chain:** Jakkur, Rachenahalli, L079, then Kalkere.
- **Stream check:** in the unburned run, 41 % of OSM drain length lies within 60 m of a modelled
  stream. This is the independent check; the burned run gives 63 % by construction.
- **Flow leaving the lake set:** 31 lakes have no downstream lake, and 80 % of grid cells drain to no
  lake.
- **Tiny catchments:** three are smaller than 5 times their lake (Agara 2.5x, BEL 2.8x, Kengeri 4.7x),
  probably routing errors in a surface model.

The class comparisons are in Table IV and Fig. 7:

- **Built-up share:** no difference by class (Kruskal-Wallis p = 0.49 for the total catchment, 0.60
  for the incremental one). It does not correlate with the wetness score either (ρ = 0.11, 95 % CI
  −0.09 to 0.30).
- **Distance to the nearest OSM plant:** a difference by class (p = 0.036). Weed-covered lakes lie at
  a median of 0.11 km, against 0.94 km (open water) and 1.11 km (low water); weed-covered vs low water
  gives Holm p = 0.03.
- **Plant distance and the score:** wetter lakes are closer to plants (ρ = −0.33, CI −0.48 to −0.15,
  block-permutation p = 0.002). The residuals are spatially autocorrelated (Moran's I = 0.11,
  p = 0.021), so these p-values are optimistic.

*Post-hoc large-plant rerun.* Only the 62 plants with a mapped footprint of at least 0.5 ha were kept,
mostly named municipal plants. The class difference strengthened: weed-covered lakes lie at a median of
0.02 km, against 1.78 and 1.72 km (p = 0.003). The correlation with the score vanished (ρ = −0.01, CI
−0.21 to 0.18), so the earlier ρ came from the small plants.

Only 7 lakes are weed-covered, and the analysis is exploratory. The plant result is an association,
consistent with treated water being released into nearby lakes, not a causal claim.

::: wide

Table: Upstream and plant predictors by class (exploratory; the last row is post-hoc). Class medians
and Kruskal-Wallis p. Sources: `outputs/catchments/rq5_kruskal.csv`, `rq5_posthoc_large_plants.csv`.

| Predictor | Open water | Weed-covered | Low water | p |
|---|---:|---:|---:|---:|
| Built-up share, total catchment | 0.63 | 0.65 | 0.54 | 0.49 |
| Built-up share, incremental catchment | 0.65 | 0.65 | 0.59 | 0.60 |
| Distance to nearest OSM plant, all 134 (km) | 0.94 | 0.11 | 1.11 | 0.036 |
| Distance to nearest plant ≥ 0.5 ha, 62 plants (km), post-hoc | 1.78 | 0.02 | 1.72 | 0.003 |

:::

![Weed-covered lakes lie beside large treatment plants; built-up share shows no link (exploratory,
proposal RQ5). Lake links are straight lines from each lake to the next lake downstream (86 links).
The large-plant analysis is post-hoc. Only 7 lakes are weed-covered: this is an association, not a
cause. The DEM is a surface model. Sources: `outputs/catchments/catchments.gpkg`, `lake_chains.csv`,
`rq5_lakes.csv`, `rq5_kruskal.csv`,
`rq5_posthoc_large_plants.csv`.](../outputs/figures/F7_catchments.png){#fig:f7 width=78%}

## CNN autoencoder (exploratory; rerun post-hoc)

**Declared result (step 11).** On held-out lakes, the CNN beat PCA in reconstruction: masked MSE
0.0165 ± 0.0008 over 5 seeds, against 0.0256. The gain was mostly in the rain channel (0.0096 vs
0.0346); for Sentinel-1 water it was small (0.0128 vs 0.0139). The latent clusters did not recover
lake types:

- CNN k-means (k = 2) split the lake-years by rain year. Its ARI with lake identity was −0.002, and
  its lake-level ARI with the rule 0.03.
- It was unstable across seeds (ARI 0.07 ± 0.10).
- Every reference lake-year landed in a "partial water" cluster.

The city-wide rain signal dominated the latent space. This step-11 result remains the declared one.

**Post-hoc rerun (Table V, Fig. 8).** Version A (rain channel dropped) passed all three declared
checks: lake-level ARI with the rule 0.78, ARI with the water year 0.003, and stability 0.84. Version
A has three limits:

- It recovers only two types. Low water (40 of 42) and open water (66 of 68) separate cleanly, but 6
  of the 7 weed-covered lakes fall with low water.
- Its lake-level ARI is about the same as plain k-means on the fingerprint features (0.75), so the CNN
  adds no clustering gain.
- It beats PCA only narrowly (0.0094 vs 0.0101).

Version B (year mean removed) did not recover lake types (lake ARI 0.015). The website's
"similar lakes" panel uses version A, with these caveats stated.

::: wide

Table: CNN autoencoder runs (k-means on the latent space). MSEs are not comparable across runs,
because the channels differ. Source: `outputs/cnn_posthoc/comparison.csv`.

| Run | Status | CNN vs PCA held-out MSE | ARI with rule (lake) | ARI with water year | Stability |
|---|---|---|---:|---:|---:|
| With rain (step 11) | declared | 0.0165 vs 0.0256 | 0.03 | 0.18 | 0.07 |
| A: rain dropped | post-hoc | 0.0094 vs 0.0101 | 0.78 | 0.003 | 0.84 |
| B: year mean removed | post-hoc | 0.0589 vs 0.1198 | 0.015 | 0.005 | 0.72 |

:::

![Without the rain channel, the autoencoder separates open water from dry beds (exploratory; panel a
and versions A and B are post-hoc). (a) Latent space of the rain-free version A; latent PC1 runs from
low water / dry bed to open water. (b) k-means results against the pass test fixed before the rerun.
Version A finds only 2 types and ties plain k-means. Sources: `outputs/cnn/run_meta.json`,
`outputs/cnn_posthoc/comparison.csv`,
`version_A/latent_2d.csv`.](../outputs/figures/F8_cnn.png){#fig:f8 width=80%}

## Pipeline summary

Fig. 9 places all analyses in one pipeline: six open data sources; features for 1,053 classified
lake-years; 125 agreed switches, the score and the exploratory analyses; and the report figures and
web viewer. The validation sources (dashed boxes) only check results and never set thresholds,
features or labels.

![From six open data sources to lake classes, switches and scores. Validation sources (JRC surface
water; 5 documented interventions and 6 test events; 39 KSPCB monthly reports with the frozen
hypotheses H1-H3) only check results. Sources: `outputs/classification/final_class_counts.csv`,
`lake_year_classes.csv`, `outputs/switches/switch_events.csv`, `data/kspcb/reports.csv`,
`data/interventions.csv`,
`data/documented_events.csv`.](../outputs/figures/F9_method.png){#fig:f9 width=80%}

# Validation

## Reference lakes

The dry-season rule placed all four reference lakes as their sources predict:

- **Jakkur:** open water in all 9 years.
- **Bellandur and Varthur:** weed-covered in their pre-drainage label years.
- **Nayandahalli:** low water in water year 2022, before treated water arrived, and open water from
  2023.

The independent support for the wet-green split is that dry green and bare surfaces dominate
Bellandur and Varthur in their documented drainage years. The split itself was tuned on these two
lakes, so their wet-green shares in 2017-2018 are in-sample.

## JRC Global Surface Water

Across 4,769 lake-months from 2017 to 2021 (JRC at least 60 % valid) [@pekel2016], the Sentinel-1
water fraction correlates with JRC at r = 0.76. Sentinel-1 reads higher: the mean difference is
+0.146 and the MAE 0.164. The gap is largest in April and May (+0.19 and +0.24).

In the same January-April lake-months (n = 2,268), Sentinel-1 agrees closely with our own Landsat
MNDWI water (r = 0.96, mean difference +0.010). Both read above JRC: Sentinel-1 by +0.131 and Landsat
by +0.122. The offset therefore comes from JRC's classification of these lakes, not from the radar.
For Jakkur, for example, JRC gives a mean water fraction of 0.475 where Sentinel-1 gives 0.95, while
our Landsat data and the thumbnails show open water. JRC is not a clean truth set for these urban
lakes.

Two further checks support the optical data. Sentinel-2 and Landsat January-April water-or-green
shares in the same lake-months (2019-2026, 3,670 pairs) agree at r = 0.90; Sentinel-2 sees slightly
more bare surface (mean difference −0.060, MAE 0.072). And 98.1 % of Landsat January-April lake-months
were at least 60 % valid.

## Independent documented events

Six documented events were held back for testing. They are separate from the interventions used to
flag water years, and they were never used to design anything:

- **Restorations:** Nayandahalli (treated water released, February 2023), Kaggadasapura (restoration
  completed, about October 2024) and Abbigere (rejuvenation, about 2023).
- **Drainages:** Nagawara, Hebbal and Ulsoor, all in February 2026.

Methods A and B and the agreed method each detected 5 of 6; Method C detected 1. The two post-hoc
window sensitivity checks also detected 5 of 6. They are reported only in the validation tables, and
they never feed the periods, events or web outputs. Abbigere, dated only to "about 2023", was missed
by every setting: its nearest switch is November 2024, 16 months after mid-2023.

## Frozen KSPCB hypotheses (H1-H3)

**Pairing (H3).** The 4,704 KSPCB station-months were filtered in three steps:

- 2,859 rows came from high- or medium-matched stations;
- 384 were dropped because their water year had no satellite class for the lake;
- 100 more were dropped as intervention water years.

That left 2,375 paired samples from 79 lakes. Bellandur and Varthur are absent from H1, because all
of their KSPCB water years are intervention years.

**H1 was not supported, and the direction was reversed** (Table VI). The test compared 68
persistent-water lake units with 27 low-water units; 16 lakes contributed to both groups, in
different periods. Lakes with persistent water had *lower* median ammonical-N and fecal coliform than
low-water lakes. Neither one-sided test approached significance, and the 95 % CI of the
fecal-coliform effect size lies wholly below zero. Two additional checks, not part of the frozen plan,
gave the same conclusion: a within-block permutation (p = 0.91 for ammonical-N, 0.98 for fecal
coliform), and the same test without the reference lakes.

::: wide

Table: Frozen hypothesis H1 (KSPCB, validation only). Lake-period medians; one-sided Mann-Whitney U
(prediction: persistent > low water); Cliff's δ with bootstrap 95 % CI. Source:
`outputs/validation/h1_results.csv`.

| Parameter | Median, persistent | Median, low water | U | One-sided p | Cliff's δ (95 % CI) |
|---|---:|---:|---:|---:|---|
| Ammonical-N (mg/L) | 0.62 | 0.86 | 695.0 | 0.97 | −0.24 (−0.51 to 0.02) |
| Fecal coliform (MPN/100 mL) | 480 | 1,300 | 659.5 | 0.98 | −0.28 (−0.54 to −0.01) |

:::

**H2 was untestable as specified.** KSPCB covers water years 2023-2026, and satellite classes exist up
to water year 2025. Each lake therefore has at most 3 overlapping water years, below the score's
minimum of 5. No substitute H2 test was run, and Moran's I on the residuals was not computed.

## Exploratory results (post-hoc)

These analyses were added after seeing H1. They are not tests of the frozen hypotheses, and they use
the same H3 pairing on the same 79 lakes:

- **Wetness vs water quality:** mean dry-season wetness in 2023-2025 does not correlate with any KSPCB
  median (ammonical-N ρ = 0.02, BOD −0.03, fecal coliform −0.03, dissolved oxygen 0.08). All 95 % CIs
  span zero, and Holm-adjusted p = 1.00.
- **Dilution check:** lake area against ammonical-N gives ρ = 0.13 (CI −0.10 to 0.36, Holm
  p = 0.99). The sign is the wrong one for dilution.

# Discussion: inflow regime, not pollution

Four results, each from a different source, point the same way.

**Persistence is not driven by rain.** Rain dependence is near zero: a median slope of +0.0013 per
100 mm over a monsoon range of 509-1,225 mm. The lakes that are wet in the dry season are wet
whatever the monsoon brought. A dry-season inflow is the simplest explanation, and the fingerprint
captures it well. The reference lakes fall where their sources predict, Jakkur is flat and wet, and
dated drainages and restorations appear as switches.

**Persistence does not predict pollution.** The frozen H1 predicted that persistent lakes would be
more polluted. The data show the reverse, and the post-hoc correlations are all near zero. A lake fed
year-round by treated wastewater (Jakkur, Nayandahalli) and a lake fed by raw sewage (Bellandur before
2019) both look persistent from orbit. Concentrations of ammonical-N or coliform depend on what
enters, on dilution and on treatment. None of these changes how much of the surface is wet.
Low-water lakes may also concentrate whatever enters them in a small residual pool; the KSPCB data
cannot separate these explanations.

**Weed cover and plant proximity point to treated-water release.** The exploratory link between
weed-covered lakes and large treatment plants (post-hoc, n = 7) is consistent with nutrient-rich
treated water released into nearby lakes. Again, it concerns the source of the water, not a measured
pollution level.

**Rain dominates any model that sees it.** The declared CNN, with rain as an input, clustered rain
years, not lakes. Lake types appeared only after the rain channel was removed. The between-lake signal
is the inflow regime; the between-year signal is the monsoon.

The satellite record is therefore a screening tool for *how a lake is fed*: year-round inflow,
seasonal inflow or none, and when that changed. It does not rank lakes by water quality. Its value is
coverage and dating: 117 lakes over nearly ten years at no field cost. It complements water sampling,
which remains the only measure of what is in the water.

# Changes from the proposal

Table VII lists each change from the proposal, what was done instead, and why.

::: wide

Table: Changes from the proposal.

| Proposed | Done | Why |
|---|---|---|
| Lakes > 1 ha from BBMP or Karnataka GIS polygons | OSM lakes ≥ 3 ha (117 lakes) | official polygons not obtained; 3 ha keeps enough clean Landsat pixels |
| Supervised temporal CNN (3 classes) benchmarked against a Random Forest, with leave-lake-out accuracy, F1 and a confusion matrix | dry-season rule with k-means and GMM; a label-free CNN autoencoder (exploratory) | no rain-fed labels, and only 3 usable sewage-fed lake-years after intervention exclusions; no accuracy claim is made |
| Classes rain-fed / sewage-fed / treated-wastewater-fed | open water / weed-covered / low water or dry vegetated bed | surface behaviour, not source, is what the data separate; source labels exist for 4 lakes only |
| Sewage score from an LSTM trained on rain-fed lakes | per-lake Theil-Sen regression of dry-season wetness on monsoon rain, read at P10 rain; renamed the dry-season wetness score | no rain-fed reference lakes; rain dependence turned out near zero, so the score measures persistence |
| Sentinel-2 as the main optical source from 2017 | Landsat 8/9 for the dry-season feature (2017-2026); Sentinel-2 as a cross-check from 2019 | Sentinel-2 SR is too sparse over the lakes in 2017-2018, with no monsoon scenes |
| NDCI as an algae / sewage signal | kept as a column only | did not separate the reference lakes in the 2023 test |
| SRTM DEM, catchments in QGIS | Copernicus GLO-30, WhiteboxTools in Python | newer DEM on the same scripted grid; it is a surface model (a limitation) |
| BWSSB treatment-plant locations | OSM `man_made=wastewater_plant` (134; 62 ≥ 0.5 ha, post-hoc) | BWSSB locations not obtained |
| Labels from IISc and KSPCB | KSPCB used only to test frozen hypotheses; labels only from cited sources | using KSPCB to set labels or thresholds would make the validation circular |
| Water-mask check on 30 Google Earth lake-months | JRC comparison over 4,769 lake-months, plus Sentinel-2 thumbnail checks | systematic and reproducible; Google Earth dates are hard to match by month |
| Field visit to 5-10 lakes | not done | out of scope for the term |
| Single seasonal-model switch detector | three detectors with a 2-of-3 agreement rule, validated on documented events | one detector either missed events or over-segmented |
| Earth Engine app as web viewer | static website (story page, explorer, methods) built from `outputs/web/` | no runtime dependence on Earth Engine; every number traceable to a file |

:::

# Limitations

- **Green is ambiguous.** NDVI > 0.3 cannot separate floating weeds from grass on a dry bed, and the
  NDMI split was calibrated on Bellandur and Varthur only. Kaggadasapura is described in the news as
  weed- and hyacinth-covered, but its NDMI lies right at the threshold, so its green splits about half
  wet and half dry. It is classed as low water. Weed mats drier than the calibration mats are misread.
- **Few labels.** There are no rain-fed reference lakes and only 3 usable sewage-fed lake-years. The
  classes describe surface behaviour; they are not validated source labels.
- **Late switches.** The agreed method is conservative and was 10-13 months late on the 2019
  drainages. Sentinel-1B stopped in December 2021 and Sentinel-1C joined in 2025, so the number of
  scenes per month changes; this was not corrected.
- **Surface-model routing.** GLO-30 includes buildings and trees, so routing in dense areas follows
  roofs and streets. Only 41 % of OSM drain length lies near an unburned modelled stream, and three
  catchments are implausibly small.
- **Incomplete plant data.** OSM treatment plants mix municipal plants with small private units, and
  coverage of municipal plants may be incomplete.
- **Thin KSPCB overlap.** KSPCB overlaps the satellite classes for at most 3 water years per lake, so
  H2 could not be tested. November 2023 is missing. Two stations (STN5568, STN5569) carry wrong 2026
  coordinates and were left unmatched.
- **Uncertain dates.** The Bellandur and Varthur intervention start dates are approximate, and some
  news pages could not be fetched to confirm them. CHIRPS rain for October 2026 is missing.
- **Small groups.** Only 7 lakes are weed-covered, so every weed-covered result rests on a small
  group.
- **Spatial dependence.** The RQ5 residuals are spatially autocorrelated, so those p-values are
  optimistic.

# Future work

- **Field labels:** a dry-season field check of the uncertain lakes, especially the 7 weed-covered
  lakes, none of which is high confidence. Photographs of inlets and kit tests of ammonia would give
  the first field labels.
- **Weed detection:** a weed/dry-vegetation split calibrated on more lakes, or radar-optical fusion
  (VH/VV backscatter over vegetation), so that weed mats are not misread as dry beds.
- **Treatment plants:** official BWSSB plant locations, capacities and outfalls, to replace the OSM
  plants and test the plant-proximity association directly.
- **Pollution grading:** a water-quality retrieval (for example of chlorophyll-a), to address pollution level, which this fingerprint does not measure.
- **H2:** a test as specified once 5 overlapping water years of KSPCB data exist.
- **Monitoring:** a yearly rerun of the switch detection, to keep the record of drainages and
  restorations current.

# Conclusion

The project built a complete, reproducible satellite record of 117 Bengaluru lakes from 2017 to 2026:

- **RQ1:** 68 lakes hold persistent open water, 7 are weed-covered and 42 are low water or dry beds.
- **RQ3:** dry-season wetness barely depends on monsoon rain.
- **RQ4:** 82 lakes changed behaviour at least once. The changes can be dated, but the agreed method
  is late on some drainages.
- **Validation:** the pre-declared KSPCB test was not supported, and post-hoc correlations with water
  quality are near zero.
- **RQ2:** not answerable as posed. No supervised accuracy was possible, and the label-free CNN only
  tied simple clustering.
- **RQ5:** exploratory results link weed-covered lakes to large treatment plants, but not to built-up
  catchments.

The satellite fingerprint answers RQ1 in a narrower form than proposed. It identifies the inflow
regime, whether a lake is fed through the dry season, but not the type or quality of that water.

# Data and code availability {.unnumbered}

- **Repository:** all code, input tables, intermediate caches and results are at
  <https://github.com/Shrey0604/Sewage-Fingerprint>. Every number in this report comes from a file in
  `outputs/` (Appendix A); a few input facts, such as lake counts and event dates, come from
  provenance files in `data/`.
- **Figures:** F1-F9 are in `outputs/figures/`, with captions in `captions.md` and value checks in
  `verification.csv` (36 of 36 match).
- **Website:** the interactive site is at <https://sewage-fingerprint-9lzx.vercel.app>, with a story
  page, a lake explorer and a methods page.
- **Reproduction:** the repository README gives the run order and the commands to reproduce every
  step.

::: {#appendix}

# Numbers audit

`report/audit_numbers.py` recomputes every number in the report from its source file, rounds it as
reported, checks the text, and scans for any number not covered.

<!-- AUDIT:BEGIN -->

Summary: 346 audited quantities, 346 match their source file and none differ. The scan found 693 numbers in the report text: 461 are covered by the table below, 232 are exempt (dates, identifiers, specifications, quoted plans and literature, units, labels) and 0 are uncovered. Exempt numbers by reason: calendar year or month (date) (118); product, sensor or software name / version (54); presentation bin edge or definition (11); figure cross-reference (9); dataset resolution (sensor specification, Table I) (8); unit (6); proposal plan, quoted (6); confidence level (statistical convention) (6); calendar date (5); pipeline step label (3); water-year definition (Y+1) (2); method setting name (parameters audited in Section IV-D rows) (2); cited literature [Ramachandra and Aithal 2019], not a project result (1); definition (a water year has 12 months) (1).

Table: Numbers audit. Each reported value is recomputed from its source file (paths under outputs/ unless marked data/ or scripts/) and rounded as in the text; Match = yes when they agree at every place the number appears.

::: auditlong

| # | Quantity | Reported | Recomputed | Source file | Match |
|---:|---|---|---|---|---|
| 1 | lakes in the analysis | 117 | 117 | classification/final\_class\_counts.csv | yes |
| 2 | lakes in the analysis (other phrasings) | 117 | 117 | classification/final\_class\_counts.csv | yes |
| 3 | lakes (coverage) | 117 | 117 | classification/final\_class\_counts.csv | yes |
| 4 | lakes (Table VII) | 117 | 117 | classification/final\_class\_counts.csv | yes |
| 5 | persistent open water lakes | 68 | 68 | classification/final\_class\_counts.csv | yes |
| 6 | weed-covered lakes | 7 | 7 | classification/final\_class\_counts.csv | yes |
| 7 | low water lakes | 42 | 42 | classification/final\_class\_counts.csv | yes |
| 8 | open water, of 117 | 68 | 68 | classification/final\_class\_counts.csv | yes |
| 9 | open water, high confidence | 61 | 61 | classification/final\_class\_counts.csv | yes |
| 10 | weed-covered lakes (phrases) | 7 | 7 | classification/final\_class\_counts.csv | yes |
| 11 | open water total | 68 | 68 | classification/final\_class\_counts.csv | yes |
| 12 | open water high | 61 | 61 | classification/final\_class\_counts.csv | yes |
| 13 | open water moderate | 6 | 6 | classification/final\_class\_counts.csv | yes |
| 14 | open water low | 1 | 1 | classification/final\_class\_counts.csv | yes |
| 15 | weed total | 7 | 7 | classification/final\_class\_counts.csv | yes |
| 16 | weed high | 0 | 0 | classification/final\_class\_counts.csv | yes |
| 17 | weed moderate | 5 | 5 | classification/final\_class\_counts.csv | yes |
| 18 | weed low | 2 | 2 | classification/final\_class\_counts.csv | yes |
| 19 | low water total | 42 | 42 | classification/final\_class\_counts.csv | yes |
| 20 | low water high | 18 | 18 | classification/final\_class\_counts.csv | yes |
| 21 | low water moderate | 18 | 18 | classification/final\_class\_counts.csv | yes |
| 22 | low water low | 6 | 6 | classification/final\_class\_counts.csv | yes |
| 23 | ARI rule vs original k-means | 0.75 | 0.75 | classification/run\_meta.json | yes |
| 24 | ARI rule vs original GMM | 0.62 | 0.62 | classification/run\_meta.json | yes |
| 25 | ARI rule vs balanced k-means | 0.52 | 0.52 | classification/run\_meta.json | yes |
| 26 | ARI rule vs balanced GMM | 0.54 | 0.54 | classification/run\_meta.json | yes |
| 27 | Jakkur years classed open water | 9 | 9 | classification/lake\_year\_classes.csv | yes |
| 28 | OSM features downloaded | 1,982 | 1,982 | data/lakes\_provenance.json | yes |
| 29 | water bodies after filters | 119 | 119 | data/lakes\_provenance.json | yes |
| 30 | OSM boundary relation | 7902476 | 7902476 | data/lakes\_provenance.json | yes |
| 31 | minimum lake area (ha) | 3 | 3 | data/lakes\_provenance.json | yes |
| 32 | smallest lake (ha) | 3.0 | 3.0 | data/lakes.gpkg | yes |
| 33 | largest lake (ha) | 315 | 315 | data/lakes.gpkg | yes |
| 34 | median lake area (ha) | 7.3 | 7.3 | data/lakes.gpkg | yes |
| 35 | total lake area (ha) | 1,871 | 1,871 | data/lakes.gpkg | yes |
| 36 | inward buffer (m) | 10 | 10 | data/lakes\_provenance.json | yes |
| 37 | dot marker size limit (ha) | 40 | 40 | figures/captions.md | yes |
| 38 | reference lakes with a documented source | 4 | 4 | data/labels.csv | yes |
| 39 | KSPCB reports | 39 | 39 | data/kspcb/reports.csv | yes |
| 40 | KSPCB station-rows | 4,704 | 4,704 | validation/kspcb\_provenance.json | yes |
| 41 | KSPCB stations | 156 | 156 | validation/kspcb\_provenance.json | yes |
| 42 | KSPCB stations with coordinates | 140 | 140 | validation/kspcb\_provenance.json | yes |
| 43 | S2 scenes over the lakes, 2017 | 7 | 7 | monthly\_series\_provenance.json | yes |
| 44 | S2 scenes over the lakes, 2018 | 15 | 15 | monthly\_series\_provenance.json | yes |
| 45 | speckle filter window | 3 x 3 | 3 x 3 | monthly\_series\_provenance.json | yes |
| 46 | S1 water threshold (dB) | -15.0 | -15.0 | s1\_threshold.json | yes |
| 47 | land ring (m) | 100-300 | 100-300 | s1\_threshold.json | yes |
| 48 | S1 water omission (%) | 0.2 | 0.2 | s1\_threshold.json | yes |
| 49 | S1 land commission (%) | 0.6 | 0.6 | s1\_threshold.json | yes |
| 50 | Bellandur histogram valley (dB) | -15.4 | -15.4 | s1\_threshold.json | yes |
| 51 | rejected pooled threshold (dB) | -10.75 | -10.75 | s1\_threshold.json | yes |
| 52 | Cloud Score+ threshold | 0.6 | 0.6 | monthly\_series\_provenance.json | yes |
| 53 | S2 valid fraction rule | 0.6 | 0.6 | monthly\_series\_provenance.json | yes |
| 54 | MNDWI water rule | 0 | 0 | dry\_season\_provenance.json | yes |
| 55 | NDVI green rule | 0.3 | 0.3 | dry\_season\_provenance.json | yes |
| 56 | Landsat valid-month rule (%) | 60 | 60 | dry\_season\_provenance.json | yes |
| 57 | NDMI wet/dry threshold | 0.34 | 0.34 | landsat\_ndmi\_threshold.json | yes |
| 58 | wet-green omission (%) | 6.2 | 6.2 | landsat\_ndmi\_threshold.json | yes |
| 59 | dry-green commission (%) | 6.8 | 6.8 | landsat\_ndmi\_threshold.json | yes |
| 60 | land-ring pixels called wet green (%) | 5.0 | 5.0 | landsat\_ndmi\_threshold.json | yes |
| 61 | low-water month threshold | 0.1 | 0.1 | classification/run\_meta.json | yes |
| 62 | lowest months averaged | 3 | 3 | scripts/04\_classify.py (feature s1\_low3\_mean) | yes |
| 63 | duplicate-feature correlation | 0.9 | 0.9 | classification/run\_meta.json | yes |
| 64 | rain variance share between years (%) | 88.5 | 88.5 | classification/run\_meta.json | yes |
| 65 | classified lake-years | 1,053 | 1,053 | classification/run\_meta.json | yes |
| 66 | fitted lake-years | 1,035 | 1,035 | classification/run\_meta.json | yes |
| 67 | rule wet threshold | 0.5 | 0.5 | classification/run\_meta.json | yes |
| 68 | original k-means k | 3 | 3 | classification/run\_meta.json | yes |
| 69 | original GMM components | 7 | 7 | classification/run\_meta.json | yes |
| 70 | balanced k-means k | 2 | 2 | classification/run\_meta.json | yes |
| 71 | balanced GMM components | 6 | 6 | classification/run\_meta.json | yes |
| 72 | k-means parsimony margin | 0.02 | 0.02 | classification/run\_meta.json | yes |
| 73 | GMM variance floor | 0.032 | 0.032 | classification/run\_meta.json | yes |
| 74 | harmonic fit window (months) | 24 | 24 | switches/switch\_provenance.json | yes |
| 75 | consecutive departures | 3 | 3 | switches/switch\_provenance.json | yes |
| 76 | harmonic k (main) | 3 | 3 | switches/switch\_provenance.json | yes |
| 77 | RMSE floor (S1 vs Landsat MAE) | 0.062 | 0.062 | switches/switch\_provenance.json | yes |
| 78 | PELT penalty multiplier | 2 | 2 | switches/switch\_provenance.json | yes |
| 79 | PELT minimum segment (months) | 6 | 6 | switches/switch\_provenance.json | yes |
| 80 | state persistence (years) | 2 | 2 | switches/switch\_provenance.json | yes |
| 81 | methods needed to agree | 2 | 2 | switches/switch\_provenance.json | yes |
| 82 | agreement window (months) | 6 | 6 | switches/switch\_provenance.json | yes |
| 83 | hit window (months) | 3 | 3 | switches/switch\_provenance.json | yes |
| 84 | harmonic k sensitivity | 2.5 and 3.5 | 2.5 and 3.5 | switches/switch\_provenance.json | yes |
| 85 | PELT penalty sensitivity | 1, 4 | 1x and 4x | switches/switch\_provenance.json | yes |
| 86 | PELT 4x penalty (sensitivity) | 4 | 4 | switches/switch\_provenance.json | yes |
| 87 | minimum years for a score | 5 | 5 | score/score\_provenance.json | yes |
| 88 | rain percentile for the score | 10 | 10 | score/score\_provenance.json | yes |
| 89 | P10 monsoon rain (mm) | 638 | 638 | score/score\_provenance.json | yes |
| 90 | interval width (%) | 90 | 90 | score/score\_provenance.json | yes |
| 91 | bootstrap resamples | 1,000 | 1,000 | score/score\_provenance.json | yes |
| 92 | median rain slope (per 100 mm) | +0.0013 | +0.0013 | score/dry\_season\_wetness\_scores.csv | yes |
| 93 | slope lower quartile | -0.0045 | -0.0045 | score/dry\_season\_wetness\_scores.csv | yes |
| 94 | slope upper quartile | +0.0173 | +0.0173 | score/dry\_season\_wetness\_scores.csv | yes |
| 95 | scored lakes | 115 | 115 | score/dry\_season\_wetness\_scores.csv | yes |
| 96 | lakes beyond +-0.05 | 18 | 18 | score/dry\_season\_wetness\_scores.csv | yes |
| 97 | slope cut (per 100 mm) | 0.05 | 0.05 | figures/verification.csv (F4 check label) | yes |
| 98 | min lake-year monsoon rain (mm) | 509 | 509 | score/dry\_season\_wetness\_lake\_years.csv | yes |
| 99 | max lake-year monsoon rain (mm) | 1,225 | 1,225 | score/dry\_season\_wetness\_lake\_years.csv | yes |
| 100 | city mean rain 2018 (mm) | 620 | 620 | score/dry\_season\_wetness\_lake\_years.csv | yes |
| 101 | city mean rain 2021 (mm) | 1,138 | 1,138 | score/dry\_season\_wetness\_lake\_years.csv | yes |
| 102 | lakes with score in [-9, 0.2) | 20 | 20 | score/dry\_season\_wetness\_scores.csv | yes |
| 103 | lakes with score in [0.2, 0.4) | 10 | 10 | score/dry\_season\_wetness\_scores.csv | yes |
| 104 | lakes with score in [0.4, 0.6) | 14 | 14 | score/dry\_season\_wetness\_scores.csv | yes |
| 105 | lakes with score in [0.6, 0.8) | 38 | 38 | score/dry\_season\_wetness\_scores.csv | yes |
| 106 | lakes with score in [0.8, 9) | 33 | 33 | score/dry\_season\_wetness\_scores.csv | yes |
| 107 | scores below 0 | 4 | 4 | score/dry\_season\_wetness\_scores.csv | yes |
| 108 | upper bounds above 1 | 14 | 14 | score/dry\_season\_wetness\_scores.csv | yes |
| 109 | S1 vs Landsat score rank correlation | 0.77 | 0.77 | score/score\_provenance.json | yes |
| 110 | Jakkur rank | 3 | 3 | score/reference\_scores.csv | yes |
| 111 | Jakkur score | 0.954 | 0.954 | score/reference\_scores.csv | yes |
| 112 | Jakkur score lower bound | 0.937 | 0.937 | score/reference\_scores.csv | yes |
| 113 | Jakkur score upper bound | 0.974 | 0.974 | score/reference\_scores.csv | yes |
| 114 | Bellandur label years | 1 | 1 | score/reference\_scores.csv | yes |
| 115 | Varthur label years | 2 | 2 | score/reference\_scores.csv | yes |
| 116 | Nayandahalli label years | 4 | 4 | score/reference\_scores.csv | yes |
| 117 | Bellandur label-year wetness | 0.88 | 0.88 | score/reference\_scores.csv | yes |
| 118 | Varthur label-year wetness | 0.93 | 0.93 | score/reference\_scores.csv | yes |
| 119 | Nayandahalli label-year wetness | 0.76 | 0.76 | score/reference\_scores.csv | yes |
| 120 | Nayandahalli whole-series score | 0.50 | 0.50 | score/reference\_scores.csv | yes |
| 121 | Nayandahalli whole-series rank | 81 | 81 | score/reference\_scores.csv | yes |
| 122 | usable sewage-fed lake-years | 3 | 3 | score/reference\_scores.csv | yes |
| 123 | KSPCB titles with inferred year | three | three | data/kspcb/reports.csv | yes |
| 124 | station match distance (m) | 150 | 150 | validation/kspcb\_provenance.json | yes |
| 125 | lakes matched high | 67 | 67 | validation/kspcb\_provenance.json | yes |
| 126 | lakes matched medium | 14 | 14 | validation/kspcb\_provenance.json | yes |
| 127 | lakes matched low only | 7 | 7 | validation/kspcb\_provenance.json | yes |
| 128 | matched station-months | 2,859 | 2,859 | validation/kspcb\_validation\_provenance.json | yes |
| 129 | dropped: no satellite class | 384 | 384 | validation/kspcb\_validation\_provenance.json | yes |
| 130 | dropped: intervention years | 100 | 100 | validation/kspcb\_validation\_provenance.json | yes |
| 131 | paired samples | 2,375 | 2,375 | validation/kspcb\_validation\_provenance.json | yes |
| 132 | lakes in H1 | 79 | 79 | validation/kspcb\_validation\_provenance.json | yes |
| 133 | H1 persistent units | 68 | 68 | validation/h1\_results.csv | yes |
| 134 | H1 low-water units | 27 | 27 | validation/h1\_results.csv | yes |
| 135 | lakes in both groups | 16 | 16 | validation/kspcb\_validation\_provenance.json | yes |
| 136 | H1 ammonical-N median, persistent | 0.62 | 0.62 | validation/h1\_results.csv | yes |
| 137 | H1 ammonical-N median, low water | 0.86 | 0.86 | validation/h1\_results.csv | yes |
| 138 | H1 ammonical-N one-sided p | 0.97 | 0.97 | validation/h1\_results.csv | yes |
| 139 | H1 ammonical-N U | 695.0 | 695.0 | validation/h1\_results.csv | yes |
| 140 | H1 ammonical-N Cliff's delta | -0.24 | -0.24 | validation/h1\_results.csv | yes |
| 141 | H1 ammonical-N delta CI low | -0.51 | -0.51 | validation/h1\_results.csv | yes |
| 142 | H1 ammonical-N delta CI high | 0.02 | 0.02 | validation/h1\_results.csv | yes |
| 143 | H1 fecal coliform median, persistent | 480 | 480 | validation/h1\_results.csv | yes |
| 144 | H1 fecal coliform median, low water | 1,300 | 1,300 | validation/h1\_results.csv | yes |
| 145 | H1 fecal coliform U | 659.5 | 659.5 | validation/h1\_results.csv | yes |
| 146 | H1 fecal coliform one-sided p | 0.98 | 0.98 | validation/h1\_results.csv | yes |
| 147 | H1 fecal coliform Cliff's delta | -0.28 | -0.28 | validation/h1\_results.csv | yes |
| 148 | H1 fecal coliform delta CI low | -0.54 | -0.54 | validation/h1\_results.csv | yes |
| 149 | H1 fecal coliform delta CI high | -0.01 | -0.01 | validation/h1\_results.csv | yes |
| 150 | within-block permutation p, ammonical-N | 0.91 | 0.91 | validation/robustness\_results.csv | yes |
| 151 | within-block permutation p, fecal coliform | 0.98 | 0.98 | validation/robustness\_results.csv | yes |
| 152 | max overlapping water years (H2) | 3 | 3 | validation/h2\_results.csv | yes |
| 153 | score minimum years (H2) | 5 | 5 | validation/h2\_results.csv | yes |
| 154 | wetness vs ammonical-N rho | 0.02 | 0.02 | validation/exploratory\_quality\_results.csv | yes |
| 155 | wetness vs BOD rho | -0.03 | -0.03 | validation/exploratory\_quality\_results.csv | yes |
| 156 | wetness vs fecal coliform rho | -0.03 | -0.03 | validation/exploratory\_quality\_results.csv | yes |
| 157 | wetness vs DO rho | 0.08 | 0.08 | validation/exploratory\_quality\_results.csv | yes |
| 158 | wetness Holm p (max) | 1.00 | 1.00 | validation/exploratory\_quality\_results.csv | yes |
| 159 | area vs ammonical-N rho | 0.13 | 0.13 | validation/exploratory\_quality\_results.csv | yes |
| 160 | area rho CI low | -0.10 | -0.10 | validation/exploratory\_quality\_results.csv | yes |
| 161 | area rho CI high | 0.36 | 0.36 | validation/exploratory\_quality\_results.csv | yes |
| 162 | area Holm p | 0.99 | 0.99 | validation/exploratory\_quality\_results.csv | yes |
| 163 | lakes with an agreed switch | 82 | 82 | switches/switch\_events.csv | yes |
| 164 | agreed switch events | 125 | 125 | switches/switch\_events.csv | yes |
| 165 | class-changing events | 83 | 83 | switches/switch\_events.csv | yes |
| 166 | lakes with class-changing events | 61 | 61 | switches/switch\_events.csv | yes |
| 167 | documented interventions | seven | seven | switches/method\_validation.csv | yes |
| 168 | B false-alarm rate | 0.49 | 0.49 | switches/method\_validation.csv | yes |
| 169 | B 4x false-alarm rate | 0.37 | 0.37 | switches/method\_validation.csv | yes |
| 170 | agreed hits on interventions | 5 of 7 | 5 of 7 | switches/method\_validation.csv | yes |
| 171 | agreed false-alarm rate | 0.11 | 0.11 | switches/method\_validation.csv | yes |
| 172 | agreed lag, Bellandur 2019 | 13 | 13 | switches/method\_validation.csv | yes |
| 173 | agreed lag, Varthur 2019 | 10 | 10 | switches/method\_validation.csv | yes |
| 174 | agreed lag range on 2019 drains | 10, 13 | 10 to 13 | switches/method\_validation.csv | yes |
| 175 | A k=3.0: hits | 5/7 | 5/7 | switches/method\_validation.csv | yes |
| 176 | A k=3.0: Bellandur lag | +12 | +12 | switches/method\_validation.csv | yes |
| 177 | A k=3.0: Varthur lag | +10 | +10 | switches/method\_validation.csv | yes |
| 178 | A k=3.0: breaks per lake-year | 0.08 | 0.08 | switches/method\_validation.csv | yes |
| 179 | B pen=2.0x: hits | 7/7 | 7/7 | switches/method\_validation.csv | yes |
| 180 | B pen=2.0x: Bellandur lag | -1 | -1 | switches/method\_validation.csv | yes |
| 181 | B pen=2.0x: Varthur lag | +3 | +3 | switches/method\_validation.csv | yes |
| 182 | B pen=2.0x: breaks per lake-year | 0.49 | 0.49 | switches/method\_validation.csv | yes |
| 183 | B pen=4.0x: hits | 7/7 | 7/7 | switches/method\_validation.csv | yes |
| 184 | B pen=4.0x: Bellandur lag | -1 | -1 | switches/method\_validation.csv | yes |
| 185 | B pen=4.0x: Varthur lag | +3 | +3 | switches/method\_validation.csv | yes |
| 186 | B pen=4.0x: breaks per lake-year | 0.37 | 0.37 | switches/method\_validation.csv | yes |
| 187 | C states: hits | 0/7 | 0/7 | switches/method\_validation.csv | yes |
| 188 | C states: Bellandur lag | +17 | +17 | switches/method\_validation.csv | yes |
| 189 | C states: Varthur lag | +13 | +13 | switches/method\_validation.csv | yes |
| 190 | C states: breaks per lake-year | 0.07 | 0.07 | switches/method\_validation.csv | yes |
| 191 | Agreed (>=2 of 3, main): hits | 5/7 | 5/7 | switches/method\_validation.csv | yes |
| 192 | Agreed (>=2 of 3, main): Bellandur lag | +13 | +13 | switches/method\_validation.csv | yes |
| 193 | Agreed (>=2 of 3, main): Varthur lag | +10 | +10 | switches/method\_validation.csv | yes |
| 194 | Agreed (>=2 of 3, main): breaks per lake-year | 0.11 | 0.11 | switches/method\_validation.csv | yes |
| 195 | Nagawara Jan 2026 S1 water | 0.62 | 0.62 | monthly\_series.csv | yes |
| 196 | Nagawara Feb 2026 S1 water | 0.00 | 0.00 | monthly\_series.csv | yes |
| 197 | Ulsoor Jan 2026 | 0.83 | 0.83 | monthly\_series.csv | yes |
| 198 | Ulsoor Feb 2026 | 0.23 | 0.23 | monthly\_series.csv | yes |
| 199 | Ulsoor Apr 2026 | 0.00 | 0.00 | monthly\_series.csv | yes |
| 200 | Ulsoor May 2026 | 0.73 | 0.73 | monthly\_series.csv | yes |
| 201 | Hebbal Jan 2026 | 0.79 | 0.79 | monthly\_series.csv | yes |
| 202 | Hebbal Mar 2026 | 0.52 | 0.52 | monthly\_series.csv | yes |
| 203 | Hebbal Apr 2026 | 0.16 | 0.16 | monthly\_series.csv | yes |
| 204 | Nayandahalli 12-month S1 water before switch | 0.00 | 0.00 | switches/switch\_events.csv | yes |
| 205 | Nayandahalli 12-month S1 water after switch | 0.91 | 0.91 | switches/switch\_events.csv | yes |
| 206 | Kaggadasapura before | 0.12 | 0.12 | switches/switch\_events.csv | yes |
| 207 | Kaggadasapura after | 0.74 | 0.74 | switches/switch\_events.csv | yes |
| 208 | switch window for the before/after means (months) | 12 | 12 | switches/switch\_events.csv (column s1\_water\_12mo\_before) | yes |
| 209 | independent events detected (agreed) | 5 | 5 | switches/independent\_test.csv | yes |
| 210 | independent test events | 6 | 6 | switches/independent\_test.csv | yes |
| 211 | events detected by method C | 1 | 1 | switches/independent\_test.csv | yes |
| 212 | Abbigere nearest-switch lag (months) | 16 | 16 | switches/independent\_test.csv | yes |
| 213 | documented interventions in the pipeline | 5 | 5 | data/interventions.csv | yes |
| 214 | Bellandur 2017 water (%) | 23 | 23 | landsat\_dry\_season\_yearly.csv | yes |
| 215 | Bellandur 2017 wet green (%) | 69 | 69 | landsat\_dry\_season\_yearly.csv | yes |
| 216 | Bellandur 2017 dry green (%) | 7 | 7 | landsat\_dry\_season\_yearly.csv | yes |
| 217 | Bellandur 2017 bare (%) | 0 | 0 | landsat\_dry\_season\_yearly.csv | yes |
| 218 | Bellandur 2023 water (%) | 16 | 16 | landsat\_dry\_season\_yearly.csv | yes |
| 219 | Bellandur 2023 wet green (%) | 4 | 4 | landsat\_dry\_season\_yearly.csv | yes |
| 220 | Bellandur 2023 dry green (%) | 54 | 54 | landsat\_dry\_season\_yearly.csv | yes |
| 221 | Bellandur 2023 bare (%) | 26 | 26 | landsat\_dry\_season\_yearly.csv | yes |
| 222 | Jakkur 2024 water (%) | 93 | 93 | landsat\_dry\_season\_yearly.csv | yes |
| 223 | open-water lakes (n) | 68 | 68 | classification/final\_class\_counts.csv | yes |
| 224 | open-water class April median S1 water | 0.59 | 0.59 | monthly\_series.csv | yes |
| 225 | open-water class: lowest monthly median | 0.58 | 0.58 | monthly\_series.csv | yes |
| 226 | open-water class: highest monthly median | 0.67 | 0.67 | monthly\_series.csv | yes |
| 227 | weed and low-water monthly medians: lowest | 0.13 | 0.13 | monthly\_series.csv | yes |
| 228 | weed and low-water monthly medians: highest | 0.30 | 0.30 | monthly\_series.csv | yes |
| 229 | JRC lake-months | 4,769 | 4,769 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 230 | JRC valid threshold (%) | 60 | 60 | validation/jrc\_provenance.json | yes |
| 231 | S1 vs JRC r | 0.76 | 0.76 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 232 | S1 - JRC mean difference | +0.146 | +0.146 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 233 | S1 vs JRC MAE | 0.164 | 0.164 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 234 | S1 - JRC, April | +0.19 | +0.19 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 235 | S1 - JRC, May | +0.24 | +0.24 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 236 | Jan-Apr three-way pairs | 2,268 | 2,268 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 237 | S1 vs Landsat r | 0.96 | 0.96 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 238 | S1 - Landsat mean difference | +0.010 | +0.010 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 239 | S1 - JRC, Jan-Apr | +0.131 | +0.131 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 240 | Landsat - JRC, Jan-Apr | +0.122 | +0.122 | validation/jrc\_vs\_s1\_diagnostics.json | yes |
| 241 | Jakkur JRC mean water | 0.475 | 0.475 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 242 | Jakkur S1 mean water | 0.95 | 0.95 | validation/jrc\_vs\_s1\_metrics.json | yes |
| 243 | S2 vs Landsat pairs | 3,670 | 3,670 | validation/dry\_season\_s2\_vs\_landsat\_metrics.json | yes |
| 244 | S2 vs Landsat r | 0.90 | 0.90 | validation/dry\_season\_s2\_vs\_landsat\_metrics.json | yes |
| 245 | S2 - Landsat mean difference | -0.060 | -0.060 | validation/dry\_season\_s2\_vs\_landsat\_metrics.json | yes |
| 246 | S2 vs Landsat MAE | 0.072 | 0.072 | validation/dry\_season\_s2\_vs\_landsat\_metrics.json | yes |
| 247 | Landsat months >= 60 % valid (%) | 98.1 | 98.1 | validation/dry\_season\_s2\_vs\_landsat\_metrics.json | yes |
| 248 | grid resolution (m) | 30 | 30 | data/catchments/data\_provenance.json | yes |
| 249 | grid buffer around the city (km) | 10 | 10 | data/catchments/data\_provenance.json | yes |
| 250 | grid width (cells) | 1,838 | 1,838 | data/catchments/data\_provenance.json | yes |
| 251 | grid height (cells) | 1,808 | 1,808 | data/catchments/data\_provenance.json | yes |
| 252 | OSM waterways burned (km) | 1,139 | 1,139 | data/catchments/data\_provenance.json | yes |
| 253 | burn depth (m) | 5 | 5 | catchments/catchments\_provenance.json | yes |
| 254 | OSM wastewater plants | 134 | 134 | catchments/catchments\_provenance.json | yes |
| 255 | lakes draining directly into Bellandur | 9 | 9 | catchments/catchments\_provenance.json | yes |
| 256 | lakes upstream of Bellandur | 19 | 19 | catchments/catchments\_provenance.json | yes |
| 257 | OSM drain length near unburned stream (%) | 41 | 41 | catchments/catchments\_provenance.json | yes |
| 258 | overlay distance (m) | 60 | 60 | catchments/catchments\_provenance.json | yes |
| 259 | burned run overlay (%) | 63 | 63 | catchments/catchments\_provenance.json | yes |
| 260 | lakes with no downstream lake | 31 | 31 | catchments/catchments\_provenance.json | yes |
| 261 | grid cells draining to no lake (%) | 80 | 80 | catchments/catchments\_provenance.json | yes |
| 262 | tiny-catchment ratio | 5 | 5 | catchments/catchments\_provenance.json | yes |
| 263 | Agara catchment/lake ratio | 2.5 | 2.5 | catchments/catchments\_provenance.json | yes |
| 264 | BEL catchment/lake ratio | 2.8 | 2.8 | catchments/catchments\_provenance.json | yes |
| 265 | Kengeri catchment/lake ratio | 4.7 | 4.7 | catchments/catchments\_provenance.json | yes |
| 266 | KW p, built-up total | 0.49 | 0.49 | catchments/rq5\_kruskal.csv | yes |
| 267 | KW p, built-up incremental | 0.60 | 0.60 | catchments/rq5\_kruskal.csv | yes |
| 268 | rho built-up vs score | 0.11 | 0.11 | catchments/rq5\_spearman.csv | yes |
| 269 | rho built-up CI low | -0.09 | -0.09 | catchments/rq5\_spearman.csv | yes |
| 270 | rho built-up CI high | 0.30 | 0.30 | catchments/rq5\_spearman.csv | yes |
| 271 | KW p, plant distance | 0.036 | 0.036 | catchments/rq5\_kruskal.csv | yes |
| 272 | median km, weed-covered | 0.11 | 0.11 | catchments/rq5\_kruskal.csv | yes |
| 273 | median km, open water | 0.94 | 0.94 | catchments/rq5\_kruskal.csv | yes |
| 274 | median km, low water | 1.11 | 1.11 | catchments/rq5\_kruskal.csv | yes |
| 275 | Holm p, weed vs low water | 0.03 | 0.03 | catchments/rq5\_pairwise.csv | yes |
| 276 | rho plant distance vs score | -0.33 | -0.33 | catchments/rq5\_spearman.csv | yes |
| 277 | rho plant CI low | -0.48 | -0.48 | catchments/rq5\_spearman.csv | yes |
| 278 | rho plant CI high | -0.15 | -0.15 | catchments/rq5\_spearman.csv | yes |
| 279 | block-permutation p | 0.002 | 0.002 | catchments/rq5\_spearman.csv | yes |
| 280 | Moran's I (k = 5) | 0.11 | 0.11 | catchments/rq5\_spearman.csv | yes |
| 281 | Moran's I p | 0.021 | 0.021 | catchments/rq5\_spearman.csv | yes |
| 282 | large plants | 62 | 62 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 283 | large-plant footprint (ha) | 0.5 | 0.5 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 284 | large plant: median km, weed | 0.02 | 0.02 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 285 | large plant: median km, open | 1.78 | 1.78 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 286 | large plant: median km, low | 1.72 | 1.72 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 287 | large plant: KW p | 0.003 | 0.003 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 288 | large plant: rho with score | -0.01 | -0.01 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 289 | large plant: rho CI low | -0.21 | -0.21 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 290 | large plant: rho CI high | 0.18 | 0.18 | catchments/rq5\_posthoc\_large\_plants.csv | yes |
| 291 | median built-up share, total catchment, persistent open water | 0.63 | 0.63 | catchments/rq5\_kruskal.csv | yes |
| 292 | median built-up share, total catchment, weed-covered water | 0.65 | 0.65 | catchments/rq5\_kruskal.csv | yes |
| 293 | median built-up share, total catchment, low water / dry vegetated bed | 0.54 | 0.54 | catchments/rq5\_kruskal.csv | yes |
| 294 | KW p, total catchment | 0.49 | 0.49 | catchments/rq5\_kruskal.csv | yes |
| 295 | median built-up share, incremental catchment, persistent open water | 0.65 | 0.65 | catchments/rq5\_kruskal.csv | yes |
| 296 | median built-up share, incremental catchment, weed-covered water | 0.65 | 0.65 | catchments/rq5\_kruskal.csv | yes |
| 297 | median built-up share, incremental catchment, low water / dry vegetated bed | 0.59 | 0.59 | catchments/rq5\_kruskal.csv | yes |
| 298 | KW p, incremental catchment | 0.60 | 0.60 | catchments/rq5\_kruskal.csv | yes |
| 299 | lake chain links | 86 | 86 | catchments/lake\_chains.csv | yes |
| 300 | CNN parameters | 2,896 | 2,896 | cnn/run\_meta.json | yes |
| 301 | latent dimensions | 4 | 4 | cnn/run\_meta.json | yes |
| 302 | training samples | 710 | 710 | cnn/run\_meta.json | yes |
| 303 | validation samples | 126 | 126 | cnn/run\_meta.json | yes |
| 304 | held-out samples | 199 | 199 | cnn/run\_meta.json | yes |
| 305 | PCA components | 4 | 4 | cnn/reconstruction\_comparison.csv | yes |
| 306 | seeds | 5 | 5 | cnn/run\_meta.json | yes |
| 307 | pass rule: lake ARI | 0.5 | 0.5 | cnn\_posthoc/summary.json | yes |
| 308 | pass rule: water-year ARI | 0.1 | 0.1 | cnn\_posthoc/summary.json | yes |
| 309 | pass rule: stability | 0.6 | 0.6 | cnn\_posthoc/summary.json | yes |
| 310 | CNN held-out MSE (declared) | 0.0165 | 0.0165 | cnn/reconstruction\_comparison.csv | yes |
| 311 | CNN MSE seed SD | 0.0008 | 0.0008 | cnn/reconstruction\_comparison.csv | yes |
| 312 | PCA held-out MSE (declared) | 0.0256 | 0.0256 | cnn/reconstruction\_comparison.csv | yes |
| 313 | CNN rain-channel MSE | 0.0096 | 0.0096 | cnn/reconstruction\_comparison.csv | yes |
| 314 | PCA rain-channel MSE | 0.0346 | 0.0346 | cnn/reconstruction\_comparison.csv | yes |
| 315 | CNN S1-channel MSE | 0.0128 | 0.0128 | cnn/reconstruction\_comparison.csv | yes |
| 316 | PCA S1-channel MSE | 0.0139 | 0.0139 | cnn/reconstruction\_comparison.csv | yes |
| 317 | declared CNN k-means k | 2 | 2 | cnn\_posthoc/comparison.csv | yes |
| 318 | declared ARI with lake identity | -0.002 | -0.002 | cnn\_posthoc/comparison.csv | yes |
| 319 | declared ARI with rule (lake) | 0.03 | 0.03 | cnn\_posthoc/comparison.csv | yes |
| 320 | declared stability | 0.07 | 0.07 | cnn\_posthoc/comparison.csv | yes |
| 321 | declared stability SD | 0.10 | 0.10 | cnn\_posthoc/comparison.csv | yes |
| 322 | declared ARI with water year | 0.18 | 0.18 | cnn\_posthoc/comparison.csv | yes |
| 323 | A: ARI with rule (lake) | 0.78 | 0.78 | cnn\_posthoc/comparison.csv | yes |
| 324 | A: ARI with water year | 0.003 | 0.003 | cnn\_posthoc/comparison.csv | yes |
| 325 | A: stability | 0.84 | 0.84 | cnn\_posthoc/comparison.csv | yes |
| 326 | A: low water lakes with low-water cluster | 40 | 40 | cnn\_posthoc/version\_A/crosstab\_rule\_vs\_kmeans.csv | yes |
| 327 | A: open water lakes with water cluster | 66 | 66 | cnn\_posthoc/version\_A/crosstab\_rule\_vs\_kmeans.csv | yes |
| 328 | A: weed lakes with low water | 6 | 6 | cnn\_posthoc/version\_A/crosstab\_rule\_vs\_kmeans.csv | yes |
| 329 | A: denominators (class sizes) | 42, 68 | 42, 68 | classification/final\_class\_counts.csv | yes |
| 330 | plain k-means lake ARI with rule | 0.75 | 0.75 | classification/run\_meta.json | yes |
| 331 | A: CNN MSE | 0.0094 | 0.0094 | cnn\_posthoc/comparison.csv | yes |
| 332 | A: PCA MSE | 0.0101 | 0.0101 | cnn\_posthoc/comparison.csv | yes |
| 333 | B: lake ARI with rule | 0.015 | 0.015 | cnn\_posthoc/comparison.csv | yes |
| 334 | B: CNN MSE | 0.0589 | 0.0589 | cnn\_posthoc/comparison.csv | yes |
| 335 | B: PCA MSE | 0.1198 | 0.1198 | cnn\_posthoc/comparison.csv | yes |
| 336 | B: ARI with water year | 0.005 | 0.005 | cnn\_posthoc/comparison.csv | yes |
| 337 | B: stability | 0.72 | 0.72 | cnn\_posthoc/comparison.csv | yes |
| 338 | A: cluster count | 2, two | 2 | cnn\_posthoc/comparison.csv | yes |
| 339 | switch detectors | 3 | 3 | switches/method\_validation.csv | yes |
| 340 | non-lakes excluded | 2 | 2 | data/lake\_flags.csv | yes |
| 341 | median km to any OSM plant, persistent open water | 0.94 | 0.94 | catchments/rq5\_kruskal.csv | yes |
| 342 | median km to any OSM plant, weed-covered water | 0.11 | 0.11 | catchments/rq5\_kruskal.csv | yes |
| 343 | median km to any OSM plant, low water / dry vegetated bed | 1.11 | 1.11 | catchments/rq5\_kruskal.csv | yes |
| 344 | figure checks matching | 36 | 36 | figures/verification.csv | yes |
| 345 | figure checks total | 36 | 36 | figures/verification.csv | yes |
| 346 | monthly KSPCB reports in the pipeline | 39 | 39 | data/kspcb/reports.csv | yes |

:::

<!-- AUDIT:END -->

:::
