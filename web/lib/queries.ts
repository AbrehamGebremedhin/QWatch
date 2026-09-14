"use client";

import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { NOT_MODIFIED, api, del, getWithEtag, patch, post, putRaw } from "@/lib/api";
import {
  isTerminal,
  type Account,
  type ApiToken,
  type Channel,
  type LogChunk,
  type Repo,
  type RepoConfigWrite,
  type RepoPlan,
  type Run,
  type TierInfo,
  type TokenScope,
} from "@/lib/types";

export const keys = {
  account: ["account"] as const,
  repos: ["repos"] as const,
  repo: (id: string) => ["repo", id] as const,
  githubRepos: ["github-repos"] as const,
  runs: ["runs"] as const,
  repoRuns: (repoId: string) => ["runs", { repoId }] as const,
  // deliberately NOT under ["runs"]: invalidating the lists must not invalidate the poll itself
  running: ["running-runs"] as const,
  run: (id: string) => ["run", id] as const,
  plan: (repoId: string) => ["plan", repoId] as const,
  channels: ["channels"] as const,
  tokens: ["tokens"] as const,
};

export function useAccount() {
  return useQuery({
    queryKey: keys.account,
    queryFn: () => api<Account>("/account"),
    staleTime: 60_000,
  });
}

export function useRepos() {
  return useQuery({
    queryKey: keys.repos,
    queryFn: async () => (await api<{ repos: Repo[] }>("/repos")).repos,
  });
}

export function useRepo(id: string) {
  return useQuery({ queryKey: keys.repo(id), queryFn: () => api<Repo>(`/repos/${id}`) });
}

/** The install's repo pick-list. Hits GitHub server-side, so it is slow and not worth re-fetching. */
export function useGithubRepos(enabled = true) {
  return useQuery({
    queryKey: keys.githubRepos,
    queryFn: async () => (await api<{ repos: string[] }>("/github/repos")).repos,
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function useRuns(repoId?: string) {
  return useQuery({
    queryKey: repoId ? keys.repoRuns(repoId) : keys.runs,
    queryFn: async () =>
      (await api<{ runs: Run[] }>(`/runs${repoId ? `?repo_id=${repoId}` : ""}`)).runs,
  });
}

/**
 * §7 — dashboard liveness is ONE aggregate poll, never a fan-out. Ten running repos must not
 * become ten requests per tick. Faster while something is live, slow while the console is idle.
 */
export function useRunningRuns() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: keys.running,
    queryFn: async () => (await api<{ runs: Run[] }>("/runs?status=running")).runs,
    refetchInterval: (query) => (query.state.data?.length ? 5_000 : 20_000),
    staleTime: 0,
  });
  // A run entering or leaving `running` is the only cue that the run LISTS are stale, so this one
  // poll drives every live surface — no second interval on /runs.
  const liveIds = (q.data ?? [])
    .map((r) => r.id)
    .sort()
    .join(",");
  useEffect(() => {
    qc.invalidateQueries({ queryKey: keys.runs });
  }, [liveIds, qc]);
  return q;
}

export function useConnectRepo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      full_name: string;
      target_url: string;
      execution: string;
      branches: string;
    }) => post<Repo>("/repos", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.repos }),
  });
}

/**
 * Inline PATCH on change with optimistic UI (§7): the switch moves under the finger, and rolls
 * back with a toast if the write loses.
 */
export function useUpdateRepo(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RepoConfigWrite) => patch<Repo>(`/repos/${id}`, body),
    onMutate: async (body) => {
      await qc.cancelQueries({ queryKey: keys.repo(id) });
      const previous = qc.getQueryData<Repo>(keys.repo(id));
      if (previous) qc.setQueryData<Repo>(keys.repo(id), { ...previous, ...body });
      return { previous };
    },
    onError: (_e, _body, ctx) => {
      if (ctx?.previous) qc.setQueryData(keys.repo(id), ctx.previous);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.repo(id) });
      qc.invalidateQueries({ queryKey: keys.repos });
    },
  });
}

/** §IMPL-2 2B.1 — the saved session gets its own endpoint, separate from PATCH, so it can never
 * round-trip: the response reports has_auth/auth_state_updated only. */
export function usePutRepoAuth(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (storageStateJson: string) => putRaw<Repo>(`/repos/${id}/auth`, storageStateJson),
    onSuccess: (repo) => {
      qc.setQueryData(keys.repo(id), repo);
      qc.invalidateQueries({ queryKey: keys.repo(id) });
    },
  });
}

export function useDeleteRepoAuth(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => del<Repo>(`/repos/${id}/auth`),
    onSuccess: (repo) => {
      qc.setQueryData(keys.repo(id), repo);
      qc.invalidateQueries({ queryKey: keys.repo(id) });
    },
  });
}

export function usePlan(repoId: string) {
  return useQuery({
    queryKey: keys.plan(repoId),
    queryFn: () => api<RepoPlan>(`/repos/${repoId}/plan`),
  });
}

export function useRunNow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (repoId: string) => post<{ id: string }>(`/repos/${repoId}/runs`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.runs });
      qc.invalidateQueries({ queryKey: keys.running });
    },
  });
}

export { areaSet, encodeAreas } from "@/lib/areas";

// -- channels · billing · runners --------------------------------------------

export function useChannels() {
  return useQuery({
    queryKey: keys.channels,
    queryFn: async () => (await api<{ channels: Channel[] }>("/channels")).channels,
  });
}

export function useAddChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { kind: string; config: Record<string, string>; secret: string }) =>
      post<{ id: string }>("/channels", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.channels }),
  });
}

export function useDeleteChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => del<{ ok: boolean }>(`/channels/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.channels }),
  });
}

/** Public and unchanging within a session — the same table that enforces the limits (§5.9). */
export function useTiers() {
  return useQuery({
    queryKey: ["tiers"],
    queryFn: async () => (await api<{ tiers: TierInfo[] }>("/tiers")).tiers,
    staleTime: Infinity,
  });
}

export function useCheckout() {
  return useMutation({
    mutationFn: (tier: string) => post<{ url: string }>("/billing/checkout", { tier }),
  });
}

/** §IMPL-4 divergence 1 — additive named tokens. The plaintext comes back on the mint response
 * and nowhere else, so the caller has to show it immediately or lose it. */
export function useTokens() {
  return useQuery({
    queryKey: keys.tokens,
    queryFn: async () => (await api<{ tokens: ApiToken[] }>("/tokens")).tokens,
  });
}

export function useMintToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; scope: TokenScope; repo_id?: string | null }) =>
      post<{ id: string; token: string; scope: TokenScope }>("/tokens", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.tokens }),
  });
}

export function useRevokeToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => del<{ ok: boolean }>(`/tokens/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.tokens }),
  });
}

export function useLogout() {
  return useMutation({ mutationFn: () => post<{ ok: boolean }>("/auth/logout") });
}

// -- run detail (§7's polling contract) --------------------------------------

/** §7 interval escalation: a fresh run is worth 2s, an hour-old one is not. */
export function pollInterval(createdEpoch: number) {
  const elapsed = Date.now() / 1000 - createdEpoch;
  if (elapsed < 60) return 2_000;
  if (elapsed < 300) return 5_000;
  return 15_000;
}

// Transport state, not app state: the validator for each run's last-seen payload.
const etags = new Map<string, string>();

/**
 * The run panel's spine. Polls `GET /runs/{id}` — status, cost and `cases[]` — under
 * `If-None-Match`, so a tick where nothing moved costs a 304 with no body.
 */
export function useRun(id: string) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: keys.run(id),
    queryFn: async () => {
      const previous = qc.getQueryData<Run>(keys.run(id));
      const { data, etag } = await getWithEtag<Run>(`/runs/${id}`, etags.get(id));
      if (etag) etags.set(id, etag);
      if (data !== NOT_MODIFIED) return data;
      // A 304 has an EMPTY body — .json() on it throws. Hand back what we already had and let
      // the interval keep ticking; without this the panel blanks every other poll.
      if (previous) return previous;
      // validator with nothing behind it (cache evicted): drop it and ask for the body
      etags.delete(id);
      return api<Run>(`/runs/${id}`);
    },
    refetchInterval: (query) => {
      const run = query.state.data;
      return !run || isTerminal(run.status) ? false : pollInterval(run.created);
    },
    staleTime: 0,
  });
}

type LogState = { text: string; cursor: number; gap: boolean };

/**
 * §8.2 — an append-only tail over a byte cursor: each poll returns only what is new, so the log
 * is never re-downloaded. A `gap` response replaces rather than concatenates, because the server
 * is telling us the text does not join up.
 */
export function useRunLog(runId: string, live: boolean, createdEpoch: number | undefined) {
  const qc = useQueryClient();
  const key = ["run-log", runId] as const;
  return useQuery({
    queryKey: key,
    queryFn: async (): Promise<LogState> => {
      const previous = qc.getQueryData<LogState>(key);
      const chunk = await api<LogChunk>(`/runs/${runId}/log?since=${previous?.cursor ?? 0}`);
      return {
        text: chunk.gap ? chunk.log : (previous?.text ?? "") + chunk.log,
        cursor: chunk.cursor,
        // sticky: text is still missing above, whatever later polls look like
        gap: !!chunk.gap || !!previous?.gap,
      };
    },
    refetchInterval: live && createdEpoch ? pollInterval(createdEpoch) : false,
    staleTime: 0,
  });
}

export function useCancelRun(runId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ status: string }>(`/runs/${runId}/cancel`),
    onSuccess: () => {
      etags.delete(runId); // the payload definitely changed; don't revalidate against a stale tag
      qc.invalidateQueries({ queryKey: keys.run(runId) });
      qc.invalidateQueries({ queryKey: keys.runs });
      qc.invalidateQueries({ queryKey: keys.running });
    },
  });
}
