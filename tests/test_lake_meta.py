# run: .venv\Scripts\python.exe -m pytest -q
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pytest  # noqa: E402

from lake_meta import _match_names, add_flags, water_year  # noqa: E402


def test_match_names_ignores_duplicates_of_unlisted_lakes() -> None:
    lakes = pd.DataFrame({"lake_id": ["L1", "L2", "L3"], "name": ["Jakkur Lake", "Hosakere", "Hosakere"]})
    out = _match_names(pd.DataFrame({"lake_name": ["Jakkur Lake"]}), lakes, "t")
    assert out["lake_id"].tolist() == ["L1"]
    with pytest.raises(ValueError):
        _match_names(pd.DataFrame({"lake_name": ["Hosakere"]}), lakes, "t")


def test_water_year_boundaries() -> None:
    months = pd.Series(["2019-05", "2019-06", "2020-01", "2020-05", "2020-06"])
    assert water_year(months).tolist() == [2018, 2019, 2019, 2019, 2020]


def _iv(start: str, end: str | None) -> pd.DataFrame:
    return pd.DataFrame({"lake_id": ["L1"], "start": [pd.Timestamp(start)],
                         "end": [pd.Timestamp(end) if end else pd.NaT]})


def test_open_ended_intervention_flags_overlapping_water_years() -> None:
    series = pd.DataFrame({"lake_id": ["L1"] * 4 + ["L2"],
                           "month": ["2019-05", "2019-06", "2020-01", "2024-03", "2020-01"]})
    out = add_flags(series, _iv("2020-01-01", None), ("2017-01", "2026-10"))
    # WY2018 (Jun 2018-May 2019) is before the start; WY2019 contains Jan 2020.
    assert out["intervention_wy"].tolist() == [False, True, True, True, False]
    assert out["intervention_month"].tolist() == [False, False, True, True, False]


def test_closed_intervention_and_completeness() -> None:
    series = pd.DataFrame({"lake_id": ["L1"] * 3, "month": ["2017-02", "2021-07", "2026-08"]})
    out = add_flags(series, _iv("2020-01-01", "2021-03-31"), ("2017-01", "2026-10"))
    assert out["intervention_wy"].tolist() == [False, False, False]
    # WY2016 starts before the window; WY2026 ends after it.
    assert out["wy_complete"].tolist() == [False, True, False]
