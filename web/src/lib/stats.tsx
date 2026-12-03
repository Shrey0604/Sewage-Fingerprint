// Headline numbers from /data/stats.json, so no number on screen is typed into the UI code.
import { createContext, useContext } from "react";
import type { Stats } from "./data";

export const StatsContext = createContext<Stats | null>(null);
export function useStats() { return useContext(StatsContext); }
/** Value of a stats.json key, or a dash while it loads. */
export function sv(s: Stats | null, key: string): any {
  return s && key in s ? s[key].value : "–";
}
