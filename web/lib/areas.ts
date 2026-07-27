// repos.enabled_areas is the backend's own encoding: '' means EVERY area, otherwise a
// comma-separated allowlist. The empty string is the trap — read naively it looks like "none".

/** What the plan's area switches should show, given the stored value and the plan's areas. */
export const areaSet = (enabledAreas: string, allAreas: string[]) =>
  new Set(enabledAreas ? enabledAreas.split(",").filter(Boolean) : allAreas);

/**
 * What to store for a chosen set. Everything selected collapses back to '' (the engine's "all").
 *
 * Returns **null** when the selection has no representation: since '' already means ALL, "no areas
 * at all" cannot be stored, and encoding it as '' would silently enable everything — the exact
 * opposite of what the user clicked. Callers must refuse the change instead.
 */
export function encodeAreas(chosen: Set<string>, allAreas: string[]): string | null {
  const kept = allAreas.filter((a) => chosen.has(a));
  if (kept.length === 0) return null;
  return kept.length >= allAreas.length ? "" : kept.join(",");
}
