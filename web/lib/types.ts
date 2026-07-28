// Mirrors the Phase 6 API payloads (cloud/qwatch_cloud/api.py). Kept hand-written and small —
// ponytail: no codegen for nine shapes; regenerate the day the API grows an OpenAPI consumer.

export type RunStatus = "queued" | "running" | "done" | "failed" | "cancelling" | "cancelled";
export type Verdict = "pass" | "fail" | "flaky" | "skip" | "running" | "queued";
export type Execution = "hosted" | "local";
export type Tier = "free" | "pro" | "max";

export type Run = {
  id: string;
  status: RunStatus;
  cost: number;
  error: string | null;
  created: number;
  finished: number | null;
  repo: string;
  commit_sha: string | null;
  repo_id?: string | null;
  /** §8.3 — per-case progress; run detail only, never on the list or aggregate poll. */
  cases?: RunCase[];
  /** detail only — so the evidence panel never frames a 404 (§9.5). */
  has_report?: boolean;
  /** detail only — distinguishes a blank local run from a stalled hosted one (§5.6). */
  execution?: Execution;
};

export type RunCase = {
  id: string;
  title: string;
  area: string;
  status: Verdict;
  duration_ms: number | null;
  severity?: string;
  reason?: string;
  actual?: string;
  repro?: string[];
  /** console + page errors and failed requests the browser noticed, as the engine phrased them */
  evidence?: string[];
};

export type Repo = {
  id: string;
  full_name: string;
  target_url: string;
  branches: string;
  qa_on_commit: number;
  enabled_areas: string;
  execution: Execution;
  provider: string;
  created: number;
  /** §8.10 — 0 once the GitHub App installation is gone. Absent until that webhook lands. */
  connected?: number;
};

export type PlanCase = {
  id: string;
  area: string;
  title: string;
  steps?: string[];
  expected?: string;
  tags?: string[];
};

export type RepoPlan = {
  cases: PlanCase[];
  areas: string[];
  generated: number | null;
};

export const CHANNEL_KINDS = ["telegram", "slack", "discord", "email"] as const;
export type ChannelKind = (typeof CHANNEL_KINDS)[number];

export type Channel = {
  id: string;
  kind: ChannelKind;
  config: Record<string, string>;
};

export type TierInfo = {
  id: Tier;
  monthly_runs: number;
  max_cases: number;
  max_areas: number;
  cost_cap: number;
  browsers: string[];
  viewports: string[];
  channels: string[];
  signoff: boolean;
  a11y: boolean;
  secrets: boolean;
};

export type Account = {
  id: string;
  tier: Tier;
  github_login: string | null;
  subscribed: boolean;
  runs_this_month: number;
  limits: {
    monthly_runs: number;
    max_cases: number;
    cost_cap: number;
    channels: string[];
    browsers: string[];
    viewports: string[];
  };
};

export type LogChunk = {
  status: RunStatus;
  log: string;
  cursor: number;
  /** true when the requested cursor fell out of retention — LogTail renders a visible gap rule. */
  gap?: boolean;
};

export const TERMINAL: RunStatus[] = ["done", "failed", "cancelled"];
export const isTerminal = (s: RunStatus) => TERMINAL.includes(s);
