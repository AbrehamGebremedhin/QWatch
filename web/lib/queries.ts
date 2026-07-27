"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "@/lib/api";
import type { Account, Repo, Run } from "@/lib/types";

export const keys = {
  account: ["account"] as const,
  repos: ["repos"] as const,
  runs: ["runs"] as const,
  repoRuns: (repoId: string) => ["runs", { repoId }] as const,
  running: ["runs", "running"] as const,
  run: (id: string) => ["run", id] as const,
  plan: (repoId: string) => ["plan", repoId] as const,
  channels: ["channels"] as const,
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

export function useRuns(repoId?: string) {
  return useQuery({
    queryKey: repoId ? keys.repoRuns(repoId) : keys.runs,
    queryFn: async () =>
      (await api<{ runs: Run[] }>(`/runs${repoId ? `?repo_id=${repoId}` : ""}`)).runs,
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
