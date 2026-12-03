// Inertial smooth scrolling for mouse wheels and trackpads (laptops, projectors). Touch devices keep the
// browser's native scrolling, which is already smooth and is what people expect on a phone.
import { useEffect } from "react";
import Lenis from "lenis";

let lenis: Lenis | null = null;

export function useSmoothScroll() {
  useEffect(() => {
    const fine = window.matchMedia("(pointer: fine)").matches;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!fine || reduce) return;
    lenis = new Lenis({ lerp: 0.11, wheelMultiplier: 0.95, smoothWheel: true, anchors: { offset: -88 } });
    let id = 0;
    const raf = (t: number) => { lenis?.raf(t); id = requestAnimationFrame(raf); };
    id = requestAnimationFrame(raf);
    return () => { cancelAnimationFrame(id); lenis?.destroy(); lenis = null; };
  }, []);
}

/** Scroll the page to a y position, smoothly where that is wanted. */
export function scrollToY(y: number, smooth = true) {
  if (lenis) lenis.scrollTo(y, { duration: smooth ? 1.1 : 0, immediate: !smooth });
  else window.scrollTo({ top: y, behavior: smooth ? "smooth" : "auto" });
}
