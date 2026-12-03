import { useLayoutEffect, useRef } from "react";
import { subscribeMode } from "../lib/theme";
import { tip } from "../lib/charts";

/** Mounts an imperative D3 drawing; redraws on resize and on projector-mode change. */
export function Chart({ draw, deps, className = "" }: { draw: (el: HTMLDivElement) => void; deps: unknown[]; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const drawRef = useRef(draw);
  drawRef.current = draw;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let w = el.clientWidth;
    drawRef.current(el);
    const ro = new ResizeObserver(() => {
      if (Math.abs(el.clientWidth - w) > 2) { w = el.clientWidth; drawRef.current(el); }
    });
    ro.observe(el);
    const unsub = subscribeMode(() => requestAnimationFrame(() => drawRef.current(el)));
    return () => { ro.disconnect(); unsub(); tip(null); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return <div ref={ref} className={`w-full ${className}`} />;
}
