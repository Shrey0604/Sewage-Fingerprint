const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}
/** "2023-02" -> "Feb 2023"; "2023" -> "2023" */
export function month(ym: string | null | undefined): string {
  if (!ym) return "";
  const [y, m] = ym.split("-");
  return m ? `${MONTHS[Number(m) - 1]} ${y}` : y;
}
export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return v.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function int(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  return Math.round(v).toLocaleString("en-GB");
}
export function signed(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined) return "–";
  const s = num(Math.abs(v), digits);
  return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s;
}
export function pct(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  return `${Math.round(v * 100)} %`;
}
export function km(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  return v < 1 ? `${Math.round(v * 1000).toLocaleString("en-GB")} m` : `${num(v, 2)} km`;
}
/** Parse "YYYY-MM" to a Date at mid-month (UTC). */
export function ymDate(ym: string, endOfMonth = false): Date {
  const [y, m] = ym.split("-").map(Number);
  return endOfMonth ? new Date(Date.UTC(y, m, 1)) : new Date(Date.UTC(y, m - 1, 1));
}

const MINOR = new Set(["a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet", "as", "at", "by", "in", "of", "off", "on", "per", "to", "via", "vs"]);
/** Title Case for headings: minor words stay lower case except at the start, the end and after a colon or semicolon.
 *  Words that already carry capitals (KSPCB, H1, Landsat) are kept as written; hyphenated parts are each capitalised. */
export function titleCase(s: string): string {
  const words = s.split(" ");
  return words.map((w, i) => {
    const prev = i > 0 ? words[i - 1] : "";
    const forceCap = i === 0 || i === words.length - 1 || /[:;]$/.test(prev);
    return w.split("-").map((part, j) => {
      const m = part.match(/^([^A-Za-z]*)([A-Za-z].*)$/);
      if (!m) return part;
      const [, lead, core] = m;
      if (/[A-Z]/.test(core.slice(1)) || /\d/.test(core)) return part;
      const bare = core.toLowerCase().replace(/[^a-z’']/g, "");
      if (!forceCap && j === 0 && MINOR.has(bare)) return lead + core.toLowerCase();
      return lead + core[0].toUpperCase() + core.slice(1);
    }).join("-");
  }).join(" ");
}
