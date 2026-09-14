// Mirrors the Phase 6 API payloads (cloud/qwatch_cloud/api.py). Kept hand-written and small —
// ponytail: no codegen for nine shapes; regenerate the day the API grows an OpenAPI consumer.

export type RunStatus =
  | "queued"
  | "running"
  | "done"
  | "failed"
  | "cancelling"
  | "cancelled"
  // a stopped run, not a failed one: too many pre-authenticated cases hit a login page, so the
  // engine gave up early rather than reporting a wall of blocker-severity defects (§IMPL-2 2B.2)
  | "auth_expired";
export type Verdict = "pass" | "fail" | "flaky" | "skip" | "running" | "queued";
// "ci" — ingested from the GitHub Action (§IMPL-3 stage 3, "the lens"); the platform never
// dispatched it, so it's not "hosted" or "local" in the dispatch sense those two describe.
export type Execution = "hosted" | "local" | "ci";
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
  /** §IMPL-2 2B.1 — derived facts only; the saved session itself never round-trips. */
  has_auth: boolean;
  auth_state_updated: number | null;
  /** §IMPL-3 stage 3 — file a GitHub issue per new failure ingested from CI. */
  auto_file_issues: number;
};

/** §IMPL-4 divergence 1 — a named, scoped credential. `ingest` posts run results and nothing
 * else: it is the one that sits in dozens of repository secret stores. Minting never invalidates
 * another token, unlike the account-key rotation this replaced. */
export type TokenScope = "admin" | "ingest";

export type ApiToken = {
  id: string;
  name: string;
  scope: TokenScope;
  repo_id: string | null;
  created: number;
  last_used: number | null;
  revoked: number;
};

/** PATCH-only field: init_script is write-only, like the auth state, and never comes back on a
 * GET — it can embed a token. Kept off `Repo` so nothing renders it by accident. */
export type RepoConfigWrite = Partial<Repo> & { init_script?: string };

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

export const CHANNEL_KINDS = ["telegram", "slack", "discord"] as const;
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

export const TERMINAL: RunStatus[] = ["done", "failed", "cancelled", "auth_expired"];
export const isTerminal = (s: RunStatus) => TERMINAL.includes(s);
