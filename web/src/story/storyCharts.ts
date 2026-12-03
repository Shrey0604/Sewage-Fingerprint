// D3 charts drawn only on the story page. All values arrive from /data files.
import { scaleLinear, scaleLog, scaleUtc } from "d3-scale";
import { line } from "d3-shape";
import { median } from "d3-array";
import { el, svg, tip, T0, T1 } from "../lib/charts";
import { cssVar } from "../lib/theme";
import { esc, int, month, num, signed, ymDate } from "../lib/format";

const font = (size = 12, fill = cssVar("ink-secondary")) => ({ "font-family": cssVar("ff-text"), "font-size": size, fill });

/** Each lake's rain slope as a dot; stacked into a simple beeswarm. */
export function slopeStrip(container: HTMLElement, o: { lakes: { name: string; slope: number }[]; band: number; med: number; height?: number }) {
  const W = container.clientWidth || 420, H = o.height ?? 168, m = { l: 12, r: 12, b: W >= 360 ? 34 : 22 };
  const s = svg(container, W, H, `Rain dependence of ${o.lakes.length} lakes; median ${signed(o.med)} per 100 mm`);
  const ext = Math.max(0.1, ...o.lakes.map((d) => Math.abs(d.slope))) * 1.06;
  const x = scaleLinear().domain([-ext, ext]).range([m.l, W - m.r]);
  const base = H - m.b;
  const g = el(s, "g");
  el(g, "rect", { x: x(-o.band), y: 22, width: x(o.band) - x(-o.band), height: base - 22, fill: "rgb(255 255 255 / 0.06)", rx: 6 });
  el(g, "line", { x1: m.l, x2: W - m.r, y1: base, y2: base, stroke: cssVar("rule") });
  for (const v of [-0.1, -0.05, 0, 0.05, 0.1]) {
    if (Math.abs(v) > ext) continue;
    el(g, "text", { ...font(11), x: x(v), y: base + 14, "text-anchor": "middle" }, v === 0 ? "0" : signed(v, 2));
  }
  // pick the largest dot size whose tallest stack still fits under the labels
  const sorted = [...o.lakes].sort((a, b) => Math.abs(a.slope) - Math.abs(b.slope));
  const room = base - 28;
  let r = 3.6;
  for (; r > 1.4; r -= 0.2) {
    const cnt = new Map<number, number>();
    for (const d of sorted) { const k = Math.round(x(d.slope) / (r * 2.1)); cnt.set(k, (cnt.get(k) ?? 0) + 1); }
    if (Math.max(...cnt.values()) * r * 2.05 <= room) break;
  }
  const bins = new Map<number, number>();
  for (const d of sorted) {
    const k = Math.round(x(d.slope) / (r * 2.1));
    const n = bins.get(k) ?? 0; bins.set(k, n + 1);
    const out = Math.abs(d.slope) > o.band;
    const c = el(g, "circle", { cx: k * r * 2.1, cy: base - r - 1 - n * r * 2.05, r, fill: out ? cssVar("low-water") : cssVar("open-water"), stroke: "#11100e", "stroke-width": r > 2.4 ? 0.8 : 0.5 });
    c.addEventListener("pointermove", (e) => tip(`<b>${esc(d.name)}</b><br>${signed(d.slope)} per 100 mm of monsoon rain`, e.clientX, e.clientY));
    c.addEventListener("pointerleave", () => tip(null));
  }
  el(g, "line", { x1: x(o.med), x2: x(o.med), y1: 4, y2: base, stroke: "#ffffff", "stroke-width": 1.5 });
  el(g, "text", { ...font(11.5, cssVar("ink")), x: x(o.med) - 6, y: 15, "text-anchor": "end", "font-weight": 600 }, `median ${signed(o.med)}`);
  el(g, "text", { ...font(11), x: x(o.band) + 6, y: 15 }, `outside ±${o.band}`);
  if (W >= 360) el(g, "text", { ...font(11), x: W - m.r, y: H - 1, "text-anchor": "end" }, "change per 100 mm of rain");
}

/** City monsoon rain by water year: small bars. */
export function rainBars(container: HTMLElement, byYear: Record<string, number>) {
  const W = container.clientWidth || 420, H = 92, m = { l: 4, r: 4, t: 18, b: 18 };
  const yrs = Object.keys(byYear).sort();
  const s = svg(container, W, H, "Mean monsoon rain over the lakes by water year");
  const max = Math.max(...yrs.map((y) => byYear[y]));
  const bw = (W - m.l - m.r) / yrs.length;
  const y = scaleLinear().domain([0, max]).range([H - m.b, m.t]);
  const g = el(s, "g");
  yrs.forEach((yr, i) => {
    const v = byYear[yr], hi = v === max || v === Math.min(...yrs.map((k) => byYear[k]));
    el(g, "rect", { x: m.l + i * bw + 3, y: y(v), width: bw - 6, height: y(0) - y(v), rx: 3, fill: hi ? "#ffffff" : "rgb(255 255 255 / 0.28)" });
    el(g, "text", { ...font(10.5), x: m.l + i * bw + bw / 2, y: H - 4, "text-anchor": "middle" }, `’${yr.slice(2)}`);
    if (hi) el(g, "text", { ...font(11, cssVar("ink")), x: m.l + i * bw + bw / 2, y: y(v) - 5, "text-anchor": "middle", "font-weight": 600 }, `${int(v)}`);
  });
}

/** Small radar-water line, 2017-2026, with one event month marked. */
export function miniLine(container: HTMLElement, o: { months: string[]; s1: (number | null)[]; event: string; label: string; from?: string; height?: number }) {
  const W = container.clientWidth || 200, H = o.height ?? 104, m = { l: 4, r: 4, t: 10, b: 16 };
  const start = o.from ? ymDate(o.from) : T0;
  const s = svg(container, W, H, `${o.label}: radar water fraction, event ${month(o.event)}`);
  const x = scaleUtc().domain([start, T1]).range([m.l, W - m.r]);
  const y = scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const g = el(s, "g");
  el(g, "line", { x1: m.l, x2: W - m.r, y1: y(0), y2: y(0), stroke: cssVar("rule") });
  el(g, "line", { x1: m.l, x2: W - m.r, y1: y(1), y2: y(1), stroke: "rgb(255 255 255 / 0.06)" });
  const pts = o.months.map((mm, i) => [ymDate(mm), o.s1[i]] as [Date, number | null]).filter((d) => d[0] >= start);
  const ln = line<[Date, number | null]>().defined((d) => d[1] !== null).x((d) => x(d[0])).y((d) => y(d[1] as number));
  const ex = x(ymDate(o.event));
  el(g, "line", { x1: ex, x2: ex, y1: m.t - 4, y2: y(0), stroke: cssVar("accent"), "stroke-width": 1.5, "stroke-dasharray": "3 2" });
  el(g, "path", { d: ln(pts) ?? "", fill: "none", stroke: cssVar("open-water"), "stroke-width": 2, "stroke-linejoin": "round" });
  el(g, "text", { ...font(10.5), x: m.l, y: H - 3 }, String(start.getUTCFullYear()));
  el(g, "text", { ...font(10.5), x: W - m.r, y: H - 3, "text-anchor": "end" }, "2026");
  const hit = el(g, "rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" });
  hit.addEventListener("pointermove", (e) => {
    const r = s.getBoundingClientRect();
    const t = x.invert(e.clientX - r.left);
    const key = `${t.getUTCFullYear()}-${String(t.getUTCMonth() + 1).padStart(2, "0")}`;
    const i = o.months.indexOf(key);
    if (i >= 0) tip(`<b>${month(key)}</b><br>Radar water ${num(o.s1[i])}`, e.clientX, e.clientY);
  });
  hit.addEventListener("pointerleave", () => tip(null));
}

/** Frozen H1: lake-period medians per group on a log axis, with group medians. */
export function h1Dots(container: HTMLElement, o: { persistent: number[]; low: number[]; unit: string; label: string; height?: number }) {
  const W = container.clientWidth || 420, H = o.height ?? 132, m = { l: 92, r: 10, t: 10, b: 26 };
  const all = [...o.persistent, ...o.low].filter((v) => v > 0);
  const s = svg(container, W, H, `${o.label}: KSPCB medians for persistent-water vs low-water lake periods`);
  const x = scaleLog().domain([Math.min(...all) * 0.8, Math.max(...all) * 1.25]).range([m.l, W - m.r]).nice();
  const g = el(s, "g");
  const rows: [string, number[], string][] = [["Persistent water", o.persistent, cssVar("open-water")], ["Low water", o.low, cssVar("low-water")]];
  rows.forEach(([lab, vals, col], ri) => {
    const cy = m.t + 16 + ri * ((H - m.t - m.b - 16) / 1.6);
    el(g, "text", { ...font(12, cssVar("ink")), x: 0, y: cy + 4 }, lab);
    el(g, "line", { x1: m.l, x2: W - m.r, y1: cy, y2: cy, stroke: "rgb(255 255 255 / 0.07)" });
    vals.forEach((v, i) => {
      if (!(v > 0)) return;
      const jitter = ((i * 7919) % 13) / 13 * 14 - 7;
      el(g, "circle", { cx: x(v), cy: cy + jitter, r: 3.2, fill: col, opacity: 0.8 });
    });
    const md = median(vals.filter((v) => v > 0)) ?? 0;
    el(g, "line", { x1: x(md), x2: x(md), y1: cy - 14, y2: cy + 14, stroke: "#ffffff", "stroke-width": 2.5, "stroke-linecap": "round" });
  });
  for (const t of x.ticks(4)) {
    const lab = x.tickFormat(4, "~s")(t);
    if (!lab) continue;
    el(g, "text", { ...font(10.5), x: x(t), y: H - 6, "text-anchor": "middle" }, lab);
  }
  el(g, "text", { ...font(10.5), x: W - m.r, y: m.t - 0, "text-anchor": "end" }, o.unit);
}
