"""Landsat 8/9 Collection 2 Level 2 helpers shared by steps 02d and 03.

One processing chain for every Landsat number in the project:
  scale factors   SR = DN * 0.0000275 - 0.2 (optical SR_B bands)
  cloud mask      QA_PIXEL bits 0 fill, 1 dilated cloud, 2 cirrus, 3 cloud,
                  4 cloud shadow, 5 snow all 0, and QA_RADSAT == 0
  indices         NDVI = (B5 - B4)/(B5 + B4), MNDWI = (B3 - B6)/(B3 + B6),
                  NDMI = (B5 - B6)/(B5 + B6) per scene
  monthly         per-pixel median of the per-scene indices
  classes         water = MNDWI > 0, green = NDVI > 0.3, water_or_green = either,
                  bare = neither (shares of valid pixels).
                  With an NDMI threshold t, green pixels that are not water split into
                  wet_green (NDMI > t) and dry_green (NDMI <= t), so
                  water + wet_green + dry_green + bare = 1.
Landsat 8 (OLI) and 9 (OLI-2) C2 L2 share band numbers and processing; they are
merged into one collection.
"""
from __future__ import annotations

import ee

L8_ID = "LANDSAT/LC08/C02/T1_L2"
L9_ID = "LANDSAT/LC09/C02/T1_L2"
LANDSAT_SCALE_M = 30
SR_MULT, SR_ADD = 0.0000275, -0.2
QA_MASK_BITS = (0, 1, 2, 3, 4, 5)  # fill, dilated cloud, cirrus, cloud, cloud shadow, snow
MNDWI_WATER_MIN = 0.0
NDVI_GREEN_MIN = 0.3
MIN_VALID_FRAC = 0.6
FRACTION_BANDS = ["ndvi", "water", "green", "water_or_green", "bare"]
WETNESS_BANDS = ["ndmi", "wet_green", "dry_green"]


def fraction_bands(with_wetness: bool) -> list[str]:
    """Names of the class bands produced by class_bands()."""
    return FRACTION_BANDS + (WETNESS_BANDS if with_wetness else [])


def qa_clear(img: ee.Image) -> ee.Image:
    """1 where no QA_PIXEL mask bit is set and no band is saturated."""
    bad = sum(1 << b for b in QA_MASK_BITS)
    return img.select("QA_PIXEL").bitwiseAnd(bad).eq(0).And(img.select("QA_RADSAT").eq(0))


def scaled(img: ee.Image) -> ee.Image:
    """Optical SR bands with the Collection 2 Level 2 scale factors applied."""
    return img.addBands(img.select("SR_B.").multiply(SR_MULT).add(SR_ADD), None, True)


def landsat_collection(region: ee.Geometry, ids: tuple[str, ...] = (L8_ID, L9_ID)) -> ee.ImageCollection:
    """Cloud-masked per-scene NDVI and MNDWI from the given Landsat C2 L2 collections."""
    def prep(img):
        sr = scaled(img).updateMask(qa_clear(img))
        idx = (sr.normalizedDifference(["SR_B5", "SR_B4"]).rename("ndvi")
               .addBands(sr.normalizedDifference(["SR_B3", "SR_B6"]).rename("mndwi"))
               .addBands(sr.normalizedDifference(["SR_B5", "SR_B6"]).rename("ndmi")))
        return idx.copyProperties(img, ["system:time_start", "SPACECRAFT_ID"])

    merged = ee.ImageCollection(ids[0])
    for other in ids[1:]:
        merged = merged.merge(ee.ImageCollection(other))
    return merged.filterBounds(region).map(prep)


def class_bands(ndvi: ee.Image, mndwi: ee.Image, ndmi: ee.Image | None = None,
                ndmi_threshold: float | None = None) -> ee.Image:
    """Class bands from (median) indices; adds ndmi, wet_green, dry_green when NDMI and t are given."""
    water = mndwi.gt(MNDWI_WATER_MIN)
    green = ndvi.gt(NDVI_GREEN_MIN)
    either = water.Or(green)
    out = (ndvi.rename("ndvi").addBands(water.rename("water")).addBands(green.rename("green"))
           .addBands(either.rename("water_or_green")).addBands(either.Not().rename("bare")))
    if ndmi is None or ndmi_threshold is None:
        return out
    veg = green.And(water.Not())
    return (out.addBands(ndmi.rename("ndmi"))
            .addBands(veg.And(ndmi.gt(ndmi_threshold)).rename("wet_green"))
            .addBands(veg.And(ndmi.lte(ndmi_threshold)).rename("dry_green")))


def month_fractions(col: ee.ImageCollection, start: ee.Date, ndmi_threshold: float | None = None) -> ee.Image:
    """Monthly class bands plus valid flag and valid-observation count; n_scenes as a property."""
    month = col.filterDate(start, start.advance(1, "month"))
    med = month.median()
    names = fraction_bands(ndmi_threshold is not None)
    built = class_bands(med.select("ndvi"), med.select("mndwi"), med.select("ndmi"), ndmi_threshold).addBands(
        ee.Image(1).updateMask(med.select("ndvi").mask()).unmask(0).rename("valid")
    ).addBands(month.select("ndvi").count().unmask(0).rename("n_valid_obs"))
    empty = (ee.Image.constant([0] * len(names)).rename(names)
             .updateMask(ee.Image(0))
             .addBands(ee.Image.constant([0, 0]).rename(["valid", "n_valid_obs"])))
    return ee.Image(ee.Algorithms.If(month.size().gt(0), built, empty)).set("n_scenes", month.size())
