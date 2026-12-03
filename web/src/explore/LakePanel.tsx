import { useEffect, useRef, type ReactNode } from "react";
import { X } from "@phosphor-icons/react";
import type { Embedding, Events, Kspcb, LakeProps, Landsat, Periods, Series } from "../lib/data";
import { CLASS_LABEL, CLASS_SHORT, classColor } from "../lib/theme";
import { int, km, month, num, signed } from "../lib/format";
import { Chart } from "../components/Chart";
import { Section, Rows, Key, swatch, hatchSwatch } from "../components/ui";
import { sv, useStats } from "../lib/stats";
import { SHARE_KEYS, SHARE_LABEL, SHARE_TOKEN, landsatBars, periodStrip, scoreStrip, waterRainChart } from "../lib/charts";

export interface PanelData {
  series: Series | null; periods: Periods | null; landsat: Landsat | null; events: Events | null;
  kspcb: Kspcb | null; embedding: Embedding | null; byId: Map<string, LakeProps>; allScores: number[];
}

function LakeLink({ p, onOpen }: { p: LakeProps | undefined; onOpen: (id: string) => void }) {
  if (!p) return null;
  return (
    <button type="button" onClick={() => onOpen(p.id)}
      className="well inline-flex h-9 cursor-pointer items-center gap-2 rounded-[10px] px-3 text-label transition-colors duration-150 hover:bg-[rgb(255_255_255/0.1)]">
      <span className="size-2 rounded-full" style={{ background: classColor(p.final_class, p.confidence) }} />
      {p.name}
    </button>
  );
}
const Loading = ({ what }: { what: string }) => <p className="text-ui text-ink-2">Loading {what}</p>;
const Body = ({ children }: { children: ReactNode }) => <p className="text-ui text-ink-2">{children}</p>;
const Fine = ({ children }: { children: ReactNode }) => <p className="mt-3 text-caption text-ink-3">{children}</p>;

export function LakePanel({ p, d, onClose, onOpen }: { p: LakeProps; d: PanelData; onClose: () => void; onOpen: (id: string) => void }) {
  const S = useStats();
  const headRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => { headRef.current?.focus({ preventScroll: true }); }, [p.id]);

  const per = d.periods?.lakes[p.id];
  const ivs = (d.events?.interventions ?? []).filter((i) => i.lake_id === p.id);
  const docs = (d.events?.documented_events ?? []).filter((e) => e.lake_id === p.id);
  const ser = d.series?.lakes[p.id];
  const ls = d.landsat?.lakes[p.id];
  const ks = d.kspcb?.lakes[p.id];
  const emb = d.embedding?.lakes[p.id];
  const upstream = [...d.byId.values()].filter((l) => l.downstream === p.id);
  const changed = per?.events.filter((e) => e.class_changed) ?? [];
  const conf = ["high", "moderate", "low"].includes(p.current_confidence) ? p.current_confidence : null;

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-[3] bg-[#1b1a17] px-6 pt-6 pb-5 hair-b">
        <p className="pr-12 text-label text-ink-2">
          {!p.excluded && <span className="mr-2 inline-block size-2 rounded-full align-[0.1em]" style={{ background: classColor(p.final_class, p.confidence) }} />}
          {p.excluded ? "Not a lake, excluded" : CLASS_LABEL[p.final_class ?? ""]}
          {p.label && <span className="text-ink-3">, reference lake</span>}
        </p>
        <h2 ref={headRef} id="panel-title" tabIndex={-1} className="mt-1 pr-12 text-[1.75rem] leading-[1.1] outline-none">{p.name}</h2>
        {!p.excluded && (
          <dl className="mt-5 grid grid-cols-3 gap-px overflow-hidden rounded-[12px] bg-[rgb(255_255_255/0.07)]">
            {[["Area", `${num(p.area_ha, 1)} ha`], ["Wetness score", p.score === null ? "Not scored" : num(p.score)], ["Switches", String(p.n_switches)]].map(([k, v]) => (
              <div key={k} className="bg-[#1f1e1b] px-3 py-3">
                <dt className="text-caption text-ink-2">{k}</dt>
                <dd className={`mt-1 font-semibold ${v === "Not scored" ? "text-ui text-ink-2" : "text-[1.125rem]"}`}>{v}</dd>
              </div>
            ))}
          </dl>
        )}
        <button type="button" onClick={onClose} aria-label="Close lake details"
          className="absolute top-5 right-5 grid size-9 cursor-pointer place-items-center rounded-[10px] text-ink-2 transition-colors duration-150 hover:bg-[rgb(255_255_255/0.08)] hover:text-ink">
          <X size={18} />
        </button>
      </header>

      {p.excluded ? (
        <Section title="Why it is excluded">
          <Body>{p.excluded_reason}</Body>
          <Fine>Left out of every count, class and score.</Fine>
        </Section>
      ) : (
        <>
          <Section title="Current class" sub={p.label ? `Reference lake: ${p.label}` : undefined}>
            <p className="flex items-center gap-2 text-ui font-medium">
              {swatch(classColor(p.current_class, p.current_confidence))}
              {p.current_class ? CLASS_LABEL[p.current_class] : "No class yet in the latest period"}
            </p>
            <Fine>
              {!p.current_class ? "The latest period has no complete dry season yet. "
                : conf ? `${conf[0].toUpperCase()}${conf.slice(1)} confidence in the latest period. `
                : "Carried from the last period with a dry season. "}
              Over 2017–2025 the median class is {CLASS_SHORT[p.final_class ?? ""]?.toLowerCase()}, {p.confidence} confidence.
            </Fine>
          </Section>

          <Section title="Class over time" sub={p.n_switches === 0 ? "No agreed switches" : `${p.n_switches} agreed switch${p.n_switches > 1 ? "es" : ""}, ${changed.length} changing the class`}>
            {per ? (
              <>
                <Chart deps={[p.id]} draw={(el) => periodStrip(el, { periods: per.periods, events: per.events, interventions: ivs })} />
                <Key items={[
                  [<span className="inline-block h-3 w-px bg-ink" />, "Switch"],
                  ...(ivs.length ? [[hatchSwatch, "Documented intervention"] as [ReactNode, string]] : []),
                  ...(per.periods.some((x) => !x.class) ? [[swatch(classColor(null)), "No dry season yet"] as [ReactNode, string]] : []),
                ]} />
                {changed.length > 0 && (
                  <Rows className="mt-4" rows={changed.map((e) => [month(e.date), `${CLASS_SHORT[e.from ?? ""] ?? "–"} to ${(CLASS_SHORT[e.to ?? ""] ?? "no class yet").toLowerCase()}`])} />
                )}
                {changed.length > 0 && <Fine>Radar water, 12-month mean before and after: {changed.map((e) => `${num(e.s1_12mo_before)} to ${num(e.s1_12mo_after)}`).join("; ")}.</Fine>}
              </>
            ) : <Loading what="periods" />}
          </Section>

          <Section title="Water and rain, every month" sub="Sentinel-1 radar water share and CHIRPS rain, Jan 2017 to Oct 2026">
            {ser && d.series ? (
              <>
                <Chart deps={[p.id]} draw={(el) => waterRainChart(el, { months: d.series!.months, s1: ser.s1, rain: ser.rain, events: per?.events ?? [], docs, interventions: ivs })} />
                <Key items={[
                  [<span className="inline-block h-0.5 w-4 rounded bg-open" />, "Water share"],
                  [<span className="inline-block h-3 w-2 rounded-[2px] bg-ink-3" />, "Rain"],
                  [<span className="inline-block size-3 rounded-[3px] bg-[rgb(255_255_255/0.1)]" />, "Jan–Apr"],
                  ...(docs.length ? [[<span className="inline-block size-2 rotate-45 bg-accent" />, "Reported event"] as [ReactNode, string]] : []),
                ]} />
                {(docs.length > 0 || ivs.length > 0) && (
                  <ul className="mt-4 flex list-none flex-col gap-3 p-0">
                    {docs.map((e) => (
                      <li key={e.event} className="text-label">
                        <span className="font-medium">{month(e.date)}</span> <span className="text-ink-2">{e.event}. {e.detected ? (e.lag_months ? `Found ${Math.abs(e.lag_months)} month${Math.abs(e.lag_months) > 1 ? "s" : ""} ${e.lag_months > 0 ? "after" : "before"} the report.` : "Found in the same month.") : `Missed; nearest switch ${e.lag_months} months away.`}</span>{" "}
                        {e.urls[0] && <a href={e.urls[0]} target="_blank" rel="noreferrer" className="text-ink-2 hover:text-ink">Source</a>}
                      </li>
                    ))}
                    {ivs.map((i) => (
                      <li key={i.start} className="text-label">
                        <span className="font-medium">{month(i.start)} to {i.end ? month(i.end) : "now"}</span> <span className="text-ink-2">{i.type}.</span>{" "}
                        {i.urls[0] && <a href={i.urls[0]} target="_blank" rel="noreferrer" className="text-ink-2 hover:text-ink">Source</a>}
                      </li>
                    ))}
                  </ul>
                )}
                <details className="mt-4 text-caption">
                  <summary className="cursor-pointer text-ink-2 hover:text-ink">Show values as a table</summary>
                  <table className="mt-2 w-full border-collapse">
                    <thead><tr className="text-ink-2"><th className="py-1 text-left font-normal">Month</th><th className="text-right font-normal">Water share</th><th className="text-right font-normal">Rain, mm</th></tr></thead>
                    <tbody>
                      {d.series.months.map((m, i) => (
                        <tr key={m} className="border-t border-[rgb(255_255_255/0.06)]"><td className="py-1">{month(m)}</td><td className="text-right">{num(ser.s1[i])}</td><td className="text-right">{int(ser.rain[i])}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              </>
            ) : <Loading what="the monthly series" />}
          </Section>

          <Section title="Dry season surface" sub="Landsat, January to April, share of the lake">
            {ls ? (
              <>
                <Chart deps={[p.id]} draw={(el) => landsatBars(el, ls)} />
                <Key items={[...SHARE_KEYS.map((k) => [swatch(`var(--${SHARE_TOKEN[k]})`), SHARE_LABEL[k]] as [ReactNode, string]), ...(ls.some((y) => y.intervention) ? [[hatchSwatch, "Intervention year"] as [ReactNode, string]] : [])]} />
                <Fine>Green means NDVI above {sv(S, "ndvi_green")}, which cannot tell floating weeds from grass on a dry bed. It is split into wet and dry at NDMI {sv(S, "ndmi_threshold")}.</Fine>
              </>
            ) : <Loading what="Landsat shares" />}
          </Section>

          <Section title="Dry-season wetness score" sub="How wet the lake stays after a poor monsoon. A measure of persistence, not pollution">
            {p.score !== null ? (
              <>
                <p className="flex items-baseline gap-3"><span className="text-[2rem] leading-none font-semibold tracking-[-0.02em]">{num(p.score)}</span>
                  <span className="text-ui text-ink-2">rank {p.score_rank} of {d.allScores.length}</span></p>
                <Chart className="mt-3" deps={[p.id, d.allScores.length]} draw={(el) => scoreStrip(el, { all: d.allScores, score: p.score!, lo: p.score_lo, hi: p.score_hi })} />
                <Rows className="mt-2" rows={[["90 % interval", `${num(p.score_lo)} to ${num(p.score_hi)}`], ["Years used", String(p.score_n_years)], ["Change per 100 mm of rain", signed(p.rain_slope_per_100mm)]]} />
              </>
            ) : (
              <Body>Not scored: {p.score_n_years ?? 0} usable year{p.score_n_years === 1 ? "" : "s"}, and the score needs at least {sv(S, "score_min_years")}.</Body>
            )}
          </Section>

          {ks && (
            <Section title="Water quality" sub={`KSPCB monthly samples, ${month(ks.first_month)} to ${month(ks.last_month)}. Used only to check the satellite results`}>
              <Rows rows={[
                ["Ammonical-N, median", ks.median_ammonical_n_mg_l === null ? "–" : `${num(ks.median_ammonical_n_mg_l)} mg/L`],
                ["BOD, median", ks.median_bod_mg_l === null ? "–" : `${num(ks.median_bod_mg_l, 1)} mg/L`],
                ["Fecal coliform, median", ks.median_fecal_coliform_mpn_100ml === null ? "–" : `${int(ks.median_fecal_coliform_mpn_100ml)} MPN/100 mL`],
                ["Samples", `${ks.n_samples} over ${ks.n_months} months`],
                ["Station", `${ks.stations}, ${ks.match_confidence} match`],
              ]} />
              {[ks.median_ammonical_n_note, ks.median_bod_note, ks.median_fecal_coliform_note].some(Boolean) && (
                <Fine>Below detection limit: {[["ammonical-N", ks.median_ammonical_n_note], ["BOD", ks.median_bod_note], ["fecal coliform", ks.median_fecal_coliform_note]].filter((x) => x[1]).map((x) => `${x[0]} ${x[1]}`).join("; ")}.</Fine>
              )}
            </Section>
          )}

          <Section title="Flow between lakes" sub="Traced over a 30 m surface model that includes buildings, so routes are approximate">
            <Rows rows={[
              ["Lakes upstream", p.n_upstream_total === null ? "–" : String(p.n_upstream_total)],
              ["Catchment with upstream lakes", p.catchment_total_km2 === null ? "–" : `${num(p.catchment_total_km2, 1)} km²`],
              ["Built-up share of catchment", p.built_share_total === null ? "–" : `${Math.round(p.built_share_total * 100)} %`],
            ]} />
            <p className="mt-4 text-caption text-ink-2">Flows to</p>
            <div className="mt-2 flex flex-wrap gap-2">{p.downstream ? <LakeLink p={d.byId.get(p.downstream)} onOpen={onOpen} /> : <span className="text-ui text-ink-2">No lake downstream</span>}</div>
            {upstream.length > 0 && (<>
              <p className="mt-4 text-caption text-ink-2">Fed directly by</p>
              <div className="mt-2 flex flex-wrap gap-2">{upstream.map((u) => <LakeLink key={u.id} p={u} onOpen={onOpen} />)}</div>
            </>)}
            {p.tiny_catchment && <Fine>The catchment is under five times the lake's area, which points to a routing error.</Fine>}
          </Section>

          <Section title="Nearest large sewage plant" sub={`OpenStreetMap plants of ${sv(S, "large_plant_min_ha")} ha or more, a check added after the main analysis`}>
            <Rows rows={[["Plant", p.nearest_large_plant_name ?? "Unnamed plant"], ["Distance from the lake edge", km(p.nearest_large_plant_km)]]} />
          </Section>

          {emb && (
            <Section title="Lakes with similar behaviour" sub="From a neural network added after the main analysis. It only separates open water from dry beds, so treat these as rough neighbours">
              <div className="flex flex-wrap gap-2">{emb.similar_lakes.map((id) => <LakeLink key={id} p={d.byId.get(id)} onOpen={onOpen} />)}</div>
            </Section>
          )}
        </>
      )}
    </div>
  );
}
