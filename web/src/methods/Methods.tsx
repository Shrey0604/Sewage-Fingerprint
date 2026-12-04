import { useEffect, useMemo, useState, type ReactNode } from "react";
import { motion, useReducedMotion } from "motion/react";
import { ArrowUpRight, DownloadSimple } from "@phosphor-icons/react";
import { load, type FC, type LakeFeature, type Series, type Stats } from "../lib/data";
import { CLASSES, CLASS_LABEL, classColor } from "../lib/theme";
import { int, month, num, signed, titleCase } from "../lib/format";
import { StatsContext, sv } from "../lib/stats";
import { Chart } from "../components/Chart";
import { NavPill } from "../components/ui";
import { useSmoothScroll } from "../lib/smoothScroll";
import { SHARE_KEYS, SHARE_LABEL, SHARE_TOKEN, waterRainChart } from "../lib/charts";
import { miniLine, slopeStrip } from "../story/storyCharts";
import { asset } from "../lib/asset";

interface Manifest { files: { file: string; bytes: number; sources: string[]; description: string }[] }
interface Basemap { frame_wgs84: [number, number, number, number]; satellite?: { quadrants: { file: string; coordinates: [number, number][] }[] } }
interface Scene { lake: string; month: string; jan_apr_shares: Record<string, number> | null }

const CATALOG = "https://developers.google.com/earth-engine/datasets/catalog/";
const SOURCE_GROUPS: [string, [string, string, string][]][] = [
  ["Satellites", [
    ["Sentinel-1 radar", "Monthly water share of every lake, through monsoon cloud", `${CATALOG}COPERNICUS_S1_GRD`],
    ["Sentinel-2 optical", "Water and vegetation from 2019, and this site's basemap", `${CATALOG}COPERNICUS_S2_SR_HARMONIZED`],
    ["Landsat 8 and 9", "January to April surface of every lake since 2017", `${CATALOG}LANDSAT_LC08_C02_T1_L2`],
  ]],
  ["Rain, terrain and land", [
    ["CHIRPS", "Monthly and monsoon rain at each lake", `${CATALOG}UCSB-CHG_CHIRPS_DAILY`],
    ["Copernicus GLO-30", "Flow routing, catchments and the 3D terrain", `${CATALOG}COPERNICUS_DEM_GLO30`],
    ["ESA WorldCover", "Built-up share of each catchment", `${CATALOG}ESA_WorldCover_v200`],
  ]],
  ["Maps and checks", [
    ["OpenStreetMap", "Lake outlines, sewage plants, drains, city boundary", "https://www.openstreetmap.org/copyright"],
    ["JRC Global Surface Water", "Independent check of the radar water share", `${CATALOG}JRC_GSW1_4_MonthlyHistory`],
    ["KSPCB samples", "Monthly lake water quality, used only to check results", "https://data.opencity.in/"],
  ]],
];
const TOC: [string, string][] = [["pipeline", "Pipeline"], ["results", "Results"], ["data", "Data"], ["limits", "Limitations"], ["future", "Future work"], ["downloads", "Downloads"], ["team", "Team"]];

// ---------------------------------------------------------------- geometry in the basemap's Web Mercator frame
const R = 6378137;
const merc = ([lon, lat]: number[]) => [R * (lon * Math.PI) / 180, R * Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))];
function useFrame(frame: [number, number, number, number] | null, width = 1000) {
  return useMemo(() => {
    if (!frame) return null;
    const [x0, y0] = merc([frame[0], frame[1]]), [x1, y1] = merc([frame[2], frame[3]]);
    const h = (width * (y1 - y0)) / (x1 - x0);
    const p = (c: number[]) => { const [x, y] = merc(c); return [((x - x0) / (x1 - x0)) * width, ((y1 - y) / (y1 - y0)) * h]; };
    const path = (g: GeoJSON.Geometry): string => {
      const ring = (r: number[][]) => r.map((c, i) => `${i ? "L" : "M"}${p(c).map((v) => v.toFixed(1)).join(",")}`).join("") + "Z";
      const line = (r: number[][]) => r.map((c, i) => `${i ? "L" : "M"}${p(c).map((v) => v.toFixed(1)).join(",")}`).join("");
      if (g.type === "Polygon") return g.coordinates.map(ring).join("");
      if (g.type === "MultiPolygon") return g.coordinates.flatMap((pg) => pg.map(ring)).join("");
      if (g.type === "LineString") return line(g.coordinates);
      if (g.type === "MultiLineString") return g.coordinates.map(line).join("");
      return "";
    };
    return { w: width, h, path, p };
  }, [frame, width]);
}

// ---------------------------------------------------------------- hero: three real data layers, stacked
function LayerStack({ basemap, lakes, chains, city }: { basemap: Basemap; lakes: LakeFeature[]; chains: FC; city: FC }) {
  const reduce = useReducedMotion();
  const fr = useFrame(basemap.frame_wgs84);
  if (!fr) return null;
  const quads = basemap.satellite?.quadrants ?? [];
  const order = ["s2_nw.jpg", "s2_ne.jpg", "s2_sw.jpg", "s2_se.jpg"];
  const layers: { key: string; label: string; body: ReactNode }[] = [
    { key: "img", label: "Sentinel-2, dry season 2026", body: (
      <div className="grid h-full w-full grid-cols-2 grid-rows-2">
        {order.filter((f) => quads.some((q) => q.file === f)).map((f) => <img key={f} src={asset(`/basemap/${f}`)} alt="" className="block h-full w-full object-cover" />)}
      </div>) },
    { key: "flow", label: "Flow from lake to lake", body: (
      <svg viewBox={`0 0 ${fr.w} ${fr.h}`} className="h-full w-full">
        {city.features.map((f, i) => <path key={i} d={fr.path(f.geometry)} fill="none" stroke="rgb(255 255 255 / 0.45)" strokeWidth="2" strokeDasharray="6 5" />)}
        {chains.features.map((f, i) => <path key={i} d={fr.path(f.geometry)} fill="none" stroke="#ffffff" strokeWidth="2.4" strokeLinecap="round" />)}
      </svg>) },
    { key: "lakes", label: `${lakes.filter((l) => !l.properties.excluded).length} lakes by class`, body: (
      <svg viewBox={`0 0 ${fr.w} ${fr.h}`} className="h-full w-full">
        {lakes.filter((l) => !l.properties.excluded).map((l) => {
          const c = classColor(l.properties.final_class, l.properties.confidence);
          const small = l.properties.area_ha < 40;
          if (!small) return <path key={l.properties.id} d={fr.path(l.geometry)} fill={c} stroke={c} strokeWidth="2" />;
          const ring = l.geometry.type === "Polygon" ? l.geometry.coordinates[0] : l.geometry.coordinates[0][0];
          const cx = ring.reduce((a, q) => a + q[0], 0) / ring.length, cy = ring.reduce((a, q) => a + q[1], 0) / ring.length;
          const [x, y] = fr.p([cx, cy]);
          return <circle key={l.properties.id} cx={x} cy={y} r="7" fill={c} />;
        })}
      </svg>) },
  ];
  const gap = 84;
  return (
    <figure className="m-0">
      <div className="relative mx-auto aspect-[1/0.9] w-full max-w-[36rem] [perspective:2200px]" aria-hidden="true">
        <div className="absolute inset-x-[16%] top-[22%] aspect-[1.04] [transform-style:preserve-3d]" style={{ transform: "rotateX(56deg) rotateZ(-36deg)" }}>
          {layers.map((L, i) => (
            <motion.div key={L.key} initial={reduce ? false : { z: 0, opacity: i ? 0 : 1 }} animate={{ z: i * gap, opacity: 1 }}
              transition={{ duration: 0.9, delay: reduce ? 0 : 0.25 + i * 0.12, ease: [0.2, 0, 0, 1] }}
              className={`absolute inset-0 overflow-hidden rounded-[10px] ${i === 0 ? "shadow-[0_40px_80px_rgb(0_0_0/0.55)]" : "bg-[rgb(17_16_14/0.16)] ring-1 ring-[rgb(255_255_255/0.22)]"}`}>
              {L.body}
            </motion.div>
          ))}
        </div>
      </div>
      <figcaption className="mx-auto mt-2 flex max-w-[30rem] flex-wrap justify-center gap-x-5 gap-y-1 text-caption text-ink-2">
        {[...layers].reverse().map((L, i) => <span key={L.key}><span className="text-ink-3 tabular-nums">{["Top", "Middle", "Base"][i]}</span> {L.label}</span>)}
      </figcaption>
    </figure>
  );
}

// ---------------------------------------------------------------- small shared pieces
function Sec({ id, title, intro, children }: { id: string; title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="scroll-mt-24 border-t border-[rgb(255_255_255/0.08)] py-14 first:border-t-0 first:pt-0 md:py-20">
      <h2 id={`${id}-h`} className="text-[clamp(1.6rem,2.4vw,2.1rem)] leading-tight tracking-[-0.02em]">{titleCase(title)}</h2>
      {intro && <p className="mt-3 max-w-[40rem] text-body text-ink-2">{intro}</p>}
      <div className="mt-8">{children}</div>
    </section>
  );
}
const Frame = ({ children }: { children: ReactNode }) => (
  <div className="rounded-[16px] bg-[rgb(255_255_255/0.035)] p-4 ring-1 ring-[rgb(255_255_255/0.06)] ring-inset">{children}</div>
);
function StackBar({ shares }: { shares: Record<string, number> }) {
  return (
    <div className="flex h-2.5 gap-px overflow-hidden rounded-[3px]">
      {SHARE_KEYS.map((k) => (shares[k] ?? 0) > 0 && <span key={k} style={{ width: `${shares[k] * 100}%`, background: `var(--${SHARE_TOKEN[k]})` }} />)}
    </div>
  );
}

// ---------------------------------------------------------------- page
export function Methods() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [lakes, setLakes] = useState<LakeFeature[] | null>(null);
  const [chains, setChains] = useState<FC | null>(null);
  const [city, setCity] = useState<FC | null>(null);
  const [basemap, setBasemap] = useState<Basemap | null>(null);
  const [series, setSeries] = useState<Series | null>(null);
  const [scenes, setScenes] = useState<Scene[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [here, setHere] = useState("pipeline");
  useSmoothScroll();
  useEffect(() => {
    const fail = () => setFailed(true);
    load<Stats>("stats.json").then(setStats).catch(fail);
    load<Manifest>("manifest.json").then(setManifest).catch(fail);
    load<FC>("lakes.geojson").then((v) => setLakes(v.features as unknown as LakeFeature[])).catch(fail);
    load<FC>("chains.geojson").then(setChains).catch(fail);
    load<FC>("city.geojson").then(setCity).catch(fail);
    load<Series>("series.json").then(setSeries).catch(fail);
    load<{ scenes: Scene[] }>("scenes.json").then((v) => setScenes(v.scenes)).catch(fail);
    fetch(asset("/basemap/basemap.json")).then((r) => (r.ok ? r.json() : Promise.reject())).then(setBasemap).catch(fail);
  }, []);
  useEffect(() => {
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && setHere(e.target.id)), { rootMargin: "-30% 0px -60% 0px" });
    TOC.forEach(([id]) => { const n = document.getElementById(id); if (n) io.observe(n); });
    return () => io.disconnect();
  }, []);

  const S = stats;
  const nv = (k: string) => (sv(S, k) === "–" ? null : sv(S, k));
  const fcc = sv(S, "class_counts") as any;
  const counts = fcc !== "–" && fcc ? fcc : null;
  const h1v = sv(S, "h1");
  const h1: any[] = Array.isArray(h1v) ? h1v : [];
  const lakeFrame = useFrame(basemap?.frame_wgs84 ?? null, 600);
  const cnn = sv(S, "cnn_comparison");
  const cnnA: number | null = Array.isArray(cnn) ? cnn.find((r: any) => String(r.run).startsWith("POST-HOC A") && r.clustering === "cnn_kmeans")?.ari_rule_lake ?? null : null;
  const ser = (id: string) => series?.lakes[id];
  const shares = (m: string) => scenes?.find((s) => s.lake === "Bellandur" && s.month === m)?.jan_apr_shares ?? null;
  const props = (lakes ?? []).map((l) => l.properties);

  const steps: { t: string; body: ReactNode; vis: ReactNode }[] = [
    { t: "Map the lakes",
      body: <>OpenStreetMap water bodies inside Bengaluru of at least 3 ha: {sv(S, "n_lakes")} lakes. Two mapped water bodies turned out to be a sports ground and bare ground and are left out.</>,
      vis: lakeFrame && lakes && city ? (
        <svg viewBox={`0 0 ${lakeFrame.w} ${lakeFrame.h}`} className="mx-auto block h-44 w-auto" role="img" aria-label="Outline of the 117 lakes inside the city boundary">
          {city.features.map((f, i) => <path key={i} d={lakeFrame.path(f.geometry)} fill="rgb(255 255 255 / 0.03)" stroke="rgb(255 255 255 / 0.35)" strokeWidth="1.5" strokeDasharray="4 3" />)}
          {lakes.filter((l) => !l.properties.excluded).map((l) => <path key={l.properties.id} d={lakeFrame.path(l.geometry)} fill="#f2efe8" stroke="#f2efe8" strokeWidth="2.5" />)}
        </svg>) : null },
    { t: "Build monthly series",
      body: <>Every lake, every month since January 2017: the share radar sees as water (VV below {signed(nv("s1_threshold_db"), 0)} dB) and the rain that fell. Gaps stay gaps.</>,
      vis: series && ser("L006") ? <><p className="mb-1 text-caption text-ink-2">Jakkur, radar water and rain</p><Chart deps={[series]} draw={(el) => waterRainChart(el, { months: series.months, s1: ser("L006")!.s1, rain: ser("L006")!.rain, events: [], docs: [], interventions: [], height: 150, compact: true })} /></> : null },
    { t: "Read the dry season",
      body: <>Each January to April, Landsat splits every lake into water, wet green, dry green and bare. Green means NDVI above {sv(S, "ndvi_green")}, split at NDMI {sv(S, "ndmi_threshold")}.</>,
      vis: shares("2017-03") && shares("2023-03") ? (
        <div className="flex flex-col gap-4">
          {[["2017-03", "Bellandur 2017"], ["2023-03", "Bellandur 2023, drained"]].map(([m, l]) => (
            <div key={m}><p className="mb-1.5 text-caption text-ink-2">{l}</p><StackBar shares={shares(m)!} /></div>
          ))}
          <p className="flex flex-wrap gap-x-3 gap-y-1 text-caption text-ink-2">{SHARE_KEYS.map((k) => <span key={k} className="inline-flex items-center gap-1.5"><span className="size-2 rounded-[2px]" style={{ background: `var(--${SHARE_TOKEN[k]})` }} />{SHARE_LABEL[k]}</span>)}</p>
        </div>) : null },
    { t: "Classify each lake",
      body: <>One dry-season rule, fixed before any result, gives each lake one of three behaviours. Two clustering methods check it, and their agreement sets the confidence.</>,
      vis: counts ? (
        <div className="flex flex-col gap-3">
          {CLASSES.map((c) => {
            const v = counts[c]; const max = Math.max(...CLASSES.map((k) => counts[k]?.total ?? 0));
            return v && (
              <div key={c} className="grid grid-cols-[1fr_2.5rem] items-center gap-3">
                <div><p className="mb-1 text-caption text-ink-2">{CLASS_LABEL[c]}</p><span className="block h-2.5 rounded-[3px]" style={{ width: `${(v.total / max) * 100}%`, background: classColor(c) }} /></div>
                <span className="text-right text-[1.125rem] font-semibold tabular-nums">{v.total}</span>
              </div>
            );
          })}
        </div>) : null },
    { t: "Detect switches",
      body: <>Three change detectors run on the radar series and a switch counts when two agree. They were tested on {sv(S, "independent_n")} news-reported events never used to tune them.</>,
      vis: series && ser("L114") ? <><p className="mb-1 text-caption text-ink-2">Nayandahalli, treated water arrives Feb 2023</p><Chart deps={[series]} draw={(el) => miniLine(el, { months: series.months, s1: ser("L114")!.s1, event: "2023-02", label: "Nayandahalli", from: "2020-01", height: 120 })} /></> : null },
    { t: "Score and test",
      body: <>The wetness score reads how wet each lake stays after a poor monsoon ({sv(S, "rain_p10_mm")} mm). Pollution board samples then tested hypotheses written down in advance.</>,
      vis: props.length && S ? <><p className="mb-1 text-caption text-ink-2">How much rain changes each lake</p><Chart deps={[props.length, S]} draw={(el) => slopeStrip(el, { lakes: props.filter((p) => p.rain_slope_per_100mm !== null).map((p) => ({ name: p.name, slope: p.rain_slope_per_100mm! })), band: 0.05, med: sv(S, "slope_median"), height: 176 })} /></> : null },
  ];

  const before: [ReactNode, string, ReactNode][] = [
    [counts ? `${counts["persistent open water"]?.total} / ${counts["weed-covered water"]?.total} / ${counts["low water / dry vegetated bed"]?.total}` : "–", "Lake classes", "Open water, weed-covered, and low water or dry bed"],
    [signed(nv("slope_median")), "Rain dependence", "Median change in dry-season wetness per 100 mm of monsoon rain"],
    [`${sv(S, "independent_hits")} of ${sv(S, "independent_n")}`, "Switch detection", <>Reported changes found; {sv(S, "lag_bellandur_2019")} and {sv(S, "lag_varthur_2019")} months late on the 2019 drains</>],
    [h1.length ? `p = ${num(h1[0].p_one_sided)}` : "–", "Wetness and pollution, H1", "Not supported: wetter lakes had lower ammonia and fecal coliform, not higher"],
    ["Untested", "Wetness score and BOD, H2", <>Could not be tested: at most three overlapping years per lake, against a {sv(S, "score_min_years")}-year minimum</>],
  ];
  const after: [ReactNode, string, ReactNode][] = [
    [`${Math.round((nv("large_plant_km")?.["weed-covered water"] ?? 0) * 1000)} m`, "Large sewage plants", <>Median distance from a weed-covered lake; only {counts?.["weed-covered water"]?.total ?? "–"} such lakes</>],
    ["No link", "Built-up catchments", "No difference between the three classes"],
    [num(cnnA, 2), "Neural network", <>Agreement with the dry-season rule, against {num(nv("ari_kmeans_fingerprint_vs_rule"), 2)} for plain k-means: no real gain</>],
    ["No link", "Wetness and all KSPCB values", "No relation for any water-quality parameter"],
  ];
  const ResultRows = ({ rows, dim }: { rows: [ReactNode, string, ReactNode][]; dim?: boolean }) => (
    <ul className="m-0 list-none p-0">
      {rows.map(([fig, name, text]) => (
        <li key={name} className="grid grid-cols-[7.5rem_1fr] items-baseline gap-5 border-t border-[rgb(255_255_255/0.07)] py-4 first:border-t-0 sm:grid-cols-[9rem_1fr]">
          <span className={`text-[1.375rem] font-semibold tracking-[-0.02em] tabular-nums ${dim ? "text-ink-2" : ""}`}>{fig}</span>
          <span><span className="block text-ui font-semibold">{name}</span><span className="mt-0.5 block text-label text-ink-2">{text}</span></span>
        </li>
      ))}
    </ul>
  );

  return (
    <StatsContext.Provider value={stats}>
      <NavPill page="methods" />

      {/* hero: title beside the stack of real data layers */}
      <header className="mx-auto grid max-w-[76rem] items-center gap-6 px-4 pt-28 pb-6 sm:px-6 md:px-8 lg:grid-cols-[1fr_1.05fr] lg:gap-10 lg:pt-32">
        <div>
          <h1 className="max-w-[14ch] text-[clamp(2.4rem,5vw,4.25rem)] leading-[1.03] tracking-[-0.035em]">{titleCase("How we read the lakes from space")}</h1>
          <p className="mt-6 max-w-[34rem] text-lede text-ink-2">Ten years of satellite images, stacked lake by lake and month by month, then checked against news reports and the pollution board’s samples.</p>
          <dl className="mt-10 grid max-w-[30rem] grid-cols-3 gap-6 border-t border-[rgb(255_255_255/0.12)] pt-5">
            {[[sv(S, "n_lakes"), "lakes"], [int(nv("n_lake_years")), "lake-years"], ["3", "satellites"]].map(([v, l]) => (
              <div key={String(l)}><dt className="sr-only">{l}</dt><dd className="m-0 text-[1.75rem] font-semibold tracking-[-0.03em] tabular-nums">{v}</dd><p className="text-caption text-ink-2">{l}</p></div>
            ))}
          </dl>
          {failed && <p role="alert" className="mt-6 max-w-[34rem] rounded-[12px] bg-[rgb(255_255_255/0.05)] p-4 text-ui">Some figures did not load. Reload the page, or rebuild the data with <code>scripts/12_build_web_data.py</code>.</p>}
        </div>
        {basemap && lakes && chains && city
          ? <LayerStack basemap={basemap} lakes={lakes} chains={chains} city={city} />
          : <div className="aspect-[1/0.9] w-full max-w-[36rem]" aria-hidden="true" />}
      </header>

      <div className="mx-auto grid max-w-[76rem] gap-10 px-4 pt-12 pb-24 sm:px-6 md:px-8 lg:grid-cols-[12rem_1fr] lg:gap-16">
        <nav aria-label="On this page" className="max-lg:hidden">
          <ul className="sticky top-28 m-0 flex list-none flex-col gap-1 p-0 text-label">
            {TOC.map(([id, label]) => (
              <li key={id}>
                <a href={`#${id}`} aria-current={here === id ? "true" : undefined}
                  className={`block rounded-[8px] px-3 py-1.5 no-underline transition-colors duration-150 ${here === id ? "bg-[rgb(255_255_255/0.07)] text-ink" : "text-ink-2 hover:text-ink"}`}>{titleCase(label)}</a>
              </li>
            ))}
          </ul>
        </nav>

        <main className="min-w-0">
          <Sec id="pipeline" title="Pipeline" intro="Six steps, each building only on the one before it. Every threshold was fixed before the results were seen.">
            <ol className="m-0 list-none p-0">
              {steps.map((s, i) => (
                <li key={s.t} className="relative grid gap-5 pb-12 last:pb-0 md:grid-cols-[2.75rem_1fr_1.1fr] md:gap-8">
                  {i < steps.length - 1 && <span aria-hidden="true" className="absolute top-12 bottom-0 left-[1.375rem] w-px bg-[rgb(255_255_255/0.1)] max-md:hidden" />}
                  <span className="grid size-11 place-items-center rounded-full bg-[#1b1a17] text-ui font-semibold tabular-nums ring-1 ring-[rgb(255_255_255/0.14)]">{i + 1}</span>
                  <div className="md:pt-2.5">
                    <h3 className="text-[1.1875rem] font-semibold tracking-[-0.01em]">{titleCase(s.t)}</h3>
                    <p className="mt-2 text-ui text-ink-2">{s.body}</p>
                  </div>
                  <div className="md:pt-1">{s.vis ? <Frame>{s.vis}</Frame> : <div className="h-40 rounded-[16px] bg-[rgb(255_255_255/0.03)]" />}</div>
                </li>
              ))}
            </ol>
          </Sec>

          <Sec id="results" title="Results" intro="What we committed to before looking is kept apart from what we checked afterwards. The second group points to leads, not findings.">
            <div className="grid gap-10 xl:grid-cols-2 xl:gap-12">
              <div><h3 className="mb-3 text-label font-semibold text-ink">{titleCase("Decided before the analysis")}</h3><ResultRows rows={before} /></div>
              <div><h3 className="mb-3 text-label font-semibold text-ink-2">{titleCase("Added after the main results")}</h3><ResultRows rows={after} dim /></div>
            </div>
          </Sec>

          <Sec id="data" title="Data" intro={`Nine open datasets. Pollution board samples cover ${month(sv(S, "kspcb_first_month"))} to ${month(sv(S, "kspcb_last_month"))}.`}>
            <div className="grid gap-8 md:grid-cols-3">
              {SOURCE_GROUPS.map(([g, items]) => (
                <div key={g}>
                  <h3 className="mb-3 text-label font-semibold">{titleCase(g)}</h3>
                  <ul className="m-0 flex list-none flex-col gap-2 p-0">
                    {items.map(([name, use, url]) => (
                      <li key={name}>
                        <a href={url} target="_blank" rel="noreferrer" className="group block rounded-[12px] bg-[rgb(255_255_255/0.035)] p-4 no-underline ring-1 ring-[rgb(255_255_255/0.06)] transition-colors duration-150 ring-inset hover:bg-[rgb(255_255_255/0.06)]">
                          <span className="flex items-center justify-between gap-2 text-ui font-medium text-ink">{name}<ArrowUpRight size={14} className="text-ink-3 transition-colors group-hover:text-ink" /></span>
                          <span className="mt-1 block text-label text-ink-2">{use}</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </Sec>

          <Sec id="limits" title="Limitations">
            <dl className="m-0 grid gap-x-10 gap-y-7 md:grid-cols-2">
              {[
                ["Green is not always wet", <>NDVI cannot separate floating weeds from grass on a dry bed, and the wet and dry split was tuned on two lakes. Kaggadasapura’s weeds read as dry vegetation.</>],
                ["Switches can be late", <>The method was {sv(S, "lag_bellandur_2019")} months late on Bellandur’s 2019 drain, and lakes with no reported change still show about {sv(S, "false_alarm_rate")} switches a year.</>],
                ["Fewer radar passes after 2021", "Sentinel-1B failed in December 2021 and Sentinel-1C only arrived in 2025. This is not corrected."],
                ["A surface model, not a terrain model", "GLO-30 includes buildings and trees, so catchments and lake chains are approximate."],
                ["No accuracy figure", "No lake is labelled rain-fed, so a supervised classifier could not be trained and no accuracy is claimed."],
                ["Dates from news reports", "The 2019 drain start dates are approximate, and October 2026 rain is missing."],
              ].map(([t, b]) => (
                <div key={String(t)} className="border-l-2 border-[rgb(255_255_255/0.12)] pl-4"><dt className="text-ui font-semibold">{typeof t === "string" ? titleCase(t) : t}</dt><dd className="m-0 mt-1.5 text-ui text-ink-2">{b}</dd></div>
              ))}
            </dl>
          </Sec>

          <Sec id="future" title="Future work">
            <ol className="m-0 grid list-none gap-4 p-0 md:grid-cols-3">
              {[["More water-quality years", "Three or more overlapping years of samples per lake would make the H2 test possible."],
                ["Ground truth", "Field visits, or lakes labelled rain-fed, would allow a supervised classifier and an honest accuracy."],
                ["A bare-earth terrain model", "A DTM instead of a surface model would make catchments and chains trustworthy."]].map(([t, b]) => (
                <li key={t} className="rounded-[16px] bg-[rgb(255_255_255/0.035)] p-5 ring-1 ring-[rgb(255_255_255/0.06)] ring-inset">
                  <h3 className="text-ui font-semibold">{titleCase(t)}</h3><p className="mt-1.5 text-label text-ink-2">{b}</p>
                </li>
              ))}
            </ol>
          </Sec>

          <Sec id="downloads" title="Downloads" intro="The main tables behind the site, exactly as the analysis produced them.">
            {!manifest && !failed && <p className="text-ui text-ink-2">Loading the file list</p>}
            <ul className="m-0 grid list-none gap-2 p-0 md:grid-cols-2">
              {(manifest?.files ?? []).filter((f) => f.file.startsWith("csv/")).map((f) => (
                <li key={f.file}>
                  <a href={asset(`/data/${f.file}`)} download className="group flex items-center gap-4 rounded-[12px] bg-[rgb(255_255_255/0.035)] p-4 no-underline ring-1 ring-[rgb(255_255_255/0.06)] transition-colors duration-150 ring-inset hover:bg-[rgb(255_255_255/0.06)]">
                    <span className="grid size-10 shrink-0 place-items-center rounded-[10px] bg-[rgb(255_255_255/0.06)] text-ink-2 transition-colors group-hover:text-ink"><DownloadSimple size={18} /></span>
                    <span className="min-w-0">
                      <span className="block truncate text-ui font-medium text-ink">{f.description}</span>
                      <span className="block truncate text-caption text-ink-3">{f.file.replace("csv/", "")}, {Math.max(1, Math.round(f.bytes / 1024))} kB</span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
            <p className="mt-5 text-caption text-ink-3">Every file on the site and its source is listed in the <a href={asset("/data/manifest.json")} className="text-ink-2 hover:text-ink">data manifest</a>.</p>
          </Sec>

          <Sec id="team" title="Team">
            <div className="overflow-hidden rounded-[20px] ring-1 ring-[rgb(255_255_255/0.08)]">
              <div className="relative h-32 overflow-hidden">
                <img src={asset("/data/scenes_s2/s2_Bellandur_2023.webp")} alt="" aria-hidden="true" className="h-full w-full object-cover opacity-70" />
                <div aria-hidden="true" className="absolute inset-0 bg-[linear-gradient(180deg,rgb(17_16_14/0)_0%,#161512_100%)]" />
              </div>
              <div className="bg-[#161512] px-6 pb-7 sm:px-8">
                <p className="text-caption text-ink-2">DAS703, Geographic Information System</p>
                <p className="mt-1 max-w-[36rem] text-[1.1875rem] font-semibold leading-snug tracking-[-0.01em]">Sewage Fingerprint: identifying sewage-fed lakes in Bengaluru from satellite time series</p>
                <ul className="mt-6 grid list-none gap-3 p-0 sm:grid-cols-2">
                  {[["Shrey Modi", "SM", "BT2024125"], ["Dev Kumar Taggar", "DT", "BT2024158"]].map(([name, ini, roll]) => (
                    <li key={name} className="flex items-center gap-3">
                      <span aria-hidden="true" className="grid size-11 shrink-0 place-items-center rounded-full bg-[rgb(255_255_255/0.08)] text-label font-semibold ring-1 ring-[rgb(255_255_255/0.12)]">{ini}</span>
                      <span><span className="block text-[1.0625rem] font-medium">{name}</span><span className="block text-label text-ink-2 tabular-nums">Roll no. {roll}</span></span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </Sec>
        </main>
      </div>

      <footer className="border-t border-[rgb(255_255_255/0.08)] px-4 py-10 text-caption text-ink-3 sm:px-6 md:px-8">
        <div className="mx-auto max-w-[76rem]">Lakes © OpenStreetMap contributors. Contains modified Copernicus Sentinel data. Landsat courtesy of USGS.</div>
      </footer>
    </StatsContext.Provider>
  );
}
