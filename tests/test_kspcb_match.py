# run: .venv\Scripts\python.exe -m pytest -q
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from kspcb_match import match_lakes, normalise  # noqa: E402

# Three small square "lakes" in EPSG:32643 around Bengaluru.
LAKES = gpd.GeoDataFrame(
    {"lake_id": ["L001", "L006", "L050", "L051"],
     "name": ["Bellandur Lake", "Jakkur Lake", "Hosakere", "Hosakere"]},
    geometry=[Point(785000, 1427000).buffer(300), Point(780000, 1450000).buffer(300),
              Point(770000, 1430000).buffer(100), Point(790000, 1440000).buffer(100)],
    crs=32643,
)


def test_normalise_folds_generic_words_and_spellings() -> None:
    assert normalise("Bellanduru Kere") == normalise("Bellandur Lake")
    assert normalise("  JAKKUR  tank ") == "jakkur"


def test_exact_and_shared_names() -> None:
    out = match_lakes(pd.DataFrame({"kspcb_name": ["Bellanduru Kere", "Hosakere Lake"]}), LAKES).set_index("kspcb_name")
    assert out.loc["Bellanduru Kere", "lake_id"] == "L001"
    assert out.loc["Bellanduru Kere", "confidence"] == "high"
    # Two OSM lakes share the name: never forced, flagged low with no lake_id.
    assert out.loc["Hosakere Lake", "confidence"] == "low"
    assert pd.isna(out.loc["Hosakere Lake", "lake_id"])


def test_location_contradiction_and_no_candidate() -> None:
    far = gpd.GeoSeries([Point(800000, 1400000)], crs=32643).to_crs(4326).iloc[0]
    kspcb = pd.DataFrame({"kspcb_name": ["Jakur Lake", "Unknownpura Lake"], "lon": [far.x, None], "lat": [far.y, None]})
    out = match_lakes(kspcb, LAKES).set_index("kspcb_name")
    assert out.loc["Jakur Lake", "confidence"] == "none"  # name fits Jakkur but location is far away
    assert out.loc["Unknownpura Lake", "confidence"] == "none"
