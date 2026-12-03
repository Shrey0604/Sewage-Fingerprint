"""Match KSPCB lake names to the OSM lakes, with an explicit confidence. Never forces a match.

Confidence levels (see match_lakes):
  high    normalised names identical and unique among OSM lakes, or a fuzzy match
          confirmed by location (KSPCB point within LOCATION_CONFIRM_M of the lake)
  medium  fuzzy name score >= MEDIUM_SCORE, unique best candidate, no location to check
  low     fuzzy score >= LOW_SCORE, or the best two candidates are close (ambiguous);
          listed for manual checking, NOT used until a person confirms it
  none    no candidate, or location contradicts the name (> LOCATION_REJECT_M away)

KSPCB data is used ONLY for validation (CLAUDE.md rule 8): matching uses names and
locations only, never water-quality values.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

import geopandas as gpd
import pandas as pd

# Generic words that differ between sources and carry no identity.
GENERIC_WORDS = {"lake", "lakes", "kere", "keri", "kerey", "tank", "pond", "cheruvu", "the", "of", "amanikere",
                 "katte", "kunte", "kalyani"}
MEDIUM_SCORE = 0.90
LOW_SCORE = 0.75
AMBIGUITY_GAP = 0.05
LOCATION_CONFIRM_M = 500
LOCATION_REJECT_M = 2000


def normalise(name: str) -> str:
    """Casefold, strip accents and punctuation, drop generic words, fold common spelling variants."""
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii").casefold()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    words = [w for w in text.split() if w not in GENERIC_WORDS]
    # Generic suffixes written onto the name ("Dhorekere", "Vengaiyyanakere", "Sankeytank").
    words = [re.sub(r"(?<=[a-z]{4})(kere|keri|lake|tank)$", "", w) for w in words]
    # Kannada-to-English transliteration variants: Bellanduru/Bellandur, Doddakere/Dodda kere.
    words = [re.sub(r"(?<=[a-z]{4})u$", "", w) for w in words]
    return "".join(words).replace("oo", "u").replace("ee", "i").replace("aa", "a")


def score(a: str, b: str) -> float:
    """Similarity of two normalised names in [0, 1]."""
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def match_lakes(kspcb: pd.DataFrame, lakes: gpd.GeoDataFrame) -> pd.DataFrame:
    """One row per KSPCB lake name with best OSM candidate, score, distance and confidence.

    Args:
        kspcb: Unique KSPCB lakes with column kspcb_name and optional lon/lat columns.
        lakes: OSM lakes with lake_id, name and polygon geometry (any CRS; measured in EPSG:32643).
    """
    osm = lakes[lakes["name"].notna()].to_crs(32643).copy()
    osm["norm"] = osm["name"].map(normalise)
    has_xy = {"lon", "lat"}.issubset(kspcb.columns)
    rows = []
    for _, k in kspcb.iterrows():
        norm = normalise(k["kspcb_name"])
        scores = osm.assign(score=osm["norm"].map(lambda n: score(norm, n))).sort_values("score", ascending=False)
        best = scores.iloc[0] if len(scores) else None
        second = float(scores.iloc[1]["score"]) if len(scores) > 1 else 0.0
        exact = scores[scores["norm"] == norm]
        dist = None
        if best is not None and has_xy and pd.notna(k.get("lon")) and pd.notna(k.get("lat")):
            pt = gpd.GeoSeries.from_xy([k["lon"]], [k["lat"]], crs=4326).to_crs(32643).iloc[0]
            dist = float(best.geometry.distance(pt))
        row = {"kspcb_name": k["kspcb_name"], "kspcb_norm": norm,
               "lake_id": None, "osm_name": None, "score": None, "second_score": second,
               "distance_m": dist, "confidence": "none", "reason": ""}
        if best is None or best["score"] < LOW_SCORE:
            row["reason"] = "no candidate above LOW_SCORE"
        elif len(exact) > 1:
            row.update(score=1.0, confidence="low",
                       reason=f"name shared by {len(exact)} OSM lakes: {', '.join(exact['lake_id'])}")
        else:
            row.update(lake_id=best["lake_id"], osm_name=best["name"], score=float(best["score"]))
            if dist is not None and dist > LOCATION_REJECT_M:
                row.update(lake_id=None, osm_name=None, confidence="none",
                           reason=f"location {dist:.0f} m from best name match")
            elif len(exact) == 1 or (dist is not None and dist <= LOCATION_CONFIRM_M):
                row.update(confidence="high", reason="exact normalised name" if len(exact) == 1
                           else f"fuzzy name confirmed by location ({dist:.0f} m)")
            elif best["score"] - second < AMBIGUITY_GAP:
                row.update(confidence="low", reason=f"ambiguous: next candidate scores {second:.2f}")
            elif best["score"] >= MEDIUM_SCORE:
                row.update(confidence="medium", reason="fuzzy name, unique best candidate, no location check")
            else:
                row.update(confidence="low", reason="weak fuzzy name match")
        rows.append(row)
    return pd.DataFrame(rows)
