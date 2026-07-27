// Machine-authored strings (§2.2) — all of these render in mono with tabular figures.

export const shortSha = (sha?: string | null) => (sha ? sha.slice(0, 7) : "—");

export const shortId = (id: string) => id.slice(0, 4);

export function duration(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}m`;
}

/** A run's wall time: finished - created, or elapsed-so-far while it is still going. */
export const runDuration = (run: { created: number; finished: number | null }) =>
  duration((run.finished ?? Date.now() / 1000) - run.created);

export const cost = (n: number | null | undefined) => `$${(n ?? 0).toFixed(2)}`;

const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

// Divide down through the units until the number is small enough to read (Intl does the wording).
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["second", 60],
  ["minute", 60],
  ["hour", 24],
  ["day", 7],
  ["week", 4.34524],
  ["month", 12],
];

export function timeAgo(epochSeconds: number | null | undefined) {
  if (!epochSeconds) return "—";
  let delta = epochSeconds - Date.now() / 1000;
  for (const [unit, div] of STEPS) {
    if (Math.abs(delta) < div) return rtf.format(Math.round(delta), unit);
    delta /= div;
  }
  return rtf.format(Math.round(delta), "year");
}
