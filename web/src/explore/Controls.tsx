import { useId, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { CaretDown, CaretUp, MagnifyingGlass } from "@phosphor-icons/react";
import type { LakeProps } from "../lib/data";
import { CLASSES, CLASS_LABEL, CLASS_SHORT, SCORE_BREAKS, classColor } from "../lib/theme";
import { num, titleCase } from "../lib/format";
import { sv, useStats } from "../lib/stats";
import { Segmented, Switch } from "../components/ui";
import type { ColorBy, Overlay } from "../map/lakeMap";
import type { SortKey } from "./state";

const dot = (bg: string) => <span className="inline-block size-2.5 shrink-0 rounded-full" style={{ background: bg }} />;

function Group({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
  return (
    <section className="py-5 hair-b last:border-b-0">
      <h3 className="mb-3 text-label font-semibold text-ink">{titleCase(title)}</h3>
      {children}
      {note && <p className="mt-3 text-caption text-ink-2">{note}</p>}
    </section>
  );
}

// ---------------------------------------------------------------- search (ARIA combobox)
export function SearchBox({ lakes, onPick }: { lakes: LakeProps[]; onPick: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const matches = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return [];
    return lakes.filter((l) => l.name.toLowerCase().includes(s) || l.id.toLowerCase() === s)
      .sort((a, b) => Number(!a.name.toLowerCase().startsWith(s)) - Number(!b.name.toLowerCase().startsWith(s)) || a.name.localeCompare(b.name))
      .slice(0, 8);
  }, [q, lakes]);
  const pick = (id: string) => { onPick(id); setOpen(false); setQ(""); };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((a) => Math.min(a + 1, matches.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Enter" && matches[active]) { e.preventDefault(); pick(matches[active].id); }
    else if (e.key === "Escape") { setOpen(false); }
  };
  const showList = open && q.trim().length > 0;
  return (
    <div role="search" className="relative">
      <label htmlFor="search" className="sr-only">Search lakes</label>
      <MagnifyingGlass size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-2" aria-hidden="true" />
      <input id="search" type="text" role="combobox" autoComplete="off" spellCheck={false}
        aria-autocomplete="list" aria-expanded={showList} aria-controls={listId}
        aria-activedescendant={showList && matches[active] ? `${listId}-${matches[active].id}` : undefined}
        placeholder="Search lakes" value={q}
        onChange={(e) => { setQ(e.target.value); setOpen(true); setActive(0); }}
        onKeyDown={onKey} onBlur={() => setTimeout(() => setOpen(false), 120)}
        className="well h-11 w-full rounded-[12px] pr-3 pl-9 text-[1rem] text-ink placeholder:text-ink-2 focus-visible:outline-offset-0" />
      <ul id={listId} role="listbox" aria-label="Matching lakes" hidden={!showList}
        className="panel absolute top-[calc(100%+8px)] right-0 left-0 z-40 m-0 max-h-80 list-none overflow-y-auto rounded-[14px] p-1">
        {matches.length === 0 && <li role="option" aria-disabled="true" aria-selected="false" className="px-3 py-2.5 text-ui text-ink-2">No lake matches “{q.trim()}”</li>}
        {matches.map((l, i) => (
          <li key={l.id} id={`${listId}-${l.id}`} role="option" aria-selected={i === active}
            onMouseDown={(e) => { e.preventDefault(); pick(l.id); }} onMouseEnter={() => setActive(i)}
            className={`flex h-10 cursor-pointer items-center gap-3 rounded-[10px] px-3 text-ui ${i === active ? "bg-[rgb(255_255_255/0.08)]" : ""}`}>
            {dot(classColor(l.final_class, l.confidence))}
            <span className="truncate">{l.name}</span>
            <span className="ml-auto shrink-0 text-caption text-ink-2">{l.excluded ? "Not a lake" : `${num(l.area_ha, 0)} ha`}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- layers + legend
export function LayerControls(props: {
  by: ColorBy; onBy: (b: ColorBy) => void; hide: string[]; onHide: (h: string[]) => void;
  show: Overlay[]; onShow: (s: Overlay[]) => void; counts: Record<string, number>; overlayError: string | null;
}) {
  const S = useStats();
  const { by, hide, show } = props;
  const toggle = <T,>(arr: T[], v: T) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  return (
    <div>
      <Group title="Colour lakes by" note={by === "class" ? "Typical dry-season class, 2017–2025" : by === "current" ? "Class in each lake's latest period" : "How wet a lake stays after a poor monsoon"}>
        <Segmented label="Colour lakes by" size="sm" value={by} onChange={props.onBy}
          options={[["class", "Class"], ["current", "Now"], ["score", "Wetness"]] as const} />
      </Group>

      {by !== "score" ? (
        <Group title="Classes" note="Paler shades mean lower confidence: fewer of the three methods agree.">
          <div className="flex flex-col">
            {[...CLASSES, "excluded"].map((c) => {
              const on = !hide.includes(c);
              return (
                <label key={c} className={`flex h-10 cursor-pointer items-center gap-3 text-ui transition-colors duration-150 ${on ? "" : "text-ink-3"}`}>
                  <input type="checkbox" className="peer sr-only" checked={on} onChange={() => props.onHide(toggle(hide, c))} />
                  <span className={`grid size-[18px] shrink-0 place-items-center rounded-[5px] peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-select ${on ? "" : "ring-1 ring-[rgb(255_255_255/0.28)] ring-inset"}`}
                    style={on ? { background: c === "excluded" ? "var(--no-data)" : classColor(c) } : undefined}>
                    {on && <svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.2 5 8.6 9.6 3.6" stroke="#fff" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>}
                  </span>
                  <span className="flex-1 truncate">{c === "excluded" ? "Not a lake" : CLASS_LABEL[c]}</span>
                  <span className="text-ink-2 tabular-nums">{props.counts[c] ?? 0}</span>
                </label>
              );
            })}
          </div>
        </Group>
      ) : (
        <Group title="Wetness score" note={<>Grey: lakes with fewer than {sv(S, "score_min_years")} usable years are not scored.</>}>
          <div className="flex overflow-hidden rounded-[4px]">{[1, 2, 3, 4, 5].map((i) => <span key={i} className="h-2.5 flex-1" style={{ background: `var(--water-${i})` }} />)}</div>
          <div className="mt-1.5 flex justify-between text-caption text-ink-2 tabular-nums"><span>0</span>{SCORE_BREAKS.map((b) => <span key={b}>{b}</span>)}<span>1</span></div>
        </Group>
      )}

      <Group title="Overlays">
        <div className="flex flex-col">
          <Switch checked={show.includes("chains")} onChange={() => props.onShow(toggle(show, "chains"))} sub="Each lake to the next one downstream">Lake chains</Switch>
          <Switch checked={show.includes("plants")} onChange={() => props.onShow(toggle(show, "plants"))} sub={`OpenStreetMap plants of ${sv(S, "large_plant_min_ha")} ha or more`}>Large sewage plants</Switch>
          <Switch checked={show.includes("stations")} onChange={() => props.onShow(toggle(show, "stations"))} sub="Filled dots are matched to a lake">KSPCB sampling stations</Switch>
          <Switch checked={show.includes("catchments")} onChange={() => props.onShow(toggle(show, "catchments"))} sub="Approximate, from a surface model">Catchments</Switch>
        </div>
        {props.overlayError && <p role="alert" className="mt-2 text-caption text-ink">{props.overlayError}</p>}
      </Group>
    </div>
  );
}

// ---------------------------------------------------------------- ranking table (fits the sidebar; nothing stretches)
const COLS: { key: SortKey; label: string; num?: boolean; w: string }[] = [
  { key: "name", label: "Lake", w: "w-auto" },
  { key: "score", label: "Wetness", num: true, w: "w-[5.25rem]" },
  { key: "switches", label: "Switches", num: true, w: "w-[5.25rem]" },
];
export function RankingTable({ lakes, sel, sort, dir, onSort, onPick }: {
  lakes: LakeProps[]; sel: string | null; sort: SortKey; dir: "asc" | "desc";
  onSort: (k: SortKey, d: "asc" | "desc") => void; onPick: (id: string) => void;
}) {
  const S = useStats();
  const rows = useMemo(() => {
    const v = (l: LakeProps): string | number | null => sort === "name" ? l.name : sort === "class" ? (l.final_class ? CLASSES.indexOf(l.final_class) : 9) :
      sort === "score" ? l.score : sort === "area" ? l.area_ha : l.n_switches;
    return [...lakes].sort((a, b) => {
      const x = v(a), y = v(b);
      if (x === null && y === null) return a.name.localeCompare(b.name);
      if (x === null) return 1; if (y === null) return -1;
      const c = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
      return (dir === "asc" ? c : -c) || a.name.localeCompare(b.name);
    });
  }, [lakes, sort, dir]);
  return (
    <div className="py-4">
      <table className="w-full table-fixed border-collapse text-label">
        <caption className="sr-only">Lakes ranked by the selected column. Select a lake name to open it on the map.</caption>
        <thead>
          <tr>
            {COLS.map((c) => (
              <th key={c.key} scope="col" aria-sort={sort === c.key ? (dir === "asc" ? "ascending" : "descending") : undefined}
                className={`sticky top-0 z-[1] bg-[#1b1a17] p-0 font-medium ${c.w} ${c.num ? "text-right" : "text-left"} ${sort === c.key ? "text-ink" : "text-ink-2"}`}>
                <button type="button" onClick={() => onSort(c.key, sort === c.key ? (dir === "asc" ? "desc" : "asc") : c.key === "name" ? "asc" : "desc")}
                  className={`flex h-9 w-full cursor-pointer items-center gap-1 font-medium hover:text-ink ${c.num ? "justify-end" : ""}`}>
                  {c.label}
                  <span aria-hidden="true" className="inline-flex w-3">{sort === c.key ? (dir === "asc" ? <CaretUp size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />) : null}</span>
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={3} className="py-6 text-ink-2">No lakes match the class filters. Turn a class back on under Layers.</td></tr>}
          {rows.map((l) => (
            <tr key={l.id} className={`border-t border-[rgb(255_255_255/0.06)] transition-colors duration-150 ${l.id === sel ? "bg-[rgb(255_255_255/0.08)]" : "hover:bg-[rgb(255_255_255/0.03)]"}`}>
              <td className="h-10 truncate pr-2">
                <button type="button" onClick={() => onPick(l.id)} aria-current={l.id === sel ? "true" : undefined}
                  title={`${l.name}, ${l.excluded ? "not a lake" : CLASS_SHORT[l.final_class!].toLowerCase()}`}
                  className="flex w-full min-w-0 cursor-pointer items-center gap-2.5 text-left">
                  {dot(classColor(l.final_class, l.confidence))}
                  <span className="truncate font-medium">{l.name.replace(/ Lake$/, "")}</span>
                </button>
              </td>
              <td className="text-right tabular-nums">{l.score === null ? <span className="text-ink-3">–</span> : num(l.score)}</td>
              <td className="pr-4 text-right tabular-nums text-ink-2">{l.n_switches}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-4 text-caption text-ink-2">Wetness is the dry-season wetness score. Switches include background noise of about {sv(S, "false_alarm_rate")} per lake per year.</p>
    </div>
  );
}
