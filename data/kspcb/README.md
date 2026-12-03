# KSPCB lake water-quality reports (manual download)

Source: OpenCity, "Bengaluru Lake Monthly Water Quality Reports"
https://data.opencity.in/dataset/bengaluru-lake-monthly-water-quality-reports

The site sits behind a Cloudflare browser check, so scripts cannot download it
(HTTP 403 on 2026-12-03 for both the dataset page and the CKAN API).

## What to do

1. Open the dataset page above in a normal browser.
2. Download **every** resource listed on the page (each monthly report, whatever
   its format: PDF, XLSX or CSV). Keep the original file names.
3. Put all files in `data/kspcb/raw/` (this folder's `raw/` subfolder).
4. Also save the dataset page itself (Ctrl+S, "Webpage, HTML only") as
   `data/kspcb/raw/_dataset_page.html`, so the resource list and dates are on record.

Then tell Claude the files are there; the parser is written to the real format.

## Use rule

KSPCB data is used ONLY for validation (CLAUDE.md rule 8): never to choose
thresholds, features, clusters or labels.
