// Explorer state <-> URL hash, so a lake link can be shared: /explore#lake=L006&by=score&show=chains
import { useCallback, useEffect, useState } from "react";
import { CLASSES } from "../lib/theme";
import type { ColorBy, Overlay } from "../map/lakeMap";

export type SortKey = "name" | "class" | "score" | "area" | "switches";
export interface ExState {
  lake: string | null;
  by: ColorBy;
  show: Overlay[];
  hide: string[]; // classes hidden, plus "excluded"
  tab: "map" | "ranking";
  sort: SortKey;
  dir: "asc" | "desc";
}
const DEFAULT: ExState = { lake: null, by: "class", show: [], hide: [], tab: "map", sort: "score", dir: "desc" };
const OVERLAYS: Overlay[] = ["catchments", "chains", "plants", "stations"];
const HIDE_KEYS: Record<string, string> = { open: CLASSES[0], weed: CLASSES[1], low: CLASSES[2], excluded: "excluded" };
const HIDE_REV = Object.fromEntries(Object.entries(HIDE_KEYS).map(([k, v]) => [v, k]));

export function parseHash(hash: string): ExState {
  const h = hash.replace(/^#/, "");
  const s: ExState = { ...DEFAULT, show: [], hide: [] };
  if (/^L\d{3}$/.test(h)) return { ...s, lake: h };
  const q = new URLSearchParams(h);
  const lake = q.get("lake");
  if (lake && /^L\d{3}$/.test(lake)) s.lake = lake;
  const by = q.get("by");
  if (by === "class" || by === "current" || by === "score") s.by = by;
  s.show = (q.get("show") ?? "").split(",").filter((x): x is Overlay => OVERLAYS.includes(x as Overlay));
  s.hide = (q.get("hide") ?? "").split(",").map((x) => HIDE_KEYS[x]).filter(Boolean);
  if (q.get("tab") === "ranking") s.tab = "ranking";
  const sort = q.get("sort");
  if (sort && ["name", "class", "score", "area", "switches"].includes(sort)) s.sort = sort as SortKey;
  if (q.get("dir") === "asc") s.dir = "asc";
  return s;
}

export function toHash(s: ExState): string {
  const q = new URLSearchParams();
  if (s.lake) q.set("lake", s.lake);
  if (s.by !== DEFAULT.by) q.set("by", s.by);
  if (s.show.length) q.set("show", s.show.join(","));
  if (s.hide.length) q.set("hide", s.hide.map((x) => HIDE_REV[x]).join(","));
  if (s.tab !== "map") q.set("tab", s.tab);
  if (s.sort !== DEFAULT.sort) q.set("sort", s.sort);
  if (s.dir !== DEFAULT.dir) q.set("dir", s.dir);
  return q.toString().replace(/%2C/g, ",");
}

export function useHashState() {
  const [state, setState] = useState<ExState>(() => parseHash(location.hash));
  useEffect(() => {
    const onHash = () => setState(parseHash(location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const update = useCallback((patch: Partial<ExState>) => {
    setState((prev) => {
      const next = { ...prev, ...patch };
      const h = toHash(next);
      const url = `${location.pathname}${h ? `#${h}` : ""}`;
      // lake changes push history (back button returns to the previous lake); other changes replace
      if (patch.lake !== undefined && patch.lake !== prev.lake) history.pushState(null, "", url);
      else history.replaceState(null, "", url);
      return next;
    });
  }, []);
  return [state, update] as const;
}
