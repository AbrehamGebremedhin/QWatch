// The one place that talks to the backend. Cookie auth (§7): the qw_session httpOnly cookie is
// set by the API on an apex-scoped domain, so every call is credentials:"include" and there is no
// token to hold client-side.

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Sentinel for an explicit If-None-Match fetch that came back unchanged (§7). */
export const NOT_MODIFIED = Symbol("304");

function loginRedirect() {
  // §9.5 session-expiry: keep the exact path being watched across the OAuth round trip.
  if (typeof window === "undefined") return;
  const here = window.location.pathname + window.location.search;
  if (window.location.pathname !== "/login") {
    window.location.href = `/login?next=${encodeURIComponent(here)}`;
  }
}

async function readError(res: Response) {
  try {
    const body = await res.json();
    return typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? body);
  } catch {
    return res.statusText || `request failed (${res.status})`;
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });
  if (res.status === 401) {
    loginRedirect();
    throw new ApiError(401, "session expired");
  }
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const patch = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });

/** Raw-body PUT — for uploading a Playwright storage-state file verbatim, not a JS object. */
export const putRaw = <T>(path: string, body: string) => api<T>(path, { method: "PUT", body });

export const del = <T>(path: string) => api<T>(path, { method: "DELETE" });

/**
 * A GET that participates in ETag revalidation. A 304 arrives with an EMPTY body, so calling
 * .json() on it throws (§7) — callers get NOT_MODIFIED and are expected to keep prior data.
 */
export async function getWithEtag<T>(
  path: string,
  etag: string | undefined,
): Promise<{ data: T | typeof NOT_MODIFIED; etag?: string }> {
  const res = await fetch(`${API_URL}${path}`, {
    credentials: "include",
    // never let the browser cache serve this — the ETag dance is ours to run
    cache: "no-store",
    headers: etag ? { "If-None-Match": etag } : {},
  });
  if (res.status === 401) {
    loginRedirect();
    throw new ApiError(401, "session expired");
  }
  if (res.status === 304) return { data: NOT_MODIFIED, etag };
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  return { data: (await res.json()) as T, etag: res.headers.get("ETag") ?? undefined };
}

/** Where "Connect GitHub" points. `next` survives the OAuth round trip (validated server-side). */
export function githubLoginUrl(next?: string) {
  const q = next ? `?next=${encodeURIComponent(next)}` : "";
  return `${API_URL}/auth/github${q}`;
}

export const reportUrl = (runId: string) => `${API_URL}/runs/${runId}/report`;
