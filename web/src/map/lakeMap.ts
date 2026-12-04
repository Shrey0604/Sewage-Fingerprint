// Imperative MapLibre engine shared by the explorer and the story (React owns the UI, this owns the map).
import * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification, LngLatBoundsLike } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import type { FC, LakeFeature, LakeProps } from "../lib/data";
import { CLASSES, CLASS_LABEL, SCORE_BREAKS, cssVar, isProjector, reducedMotion } from "../lib/theme";
import { esc } from "../lib/format";
import { asset } from "../lib/asset";

maplibregl.setWorkerUrl(workerUrl);

export type ColorBy = "class" | "current" | "score";
export type Overlay = "catchments" | "chains" | "plants" | "stations";
export interface Camera { center: [number, number]; zoom: number; pitch?: number; bearing?: number }
interface SatTiles { tiles: { url: string; minzoom: number; maxzoom: number; tileSize: number; bounds: [number, number, number, number]; count: number } }
interface BasemapInfo { satellite_regional?: SatTiles; satellite_tiles?: SatTiles; satellite?: { quadrants: { file: string; coordinates: [number, number][] }[] }; terrain?: { zooms: [number, number]; tiles: number; bounds?: [number, number, number, number] } }

const TOK: Record<string, string> = { "persistent open water": "open-water", "weed-covered water": "weed-covered", "low water / dry vegetated bed": "low-water" };
export const CITY_VIEW: Camera = { center: [77.615, 12.975], zoom: 10.55, pitch: 0, bearing: 0 };

export function bboxOf(geom: GeoJSON.Geometry): [number, number, number, number] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const walk = (c: any) => {
    if (typeof c[0] === "number") { x0 = Math.min(x0, c[0]); y0 = Math.min(y0, c[1]); x1 = Math.max(x1, c[0]); y1 = Math.max(y1, c[1]); }
    else c.forEach(walk);
  };
  walk((geom as any).coordinates);
  return [x0, y0, x1, y1];
}
export function centroid(geom: GeoJSON.Polygon | GeoJSON.MultiPolygon): [number, number] {
  const rings: number[][][] = geom.type === "Polygon" ? [geom.coordinates[0]] : geom.coordinates.map((p: number[][][]) => p[0]);
  let best: number[][] = rings[0], bestA = 0;
  for (const r of rings) {
    let a = 0;
    for (let i = 0; i < r.length - 1; i++) a += r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1];
    if (Math.abs(a) > bestA) { bestA = Math.abs(a); best = r; }
  }
  let cx = 0, cy = 0, A = 0;
  for (let i = 0; i < best.length - 1; i++) {
    const f = best[i][0] * best[i + 1][1] - best[i + 1][0] * best[i][1];
    cx += (best[i][0] + best[i + 1][0]) * f; cy += (best[i][1] + best[i + 1][1]) * f; A += f;
  }
  return A === 0 ? [best[0][0], best[0][1]] : [cx / (3 * A), cy / (3 * A)];
}

function colorExpr(by: ColorBy): ExpressionSpecification {
  const nd = cssVar("no-data");
  if (by === "score") {
    return ["case", ["==", ["get", "score"], null], nd,
      ["step", ["get", "score"], cssVar("water-1"), SCORE_BREAKS[0], cssVar("water-2"), SCORE_BREAKS[1], cssVar("water-3"),
        SCORE_BREAKS[2], cssVar("water-4"), SCORE_BREAKS[3], cssVar("water-5")]] as ExpressionSpecification;
  }
  const clsKey = by === "class" ? "final_class" : "current_class";
  const confKey = by === "class" ? "confidence" : "current_confidence";
  const m: any[] = ["match", ["concat", ["coalesce", ["get", clsKey], "x"], "|", ["coalesce", ["get", confKey], "x"]]];
  for (const c of CLASSES) {
    m.push(`${c}|high`, cssVar(TOK[c]), `${c}|moderate`, cssVar(`${TOK[c]}-moderate`), `${c}|low`, cssVar(`${TOK[c]}-low`));
  }
  // current class carried from the last period with a dry season: solid colour
  if (by === "current") for (const c of CLASSES) m.push(`${c}|no dry season in period`, cssVar(TOK[c]));
  m.push(nd);
  return m as ExpressionSpecification;
}

/** lite: phones and touch screens. Caps pixel density and skips the always-on hillshade so scrolling stays smooth.
 *  cooperative: one finger scrolls the page, two fingers move the map (for maps inside a scrolling page). */
/** context: draw the dimmed regional imagery around the city (explorer). The story leaves it off so the city
 *  floats on the page background. */
export interface LakeMapOptions { interactive?: boolean; onSelect?: (id: string | null) => void; initial?: Camera; lite?: boolean; cooperative?: boolean; context?: boolean }
export const prefersLite = () => window.matchMedia("(max-width: 767px), (pointer: coarse)").matches;

export class LakeMap {
  map: maplibregl.Map;
  ready: Promise<void>;
  private by: ColorBy = "class";
  private byId = new Map<string, LakeFeature>();
  private hoverId: string | null = null;
  private tipEl: HTMLDivElement;
  private overlayData = new Map<Overlay, FC>();
  private emphasis: string[] | null = null;
  private orbitRaf = 0;
  hasTerrain = false;
  is3D = false;

  constructor(container: HTMLElement, lakes: LakeFeature[], city: FC, private o: LakeMapOptions = {}) {
    lakes.forEach((f) => this.byId.set(f.properties.id, f));
    const cam = o.initial ?? CITY_VIEW;
    this.map = new maplibregl.Map({
      container, center: cam.center, zoom: cam.zoom, pitch: cam.pitch ?? 0, bearing: cam.bearing ?? 0,
      attributionControl: false, maxPitch: 70, maxZoom: 16.5, minZoom: 8.3, interactive: o.interactive !== false,
      fadeDuration: o.lite ? 0 : 150, canvasContextAttributes: { antialias: !o.lite },
      pixelRatio: Math.min(window.devicePixelRatio || 1, o.lite ? 1.5 : 2),
      cooperativeGestures: o.cooperative || undefined,
      maxBounds: [[76.9, 12.3], [78.35, 13.67]],
      style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#11100e" } }] },
    } as maplibregl.MapOptions);
    if (o.interactive !== false) {
      this.map.addControl(new maplibregl.ScaleControl({ unit: "metric", maxWidth: 110 }), "bottom-left");
      this.map.touchZoomRotate.disableRotation();
    }
    this.tipEl = document.createElement("div");
    this.tipEl.className = "tooltip";
    document.body.appendChild(this.tipEl);

    const points: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: lakes.filter((f) => f.properties.area_ha < 40).map((f) => ({ type: "Feature", properties: f.properties as any, geometry: { type: "Point", coordinates: centroid(f.geometry) } })),
    };

    this.ready = new Promise((resolve) => {
      this.map.on("load", async () => {
        await this.addBasemap();
        const m = this.map;
        m.addSource("city", { type: "geojson", data: city as any });
        m.addSource("lakes", { type: "geojson", data: { type: "FeatureCollection", features: lakes as any }, promoteId: "id" });
        m.addSource("lake-pts", { type: "geojson", data: points, promoteId: "id" });
        m.addLayer({ id: "city-line", type: "line", source: "city", paint: { "line-color": "#f2efe8", "line-opacity": 0.55, "line-width": 1, "line-dasharray": [3, 2] } });
        m.addLayer({ id: "lakes-fill", type: "fill", source: "lakes", paint: { "fill-color": colorExpr("class"), "fill-opacity": 0.86 } });
        m.addLayer({ id: "lakes-line", type: "line", source: "lakes", paint: { "line-color": "#f2efe8", "line-opacity": 0.5, "line-width": 0.7 } });
        m.addLayer({ id: "lakes-excl", type: "line", source: "lakes", filter: ["==", ["get", "excluded"], true], paint: { "line-color": "#f2efe8", "line-width": 1, "line-dasharray": [2, 1.5] } });
        m.addLayer({ id: "lake-dots", type: "circle", source: "lake-pts", maxzoom: 12.2, paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 2.6, 12, 4.5], "circle-color": colorExpr("class"), "circle-stroke-color": "#f2efe8", "circle-stroke-opacity": 0.75, "circle-stroke-width": 0.8 } });
        m.addLayer({ id: "lakes-hover", type: "line", source: "lakes", filter: ["==", ["get", "id"], ""], paint: { "line-color": "#ffffff", "line-width": 1.6 } });
        m.addLayer({ id: "lakes-sel-halo", type: "line", source: "lakes", filter: ["==", ["get", "id"], ""], paint: { "line-color": "#000000", "line-opacity": 0.45, "line-width": 6, "line-blur": 2 } });
        m.addLayer({ id: "lakes-sel", type: "line", source: "lakes", filter: ["==", ["get", "id"], ""], paint: { "line-color": "#ffffff", "line-width": 2.6 } });
        m.addLayer({ id: "dots-sel", type: "circle", source: "lake-pts", maxzoom: 12.2, filter: ["==", ["get", "id"], ""], paint: { "circle-radius": 8, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#ffffff", "circle-stroke-width": 2.2 } });
        this.addIcons();
        if (o.interactive !== false) this.bindEvents();
        this.applyWidths();
        resolve();
      });
    });
  }

  // ------------------------------------------------------------ basemap: self-hosted Sentinel-2 mosaic + GLO-30 terrain
  private async addBasemap() {
    const m = this.map;
    let info: BasemapInfo | null = null;
    try { const r = await fetch(asset("/basemap/basemap.json")); if (r.ok) info = await r.json(); } catch { /* fallback below */ }
    if (info?.terrain && info.terrain.tiles > 0) {
      const dem = { type: "raster-dem" as const, tiles: [asset("/basemap/terrain/{z}/{x}/{y}.png")], tileSize: 256, encoding: "mapbox" as const, minzoom: info.terrain.zooms[0], maxzoom: info.terrain.zooms[1], bounds: info.terrain.bounds };
      m.addSource("dem", dem);
      m.addSource("dem-hs", dem);
      this.hasTerrain = true;
    }
    // regional context: lower resolution, dimmed and desaturated so Bengaluru stays the focus
    const rt = info?.satellite_regional?.tiles;
    if (rt && rt.count > 0 && this.o.context !== false) {
      m.addSource("s2wide", { type: "raster", tiles: [asset(rt.url)], tileSize: rt.tileSize, minzoom: rt.minzoom, maxzoom: rt.maxzoom, bounds: rt.bounds });
      m.addLayer({ id: "s2wide", type: "raster", source: "s2wide", paint: { "raster-brightness-max": 0.5, "raster-saturation": -0.45, "raster-contrast": -0.05, "raster-fade-duration": 0, "raster-resampling": "linear" } });
    }
    const st = info?.satellite_tiles?.tiles;
    if (st && st.count > 0) {
      m.addSource("s2", { type: "raster", tiles: [asset(st.url)], tileSize: st.tileSize, minzoom: st.minzoom, maxzoom: st.maxzoom, bounds: st.bounds });
      m.addLayer({ id: "s2", type: "raster", source: "s2", paint: { "raster-brightness-max": 0.8, "raster-saturation": -0.1, "raster-contrast": 0.05, "raster-fade-duration": 120, "raster-resampling": "linear" } });
    }
    for (const q of st && st.count > 0 ? [] : info?.satellite?.quadrants ?? []) {
      const id = `s2-${q.file}`;
      m.addSource(id, { type: "image", url: asset(`/basemap/${q.file}`), coordinates: q.coordinates as any });
      m.addLayer({ id, type: "raster", source: id, paint: { "raster-brightness-max": 0.78, "raster-saturation": -0.12, "raster-contrast": 0.06, "raster-fade-duration": 0, "raster-resampling": "linear" } });
    }
    if (this.hasTerrain && !this.o.lite && this.o.context !== false) {
      m.addLayer({ id: "hillshade", type: "hillshade", source: "dem-hs", paint: { "hillshade-exaggeration": 0.28, "hillshade-shadow-color": "#000000", "hillshade-highlight-color": "#ffffff", "hillshade-accent-color": "#000000" } });
    }
    // vignette-free dim layer so lakes stay the brightest thing
    m.addLayer({ id: "dim", type: "background", paint: { "background-color": "#000000", "background-opacity": info?.satellite || info?.satellite_tiles ? 0.12 : 0 } });
  }

  private addIcons() {
    const dpr = 2;
    const mk = (w: number, h: number, draw: (c: CanvasRenderingContext2D) => void) => {
      const cv = document.createElement("canvas"); cv.width = w * dpr; cv.height = h * dpr;
      const c = cv.getContext("2d")!; c.scale(dpr, dpr); draw(c);
      return { width: w * dpr, height: h * dpr, data: new Uint8Array(c.getImageData(0, 0, w * dpr, h * dpr).data.buffer) };
    };
    const arrow = mk(12, 12, (c) => { c.strokeStyle = "#ffffff"; c.lineWidth = 1.8; c.lineCap = "round"; c.lineJoin = "round"; c.beginPath(); c.moveTo(3, 2); c.lineTo(8.5, 6); c.lineTo(3, 10); c.stroke(); });
    const square = mk(12, 12, (c) => { c.fillStyle = "#11100e"; c.fillRect(0, 0, 12, 12); c.fillStyle = "#ffffff"; c.fillRect(2, 2, 8, 8); });
    for (const [id, img] of [["arrow", arrow], ["plant", square]] as const) {
      if (this.map.hasImage(id)) this.map.removeImage(id);
      this.map.addImage(id, img, { pixelRatio: dpr });
    }
  }

  private bindEvents() {
    const layers = ["lakes-fill", "lake-dots"];
    for (const l of layers) {
      this.map.on("mousemove", l, (e: maplibregl.MapLayerMouseEvent) => {
        const f = e.features?.[0]; if (!f) return;
        const p = this.byId.get(String(f.properties.id))?.properties; if (!p) return;
        this.map.getCanvas().style.cursor = "pointer";
        if (this.hoverId !== p.id) { this.hoverId = p.id; this.map.setFilter("lakes-hover", ["==", ["get", "id"], p.id]); }
        this.showTip(lakeTip(p, this.by), e.originalEvent.clientX, e.originalEvent.clientY);
      });
      this.map.on("mouseleave", l, () => {
        this.map.getCanvas().style.cursor = ""; this.hoverId = null; this.map.setFilter("lakes-hover", ["==", ["get", "id"], ""]); this.hideTip();
      });
    }
    this.map.on("click", (e: maplibregl.MapMouseEvent) => {
      const pts = this.map.queryRenderedFeatures(e.point, { layers: ["plants", "stations"].filter((l) => this.map.getLayer(l)) });
      if (pts.length) { this.popup(pts[0], e.lngLat); return; }
      const hits = this.map.queryRenderedFeatures([[e.point.x - 3, e.point.y - 3], [e.point.x + 3, e.point.y + 3]], { layers: layers.filter((l) => this.map.getLayer(l)) });
      this.o.onSelect?.(hits.length ? String(hits[0].properties.id) : null);
    });
    for (const l of ["plants", "stations"]) {
      this.map.on("mouseenter", l, () => { this.map.getCanvas().style.cursor = "pointer"; });
      this.map.on("mouseleave", l, () => { this.map.getCanvas().style.cursor = ""; });
    }
  }

  private popup(f: maplibregl.MapGeoJSONFeature, at: maplibregl.LngLat) {
    const p = f.properties as any;
    let html = "";
    if (f.layer.id === "plants") {
      html = `<h4>${esc(p.name ?? "Unnamed treatment plant")}</h4>${p.operator ? `${esc(p.operator)}<br>` : ""}OSM footprint ${esc(p.footprint_ha)} ha<br><span style="color:var(--ink-secondary)">Large-plant subset, post-hoc</span>`;
    } else {
      const lake = p.lake_id ? this.byId.get(p.lake_id)?.properties.name : null;
      html = `<h4>${esc(p.name)}</h4>${p.code ? `${esc(p.code)}<br>` : ""}Measured by KSPCB, ${esc(p.n_months)} monthly reports<br>${p.used ? `Matched to ${esc(lake)} (${esc(p.match)} confidence)` : `Not used for validation (match: ${esc(p.match)})`}`;
    }
    new maplibregl.Popup({ maxWidth: "18rem", closeButton: true, offset: 10 }).setLngLat(at).setHTML(html).addTo(this.map);
  }

  private showTip(html: string, x: number, y: number) {
    this.tipEl.innerHTML = html;
    const w = this.tipEl.offsetWidth, hh = this.tipEl.offsetHeight;
    this.tipEl.style.left = `${Math.min(window.innerWidth - w - 8, x + 14)}px`;
    this.tipEl.style.top = `${y - hh - 12 < 8 ? y + 16 : y - hh - 12}px`;
    this.tipEl.classList.add("on");
  }
  private hideTip() { this.tipEl.classList.remove("on"); }

  // ------------------------------------------------------------ styling state
  setColorBy(by: ColorBy) {
    this.by = by;
    this.map.setPaintProperty("lakes-fill", "fill-color", colorExpr(by));
    this.map.setPaintProperty("lake-dots", "circle-color", colorExpr(by));
  }

  /** Show only lakes whose displayed class is in `visible` ("excluded" = the two non-lakes). */
  setFilter(visible: Set<string>, by: ColorBy) {
    const key = by === "current" ? "current_class" : "final_class";
    const f: ExpressionSpecification = ["any",
      ["all", ["==", ["get", "excluded"], true], visible.has("excluded")],
      ["all", ["==", ["get", "excluded"], false], ["in", ["coalesce", ["get", key], "none"], ["literal", [...visible, ...(by === "current" && CLASSES.every((c) => visible.has(c)) ? ["none"] : [])]]]],
    ] as ExpressionSpecification;
    for (const l of ["lakes-fill", "lakes-line", "lake-dots"]) this.map.setFilter(l, f);
  }

  /** Story: keep `ids` (or lakes of `classes`) bright and fade the rest. null = all bright. */
  setEmphasis(ids: string[] | null) {
    this.emphasis = ids;
    const on = ids === null;
    const inSet: ExpressionSpecification = ["in", ["get", "id"], ["literal", ids ?? []]];
    this.map.setPaintProperty("lakes-fill", "fill-opacity", on ? 0.86 : ["case", inSet, 0.92, 0.16] as any);
    this.map.setPaintProperty("lakes-line", "line-opacity", on ? 0.5 : ["case", inSet, 0.8, 0.12] as any);
    this.map.setPaintProperty("lake-dots", "circle-opacity", on ? 1 : ["case", inSet, 1, 0.18] as any);
    this.map.setPaintProperty("lake-dots", "circle-stroke-opacity", on ? 0.75 : ["case", inSet, 0.9, 0.1] as any);
  }
  getEmphasis() { return this.emphasis; }

  setSelected(id: string | null) {
    const f: ExpressionSpecification = ["==", ["get", "id"], id ?? ""];
    for (const l of ["lakes-sel", "lakes-sel-halo", "dots-sel"]) this.map.setFilter(l, f);
  }

  // ------------------------------------------------------------ camera + 3D
  set3D(on: boolean, exaggeration = 2.4) {
    this.is3D = on;
    if (this.hasTerrain) this.map.setTerrain(on ? { source: "dem", exaggeration } : null);
    this.map.easeTo({ pitch: on ? 58 : 0, bearing: on ? -18 : 0, duration: reducedMotion() ? 0 : 900 });
  }

  fly(c: Camera, opts: { duration?: number; terrain?: number | null; padLeft?: number; padTop?: number } = {}) {
    if (opts.terrain !== undefined && this.hasTerrain) {
      this.map.setTerrain(opts.terrain ? { source: "dem", exaggeration: opts.terrain } : null);
      this.is3D = !!opts.terrain;
    }
    const d = reducedMotion() ? 0 : opts.duration ?? 1800;
    this.map.flyTo({ center: c.center, zoom: c.zoom, pitch: c.pitch ?? 0, bearing: c.bearing ?? 0, duration: d, curve: 1.3, essential: false,
      padding: { left: opts.padLeft ?? 0, right: 0, top: opts.padTop ?? 0, bottom: 0 } });
  }

  zoomTo(id: string, pad: { left?: number; right?: number; bottom?: number } = {}) {
    const f = this.byId.get(id); if (!f) return;
    const b = bboxOf(f.geometry);
    const span = Math.max(b[2] - b[0], b[3] - b[1]);
    const g = 0.01 + span * 0.7;
    this.map.fitBounds([[b[0] - g, b[1] - g], [b[2] + g, b[3] + g]] as LngLatBoundsLike, {
      padding: { top: 90, bottom: 40 + (pad.bottom ?? 0), left: 40 + (pad.left ?? 0), right: 40 + (pad.right ?? 0) },
      maxZoom: 14.2, pitch: this.is3D ? 55 : 0, bearing: this.is3D ? -18 : 0, duration: reducedMotion() ? 0 : 1100,
    });
  }

  resetView(pad: { left?: number; right?: number } = {}) {
    this.map.flyTo({ ...CITY_VIEW, pitch: this.is3D ? 50 : 0, bearing: this.is3D ? -15 : 0, padding: { left: pad.left ?? 0, right: pad.right ?? 0, top: 60, bottom: 0 }, duration: reducedMotion() ? 0 : 1200 });
  }

  /** Slow turntable for the story hero; stops on reduced motion. */
  orbit(on: boolean) {
    cancelAnimationFrame(this.orbitRaf);
    if (!on || reducedMotion()) return;
    let last = performance.now();
    const step = (t: number) => {
      const dt = t - last; last = t;
      if (!this.map.isMoving()) this.map.setBearing(this.map.getBearing() + dt * 0.0035);
      this.orbitRaf = requestAnimationFrame(step);
    };
    this.orbitRaf = requestAnimationFrame(step);
  }

  // ------------------------------------------------------------ overlays
  setOverlay(name: Overlay, on: boolean, data?: FC) {
    if (data) this.overlayData.set(name, data);
    const d = this.overlayData.get(name);
    if (!this.map.getSource(name) && d) {
      this.map.addSource(name, { type: "geojson", data: d as any });
      const before = "lakes-hover";
      if (name === "catchments") {
        this.map.addLayer({ id: "catchments", type: "line", source: name, paint: { "line-color": "#ffffff", "line-width": 0.8, "line-opacity": 0.42 } }, "lakes-fill");
      } else if (name === "chains") {
        this.map.addLayer({ id: "chains-halo", type: "line", source: name, layout: { "line-cap": "round" }, paint: { "line-color": "#000000", "line-width": 3.2, "line-opacity": 0.35, "line-blur": 1 } }, before);
        this.map.addLayer({ id: "chains", type: "line", source: name, layout: { "line-cap": "round" }, paint: { "line-color": "#ffffff", "line-width": 1.3, "line-opacity": 0.9 } }, before);
        this.map.addLayer({ id: "chains-arrows", type: "symbol", source: name, layout: { "symbol-placement": "line", "symbol-spacing": 64, "icon-image": "arrow", "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true } }, before);
      } else if (name === "plants") {
        this.map.addLayer({ id: "plants", type: "symbol", source: name, layout: { "icon-image": "plant", "icon-allow-overlap": true, "icon-ignore-placement": true, "icon-size": ["interpolate", ["linear"], ["zoom"], 10, 0.8, 14, 1.25] } });
      } else if (name === "stations") {
        this.map.addLayer({ id: "stations", type: "circle", source: name, paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 3, 14, 5.5],
          "circle-color": ["case", ["get", "used"], "#ffffff", "rgba(17,16,14,0.6)"],
          "circle-stroke-color": ["case", ["get", "used"], "#11100e", "#ffffff"], "circle-stroke-width": 1.3 } });
      }
    }
    const ids = name === "chains" ? ["chains-halo", "chains", "chains-arrows"] : [name];
    for (const id of ids) if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  }

  refreshTheme() {
    this.setColorBy(this.by);
    this.applyWidths();
  }
  private applyWidths() {
    const k = isProjector() ? 1.6 : 1;
    const set = (l: string, p: string, v: number) => { if (this.map.getLayer(l)) this.map.setPaintProperty(l, p as any, v); };
    set("lakes-line", "line-width", 0.7 * k);
    set("lakes-sel", "line-width", 2.6 * k);
    set("lakes-hover", "line-width", 1.6 * k);
    set("city-line", "line-width", 1 * k);
    set("chains", "line-width", 1.3 * k);
    set("catchments", "line-width", 0.8 * k);
  }
  resize() { this.map.resize(); }
  destroy() { cancelAnimationFrame(this.orbitRaf); this.tipEl.remove(); this.map.remove(); }
}

export function lakeTip(p: LakeProps, by: ColorBy): string {
  if (p.excluded) return `<b>${esc(p.name)}</b><br>Not a lake (excluded)`;
  let line = "";
  if (by === "score") line = p.score === null ? "Wetness score: not scored" : `Wetness score ${p.score.toFixed(2)}, rank ${p.score_rank}`;
  else if (by === "current") line = `Now: ${esc(CLASS_LABEL[p.current_class ?? ""] ?? "no class yet")}${["high", "moderate", "low"].includes(p.current_confidence) ? `, ${esc(p.current_confidence)} confidence` : ""}`;
  else line = `${esc(CLASS_LABEL[p.final_class ?? ""])}, ${esc(p.confidence)} confidence`;
  return `<b>${esc(p.name)}</b><br>${line}<br>${p.area_ha.toLocaleString("en-GB", { maximumFractionDigits: 1 })} ha`;
}
