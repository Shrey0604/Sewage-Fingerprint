// Typed loaders for web/public/data (built by scripts/12_build_web_data.py).
import { asset } from "./asset";

export type ClassName = "persistent open water" | "weed-covered water" | "low water / dry vegetated bed";
export type Confidence = "high" | "moderate" | "low";

export interface LakeProps {
  id: string; name: string; osm_name: string | null; area_ha: number; ref: string | null; label: string | null;
  excluded: boolean; excluded_reason?: string;
  final_class: ClassName | null; confidence: Confidence | null;
  current_class: ClassName | null; current_confidence: string;
  n_switches: number; n_class_switches: number;
  ls_water: number | null; ls_wet_green: number | null; ls_dry_green: number | null; ls_bare: number | null;
  s1_dry_water: number | null; s1_wet_water: number | null;
  score: number | null; score_lo: number | null; score_hi: number | null; score_rank: number | null;
  score_n_years: number | null; rain_slope_per_100mm: number | null;
  downstream: string | null; n_upstream_direct: number | null; n_upstream_total: number | null;
  catchment_total_km2: number | null; built_share_total: number | null; tiny_catchment: boolean | null;
  nearest_large_plant: string | null; nearest_large_plant_name: string | null; nearest_large_plant_km: number | null;
  kspcb: boolean; cnn_type: string | null;
}
export interface LakeFeature { type: "Feature"; properties: LakeProps; geometry: GeoJSON.Polygon | GeoJSON.MultiPolygon; }
export interface FC<P = Record<string, unknown>> { type: "FeatureCollection"; features: { type: "Feature"; properties: P; geometry: GeoJSON.Geometry }[]; }

export interface Series { months: string[]; lakes: Record<string, { s1: (number | null)[]; rain: (number | null)[]; s2: (number | null)[]; ndvi: (number | null)[]; iv: number[] }>; }
export interface Period { start: string; end: string; class: ClassName | null; confidence: string | null; mean_s1_water: number | null; intervention: boolean; }
export interface SwitchEvent { date: string; from: ClassName | null; to: ClassName | null; class_changed: boolean; methods: string; dates_by_method: string; s1_12mo_before: number | null; s1_12mo_after: number | null; documented_within_3mo: boolean; }
export interface Periods { s1_12mo_note: string; lakes: Record<string, { current_class: ClassName | null; periods: Period[]; events: SwitchEvent[] }>; }
export interface LandsatYear { year: number; water: number | null; wet_green: number | null; dry_green: number | null; bare: number | null; ok_months: number; usable: boolean; intervention: boolean; }
export interface Landsat { caveat: string; lakes: Record<string, LandsatYear[]>; }
export interface Intervention { lake_id: string; lake_name: string; start: string; end: string | null; type: string; urls: string[]; end_source: string | null; }
export interface DocEvent { lake_id: string | null; lake_name: string; event: string; date: string; precision: string; urls: string[]; date_note: string | null; detected: boolean | null; lag_months: number | null; window_months: number | null; }
export interface Events { interventions: Intervention[]; documented_events: DocEvent[]; independent_test_setting: string; }
export interface KspcbLake {
  lake_name: string; match_confidence: string; stations: string; n_stations: number; n_samples: number;
  first_month: string; last_month: string; n_months: number;
  median_bod_mg_l: number | null; median_bod_note: string | null;
  median_fecal_coliform_mpn_100ml: number | null; median_fecal_coliform_note: string | null;
  median_ammonical_n_mg_l: number | null; median_ammonical_n_note: string | null; pct_class_e: number | null;
}
export interface Kspcb { label: string; note: string; lakes: Record<string, KspcbLake>; }
export interface Embedding { caveat: string; description: string; lakes: Record<string, { x: number; y: number; cnn_type: string; n_years: number; similar_lakes: string[] }>; }
export interface Stat<T = unknown> { value: T; source: string; note?: string }
export type Stats = Record<string, Stat<any>>;

export class DataError extends Error {
  constructor(public file: string, public detail: string) { super(`${file}: ${detail}`); }
}

const cache = new Map<string, Promise<unknown>>();
export function load<T>(file: string): Promise<T> {
  if (!cache.has(file)) {
    const p = fetch(asset(`/data/${file}`)).then(async (r) => {
      if (!r.ok) throw new DataError(file, `HTTP ${r.status}`);
      try { return await r.json(); } catch { throw new DataError(file, "file is not valid JSON"); }
    });
    p.catch(() => cache.delete(file));
    cache.set(file, p);
  }
  return cache.get(file) as Promise<T>;
}
