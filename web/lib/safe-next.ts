/**
 * §8.5 — a return URL on an OAuth callback is a textbook open redirect. Only relative
 * same-origin paths survive: no scheme, no protocol-relative `//host`, no backslash tricks.
 * The backend validates independently; this is the client half of the same rule.
 */
export function safeNext(next: string | null | undefined): string | undefined {
  if (!next) return undefined;
  const v = next.trim();
  if (!v.startsWith("/")) return undefined;
  if (v.startsWith("//") || v.startsWith("/\\")) return undefined;
  if (/[\x00-\x1f]/.test(v)) return undefined;
  return v;
}
