import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { motion, useReducedMotion } from "motion/react";
import { ArrowRight, CheckCircle, XCircle } from "@phosphor-icons/react";
import { DataError, load, type Events, type FC, type LakeFeature, type LakeProps, type Series, type Stats } from "../lib/data";
import { CLASSES, CLASS_LABEL, classColor } from "../lib/theme";
import { int, km, month, num, signed, titleCase } from "../lib/format";
import { StatsContext, sv } from "../lib/stats";
import { Chart } from "../components/Chart";
import { Key, NavPill, swatch } from "../components/ui";
import { waterRainChart, SHARE_KEYS, SHARE_LABEL, SHARE_TOKEN } from "../lib/charts";
import { CITY_VIEW, LakeMap, centroid, prefersLite, type Camera, type ColorBy, type Overlay } from "../map/lakeMap";
import { scrollToY, useSmoothScroll } from "../lib/smoothScroll";
import { SearchBox } from "../explore/Controls";
import { h1Dots, miniLine, rainBars, slopeStrip } from "./storyCharts";
import { asset } from "../lib/asset";

interface Scene { lake_id: string; lake: string; month: string; scene_date: string; file: string; width: number; height: number; outline: number[][][]; jan_apr_shares: Record<string, number> | null }
interface SceneS2 { lake_id: string; lake: string; year: number; file: string; width: number; height: number }
interface H1 { results: Record<string, any>[]; units: { lake_id: string; group: string; ammonical_n_mg_l: number | null; fecal_coliform_mpn_100ml: number | null }[] }
interface StepState { cam: Camera | ((c: (id: string) => [number, number]) => Camera); terrain: number | null; by: ColorBy; emphasis: string[] | "weed" | null; overlays: Overlay[]; dim?: number }

const STEPS: Record<string, StepState> = {
  hero: { cam: { center: [77.6, 12.975], zoom: 10.75, pitch: 52, bearing: -18 }, terrain: 2.2, by: "class", emphasis: null, overlays: [] },
  jakkur: { cam: (c) => ({ center: c("L006"), zoom: 13.5, pitch: 58, bearing: 28 }), terrain: 2.2, by: "class", emphasis: ["L006"], overlays: [] },
  sensors: { cam: (c) => ({ center: c("L001"), zoom: 12.6, pitch: 48, bearing: -12 }), terrain: 2, by: "class", emphasis: ["L001"], overlays: [] },
  classes: { cam: { ...CITY_VIEW, zoom: 11.05 }, terrain: null, by: "class", emphasis: null, overlays: [] },
  rain: { cam: { center: [77.6, 12.975], zoom: 11.1, pitch: 38, bearing: 8 }, terrain: 1.6, by: "score", emphasis: null, overlays: [] },
  changes: { cam: { center: [77.575, 13.0], zoom: 11.05, pitch: 40, bearing: -6 }, terrain: 1.6, by: "current", emphasis: ["L114", "L014", "L010", "L007", "L037", "L045"], overlays: [] },
  quality: { cam: { ...CITY_VIEW, zoom: 11.05 }, terrain: null, by: "class", emphasis: null, overlays: ["stations"], dim: 0.35 },
  source: { cam: { center: [77.655, 12.94], zoom: 11.55, pitch: 62, bearing: -32 }, terrain: 3, by: "class", emphasis: "weed", overlays: ["chains", "plants"] },
  limits: { cam: { center: [77.6, 12.975], zoom: 10.95, pitch: 30, bearing: 0 }, terrain: 1.4, by: "class", emphasis: null, overlays: [], dim: 0.4 },
  explore: { cam: { center: [77.6, 12.975], zoom: 10.6, pitch: 50, bearing: 20 }, terrain: 2, by: "class", emphasis: null, overlays: [], dim: 0.2 },
};
const CHAPTERS: [string, string][] = [
  ["hero", "Opening"], ["jakkur", "A lake built for rain"], ["sensors", "What satellites see"], ["classes", "Three behaviours"],
  ["rain", "Rain no longer decides"], ["changes", "Lakes that changed"], ["quality", "Wet is not dirty"],
  ["source", "Where the water comes from"], ["limits", "What this means"], ["explore", "Explore"],
];
const OVERLAY_FILE: Record<Overlay, string> = { catchments: "catchments.geojson", chains: "chains.geojson", plants: "plants_large.geojson", stations: "kspcb_stations.geojson" };

// ---------------------------------------------------------------- one card system for every chapter
/** A tall scroll section whose card stays pinned in view; only the active chapter's card is shown. */
function useNarrow() {
  const q = "(max-width: 767px)";
  const [n, setN] = useState(() => window.matchMedia(q).matches);
  useEffect(() => { const mq = window.matchMedia(q); const on = () => setN(mq.matches); mq.addEventListener("change", on); return () => mq.removeEventListener("change", on); }, []);
  return n;
}
function Chapter({ id, active, children }: { id: string; active: string; children: ReactNode }) {
  const reduce = useReducedMotion();
  const narrow = useNarrow();
  const on = active === id;
  if (narrow) {
    // phones: ordinary page flow, one card per screen, nothing that captures the swipe
    return (
      <section data-step={id} id={id} className="relative flex min-h-[100svh] items-center px-3 py-20">
        <article className="panel flex w-full flex-col rounded-[24px]">{children}</article>
      </section>
    );
  }
  return (
    <section data-step={id} id={id} className="relative h-[170svh]">
      <div className="sticky top-0 flex h-svh items-center px-6 pt-16 md:px-[5vw]">
        <motion.article initial={false} animate={{ opacity: on ? 1 : 0, y: on ? 0 : 12 }} transition={{ duration: reduce ? 0 : 0.35, ease: [0.2, 0, 0, 1] }}
          style={{ pointerEvents: on ? "auto" : "none" }}
          className="panel no-scrollbar flex max-h-[calc(100svh-7.5rem)] w-full max-w-[34rem] flex-col overflow-y-auto rounded-[24px] will-change-[opacity,transform]">
          {children}
        </motion.article>
      </div>
    </section>
  );
}
function Head({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="px-6 pt-6 sm:px-8 sm:pt-8">
      <h2 className="text-[clamp(1.5rem,2.2vw,1.875rem)] leading-[1.12] tracking-[-0.02em] text-balance">{titleCase(title)}</h2>
      <p className="mt-3 text-ui leading-relaxed text-ink-2">{children}</p>
    </div>
  );
}
/** The visual of a card always sits in the same inset frame. */
function Visual({ children }: { children: ReactNode }) {
  return <div className="mx-6 mt-5 rounded-[16px] bg-[rgb(255_255_255/0.035)] p-4 ring-1 ring-[rgb(255_255_255/0.06)] ring-inset sm:mx-8">{children}</div>;
}
function Foot({ children, files }: { children?: ReactNode; files: string[] }) {
  return (
    <div className="mt-5 px-6 pb-6 sm:px-8 sm:pb-7">
      {children && <p className="text-caption text-ink-2">{children}</p>}
      <p className={`text-micro text-ink-3 ${children ? "mt-3" : ""}`}>Source: {files.join(", ")}</p>
    </div>
  );
}
function Stat({ value, label, note }: { value: ReactNode; label: ReactNode; note?: ReactNode }) {
  return (
    <div className="mx-6 mt-5 flex items-baseline gap-4 sm:mx-8">
      <span className="text-[2.25rem] leading-none font-semibold tracking-[-0.03em] tabular-nums">{value}</span>
      <span className="text-label text-ink-2">{label}{note && <span className="block text-ink-3">{note}</span>}</span>
    </div>
  );
}
function StackBar({ shares }: { shares: Record<string, number> }) {
  return (
    <div className="flex h-2 gap-px overflow-hidden rounded-[3px]">
      {SHARE_KEYS.map((k) => (shares[k] ?? 0) > 0 && <span key={k} style={{ width: `${shares[k] * 100}%`, background: `var(--${SHARE_TOKEN[k]})` }} />)}
    </div>
  );
}

// ---------------------------------------------------------------- page
export function Story() {
  const [lakes, setLakes] = useState<LakeFeature[] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [series, setSeries] = useState<Series | null>(null);
  const [events, setEvents] = useState<Events | null>(null);
  const [scenes, setScenes] = useState<Scene[] | null>(null);
  const [s2, setS2] = useState<SceneS2[]>([]);
  const [h1, setH1] = useState<H1 | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState("hero");
  const [frameTick, setFrameTick] = useState(0);
  const resized = useRef(false);
  const mapEl = useRef<HTMLDivElement>(null);
  const lm = useRef<LakeMap | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const reduce = useReducedMotion();
  const lite = useMemo(() => prefersLite(), []);
  useSmoothScroll();

  useEffect(() => {
    let dead = false;
    Promise.all([load<FC>("lakes.geojson"), load<FC>("city.geojson")]).then(([l, city]) => {
      if (dead) return;
      const feats = l.features as unknown as LakeFeature[];
      setLakes(feats);
      lm.current = new LakeMap(mapEl.current!, feats, city, { interactive: false, lite, context: false, initial: { center: [77.6, 12.975], zoom: 9.9, pitch: 30, bearing: -30 } });
      lm.current.ready.then(() => { if (!dead) setMapReady(true); });
    }).catch((e) => !dead && setError(e instanceof DataError ? `${e.file} (${e.detail})` : String(e)));
    load<Stats>("stats.json").then((v) => !dead && setStats(v)).catch(() => {});
    load<Series>("series.json").then((v) => !dead && setSeries(v)).catch(() => {});
    load<Events>("events.json").then((v) => !dead && setEvents(v)).catch(() => {});
    load<{ scenes: Scene[] }>("scenes.json").then((v) => !dead && setScenes(v.scenes)).catch(() => {});
    load<{ scenes: SceneS2[] }>("scenes_s2/scenes_s2.json").then((v) => !dead && setS2(v.scenes)).catch(() => {});
    load<H1>("kspcb_h1.json").then((v) => !dead && setH1(v)).catch(() => {});
    return () => { dead = true; lm.current?.destroy(); };
  }, []);

  const props = useMemo(() => (lakes ?? []).map((f) => f.properties), [lakes]);
  const byId = useMemo(() => new Map(props.map((p) => [p.id, p])), [props]);
  const centers = useMemo(() => new Map((lakes ?? []).map((f) => [f.properties.id, centroid(f.geometry)])), [lakes]);
  const weedIds = useMemo(() => props.filter((p) => p.final_class === "weed-covered water").map((p) => p.id), [props]);

  // the chapter crossing the middle of the viewport is the active one
  useEffect(() => {
    let pending = 0;
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) {
        const id = (e.target as HTMLElement).dataset.step!;
        clearTimeout(pending);
        pending = window.setTimeout(() => setActive(id), 90);
      }
    }, { rootMargin: "-50% 0px -50% 0px" });
    document.querySelectorAll("[data-step]").forEach((n) => io.observe(n));
    return () => { io.disconnect(); clearTimeout(pending); };
  }, [lakes]);

  // apply the chapter's map state
  useEffect(() => {
    if (!mapReady || !lm.current) return;
    const m = lm.current, st = STEPS[active] ?? STEPS.hero;
    const c = (id: string) => centers.get(id) ?? CITY_VIEW.center;
    const cam = typeof st.cam === "function" ? st.cam(c) : st.cam;
    const wide = window.innerWidth >= 900;
    m.setColorBy(st.by);
    m.setEmphasis(st.emphasis === "weed" ? weedIds : st.emphasis);
    m.map.setPaintProperty("dim", "background-opacity", st.dim ?? 0.12);
    (Object.keys(OVERLAY_FILE) as Overlay[]).forEach((o) => {
      if (!st.overlays.includes(o)) { m.setOverlay(o, false); return; }
      load<FC>(OVERLAY_FILE[o]).then((d) => m.setOverlay(o, true, d)).catch(() => {});
    });
    // Frame the same share of the city on every display: the zooms above are tuned for a 1440 x 900 screen,
    // and are scaled by how much map area this screen leaves visible beside the card (and by its height).
    const W = window.innerWidth, H = window.innerHeight;
    // clear area = right of the text column (hero, 40rem) or of the card (34rem), whatever the type size
    const rem = active === "explore" ? 16 : parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    const padFor = (w: number, r = rem) => (active === "explore" ? 0
      : active === "hero" ? Math.min(w * 0.55, w * 0.05 + 40 * r + 24)
      : Math.min(w * 0.6, w * 0.05 + 34 * r + 32));
    const padLeft = wide ? padFor(W) : 0;
    const ratio = Math.min((W - padLeft) / (1440 - padFor(1440, 16)), H / 900);
    const dz = Math.max(-1.3, Math.min(0.4, Math.log2(ratio)));
    const tall = !wide && active === "hero";
    m.fly({ ...cam, zoom: cam.zoom + (tall ? Math.max(dz, -0.85) : dz) }, {
      terrain: lite ? null : st.terrain, duration: resized.current ? 0 : lite ? 900 : active === "hero" ? 1800 : 1300,
      padLeft, padTop: tall ? H * 0.5 : 0 });
    resized.current = false;
  }, [active, mapReady, centers, weedIds, reduce, lite, frameTick]);

  // re-frame without animation when the window is resized or a phone rotates
  useEffect(() => {
    let t = 0;
    const on = () => { clearTimeout(t); t = window.setTimeout(() => { resized.current = true; setFrameTick((n) => n + 1); }, 200); };
    window.addEventListener("resize", on);
    return () => { window.removeEventListener("resize", on); clearTimeout(t); };
  }, []);


  const goTo = (id: string) => {
    const el = document.getElementById(id);
    if (!el) return;
    const y = id === "hero" ? 0 : el.offsetTop + (id === "explore" ? 0 : el.offsetHeight * 0.3);
    scrollToY(y, !reduce);
  };

  const S = stats;
  const fcc = sv(S, "class_counts") as Record<string, { total: number; high: number; moderate: number; low: number }> | "–";
  const h1r = (p: string) => (h1?.results ?? []).find((r) => r.parameter === p);
  const lake = (id: string): LakeProps | undefined => byId.get(id);
  const ser = (id: string) => series?.lakes[id];
  const scene = (lakeName: string, m: string) => scenes?.find((s) => s.lake === lakeName && s.month === m);
  const expl = sv(S, "exploratory_quality");
  const rhos = Array.isArray(expl) ? expl.filter((r: any) => r.predictor === "wetness").map((r: any) => r.spearman_rho as number) : [];
  const nv = (k: string) => (sv(S, k) === "–" ? null : sv(S, k));

  if (error) return (
    <div className="grid min-h-svh place-items-center p-6">
      <div className="panel max-w-lg rounded-[24px] p-8">
        <h1 className="text-h3">{titleCase("The story data did not load")}</h1>
        <p className="mt-2 text-ui text-ink-2">Could not read <code className="text-ink">{error}</code>. Reload the page, or rebuild the data with <code className="text-ink">scripts/12_build_web_data.py</code>.</p>
        <button type="button" onClick={() => location.reload()} className="mt-5 cursor-pointer rounded-[12px] bg-[#f6f4ef] px-4 py-2.5 text-label font-medium text-[#11100e]">Reload</button>
      </div>
    </div>
  );

  return (
    <StatsContext.Provider value={stats}>
      <NavPill page="story" />
      <div aria-hidden="true" className="fixed inset-0"><div ref={mapEl} className="h-full w-full" /></div>
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 max-md:hidden bg-[linear-gradient(90deg,rgb(17_16_14/0.6)_0%,rgb(17_16_14/0.2)_42%,rgb(17_16_14/0)_66%)] max-xl:bg-[linear-gradient(90deg,rgb(17_16_14/0.78)_0%,rgb(17_16_14/0.5)_45%,rgb(17_16_14/0)_72%)]" />
      <div aria-hidden="true" className={`pointer-events-none fixed inset-0 transition-opacity duration-300 md:hidden bg-[linear-gradient(180deg,rgb(17_16_14/0.9)_0%,rgb(17_16_14/0.55)_45%,rgb(17_16_14/0)_70%)] ${active === "hero" ? "opacity-100" : "opacity-0"}`} />
      {!mapReady && <div className="fixed inset-0 grid place-items-center bg-[#11100e]" role="status"><p className="text-ui text-ink-2">Loading the satellite map</p></div>}

      {/* chapter rail: jump between chapters while presenting */}
      <nav aria-label="Chapters" className="fixed top-1/2 right-4 z-40 hidden -translate-y-1/2 flex-col items-end gap-1 lg:flex">
        {CHAPTERS.map(([id, label]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-label={label} aria-current={active === id ? "step" : undefined}
            className="group flex h-6 cursor-pointer items-center gap-3">
            <span className="rounded-[6px] bg-[rgb(17_16_14/0.85)] px-2 py-0.5 text-caption text-ink opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">{titleCase(label)}</span>
            <span className={`h-0.5 rounded-full transition-[width,background-color] duration-200 ${active === id ? "w-6 bg-ink" : "w-3 bg-ink-3 group-hover:bg-ink-2"}`} />
          </button>
        ))}
      </nav>

      <main className="relative">
        {/* 1 opening */}
        <section data-step="hero" id="hero" className="relative flex min-h-svh items-start px-4 pt-24 pb-12 sm:px-6 md:items-center md:px-[5vw]">
          <div className="max-w-[40rem]">
            <motion.h1 initial={reduce ? false : { opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease: [0.2, 0, 0, 1] }}
              className="text-[clamp(2.3rem,4.3vw,4.1rem)] leading-[1.03] tracking-[-0.035em] text-balance [text-shadow:0_2px_24px_rgb(0_0_0/0.45)]">
              {titleCase("Most of Bengaluru’s lakes stay wet through the dry season, whatever the monsoon brings")}
            </motion.h1>
            <motion.p initial={reduce ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.2, ease: [0.2, 0, 0, 1] }}
              className="mt-6 max-w-[36rem] text-lede text-ink-2 [text-shadow:0_1px_12px_rgb(0_0_0/0.5)]">
              We read 117 lakes from space, 2017–2026, to see which are fed by something other than rain, and when that changes.
            </motion.p>
            <motion.div initial={reduce ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.35, ease: [0.2, 0, 0, 1] }}
              className="mt-8 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap sm:items-center">
              <a href="/explore" className="inline-flex h-12 items-center justify-center gap-2 rounded-[12px] bg-[#f6f4ef] px-5 text-ui font-semibold whitespace-nowrap text-[#11100e] no-underline transition-transform duration-150 active:scale-[0.98] sm:px-6">Explore the lakes <ArrowRight size={16} weight="bold" /></a>
              <button type="button" onClick={() => goTo("jakkur")} className="glass inline-flex h-12 cursor-pointer items-center justify-center rounded-[12px] px-5 text-ui font-medium whitespace-nowrap sm:px-6">Read the story</button>
            </motion.div>
            <dl className="mt-10 grid max-w-[38rem] grid-cols-3 gap-4 border-t border-[rgb(255_255_255/0.14)] pt-5 max-sm:hidden sm:gap-8">
              {[[sv(S, "n_lakes"), "lakes of 3 ha or more"], [sv(S, "n_persistent"), "stay wet in the dry season"], [signed(nv("slope_median")), "wetness change per 100 mm of rain"]].map(([v, l]) => (
                <div key={String(l)}><dt className="sr-only">{l}</dt><dd className="m-0 text-[clamp(1.35rem,2.4vw,2.1rem)] font-semibold tracking-[-0.03em] tabular-nums [text-shadow:0_1px_12px_rgb(0_0_0/0.5)]">{v}</dd><p className="mt-1 text-caption text-ink-2 [text-shadow:0_1px_8px_rgb(0_0_0/0.6)]">{l}</p></div>
              ))}
            </dl>
          </div>
        </section>

        {/* 2 a lake built for rain */}
        <Chapter id="jakkur" active={active}>
          <Head title="Jakkur stays full in every month, wet or dry">
            A lake fed only by rain would swell after the monsoon and shrink by April. Jakkur, which receives treated wastewater, barely moves.
          </Head>
          <Visual>
            {series && ser("L006") && <Chart deps={[series]} draw={(el) => waterRainChart(el, { months: series.months, s1: ser("L006")!.s1, rain: ser("L006")!.rain, events: [], docs: [], interventions: [], height: 190, compact: true })} />}
            <Key items={[[<span className="inline-block h-0.5 w-4 rounded bg-open" />, "Radar water share"], [<span className="inline-block h-3 w-2 rounded-[2px] bg-ink-3" />, "Rain, mm"], [<span className="inline-block size-2.5 rounded-[3px] bg-[rgb(255_255_255/0.12)]" />, "Jan–Apr"]]} />
          </Visual>
          {lake("L006") && <Stat value={num(lake("L006")!.score)} label={<>dry-season wetness score, rank {lake("L006")!.score_rank} of {sv(S, "n_scored")}</>} />}
          <Foot files={["outputs/monthly_series.csv", "outputs/score/dry_season_wetness_scores.csv"]}>No lake in the study is labelled rain-fed, so the rain-fed pattern is described, not drawn.</Foot>
        </Chapter>

        {/* 3 what satellites see */}
        <Chapter id="sensors" active={active}>
          <Head title="Radar finds the water; Landsat finds the weeds">
            Radar sees open water every month, through monsoon cloud. In the dry season Landsat adds what radar misses: weed mats covering water that is still there.
          </Head>
          <Visual>
            <div className="grid grid-cols-2 gap-3">
              {[scene("Bellandur", "2017-03"), scene("Bellandur", "2023-03")].map((sc) => sc && (
                <figure key={sc.file} className="m-0">
                  <div className="relative overflow-hidden rounded-[10px]">
                    {(() => { const hi = s2.find((x) => x.lake_id === sc.lake_id && String(x.year) === sc.month.slice(0, 4));
                      return hi
                        ? <img src={asset(`/data/${hi.file}`)} width={hi.width} height={hi.height} loading="lazy" decoding="async" alt={`Sentinel-2 view of Bellandur Lake, January to April ${hi.year}`} className="block h-auto w-full" />
                        : <img src={asset(`/data/${sc.file}`)} width={sc.width} height={sc.height} loading="lazy" alt={`Landsat view of Bellandur Lake, ${sc.scene_date}`} className="block h-auto w-full [image-rendering:pixelated]" />; })()}
                    <svg viewBox={`0 0 ${sc.width} ${sc.height}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden="true">
                      {sc.outline.map((r, i) => <polygon key={i} points={r.map((p) => p.join(",")).join(" ")} fill="none" stroke="#fff" strokeWidth="1.5" strokeOpacity="0.85" vectorEffect="non-scaling-stroke" />)}
                    </svg>
                  </div>
                  <figcaption className="mt-2.5">
                    <p className="flex justify-between text-label font-medium"><span>Bellandur, {sc.month.slice(0, 4)}</span><span className="text-ink-2">{sc.month.startsWith("2017") ? "Before draining" : "After draining"}</span></p>
                    {sc.jan_apr_shares && <div className="mt-2"><StackBar shares={sc.jan_apr_shares} /></div>}
                  </figcaption>
                </figure>
              ))}
            </div>
            <Key items={SHARE_KEYS.map((k) => [swatch(`var(--${SHARE_TOKEN[k]})`), SHARE_LABEL[k]] as [ReactNode, string])} />
          </Visual>
          <Foot files={["web/public/data/scenes_s2/scenes_s2.json", "outputs/landsat_dry_season_yearly.csv"]}>
            Wet green fell from {Math.round((scene("Bellandur", "2017-03")?.jan_apr_shares?.wet_green ?? 0) * 100)} % to {Math.round((scene("Bellandur", "2023-03")?.jan_apr_shares?.wet_green ?? 0) * 100)} % of the lake. Images are Sentinel-2 at 10 m; the shares come from Landsat. Green means NDVI above {sv(S, "ndvi_green")}, split into wet and dry at NDMI {sv(S, "ndmi_threshold")}.
          </Foot>
        </Chapter>

        {/* 4 three behaviours */}
        <Chapter id="classes" active={active}>
          <Head title="Most lakes hold open water; no weed-covered lake is certain">
            One dry-season rule, fixed before the results, sorts every lake. Two clustering methods check it, and paler shades mark where they disagree.
          </Head>
          <Visual>
            <div className="flex flex-col gap-4">
              {fcc !== "–" && CLASSES.map((c) => {
                const v = fcc[c]; if (!v) return null;
                return (
                  <div key={c}>
                    <div className="flex items-baseline justify-between gap-3"><span className="flex items-center gap-2 text-ui"><span className="size-2.5 rounded-full" style={{ background: classColor(c) }} />{CLASS_LABEL[c]}</span><span className="text-[1.5rem] font-semibold tracking-[-0.02em] tabular-nums">{v.total}</span></div>
                    <div className="mt-2 flex h-2 gap-px overflow-hidden rounded-[3px]">
                      {(["high", "moderate", "low"] as const).map((k) => v[k] > 0 && <span key={k} style={{ width: `${(v[k] / v.total) * 100}%`, background: classColor(c, k) }} />)}
                    </div>
                    <p className="mt-1.5 text-caption text-ink-2">{v.high} high, {v.moderate} moderate, {v.low} low confidence</p>
                  </div>
                );
              })}
            </div>
          </Visual>
          <Foot files={["outputs/classification/final_class_counts.csv"]} />
        </Chapter>

        {/* 5 rain no longer decides */}
        <Chapter id="rain" active={active}>
          <Head title="A wet monsoon or a dry one, the lakes look the same by April">
            For each lake we fitted dry-season wetness against the previous monsoon’s rain. The slopes cluster at zero, although rain ranged from {int(nv("rain_min_mm"))} to {int(nv("rain_max_mm"))} mm.
          </Head>
          <Visual>
            {props.length > 0 && S && <Chart deps={[props.length, S]} draw={(el) => slopeStrip(el, { lakes: props.filter((p) => p.rain_slope_per_100mm !== null).map((p) => ({ name: p.name, slope: p.rain_slope_per_100mm! })), band: 0.05, med: sv(S, "slope_median"), height: 150 })} />}
            <p className="mt-4 text-caption text-ink-2">Monsoon rain over the lakes by year, mm</p>
            {S && <Chart className="mt-1" deps={[S]} draw={(el) => rainBars(el, sv(S, "city_rain_by_wy"))} />}
          </Visual>
          <Foot files={["outputs/score/dry_season_wetness_scores.csv", "outputs/score/dry_season_wetness_lake_years.csv"]}>
            Each dot is a lake; {sv(S, "slope_n_beyond_005")} of {sv(S, "slope_n")} fall outside ±0.05. So the wetness score measures persistence, not pollution.
          </Foot>
        </Chapter>

        {/* 6 we caught lakes changing */}
        <Chapter id="changes" active={active}>
          <Head title="Satellites caught documented lake changes, Nayandahalli to the month">
            The method found {sv(S, "independent_hits")} of {sv(S, "independent_n")} changes reported in the news, none of which were used to build it.
          </Head>
          <Visual>
            {series && (
              <div className="grid grid-cols-3 gap-3">
                {[["L114", "2023-02", "Filled"], ["L014", "2026-02", "Drained"], ["L010", "2026-02", "Drained"]].map(([id, ev, what]) => ser(id) && (
                  <div key={id}>
                    <p className="truncate text-label font-medium">{lake(id)?.name.replace(" Lake", "")}</p>
                    <p className="text-micro text-ink-2">{what}, {month(ev)}</p>
                    <Chart className="mt-1" deps={[series]} draw={(el) => miniLine(el, { months: series.months, s1: ser(id)!.s1, event: ev, label: lake(id)?.name ?? id, from: "2021-01", height: 76 })} />
                  </div>
                ))}
              </div>
            )}
            <ul className="mt-4 flex list-none flex-col p-0">
              {(events?.documented_events ?? []).map((e) => (
                <li key={`${e.lake_name}${e.date}`} className="flex h-8 items-center gap-2.5 border-t border-[rgb(255_255_255/0.06)] text-label first:border-t-0">
                  {e.detected ? <CheckCircle size={16} weight="fill" className="shrink-0 text-open" aria-label="Found" /> : <XCircle size={16} weight="fill" className="shrink-0 text-ink-3" aria-label="Missed" />}
                  <span className="w-[8.5rem] shrink-0 truncate font-medium">{e.lake_name.replace(" Lake", "")}</span>
                  <span className="w-[4.75rem] shrink-0 text-ink-2 tabular-nums">{month(e.date)}</span>
                  <span className="truncate text-ink-2">{e.detected ? (e.lag_months ? `${Math.abs(e.lag_months)} mo ${e.lag_months > 0 ? "late" : "early"}` : "same month") : "missed"}</span>
                  {e.urls[0] && <a href={e.urls[0]} target="_blank" rel="noreferrer" className="ml-auto shrink-0 text-caption text-ink-2 hover:text-ink">News</a>}
                </li>
              ))}
            </ul>
          </Visual>
          <Foot files={["outputs/switches/independent_test.csv", "outputs/switches/method_validation.csv"]}>
            Nayandahalli’s radar water went from {num(sv(S, "nayandahalli_switch")?.s1_12mo_before)} to {num(sv(S, "nayandahalli_switch")?.s1_12mo_after)} (12-month means). The method is slow on drains: {sv(S, "lag_bellandur_2019")} and {sv(S, "lag_varthur_2019")} months late in 2019, and lakes with no reported change still show about {sv(S, "false_alarm_rate")} switches a year.
          </Foot>
        </Chapter>

        {/* 7 does a wet lake mean a dirty lake */}
        <Chapter id="quality" active={active}>
          <Head title="Wetter lakes were not dirtier: our pre-declared test failed">
            Before looking, we predicted that lakes holding water all year would show more ammonia and fecal bacteria in the pollution board’s monthly samples. The data point the other way.
          </Head>
          <Visual>
            {h1 && ([["ammonical_n_mg_l", "Ammonical-N", "mg/L", 2], ["fecal_coliform_mpn_100ml", "Fecal coliform", "MPN/100 mL", 0]] as const).map(([k, lab, unit, dp], i) => {
              const r = h1r(k);
              return (
                <div key={k} className={i ? "mt-4 border-t border-[rgb(255_255_255/0.06)] pt-4" : ""}>
                  <p className="flex justify-between text-label"><span className="font-medium">{lab}</span>{r && <span className="text-ink-2 tabular-nums">p = {num(r.p_one_sided)}</span>}</p>
                  <Chart className="mt-1" deps={[h1]} draw={(el) => h1Dots(el, { persistent: h1.units.filter((u) => u.group === "persistent").map((u) => u[k] as number), low: h1.units.filter((u) => u.group !== "persistent").map((u) => u[k] as number), unit, label: lab, height: 104 })} />
                  {r && <p className="text-caption text-ink-2">Median {num(r.median_persistent, dp)} for persistent water against {num(r.median_low_water, dp)} for low water, {unit}</p>}
                </div>
              );
            })}
          </Visual>
          <Foot files={["outputs/validation/h1_results.csv", "outputs/validation/exploratory_quality_results.csv"]}>
            Samples from the Karnataka State Pollution Control Board, {int(nv("kspcb_paired_samples"))} of them across {sv(S, "kspcb_h1_lakes")} lakes, used only to check results. A later check of wetness against every parameter found no link either{rhos.length ? ` (ρ ${signed(Math.min(...rhos), 2)} to ${signed(Math.max(...rhos), 2)})` : ""}.
          </Foot>
        </Chapter>

        {/* 8 where the water comes from */}
        <Chapter id="source" active={active}>
          <Head title="Seven weed-covered lakes sit beside large sewage plants">
            Tracing flow over the terrain links lakes into chains: {sv(S, "bellandur_upstream")?.total ?? "–"} lakes drain towards Bellandur. The weed-covered lakes lie almost on top of the city’s large treatment plants.
          </Head>
          {S && (
            <>
              <Stat value={km(sv(S, "large_plant_km")?.["weed-covered water"])} label="median distance to a large plant" note={`Weed-covered lakes, n = ${weedIds.length}. Found after the main analysis`} />
              <Visual>
                <div className="flex flex-col gap-3">
                  {CLASSES.map((c) => {
                    const v = sv(S, "large_plant_km")?.[c] as number; const mx = Math.max(...CLASSES.map((k) => sv(S, "large_plant_km")?.[k] ?? 0));
                    return (
                      <div key={c} className="grid grid-cols-[8.5rem_1fr_4rem] items-center gap-3 text-label">
                        <span className="truncate text-ink-2">{CLASS_LABEL[c].replace(" / dry vegetated bed", "").replace("Persistent ", "")}</span>
                        <span className="block h-2 rounded-[3px]" style={{ width: `${Math.max(2, (v / mx) * 100)}%`, background: classColor(c) }} />
                        <span className="text-right font-medium tabular-nums">{km(v)}</span>
                      </div>
                    );
                  })}
                </div>
              </Visual>
            </>
          )}
          <Foot files={["outputs/catchments/rq5_posthoc_large_plants.csv", "outputs/catchments/rq5_lakes.csv"]}>
            Plants of {sv(S, "large_plant_min_ha")} ha or more from OpenStreetMap; Kruskal-Wallis p = {num(nv("large_plant_kw_p"), 3)}. An association from few lakes, not a cause. Built-up share of the catchment shows no link.
          </Foot>
        </Chapter>

        {/* 9 what this means */}
        <Chapter id="limits" active={active}>
          <Head title="A map of how lakes are fed, not how clean they are">
            The satellite record shows which lakes stay wet and when that changes. It does not rank their water quality.
          </Head>
          <Visual>
            <div className="grid gap-5 sm:grid-cols-2">
              <div>
                <p className="flex items-center gap-2 text-label font-semibold"><CheckCircle size={16} weight="fill" className="text-open" />Holds up</p>
                <ul className="mt-2 flex list-none flex-col gap-2 p-0 text-label text-ink-2">
                  <li>Three lake behaviours, checked two ways</li>
                  <li>Rain barely changes dry-season wetness</li>
                  <li>{sv(S, "independent_hits")} of {sv(S, "independent_n")} reported changes found</li>
                </ul>
              </div>
              <div>
                <p className="flex items-center gap-2 text-label font-semibold"><XCircle size={16} weight="fill" className="text-ink-3" />Does not</p>
                <ul className="mt-2 flex list-none flex-col gap-2 p-0 text-label text-ink-2">
                  <li>Ranking lakes by pollution</li>
                  <li>A neural network beating simple clustering</li>
                  <li>Any accuracy figure: no rain-fed labels exist</li>
                </ul>
              </div>
            </div>
          </Visual>
          <Foot files={["outputs/validation/h1_results.csv", "outputs/cnn_posthoc/comparison.csv"]}>
            Known limits: green cannot always be told apart from dry grass, switches can lag drains by up to {sv(S, "lag_bellandur_2019")} months, and the terrain model includes buildings. <a href="/methods" className="text-ink underline decoration-[rgb(255_255_255/0.3)] underline-offset-[0.2em] hover:decoration-ink">Read the methods</a>
          </Foot>
        </Chapter>

        {/* 10 explore */}
        <section data-step="explore" id="explore" className="relative flex min-h-svh items-center justify-center px-3 py-24 sm:px-6">
          <div className="panel w-full max-w-[34rem] rounded-[24px] p-6 sm:p-8">
            <h2 className="text-[clamp(1.5rem,2.2vw,1.875rem)] leading-[1.12] tracking-[-0.02em]">{titleCase(`Look up any of the ${sv(S, "n_lakes")} lakes`)}</h2>
            <p className="mt-3 text-ui text-ink-2">Class, every switch, the monthly radar series, dry-season shares and, where sampled, the pollution board’s measurements.</p>
            <div className="mt-6"><SearchBox lakes={props} onPick={(id) => { location.href = `/explore#lake=${id}`; }} /></div>
            <a href="/explore" className="mt-4 inline-flex h-12 w-full items-center justify-center gap-2 rounded-[12px] bg-[#f6f4ef] px-6 text-ui font-semibold text-[#11100e] no-underline transition-transform duration-150 active:scale-[0.98]">Open the explorer <ArrowRight size={16} weight="bold" /></a>
          </div>
        </section>

        <footer className="relative border-t border-[rgb(255_255_255/0.08)] bg-[#11100e] px-4 py-10 text-caption text-ink-2 sm:px-6 md:px-[5vw]">
          <div className="flex flex-wrap justify-between gap-6">
            <p>Sewage Fingerprint, a DAS703 Geographic Information System project by Shrey Modi (BT2024125) and Dev Kumar Taggar (BT2024158).<br />Data: Copernicus Sentinel-1 and -2, Landsat 8/9 (USGS), CHIRPS, Copernicus GLO-30, OpenStreetMap, KSPCB via OpenCity.</p>
            <p><a href="/methods" className="text-ink">Methods and data</a></p>
          </div>
        </footer>
      </main>
    </StatsContext.Provider>
  );
}
