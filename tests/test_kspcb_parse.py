# run: .venv\Scripts\python.exe -m pytest -q
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from kspcb_parse import (  # noqa: E402
    canonical_column, clean_coordinate, fix_lat_lon, parse_value, sampling_month_number, title_month_year,
    use_class_letter,
)


def test_parse_value_variants() -> None:
    assert parse_value("4.3") == (4.3, "", parse_value("4.3")[2]) and math.isnan(parse_value("4.3")[2])
    v, flag, lim = parse_value("3(BDL)")
    assert math.isnan(v) and flag == "BDL" and lim == 3.0
    v, flag, lim = parse_value("0.5 (BDL)")
    assert flag == "BDL" and lim == 0.5
    v, flag, lim = parse_value(">160000")
    assert math.isnan(v) and flag == ">" and lim == 160000
    assert parse_value("NA")[1] == "NA"
    assert parse_value("4,3")[1].startswith("unparsed")
    assert parse_value("1.1E+09")[0] == 1.1e9
    assert parse_value("m17l0)")[:2] == (170.0, "cleaned:unit-fragment")
    assert parse_value("ml)\n7.8")[:2] == (7.8, "cleaned:unit-fragment")
    assert parse_value("53..12")[1].startswith("unparsed")


def test_coordinates() -> None:
    assert clean_coordinate("12.85 471") == 12.85471
    assert clean_coordinate('"77.6123"') == 77.6123
    assert math.isnan(clean_coordinate("abc"))
    assert fix_lat_lon(77.6, 12.9) == (12.9, 77.6, True)
    assert fix_lat_lon(12.9, 77.6) == (12.9, 77.6, False)


def test_headers_clean_and_garbled() -> None:
    assert canonical_column("BOD\n(mg/L)") == ("bod_mg_l", "regex")
    assert canonical_column("(mBOg/DL)") == ("bod_mg_l", "anagram")
    assert canonical_column("CSTodNe") == ("stn_code", "anagram")
    assert canonical_column("OD2is s(molgv/eLd)") == ("do_mg_l", "anagram")
    assert canonical_column("Ammoni cal-N (mg/L)")[0] == "ammonical_n_mg_l"
    assert canonical_column("Total Kjeldahl Nitrogen (mg/L)")[0] is None
    assert canonical_column("COD (mg/L)")[0] is None


def test_titles_and_months() -> None:
    assert title_month_year("Water Quality Data ... for the Month of October -2025") == (10, 2025)
    assert title_month_year("for the Month of February- 202") == (2, None)
    assert title_month_year("Month of October 2023Phenol") == (10, 2023)
    assert sampling_month_number("Jan-26") == 1
    assert sampling_month_number("12-06-2026") == 6
    assert use_class_letter("D (Propagation of wild life)") == "D"
    assert use_class_letter("") is None
