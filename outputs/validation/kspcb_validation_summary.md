# KSPCB validation: plain-language summary

**Frozen tests (written down before any comparison).** The two hypotheses fixed in
advance did not support the satellite fingerprint as a pollution marker. H1 expected lakes
that keep water through the dry season to have higher ammonical-N and fecal coliform than
lakes with low water or dry, vegetated beds. Across 79 matched lakes (2,375 paired monthly
samples; 68 persistent-water and 27 low-water lake units) the direction was reversed:
median ammonical-N 0.62 vs 0.86 mg/L and fecal coliform 480 vs 1,300 MPN/100 ml (one-sided
Mann-Whitney p = 0.97 and 0.98; Cliff's delta -0.24, 95 % CI -0.51 to 0.02, and -0.28,
-0.54 to -0.01). H2 (the score, now called the dry-season wetness score, against
ammonical-N and BOD) is untestable as specified: KSPCB spans water years 2023-2026, so each
lake has at most 3 overlapping water years with a satellite class, below the score's
5-year minimum.

**Exploratory, post-hoc (after seeing H1; not a test of the frozen hypotheses).** With the
same pairing, a lake's mean dry-season wetness over 2023-2025 showed no monotonic relation
with its KSPCB medians: Spearman rho = 0.02 for ammonical-N, -0.03 for BOD, -0.03 for fecal
coliform and 0.08 for dissolved oxygen (79 lakes; every 95 % CI spans zero; Holm-adjusted
p = 1.00, also after a within-spatial-block permutation). A crude check of the dilution
idea also found nothing: lake area against ammonical-N gave rho = 0.13 (CI -0.10 to 0.36,
Holm p = 0.99), the opposite sign to what dilution would predict, and no other outcome
came close. The reversed H1 contrast therefore reflects how lakes fall into the two class
groups rather than a steady gradient with wetness.

**Interpretation.** The satellite signal identifies a lake's inflow regime (whether it
keeps water or wet vegetation through the dry season, i.e. whether something other than
rain feeds it), not its pollution level. A lake fed by treated wastewater, by a restored
inflow or by raw sewage can look equally "persistent" from space, and KSPCB's monthly grab
samples, which measure what is in the water, do not line up with that regime in this
sample. The fingerprint is useful for mapping which lakes are fed year-round and when that
changes; it should not be read as a water-quality ranking.

Sources: outputs/validation/h1_results.csv, h2_results.csv, robustness_results.csv,
exploratory_quality_results.csv, kspcb_pairing_accounting.csv.
