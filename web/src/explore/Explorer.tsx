import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ArrowsInSimple, Cube, Minus, Plus } from "@phosphor-icons/react";
import { DataError, load, type Embedding, type Events, type FC, type Kspcb, type LakeFeature, type Landsat, type Periods, type Series, type Stats } from "../lib/data";
import { CLASSES, subscribeMode } from "../lib/theme";
import { titleCase } from "../lib/format";
import { StatsContext } from "../lib/stats";
import { IconButton, NavPill, Segmented, spring } from "../components/ui";
import { LakeMap, prefersLite, type Overlay } from "../map/lakeMap";
import { useHashState } from "./state";
import { LayerControls, RankingTable, SearchBox } from "./Controls";
import { LakePanel, type PanelData } from "./LakePanel";

type Status = { kind: "loading" } | { kind: "error"; file: string; detail: string } | { kind: "ready" };
const OVERLAY_FILE: Record<Overlay, string> = { catchments: "catchments.geojson", chains: "chains.geojson", plants: "plants_large.geojson", stations: "kspcb_stations.geojson" };

/** wide: sidebar and lake sheet side by side; compact (projectors at 1024-1279 px): the lake sheet
 *  takes the sidebar's place; stack (phones, small tablets): map on top, panels below. */
type Layout = "wide" | "compact" | "stack";
const layoutFor = (w: number): Layout => (w >= 1280 ? "wide" : w >= 768 ? "compact" : "stack");
function useLayout() {
  const [l, setL] = useState<Layout>(() => layoutFor(window.innerWidth));
  useEffect(() => {
    const on = () => setL(layoutFor(window.innerWidth));
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return l;
}

export function Explorer() {
  const [state, update] = useHashState();
  const [status, setStatus] = useState<Status>({ kind: "loading" });
  const [lakes, setLakes] = useState<LakeFeature[] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [aux, setAux] = useState<Omit<PanelData, "byId" | "allScores">>({ series: null, periods: null, landsat: null, events: null, kspcb: null, embedding: null });
  const [overlayError, setOverlayError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [threeD, setThreeD] = useState(false);
  const mapEl = useRef<HTMLDivElement>(null);
  const lm = useRef<LakeMap | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const reduce = useReducedMotion();
  const layout = useLayout();
  const wide = layout !== "stack";
  const showRef = useRef(state.show);
  showRef.current = state.show;

  const sheetW = layout === "compact" ? Math.min(420, window.innerWidth * 0.46) : 440;
  const leftW = layout === "compact" && state.lake ? sheetW : 360;
  const rightW = layout === "wide" && state.lake ? sheetW : 0;
  const pad = useCallback(() => (wide ? { left: leftW + 24, right: rightW ? rightW + 24 : 0 } : {}), [wide, leftW, rightW]);

  // ---- data
  useEffect(() => {
    let dead = false;
    setStatus({ kind: "loading" });
    Promise.all([load<FC>("lakes.geojson"), load<FC>("city.geojson")]).then(([l, city]) => {
      if (dead) return;
      const feats = l.features as unknown as LakeFeature[];
      setLakes(feats);
      lm.current?.destroy();
      lm.current = new LakeMap(mapEl.current!, feats, city, { onSelect: (id) => update({ lake: id }), lite: prefersLite(), cooperative: layoutFor(window.innerWidth) === "stack" });
      lm.current.ready.then(() => { if (!dead) { setMapReady(true); setStatus({ kind: "ready" }); } });
    }).catch((e: unknown) => {
      if (!dead) setStatus(e instanceof DataError ? { kind: "error", file: e.file, detail: e.detail } : { kind: "error", file: "the map", detail: String(e) });
    });
    const put = <K extends keyof typeof aux>(k: K) => (v: (typeof aux)[K]) => { if (!dead) setAux((a) => ({ ...a, [k]: v })); };
    load<Stats>("stats.json").then((s) => { if (!dead) setStats(s); }).catch(() => {});
    load<Series>("series.json").then(put("series")).catch(() => {});
    load<Periods>("periods.json").then(put("periods")).catch(() => {});
    load<Landsat>("landsat.json").then(put("landsat")).catch(() => {});
    load<Events>("events.json").then(put("events")).catch(() => {});
    load<Kspcb>("kspcb.json").then(put("kspcb")).catch(() => {});
    load<Embedding>("embedding.json").then(put("embedding")).catch(() => {});
    return () => { dead = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [retry]);
  useEffect(() => () => lm.current?.destroy(), []);

  const props = useMemo(() => (lakes ?? []).map((f) => f.properties), [lakes]);
  const byId = useMemo(() => new Map(props.map((p) => [p.id, p])), [props]);
  const allScores = useMemo(() => props.filter((p) => p.score !== null).map((p) => p.score!), [props]);
  const sel = state.lake ? byId.get(state.lake) ?? null : null;

  // ---- state -> map
  useEffect(() => { if (mapReady) lm.current!.setColorBy(state.by); }, [mapReady, state.by]);
  useEffect(() => {
    if (mapReady) lm.current!.setFilter(new Set([...CLASSES, "excluded"].filter((c) => !state.hide.includes(c))), state.by);
  }, [mapReady, state.hide, state.by]);
  useEffect(() => {
    if (!mapReady) return;
    lm.current!.setSelected(state.lake);
    if (state.lake && byId.has(state.lake)) lm.current!.zoomTo(state.lake, pad());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mapReady, state.lake, byId]);
  useEffect(() => {
    if (!mapReady) return;
    (Object.keys(OVERLAY_FILE) as Overlay[]).forEach((o) => {
      if (!state.show.includes(o)) { lm.current!.setOverlay(o, false); return; }
      load<FC>(OVERLAY_FILE[o]).then((d) => { lm.current?.setOverlay(o, showRef.current.includes(o), d); setOverlayError(null); })
        .catch((e) => setOverlayError(`Could not load ${OVERLAY_FILE[o]}${e instanceof DataError ? ` (${e.detail})` : ""}. Switch it on again to retry.`));
    });
  }, [mapReady, state.show]);
  useEffect(() => subscribeMode(() => lm.current?.refreshTheme()), []);
  // initial city framing that leaves room for the left panel
  useEffect(() => { if (mapReady && !state.lake && wide) lm.current!.resetView({ left: leftW + 24 }); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [mapReady]);

  const open = useCallback((id: string) => update({ lake: id }), [update]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && state.lake && !(e.target as HTMLElement).closest("[role=combobox]")) update({ lake: null }); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state.lake, update]);

  const counts = useMemo(() => {
    const key = state.by === "current" ? "current_class" : "final_class";
    const c: Record<string, number> = {};
    for (const p of props) { const k = p.excluded ? "excluded" : (p[key] ?? "none"); c[k] = (c[k] ?? 0) + 1; }
    return c;
  }, [props, state.by]);
  const visibleLakes = useMemo(() => props.filter((p) => p.excluded ? !state.hide.includes("excluded") : !state.hide.includes((state.by === "current" ? p.current_class : p.final_class) ?? "")), [props, state.hide, state.by]);

  const dx = layout === "compact" ? -16 : 16;
  const panelAnim = reduce ? {} : { initial: { opacity: 0, x: dx }, animate: { opacity: 1, x: 0 }, exit: { opacity: 0, x: dx, transition: { duration: 0.14 } }, transition: { duration: 0.24, ease: [0.2, 0, 0, 1] as const } };

  const sheet = (
      <AnimatePresence>
          {sel && (
            <motion.aside key="panel" aria-labelledby="panel-title" {...panelAnim}
              className={wide ? `panel fixed top-[76px] bottom-3 z-30 overflow-hidden rounded-panel ${layout === "compact" ? "left-3" : "right-3"}` : "panel relative z-20 mx-3 mt-3 mb-6 rounded-panel"}
              style={wide ? { width: sheetW } : undefined}>
              <div className={wide ? "no-scrollbar h-full overflow-y-auto overscroll-contain" : ""}>
                <LakePanel p={sel} d={{ ...aux, byId, allScores }} onClose={() => update({ lake: null })} onOpen={open} />
              </div>
            </motion.aside>
          )}
        </AnimatePresence>
  );

  return (
    <StatsContext.Provider value={stats}>
      <a href="#search" className="fixed -top-12 left-4 z-[100] rounded-control bg-select px-3 py-2 text-[#11100e] no-underline focus:top-3">Skip to lake search</a>
      <NavPill page="explore" />

      <section aria-label="Lake map" className={wide ? "fixed inset-0" : "relative h-[64svh]"}>
        <div ref={mapEl} className="h-full w-full" role="application" aria-label="Interactive map of lakes. Use the search or the ranking table to open a lake with the keyboard." />
        <AnimatePresence>
          {status.kind !== "ready" && (
            <motion.div key="status" role="status" exit={{ opacity: 0, transition: { duration: reduce ? 0 : 0.3 } }}
              className="absolute inset-0 z-[5] grid place-items-center bg-[#11100e] p-8 text-center">
              {status.kind === "loading" ? (
                <div className="w-72">
                  <p className="text-ui text-ink-2">Loading ten years of satellite data</p>
                  <div className="relative mt-4 h-[3px] overflow-hidden rounded-full bg-[rgb(255_255_255/0.1)]">
                    <motion.div className="absolute inset-y-0 w-1/3 rounded-full bg-open" animate={reduce ? undefined : { x: ["-100%", "300%"] }} transition={{ duration: 1.2, repeat: Infinity, ease: "easeInOut" }} />
                  </div>
                </div>
              ) : (
                <div className="panel max-w-lg rounded-panel p-8 text-left">
                  <h2 className="text-h3">{titleCase("The lake data did not load")}</h2>
                  <p className="mt-2 text-ui text-ink-2">Could not read <code className="text-ink">{status.file}</code> ({status.detail}). Running locally? Rebuild it with <code className="text-ink">scripts/12_build_web_data.py</code>, then try again.</p>
                  <button type="button" onClick={() => setRetry((r) => r + 1)} className="mt-5 cursor-pointer rounded-full bg-[#f6f4ef] px-4 py-2 text-label font-medium text-[#11100e] active:scale-[0.98]">Try again</button>
                </div>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        {status.kind === "ready" && (
          <motion.div initial={reduce ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.2, ...spring }}
            className={`glass absolute z-10 flex rounded-[16px] p-1 ${wide ? "bottom-4 flex-col transition-[left] duration-300" : "top-20 right-3 flex-col"}`} style={wide ? { left: leftW + 24 } : undefined}>
            <IconButton label="Zoom in" onClick={() => lm.current?.map.zoomIn()}><Plus size={18} weight="bold" /></IconButton>
            <IconButton label="Zoom out" onClick={() => lm.current?.map.zoomOut()}><Minus size={18} weight="bold" /></IconButton>
            <div className="mx-2 my-0.5 h-px bg-[rgb(255_255_255/0.12)]" />
            <IconButton label={threeD ? "Switch to flat map" : "Switch to 3D terrain"} aria-pressed={threeD}
              onClick={() => { const v = !threeD; setThreeD(v); lm.current?.set3D(v); }}
              className={threeD ? "bg-[rgb(255_255_255/0.16)]" : ""}><Cube size={19} weight={threeD ? "fill" : "regular"} /></IconButton>
            <IconButton label="Show the whole city" onClick={() => { update({ lake: null }); lm.current?.resetView({ left: wide ? leftW + 24 : 0 }); }}><ArrowsInSimple size={18} /></IconButton>
          </motion.div>
        )}
        <p style={wide && rightW ? { right: rightW + 24 } : undefined} className="pointer-events-none absolute right-3 bottom-2 z-[2] m-0 max-w-[50%] text-right text-[0.6875rem] leading-snug text-[rgb(242_239_232/0.78)] [text-shadow:0_1px_2px_rgb(0_0_0/0.85)]">
          <span className="max-md:hidden">Imagery: modified Copernicus Sentinel-2 data, Jan–Apr 2026. Terrain: Copernicus GLO-30. Lakes © OpenStreetMap contributors</span>
          <span className="md:hidden">© Copernicus Sentinel-2 2026, OpenStreetMap</span>
        </p>
      </section>

      {!wide && sheet}
      {!(layout === "compact" && sel) && <motion.aside aria-label="Map controls"
        className={wide ? "panel fixed top-[76px] bottom-3 left-3 z-20 flex flex-col overflow-hidden rounded-panel" : "panel relative z-20 mx-3 mt-3 flex flex-col rounded-panel"}
        style={wide ? { width: leftW } : undefined}>
        <div className="flex flex-col gap-3 px-5 pt-5 pb-4 hair-b">
          <SearchBox lakes={props} onPick={open} />
          <Segmented label="Panel" value={state.tab} onChange={(t) => update({ tab: t })} options={[["map", "Layers"], ["ranking", "Ranking"]] as const} />
        </div>
        <div className={wide ? "no-scrollbar min-h-0 flex-1 overflow-y-auto overscroll-contain px-5" : "px-5"}>
          {state.tab === "map" ? (
            <LayerControls by={state.by} onBy={(by) => update({ by })} hide={state.hide} onHide={(hide) => update({ hide })}
              show={state.show} onShow={(show) => update({ show })} counts={counts} overlayError={overlayError} />
          ) : (
            <RankingTable lakes={visibleLakes} sel={state.lake} sort={state.sort} dir={state.dir} onSort={(sort, dir) => update({ sort, dir })} onPick={open} />
          )}
        </div>
        {!sel && status.kind === "ready" && state.tab === "map" && (
          <div className="px-5 py-4 text-caption text-ink-2 hair-t">
            Pick a lake on the map, or start with{" "}
            {["L006", "L001", "L114", "L014"].map((id, i) => byId.get(id) && (
              <span key={id}>{i ? ", " : ""}<button type="button" onClick={() => open(id)} className="cursor-pointer text-ink underline decoration-[rgb(255_255_255/0.3)] underline-offset-[0.2em] hover:decoration-select">{byId.get(id)!.name.replace(" Lake", "")}</button></span>
            ))}
          </div>
        )}
      </motion.aside>}
      {wide && sheet}

    </StatsContext.Provider>
  );
}
