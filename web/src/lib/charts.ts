// Small D3 charts shared by the explorer and the story. Colours come from CSS tokens; text wears ink.
import { scaleBand, scaleLinear, scaleUtc } from "d3-scale";
import { line } from "d3-shape";
import { max } from "d3-array";
import { classColor, cssVar } from "./theme";
import { esc, month, num, pct, ymDate } from "./format";
import type { DocEvent, Intervention, LandsatYear, Period, SwitchEvent } from "./data";

const NS = "http://www.w3.org/2000/svg";
export const T0 = ymDate("2017-01");
export const T1 = ymDate("2026-10", true);

// ---------------------------------------------------------------- tooltip
let tipEl: HTMLDivElement | null = null;
export function tip(html: string | null, x = 0, y = 0) {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tooltip";
    tipEl.setAttribute("role", "status");
    document.body.appendChild(tipEl);
  }
  if (html === null) { tipEl.classList.remove("on"); return; }
  tipEl.innerHTML = html;
  const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  const left = Math.min(window.innerWidth - w - 8, x + 14);
  const top = y - h - 12 < 8 ? y + 16 : y - h - 12;
  tipEl.style.left = `${Math.max(8, left)}px`;
  tipEl.style.top = `${top}px`;
  tipEl.classList.add("on");
}

// ---------------------------------------------------------------- svg helpers
let uid = 0;
export function svg(container: HTMLElement, width: number, height: number, label: string): SVGSVGElement {
  container.innerHTML = "";
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("width", String(width));
  s.setAttribute("height", String(height));
  s.setAttribute("viewBox", `0 0 ${width} ${height}`);
  s.setAttribute("role", "img");
  s.setAttribute("aria-label", label);
  s.style.overflow = "visible";
  const hid = `hatch-${++uid}`;
  s.innerHTML = `<defs><pattern id="${hid}" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
    <line x1="0" y1="0" x2="0" y2="5" stroke="${cssVar("ink-secondary")}" stroke-width="1"/></pattern></defs>`;
  container.appendChild(s);
  return s;
}
export function el<K extends keyof SVGElementTagNameMap>(parent: Element, tag: K, attrs: Record<string, string | number> = {}, text?: string) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = text;
  parent.appendChild(e);
  return e;
}
const font = () => ({ "font-family": cssVar("ff-text"), "font-size": 12, fill: cssVar("ink-secondary") });

function yearTicks(g: Element, x: (d: Date) => number, y: number, every = 2) {
  for (let yr = 2017; yr <= 2026; yr += every) {
    const px = x(new Date(Date.UTC(yr, 0, 1)));
    el(g, "line", { x1: px, x2: px, y1: y - 4, y2: y, stroke: cssVar("rule") });
    el(g, "text", { ...font(), x: px, y: y + 13, "text-anchor": "start" }, String(yr));
  }
}

// ---------------------------------------------------------------- period strip
export function periodStrip(container: HTMLElement, o: { periods: Period[]; events: SwitchEvent[]; interventions: Intervention[] }) {
  const W = container.clientWidth || 360, H = 54, top = 12, bandH = 18;
  const s = svg(container, W, H, `Class periods 2017 to 2026 with ${o.events.length} agreed switches`);
  const hatch = s.querySelector("pattern")!.id;
  const x = scaleUtc().domain([T0, T1]).range([0, W]);
  const g = el(s, "g");
  for (const p of o.periods) {
    const x0 = x(ymDate(p.start)), x1 = x(ymDate(p.end, true));
    const r = el(g, "rect", { x: x0, y: top, width: Math.max(1, x1 - x0 - 1), height: bandH, fill: classColor(p.class, p.confidence) });
    r.addEventListener("pointermove", (ev) => tip(`<b>${month(p.start)} to ${month(p.end)}</b><br>${esc(p.class ?? "No dry season in period")}${p.confidence && p.class ? `, ${esc(p.confidence)} confidence` : ""}<br>Mean radar water ${num(p.mean_s1_water)}`, ev.clientX, ev.clientY));
    r.addEventListener("pointerleave", () => tip(null));
  }
  for (const iv of o.interventions) {
    const x0 = x(ymDate(iv.start)), x1 = x(iv.end ? ymDate(iv.end, true) : T1);
    el(g, "rect", { x: x0, y: top, width: x1 - x0, height: bandH, fill: `url(#${hatch})`, "pointer-events": "none" });
  }
  for (const e of o.events) {
    const px = x(ymDate(e.date)) ;
    el(g, "line", { x1: px, x2: px, y1: top - (e.class_changed ? 6 : 3), y2: top + bandH, stroke: cssVar("ink"), "stroke-width": 1.5 });
  }
  yearTicks(g, x, top + bandH + 6, 2);
}

// ---------------------------------------------------------------- monthly radar water + rain (two panels, one shared x)
export function waterRainChart(container: HTMLElement, o: {
  months: string[]; s1: (number | null)[]; rain: (number | null)[]; events: SwitchEvent[]; docs: DocEvent[]; interventions: Intervention[];
  highlight?: string[]; height?: number; compact?: boolean;
}) {
  const W = container.clientWidth || 360;
  const H = o.height ?? 210;
  const m = { l: 30, r: 4, t: 10 };
  const waterH = Math.round((H - 52) * 0.64), rainH = Math.round((H - 52) * 0.36);
  const yRainTop = m.t + waterH + 24;
  const s = svg(container, W, H, `Monthly radar water fraction and rainfall, Jan 2017 to Oct 2026`);
  const hatch = s.querySelector("pattern")!.id;
  const x = scaleUtc().domain([T0, T1]).range([m.l, W - m.r]);
  const y = scaleLinear().domain([0, 1]).range([m.t + waterH, m.t]);
  const rmax = Math.max(100, max(o.rain, (d) => d ?? 0) ?? 100);
  const yr = scaleLinear().domain([0, rmax]).nice(3).range([yRainTop + rainH, yRainTop]);
  const g = el(s, "g");
  // dry-season band (Jan-Apr)
  for (let yrN = 2017; yrN <= 2026; yrN++) {
    const x0 = x(new Date(Date.UTC(yrN, 0, 1))), x1 = x(new Date(Date.UTC(yrN, 4, 1)));
    el(g, "rect", { x: x0, y: m.t, width: x1 - x0, height: waterH, fill: "rgb(255 255 255 / 0.055)" });
  }
  for (const iv of o.interventions) {
    const x0 = x(ymDate(iv.start)), x1 = x(iv.end ? ymDate(iv.end, true) : T1);
    el(g, "rect", { x: x0, y: m.t, width: x1 - x0, height: waterH, fill: `url(#${hatch})`, opacity: 0.55 });
  }
  // grid + y labels
  for (const v of [0, 0.5, 1]) {
    el(g, "line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: cssVar(v === 0 ? "rule" : "grid") });
    el(g, "text", { ...font(), x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, num(v, v === 0.5 ? 1 : 0));
  }
  const rt = yr.domain()[1];
  el(g, "line", { x1: m.l, x2: W - m.r, y1: yr(0), y2: yr(0), stroke: cssVar("rule") });
  if (rt) el(g, "text", { ...font(), x: m.l - 6, y: yr(rt) + 4, "text-anchor": "end" }, String(rt));
  // rain bars
  const bw = Math.max(1, (x(ymDate("2017-02")) - x(ymDate("2017-01"))) - 1);
  o.rain.forEach((r, i) => {
    if (r === null || r <= 0) return;
    const px = x(ymDate(o.months[i]));
    el(g, "rect", { x: px, y: yr(r), width: bw, height: yr(0) - yr(r), fill: cssVar("ink-muted"), opacity: 0.7, rx: 0.5 });
  });
  // water line (gaps stay gaps)
  const pts = o.months.map((mm, i) => [x(ymDate(mm)) + bw / 2, o.s1[i]] as [number, number | null]);
  const ln = line<[number, number | null]>().defined((d) => d[1] !== null).x((d) => d[0]).y((d) => y(d[1] as number));
  el(g, "path", { d: ln(pts) ?? "", fill: "none", stroke: cssVar("open-water"), "stroke-width": 1.75, "stroke-linejoin": "round" });
  // switch ticks + documented events
  for (const e of o.events) {
    const px = x(ymDate(e.date)) + bw / 2;
    el(g, "line", { x1: px, x2: px, y1: m.t - 6, y2: m.t + waterH, stroke: cssVar("ink"), "stroke-width": 1, "stroke-dasharray": e.class_changed ? "none" : "2 2" });
  }
  for (const d of o.docs) {
    if (d.date.length < 7) continue;
    const px = x(ymDate(d.date)) + bw / 2, py = m.t - 6;
    el(g, "path", { d: `M${px},${py - 5}L${px + 4},${py}L${px},${py + 5}L${px - 4},${py}Z`, fill: cssVar("accent") });
  }
  for (const h of o.highlight ?? []) {
    const px = x(ymDate(h)) + bw / 2;
    el(g, "line", { x1: px, x2: px, y1: m.t, y2: yr(0), stroke: cssVar("accent"), "stroke-width": 1.5 });
  }
  el(g, "text", { ...font(), x: m.l + 2, y: yRainTop - 6, "font-size": 11 }, "Rain, mm per month");
  yearTicks(g, x, yr(0) + 4, o.compact ? 3 : 2);
  // hover layer
  const cross = el(g, "line", { y1: m.t, y2: yr(0), stroke: cssVar("ink"), "stroke-width": 1, opacity: 0 });
  const hit = el(g, "rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H - 18, fill: "transparent" });
  hit.addEventListener("pointermove", (ev) => {
    const r = s.getBoundingClientRect();
    const t = x.invert(ev.clientX - r.left);
    const i = Math.max(0, Math.min(o.months.length - 1, (t.getUTCFullYear() - 2017) * 12 + t.getUTCMonth()));
    const px = x(ymDate(o.months[i])) + bw / 2;
    cross.setAttribute("x1", String(px)); cross.setAttribute("x2", String(px)); cross.setAttribute("opacity", "0.5");
    const evs = o.events.filter((e) => e.date === o.months[i]);
    tip(`<b>${month(o.months[i])}</b><br>Radar water ${num(o.s1[i])}<br>Rain ${o.rain[i] === null ? "–" : `${Math.round(o.rain[i]!)} mm`}${evs.length ? `<br>Agreed switch (${esc(evs[0].methods)})` : ""}`, ev.clientX, ev.clientY);
  });
  hit.addEventListener("pointerleave", () => { tip(null); cross.setAttribute("opacity", "0"); });
}

// ---------------------------------------------------------------- Landsat Jan-Apr shares by year
export const SHARE_KEYS = ["water", "wet_green", "dry_green", "bare"] as const;
export const SHARE_LABEL: Record<string, string> = { water: "Water", wet_green: "Wet green", dry_green: "Dry green", bare: "Bare" };
export const SHARE_TOKEN: Record<string, string> = { water: "open-water", wet_green: "weed-covered", dry_green: "low-water", bare: "no-data" };
export function landsatBars(container: HTMLElement, years: LandsatYear[]) {
  const W = container.clientWidth || 360, H = 150, m = { l: 30, r: 4, t: 6, b: 20 };
  const s = svg(container, W, H, "Landsat January to April surface shares by year");
  const hatch = s.querySelector("pattern")!.id;
  const xs = scaleBand<number>().domain(years.map((d) => d.year)).range([m.l, W - m.r]).paddingInner(0.25);
  const y = scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const g = el(s, "g");
  for (const v of [0, 0.5, 1]) {
    el(g, "line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: cssVar(v === 0 ? "rule" : "grid") });
    el(g, "text", { ...font(), x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, `${v * 100}`);
  }
  for (const d of years) {
    const bx = xs(d.year)!;
    el(g, "text", { ...font(), x: bx + xs.bandwidth() / 2, y: H - 5, "text-anchor": "middle", "font-size": 11 }, `’${String(d.year).slice(2)}`);
    if (!d.usable || d.water === null) {
      el(g, "text", { ...font(), x: bx + xs.bandwidth() / 2, y: y(0) - 4, "text-anchor": "middle" }, "–");
      continue;
    }
    let acc = 0;
    const grp = el(g, "g");
    for (const k of SHARE_KEYS) {
      const v = (d[k] ?? 0);
      if (v <= 0) continue;
      el(grp, "rect", { x: bx, y: y(acc + v), width: xs.bandwidth(), height: Math.max(0, y(acc) - y(acc + v) - (acc + v < 0.999 ? 1 : 0)), fill: cssVar(SHARE_TOKEN[k]) });
      acc += v;
    }
    if (d.intervention) el(grp, "rect", { x: bx, y: y(1), width: xs.bandwidth(), height: y(0) - y(1), fill: `url(#${hatch})` });
    const hit = el(grp, "rect", { x: bx - 2, y: m.t, width: xs.bandwidth() + 4, height: H - m.t - m.b, fill: "transparent" });
    hit.addEventListener("pointermove", (ev) => tip(`<b>Jan–Apr ${d.year}</b>${d.intervention ? " (intervention year)" : ""}<br>${SHARE_KEYS.map((k) => `${SHARE_LABEL[k]} ${pct(d[k])}`).join("<br>")}<br>${d.ok_months} usable months`, ev.clientX, ev.clientY));
    hit.addEventListener("pointerleave", () => tip(null));
  }
}

// ---------------------------------------------------------------- wetness score with interval, against all scored lakes
export function scoreStrip(container: HTMLElement, o: { all: number[]; score: number; lo: number | null; hi: number | null }) {
  const W = container.clientWidth || 360, H = 50, m = { l: 8, r: 8 };
  const lo = Math.min(0, ...o.all, o.lo ?? 0), hi = Math.max(1, ...o.all, o.hi ?? 1);
  const s = svg(container, W, H, `Wetness score ${num(o.score)} among all scored lakes`);
  const x = scaleLinear().domain([lo, hi]).range([m.l, W - m.r]);
  const g = el(s, "g");
  el(g, "line", { x1: x(lo), x2: x(hi), y1: 22, y2: 22, stroke: cssVar("rule") });
  for (const v of o.all) el(g, "line", { x1: x(v), x2: x(v), y1: 15, y2: 29, stroke: cssVar("ink-muted"), "stroke-width": 1, opacity: 0.6 });
  if (o.lo !== null && o.hi !== null) el(g, "line", { x1: x(o.lo), x2: x(o.hi), y1: 22, y2: 22, stroke: cssVar("ink"), "stroke-width": 3 });
  el(g, "circle", { cx: x(o.score), cy: 22, r: 5.5, fill: cssVar("accent"), stroke: cssVar("surface"), "stroke-width": 2 });
  for (const v of [0, 0.5, 1]) el(g, "text", { ...font(), x: x(v), y: 45, "text-anchor": "middle", "font-size": 11 }, num(v, v === 0.5 ? 1 : 0));
}
