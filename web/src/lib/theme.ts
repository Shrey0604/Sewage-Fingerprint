import type { ClassName } from "./data";

export const CLASSES: ClassName[] = ["persistent open water", "weed-covered water", "low water / dry vegetated bed"];
export const CLASS_LABEL: Record<string, string> = {
  "persistent open water": "Persistent open water",
  "weed-covered water": "Weed-covered water",
  "low water / dry vegetated bed": "Low water / dry vegetated bed",
};
export const CLASS_SHORT: Record<string, string> = {
  "persistent open water": "Open water",
  "weed-covered water": "Weed-covered",
  "low water / dry vegetated bed": "Low water / dry bed",
};
const TOKEN: Record<string, string> = {
  "persistent open water": "open-water",
  "weed-covered water": "weed-covered",
  "low water / dry vegetated bed": "low-water",
};

export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}

/** Class colour with confidence as lightness (tokens: high solid, moderate 70 %, low 45 %). */
export function classColor(cls: string | null | undefined, confidence?: string | null): string {
  if (!cls || !TOKEN[cls]) return cssVar("no-data");
  const t = TOKEN[cls];
  if (confidence === "moderate") return cssVar(`${t}-moderate`);
  if (confidence === "low") return cssVar(`${t}-low`);
  return cssVar(t);
}
export function classVar(cls: string): string { return `var(--${TOKEN[cls] ?? "no-data"})`; }

export const SCORE_BREAKS = [0.2, 0.4, 0.6, 0.8];
export function scoreColor(v: number | null | undefined): string {
  if (v === null || v === undefined) return cssVar("no-data");
  const i = SCORE_BREAKS.findIndex((b) => v < b);
  return cssVar(`water-${(i === -1 ? 4 : i) + 1}`);
}

// ---------------------------------------------------------------- projector mode (a tiny external store)
const MODE_KEY = "sf-mode";
const listeners = new Set<() => void>();
export const isProjector = () => document.documentElement.dataset.mode === "projector";
export function initMode() {
  try { if (localStorage.getItem(MODE_KEY) === "projector") document.documentElement.dataset.mode = "projector"; } catch { /* storage blocked */ }
}
export function setProjector(on: boolean) {
  if (on) document.documentElement.dataset.mode = "projector"; else delete document.documentElement.dataset.mode;
  try { localStorage.setItem(MODE_KEY, on ? "projector" : "light"); } catch { /* ignore */ }
  listeners.forEach((f) => f());
}
export function subscribeMode(fn: () => void) { listeners.add(fn); return () => { listeners.delete(fn); }; }
export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
