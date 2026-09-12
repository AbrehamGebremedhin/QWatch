# QWatch Platform (Phase 6)

The self-serve product on top of the `cloud/` control plane: people and organizations connect
their VCS, pick a repo (or a local dev server), see the generated plan, choose which areas to
test, turn on QA-per-commit for the branches they want, wire up their own chat/email channels,
and manage the subscription — from a UI.

**This is not a rewrite.** It finishes the deferred Phase 5 items (5.5 trigger surface, 5.7
billing, 5.8 GitHub App) and adds a frontend and a self-serve identity model. The engine
(`qwatch/`) stays a plain CLI; the platform wraps it. Everything here extends
[`cloud/`](../cloud/).

See [ROADMAP.md](../ROADMAP.md) Phase 6 for the item list and effort tags. This doc is the
design detail: architecture, data model, API surface, and the two execution modes.

---

## Architecture

```
┌─────────── Web UI (dashboard) ───────────┐
│ connect GitHub · repos · plan/areas ·     │
│ branches · channels · billing · runs+logs │
└───────────────────┬───────────────────────┘
                    │ REST / SSE
┌───────────────────▼─── Control plane (cloud/) ───────────────────┐
│ accounts(user|org) · repos+config · plans · jobs · channels       │
│ GitHub App: OAuth login · push webhook → enqueue · repo list      │
│ Stripe: checkout + webhook → tier                                 │
└───────┬───────────────────────────────────────┬──────────────────┘
        │ hosted execution                       │ local execution
┌───────▼──────────┐                    ┌────────▼─────────────────┐
│ cloud worker     │                    │ `qwatch agent` on the     │
│ (public URL +    │                    │ user's machine: runs the  │
│ GitHub repo)     │                    │ SAME engine vs localhost, │
│ = today's worker │                    │ POSTs results back        │
└──────────────────┘                    └──────────────────────────┘
```

Both execution modes write the same `jobs` rows and feed the same dashboard. The engine binary
is identical in both — the only difference is *who executes and where the target lives*.

### Why a local agent, not a tunnel

A cloud worker cannot reach `http://localhost:3000` on a user's machine, and the SSRF guard
([`security.validate_target_url`](../cloud/qwatch_cloud/security.py)) exists precisely to block
that. Since the engine is already a local CLI, the local runner is a thin loop around it — no
new engine, no fragile tunnel, and localhost/local repo paths never leave the user's box (the
cloud only stores results). This is also the natural fit for commit-triggered QA against a
local dev server.

---

## Data model

Extends [`cloud/qwatch_cloud/db.py`](../cloud/qwatch_cloud/db.py). SQLite stays until write
concurrency demands Postgres.

| Table | Change | Fields (new/changed) |
|-------|--------|----------------------|
| `tenants` → `accounts` | rename + extend | `kind: user\|org`, `github_installation_id`, `stripe_customer_id` |
| `repos` | **new** | `id`, `account_id`, `provider`, `full_name`, `target_url`, `branches` (`["main"]` or `"all"`), `qa_on_commit` bool, `enabled_areas` (json), `execution: hosted\|local`, `runner_id?`, `auth_state_enc?`, `auth_state_updated?`, `init_script?` (write-only — §IMPL-2 2B.1), `hook_setup?`/`hook_teardown?` (stored, inert on the interim hosted path — their home is the repo's own `qwatch.toml` under CI execution, §IMPL-2 2B.3) |
| `plans` | **new** | `repo_id`, `plan_json`, `notes_md`, `generated_at`, `commit_sha` |
| `channels` | **new** | `account_id`, `kind` (telegram/slack/discord), `config_json`, `secret_enc` |
| `runners` | **new** | `id`, `account_id`, `name`, `token_hash`, `last_seen` |
| `jobs` | extend | + `repo_id`, `commit_sha`, `log` (captured engine stdout) |

`secret_enc` reuses the existing Fernet helpers in
[`security.py`](../cloud/qwatch_cloud/security.py) — same pattern as the tenant GitHub token
today. Channel secrets are decrypted only into the run's environment, never returned by the API.

---

## API surface (additions)

On top of today's `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/report`
([`api.py`](../cloud/qwatch_cloud/api.py)):

| Endpoint | Purpose |
|----------|---------|
| `GET /auth/github` · `GET /auth/github/callback` | GitHub App OAuth login → session |
| `POST /webhooks/github` | GitHub App `push` webhook → match branch → enqueue |
| `GET /repos` · `POST /repos` · `PATCH /repos/{id}` | list installed repos; configure target url / branches / areas / execution |
| `POST /repos/{id}/plan` · `GET /repos/{id}/plan` | (re)generate and read the persisted plan |
| `GET /runs` | list this account's runs (dashboard) |
| `GET /runs/{id}/log` | captured engine stdout (poll; SSE later) |
| `GET/POST/DELETE /channels` | manage per-account notification channels |
| `GET /agent/jobs` (long-poll) · `POST /agent/jobs/{id}/result` | local runner dispatch + upload |
| `POST /billing/checkout` · `POST /webhooks/stripe` | subscription → `accounts.tier` |

All account-scoped, same as the existing tenant-scoped reads.

---

## GitHub App (6.A) — the linchpin

One install delivers three requirements at once: **identity** (user or org), **repo access +
list**, and **webhook + issue-filing identity**. It replaces the operator
`add-tenant --github-token` flow ([`__main__.py`](../cloud/qwatch_cloud/__main__.py)).

Flow:
1. User installs the GitHub App on their account/org and selects repos.
2. Callback creates/updates an `accounts` row keyed by `github_installation_id`.
3. Repo list comes from the installation; the app's installation token (short-lived, fetched
   per use) replaces the stored PAT for reading repos and filing issues.
4. The App's `push` webhook drives 6.C.

Only GitHub for v1. No VCS abstraction until a real GitLab/Bitbucket user asks — the engine's
repo reader is already GitHub-or-local ([`planner.repo_tools`](../qwatch/planner.py)).

---

## Per-repo config, persisted plan, area toggles (6.B)

Today the cloud worker runs `qwatch plan` **on every job** (~$0.08 each) and throws the plan
away. That's wrong for a commit-triggered product. Instead:

1. Plan **once** per repo → store `plan_json` in `plans`.
2. The dashboard shows the areas (every case already carries an `area` —
   [`planner.py`](../qwatch/planner.py)).
3. The user selects/unselects areas → stored in `repos.enabled_areas`.
4. Each run reuses the stored plan, filtered to enabled areas.
5. Re-plan only on demand, or when a commit changes a lot of code.

**Engine change (small):** honor a `[plan] areas = [...]` allowlist at run time — the plan
loader drops cases whose `area` isn't listed. ~2 lines in the run path; the worker writes it
into the generated `qwatch.toml` the same way it writes tier caps
([`tiers.engine_config`](../cloud/qwatch_cloud/tiers.py)).

---

## Commit trigger + branch selection (6.C)

GitHub App `push` webhook → look up the repo → check the pushed branch against
`repos.branches` (`"all"` or an explicit list) → if `qa_on_commit`, enqueue a run pinned to
`commit_sha`. The enqueue path is the one that already exists; only the trigger is new.

**Engine change (small):** the GitHub reader currently reads `default_branch`
([planner.py:140](../qwatch/planner.py#L140)); parametrize it to read a passed ref so a run can
test the exact pushed commit.

---

## Local runner agent (6.F)

The engine already runs locally; the agent is a thin control loop.

```
$ qwatch agent --login      # device-code OAuth → stores a runner token (hashed server-side)
$ qwatch agent              # long-poll GET /agent/jobs for this account's local jobs
  → job: repo=/local/path url=http://localhost:3000 branch=main
  → runs the SAME plan/run code paths locally
  → POST /agent/jobs/{id}/result (multipart: results.json + report.html + screenshots)
```

- **Dispatch:** a repo with `execution: local` is pinned to a `runner_id`. Its jobs go to the
  long-poll queue instead of the cloud worker. Same `jobs` row, same webhook/enqueue path —
  only *who executes* differs.
- **Upload + metering:** reuse [`worker._collect`](../cloud/qwatch_cloud/worker.py) logic on the
  upload side (cost summed from the engine's `results.json`).
- **Security:** the runner token is account-scoped; localhost and local repo paths stay on the
  user's machine; the SSRF guard is bypassed only because nothing runs in the cloud.

This is what makes "the URL supports locally running projects" real, and it gives
commit-triggered QA against a running local dev server.

---

## Live progress (6.D)

The engine already prints `[done/total] id: VERDICT` per test. Capture the job's stdout to
`jobs.log`. v1: the dashboard polls `GET /runs/{id}` + `GET /runs/{id}/log`. SSE tail is the
upgrade; per-test structured streaming is deferred until polling feels slow.

## Channels from the UI (6.E)

The engine already sends telegram/slack/discord ([`notify.send`](../qwatch/notify.py));
email/SMTP was cut (`docs/IMPL-1-CUTS-AND-HOLDS.md` A.4 — see `ROADMAP.md` 0.3).
Store per-account channel config + encrypted secrets in `channels`; the worker (and the local
agent) inject them into the run's config/env exactly as it does the GitHub token today. No
engine change.

## Subscriptions from the UI (6.G)

Stripe Checkout + webhook sets `accounts.tier`. Tier enforcement — monthly-run quota, per-run
cost cap, plan depth, feature set, secret custody — **already exists**
([`tiers.py`](../cloud/qwatch_cloud/tiers.py), quota check in
[`api.create_run`](../cloud/qwatch_cloud/api.py)). This is only the wiring (roadmap 5.7).

---

## Build order

Spine first: **6.A → 6.B → 6.C → 6.F** delivers the whole core vision (connect · pick repo ·
choose areas · QA per commit, hosted and local). Then 6.D/6.E polish and 6.G monetizes.

## Open decisions

- **Frontend stack** — default: a small SPA (React/Vite or SvelteKit) against the FastAPI;
  server-rendered is lazier if a JS build isn't wanted. Owner's call.
- **Release scope** — default: ship 6.A–6.C roughly single-tenant, add the org model and Stripe
  at 6.G rather than building full multi-tenant SaaS on day one.

## Deferred / held (added, or revived, when a real user forces each)

- **Other-VCS abstraction** — GitHub only; the engine is already GitHub-or-local.
- **Container egress isolation** — **not applicable on the primary path** (`docs/ASSESSMENT.md`
  §7): the CI-first architecture runs the engine on the customer's own infrastructure, so there
  is no cloud-run browser for this to defend. `worker.py` stays as the stage-6 foundation and
  revives only if hosted execution returns as a convenience tier on a self-run browser fleet.
- **Durable queue / crash recovery** — **not applicable on the primary path**; the customer's CI
  is the queue. The in-process `queue.Queue` stays as-is; the upgrade path is named in
  [cloud/README.md](../cloud/README.md) for when stage 6 revives it.
- **Signed report URLs** — **held**, revives once the control-plane "lens" (stage 3) serves
  customer-authored HTML from a cookie-scoped origin.
- **Multi-provider LLM keys** — as in Phase 5's deferred list.

---

## Action plan (checklist)

Do the spine in order: **6.A → 6.B → 6.C → 6.F**. Each phase ships something usable on its own.
File references point at what to touch/extend.

**Status:** the backend for **all of 6.A–6.G** is built and tested (75 cloud + 129 engine
tests green). What's left: the **frontend SPA** (design + build plan in
[docs/frontend-plan.md](frontend-plan.md); endpoints exist and are the contract) and the
one-time **GitHub App registration** + **Stripe price/webhook setup** on those providers. A few
lazy divergences from the original plan are noted inline.

### 6.A — GitHub App + login + read-only dashboard
- [ ] Register the GitHub App on GitHub (perms: `contents:read`, `issues:write`, `metadata:read`; subscribe to `push`; OAuth callback) — external, one-time; env vars in [cloud/README.md](../cloud/README.md)
- [x] Account identity: `github_installation_id` + `github_login` on the account (kept the `tenants` table name — the rename to `accounts` was churn-only, deferred)
- [x] `GET /auth/github` + `/auth/github/callback` → upsert account by installation id, Fernet-signed session cookie
- [x] Installation-token helper ([`github.installation_token`](../cloud/qwatch_cloud/github.py)); worker injects it for App accounts with custody
- [x] `GET /github/repos` (installable) + `GET /repos` (connected)
- [x] `GET /runs` — list the account's runs
- [ ] Frontend skeleton: login → repo list → runs list → embed the existing `report.html`
- [ ] Retire operator `add-tenant` (kept for now; `POST /agent/tokens` mints keys for App accounts)

### 6.B — per-repo config + persisted plan + area toggles
- [x] New `repos` + `plans` tables
- [x] **Engine:** `[plan] areas = [...]` allowlist honored in the run path + test
- [x] `POST /repos`, `PATCH /repos/{id}` (target_url, branches, enabled_areas, qa_on_commit, execution)
- [x] `GET /repos/{id}/plan` returns the stored plan + its areas (first run generates & persists it — no separate `POST .../plan` needed)
- [x] **Worker:** reuses the stored plan, writes `[plan] areas` from `enabled_areas`, stopped re-planning every job
- [ ] Frontend: repo settings page; plan/areas view with per-area toggles

### 6.C — commit trigger + branch selection
- [x] **Engine:** `gh_tools` reads a passed ref, not always `default_branch` + test
- [x] `POST /webhooks/github`: verify signature → match branch vs `repos.branches` (`all`/list) → enqueue pinned to `commit_sha`
- [x] `jobs`: `repo_id`, `commit_sha` (+ `log`)
- [ ] Frontend: `qa_on_commit` toggle + branch selector (all / explicit list)

### 6.F — local runner agent
- [~] Auth: account bearer token via `POST /agent/tokens` (simpler than device-code; no `runners` table yet — any agent for the account claims its local jobs)
- [x] `qwatch agent --server --token [--path/--map] [--once] [--poll]` — polls, runs the engine locally, uploads
- [x] `GET /agent/jobs` — atomically claims `execution: local` jobs (skips the cloud worker)
- [x] `POST /agent/jobs/{id}/result` — raw-zip upload of `.qwatch` (not multipart) with a zip-slip guard; reuses `worker._collect` + persists a first-run plan
- [x] Dispatch split: local repos left `queued` for the agent, hosted → cloud worker
- [ ] Frontend: register/show runners; pin a repo to a runner (needs the `runners` table)

### 6.D — live progress
- [x] Stream hosted job stdout → `jobs.log` line-by-line (agent uploads its log too)
- [x] `GET /runs/{id}/log` (poll status + log)
- [ ] (later) SSE tail — only if polling feels slow

### 6.E — channels from the UI
- [x] `channels` table (Fernet-encrypted secrets)
- [x] `GET/POST/DELETE /channels` (tier-gated by the plan's allowed set; secrets never returned)
- [x] Worker + agent inject channel names, `[notify.*]` config, and secret env into the run ([`channels.resolve`](../cloud/qwatch_cloud/channels.py))
- [ ] Frontend: connect telegram / slack / discord

### 6.G — Stripe subscriptions from the UI
- [x] Tier → Stripe price via `STRIPE_PRICE_*`; Checkout session created with tier metadata ([`billing.py`](../cloud/qwatch_cloud/billing.py))
- [x] `POST /billing/checkout`; `POST /webhooks/stripe` (HMAC-verified) → `set_tier` on completed/updated/deleted
- [ ] Frontend: billing page (current plan, upgrade/downgrade)

### Before untrusted customers (cross-cutting, not blocking the UI)
- [ ] Container egress isolation — swap [`worker.py`](../cloud/qwatch_cloud/worker.py) for a sandboxed dispatcher (the real SSRF defense)
- [ ] Durable queue + crash recovery (broker or DB-polling worker)
