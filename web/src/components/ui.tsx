// Shared UI primitives. One radius scale: controls 10-12, panels 20, the nav pill fully round.
import { useId, useRef, useSyncExternalStore, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";
import { motion, useReducedMotion } from "motion/react";
import { isProjector, setProjector, subscribeMode } from "../lib/theme";
import { titleCase } from "../lib/format";

export const spring = { type: "spring", stiffness: 380, damping: 34, mass: 0.8 } as const;

export function useProjector() {
  return useSyncExternalStore(subscribeMode, isProjector, () => false);
}

/** One section of a side panel: title, one optional plain line of context, then content. */
export function Section({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <section className="px-6 py-6 hair-b last:border-b-0 last:pb-10">
      <h3 className="text-[1rem] leading-snug font-semibold">{titleCase(title)}</h3>
      {sub && <p className="mt-1 text-caption text-ink-2">{sub}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** Label / value rows with hairlines between them. */
export function Rows({ rows, className = "" }: { rows: [ReactNode, ReactNode][]; className?: string }) {
  return (
    <dl className={`m-0 ${className}`}>
      {rows.map(([k, v], i) => (
        <div key={i} className="flex items-baseline justify-between gap-4 border-t border-[rgb(255_255_255/0.07)] py-2 first:border-t-0 first:pt-0">
          <dt className="text-label text-ink-2">{k}</dt>
          <dd className="m-0 text-right text-label font-medium">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Chart key: small marks with labels in one line. */
export function Key({ items }: { items: [ReactNode, string][] }) {
  return (
    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-caption text-ink-2">
      {items.map(([mark, label]) => <span key={label} className="inline-flex items-center gap-1.5">{mark}{label}</span>)}
    </div>
  );
}
export const swatch = (color: string) => <span className="inline-block size-2.5 shrink-0 rounded-[3px]" style={{ background: color }} />;
export const hatchSwatch = <span className="hatch inline-block size-2.5 rounded-[3px] ring-1 ring-ink-2" />;

/** Apple-style segmented control (radio group semantics, arrow keys move). */
export function Segmented<T extends string>({ value, options, onChange, label, size = "md" }: {
  value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string; size?: "sm" | "md";
}) {
  const id = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const reduce = useReducedMotion();
  const onKey = (e: KeyboardEvent, i: number) => {
    if (!["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault();
    const n = (i + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
    onChange(options[n][0]); refs.current[n]?.focus();
  };
  return (
    <div role="radiogroup" aria-label={label} className="well relative flex rounded-[11px] p-[3px]">
      {options.map(([v, l], i) => {
        const on = v === value;
        return (
          <button key={v} ref={(r) => { refs.current[i] = r; }} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(v)} onKeyDown={(e) => onKey(e, i)}
            className={`relative z-[1] flex-1 cursor-pointer rounded-[8px] px-2 font-medium transition-colors duration-150 ${size === "sm" ? "py-1 text-label" : "py-1.5 text-label"} ${on ? "text-ink" : "text-ink-2 hover:text-ink"}`}>
            {on && <motion.span layoutId={`seg-${id}`} transition={reduce ? { duration: 0 } : spring}
              className="absolute inset-0 -z-[1] rounded-[8px] bg-[rgb(255_255_255/0.14)] shadow-[0_1px_3px_rgb(0_0_0/0.35),inset_0_1px_0_rgb(255_255_255/0.18)]" />}
            {l}
          </button>
        );
      })}
    </div>
  );
}

/** Switch row on a real checkbox: label, optional second line, switch on the right. */
export function Switch({ checked, onChange, children, sub }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode; sub?: string }) {
  return (
    <label className="flex min-h-12 cursor-pointer items-center gap-3 py-2 text-ui">
      <span className="flex-1 leading-snug">{children}{sub && <span className="mt-0.5 block text-caption text-ink-2">{sub}</span>}</span>
      <input type="checkbox" className="peer sr-only" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span aria-hidden="true"
        className={`relative h-6 w-10 shrink-0 rounded-full transition-colors duration-200 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-select ${checked ? "bg-open" : "bg-[rgb(255_255_255/0.16)]"}`}>
        <span className={`absolute top-0.5 left-0.5 size-5 rounded-full bg-[#f6f4ef] shadow-[0_1px_3px_rgb(0_0_0/0.35)] transition-transform duration-200 ${checked ? "translate-x-4" : ""}`} />
      </span>
    </label>
  );
}

export function IconButton({ label, children, className = "", ...rest }: { label: string; children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" aria-label={label} title={label} {...rest}
      className={`grid size-11 cursor-pointer place-items-center rounded-[12px] text-ink transition-[background-color,transform] duration-150 hover:bg-[rgb(255_255_255/0.1)] active:scale-95 disabled:cursor-default disabled:opacity-40 ${className}`}>
      {children}
    </button>
  );
}

/** The project mark: a lake outline with two inner depth contours, which also read as fingerprint ridges. */
export function Logo({ size = 22 }: { size?: number }) {
  const d = "M12 2.6c3.9 0 7.6 1.9 8.7 5.6 1 3.4-.6 5.4-2 7.4-1.5 2.2-2.7 5.4-6.4 5.6-3.6.2-6.7-2-8-5.3C3 12.4 2.9 9.2 4.7 6.5 6.3 4 9 2.6 12 2.6Z";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className="shrink-0">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" opacity="0.7" transform="translate(12 12) scale(0.64) translate(-12 -12)" vectorEffect="non-scaling-stroke" />
      <path d={d} fill="var(--open-water)" transform="translate(12 12) scale(0.3) translate(-12 -12)" />
    </svg>
  );
}

const LINKS = [
  { href: "/", label: "Story", page: "story" },
  { href: "/explore", label: "Explorer", page: "explore" },
  { href: "/methods", label: "Methods", page: "methods" },
] as const;

/** Floating glass navigation pill. */
export function NavPill({ page, floating = true }: { page: "story" | "explore" | "methods"; floating?: boolean }) {
  const projector = useProjector();
  const reduce = useReducedMotion();
  return (
    <header className={`${floating ? "pointer-events-none fixed inset-x-0 top-3 z-50 flex justify-center px-3" : "flex justify-center px-3 pt-3"}`}>
      <nav aria-label="Site" className="glass pointer-events-auto flex h-12 items-center gap-1 rounded-full py-1 pr-1.5 pl-4">
        <a href="/" aria-label="Sewage Fingerprint, home" className="mr-2 flex items-center gap-2.5 whitespace-nowrap text-ui font-semibold tracking-[-0.01em] text-ink no-underline">
          <Logo />
          <span className="max-sm:hidden">Sewage Fingerprint</span>
        </a>
        {LINKS.map((l) => (
          <a key={l.page} href={l.href} aria-current={l.page === page ? "page" : undefined}
            className={`relative rounded-full px-3.5 py-1.5 text-label font-medium no-underline transition-colors duration-150 ${l.page === page ? "text-ink" : "text-ink-2 hover:text-ink"}`}>
            {l.page === page && <motion.span layoutId="nav-active" transition={reduce ? { duration: 0 } : spring} className="absolute inset-0 -z-[1] rounded-full bg-[rgb(255_255_255/0.13)] shadow-[inset_0_1px_0_rgb(255_255_255/0.15)]" />}
            {l.label}
          </a>
        ))}
        <button type="button" aria-pressed={projector} onClick={() => setProjector(!projector)}
          aria-label="Projector mode: larger type, higher contrast" title="Projector mode"
          className={`ml-1 flex h-10 cursor-pointer items-center gap-2 rounded-full px-3 text-label font-medium transition-colors duration-150 ${projector ? "bg-[#f6f4ef] text-[#1b1a17]" : "text-ink-2 hover:bg-[rgb(255_255_255/0.08)] hover:text-ink"}`}>
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="3.5" width="13" height="8" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="M5.5 14h5M8 11.5V14" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
          <span className="max-md:hidden">Projector</span>
        </button>
      </nav>
    </header>
  );
}
