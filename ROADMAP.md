# QWatch Roadmap

**This is the feature history, not the live build plan.** Phases 0–5 shipped as written and stay
accurate below. Phase 6 shipped too, but its architecture (hosted execution as the default) was
superseded by a CI-first pivot — the live plan, with staged scope and market gates, is
[docs/IMPL-3-PHASED-PLAN.md](docs/IMPL-3-PHASED-PLAN.md); the rationale is
[docs/ASSESSMENT.md](docs/ASSESSMENT.md).

Positioning: **an AI QA analyst, not a test runner.** A real analyst doesn't just execute
steps and say pass/fail — they gather evidence, write reproducible bug reports, triage
severity, know the app's history, tell a flake from a regression, and sign off on releases.
Every phase below moves QWatch closer to that, and the SaaS wraps the engine, never
replaces it.

Competitive note: Octomind/Momentic/QA Wolf/Ranger differentiate on autonomous
exploration, self-healing tests, and evidence-rich reports. QWatch's edge to protect:
tiny portable engine, artifacts the customer owns (plan JSON, markdown/JUnit reports),
any OpenAI-compatible LLM (COGS control).

Effort: S = hours, M = a day or two, L = a week+.

Status vocabulary, so a reader can tell these apart: **shipped** — built and exposed. **cut** —
removed deliberately from the product and pricing surface; the row records why. **held** — left
in the tree, unexposed, with a recorded condition for reviving it — not the same as "deferred"
(which means still intended, just not yet built). Cut and hold rationale in detail:
[docs/ASSESSMENT.md](docs/ASSESSMENT.md) §6, [docs/IMPL-1-CUTS-AND-HOLDS.md](docs/IMPL-1-CUTS-AND-HOLDS.md).

---

## Phase 0 — Housekeeping ✅ shipped

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 0.1 | Fix README "Check" section — `test_llm.py`/`test_queue.py` are gone; it's `uv run pytest` | S | Doc drift from the pytest migration |
| 0.2 | Plan-update id collision — if the update LLM moves a case to a new area, the old copy survives the merge (`planner.update`) | S | Dedupe merged plan by case id, new wins |
| 0.3 | Email SMTP username hardcoded to `from_addr` (`notify.py`) | S | Optional `smtp_user` key, default `from_addr`. **cut** — the whole email/SMTP channel was subsequently removed (`docs/IMPL-1-CUTS-AND-HOLDS.md` A.4): one more secret shape to custody for the channel no engineering team asked for. Slack + Discord + Telegram remain. |

## Phase 1 — Evidence & judgment (analyst-grade runs) ✅ shipped

The biggest quality-per-line win. A real analyst attaches evidence, not just an opinion.

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 1.1 | **Passive evidence capture** — collect console errors, page crashes, and failed/4xx/5xx network responses on Playwright events during every test; feed them into the verdict prompt and reports | M | Few lines in `Browser`; the model currently can't see a silent 500 |
| 1.2 | **Structured bug reports** — on fail, emit a real bug report: repro steps (already recorded), expected vs actual, severity (blocker/major/minor/cosmetic), evidence (screenshots + console/network from 1.1) | M | Mostly a verdict-schema + prompt change in `runner.py` |
| 1.3 | **Token & cost metering** — count tokens per `tool_loop` call, price per model, report cost per test / per run | M | In `llm.py`; also the billing basis for the SaaS (Phase 5) |
| 1.4 | **Smoke/full tiers** — `tags` on cases, `--tag smoke` on run | S | Analysts prioritize under time pressure; CI wants a 3-min smoke |
| 1.5 | **Verdict includes environment** — record app URL, browser version, timestamp per run | S | Bug reports need environment lines |

## Phase 2 — Memory & discrimination (know the app's history) ✅ shipped

An analyst who forgets yesterday's run isn't an analyst. Prereq for flake detection,
regression flagging, and issue dedupe.

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 2.1 | **Run history index** — `.qwatch/history.json`: per test id, rolling record of verdicts/durations/costs across runs | M | `results.json` already exists per run; this is the cross-run index |
| 2.2 | **Failure classification** — using history: *new failure* (was green), *still failing* (known), *flaky* (alternating), *infra* (already tracked). Shown in reports and notifications | M | The single most analyst-like judgment: defect vs environment vs flake |
| 2.3 | **`qwatch retest`** — re-run only the last run's failures | S | The fix-verify loop every analyst runs |
| 2.4 | **Root-cause hints** — on a *new* failure, feed `git diff` since the last green run to the LLM for a suspected-cause note in the bug report | M | Needs target repo git access; local repos first |
| 2.5 | **Known-issues ledger** — `.qwatch/known-issues.json`; expected failures marked `known` and excluded from alerts until they change | S | Stops alert fatigue; analysts don't re-report filed bugs |

## Phase 3 — Analyst behaviors (new modes) ✅ shipped

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 3.1 | **Exploratory mode** — `qwatch explore [--area]`: no script; the agent wanders the app hunting anomalies (dead links, console errors, error pages, stuck states), reports findings as bug candidates | M | **superseded** — `docs/IMPL-3-PHASED-PLAN.md` stage 4 shipped: `qwatch explore` is gone; `qwatch plan` now crawls the live app breadth-first for a route inventory (`.qwatch/routes.json`) and prints/records the same kind of anomalies as part of planning, not a separate command a user has to remember to run |
| 3.2 | **Requirements ingestion** — planner also reads specs/user stories/acceptance criteria (docs dir, or pasted); each case links `requirement`; report shows a traceability matrix | M | Analysts test against requirements, not just code |
| 3.3 | **Auto-file issues** — open a GitHub issue per *new* failure with the Phase 1 bug report; dedupe via the known-issues ledger; close-verify via retest | M | `gh`/REST; Jira later if customers pull |
| 3.4 | **Release sign-off memo** — after a run, LLM writes a short QA summary: build health, defect trends vs last run, risk areas, ship/no-ship recommendation | S | One extra LLM call over history + results; the weekly quality summary a senior analyst owes the team |
| 3.5 | **Plan review flow** — `qwatch plan --review` writes `testplan.proposed.json` and prints it, leaving the live plan untouched until you adopt it | S | Human-in-the-loop planning, CI-safe (non-interactive); no silent clobber of a curated plan |

## Phase 4 — Coverage & matrix ✅ shipped (4.1 partial cut, 4.4 cut)

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 4.1 | **Browser/viewport matrix** — `[matrix] browsers × viewports`; multi-combo suffixes ids `@engine-viewport` so history/shots/reports stay per-variant | M | **partial cut** — viewports ✅ shipped (desktop/mobile genuinely change the accessibility tree); the multi-*engine* offering is **cut**: the agent reads an accessibility tree, not pixels, and Firefox/WebKit produce near-identical snapshots at 3x cost. Mechanism (`Browser(engine=...)`, `expand_matrix`) stays, only the configured engine set narrows to `["chromium"]` on every tier — reviving multi-engine is a one-line config change. |
| 4.2 | **Coverage map** ✅ **shipped in full** — report lists exercised paths *and* names untested ones, diffed against the crawl-persisted route inventory (`docs/IMPL-3-PHASED-PLAN.md` stage 4) | M | Was exercised-set only; the untested-routes gap needed a route inventory to diff against, and now has one |
| 4.3 | **Accessibility scan** ✅ **shipped, ungated** — `[browser] a11y = true`; native JS heuristic (missing alt / unlabelled controls / nameless buttons) surfaced as findings | M | Went dependency-free instead of vendoring 500KB axe-core + CDN/CSP risk; swap in axe if depth is needed. Removed from tier gating and the pricing/billing surface — three heuristics is a useful free signal, not a defensible accessibility product against axe/BrowserStack/Applitools; it now runs on every tier unconditionally. |
| 4.4 | **Visual regression** — baseline screenshots per step, pixel-diff on later runs, flag drift | L | **cut, out of architecture.** Pixel-diffing tests driven by aria snapshots is incoherent — the agent cannot see what the differ compares — and it is squarely Applitools' category, not an autonomous agent's scope. Not revisited post-launch; this is a permanent cut, not a deferral. |
| 4.5 | **Test data hooks** ✅ — `[hooks] setup`/`teardown` shell commands; teardown always runs (even on crash) | S | Global, not per-area (YAGNI); per-area is **held** until a customer needs it |

## Phase 5 — SaaS platform (scaffolded in `cloud/`; engine stays a CLI)

Vertical slice scaffolded: auth → SSRF-guarded run creation → job queue → per-tenant CLI
worker → metered cost → hosted report. Security-critical parts built for real; commercial
and network-isolation parts deferred with rationale in `cloud/README.md`.

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 5.1 | **Unit economics** ✅ (basis) — each job records metered cost from the engine's `results.json`; dashboards/pricing on top | M | Metering done; presentation later |
| 5.2 | **Secrets custody** ✅ — tenant tokens Fernet-encrypted at rest, decrypted only into the worker subprocess env, never logged/returned; API keys stored as hashes | L | `cloud/security.py` |
| 5.3 | **Abuse & isolation** ◑ — SSRF target-URL validation ✅ (public-IP-only); egress-filtered containers + ownership proof | L | **not applicable on the primary path** — the CI-first architecture (`docs/ASSESSMENT.md` §7) runs the engine on the customer's own infrastructure, so there is no cloud-run browser for container egress isolation to defend, and the GitHub App install on the repo is the ownership proof. SSRF validation on hosted target URLs stays. Revives if stage 6 (hosted execution as a convenience tier) ships on a self-run browser fleet. |
| 5.4 | **Multi-tenancy plumbing** ✅ — bearer auth, tenants/jobs tables, per-repo working dirs (per-job for ad-hoc runs), tenant-scoped reads. Engine needs no `--path` change: worker uses per-repo CWD | M–L | Lazier than the planned explicit-paths engine change. Working dir was per-job until `docs/IMPL-2-BLOCKING-DEFECTS.md` 2A made it per-repo so `.qwatch/history.json` survives across runs |
| 5.5 | **Trigger surface** — HTTP `POST /runs` ✅ (hosted dispatch, interim); **GitHub Action** ✅ shipped in `action/`, but not as a thin wrapper calling `POST /runs` — it runs the engine directly in the caller's own CI, against repo-owned `.qwatch/` (`docs/ASSESSMENT.md` §7's CI-first architecture superseded the original "Action calls the API" design) | M | See `action/README.md`. The engine is licensed (Apache-2.0, `LICENSE`) and `pyproject.toml` carries publishable metadata; the PyPI publish itself, repository visibility, and a real GitHub App/marketplace listing are still open, deliberately (business decisions, not engineering) |
| 5.6 | **Hosted results** ✅ — `GET /runs/{id}/report` serves the run's `report.html`, auth-gated (signed URLs = upgrade) | S | Reuses the engine's existing HTML report |
| 5.7 | **Billing** — Stripe metered billing on `jobs.cost` | M | **held to stage 5** (commercial — org accounts, Stripe, metered usage, published pricing). Cost is already captured per run; `max` has `cost_cap: 0.0` on flat billing, which is unbounded exposure until this lands, but there is nobody to bill yet. |
| 5.8 | **GitHub App onboarding** ⚠️ deferred — repo access + ownership proof + issue identity in one install | M | |

## Phase 6 — Platform (Render-style UI over the engine) — superseded as the live plan

**This phase shipped as written (6.A–6.G below, all built), but it is no longer the plan being
extended.** The architecture it assumed — hosted cloud execution as the default, local runner
agent as the special case — is not what's being built forward from here. The live plan is
[docs/IMPL-3-PHASED-PLAN.md](docs/IMPL-3-PHASED-PLAN.md) (CI-first: the engine runs in the
customer's own CI, `.qwatch/` is committed in their repository, `cloud/` becomes a lens over
results it doesn't own). Design detail for what's below: [docs/platform.md](docs/platform.md),
now headed with the same pointer.

The self-serve product: people and orgs connect their VCS, pick a repo (or a local dev
server), see the plan, choose which areas to test, turn on QA-per-commit for the branches
they want, wire up their own chat channels, and manage the subscription — all from a
UI. This is **5.5 + 5.7 + 5.8 finished, plus a frontend and a self-serve identity model**;
it extends the `cloud/` control plane, it does not replace the engine. Build spine: A→B→C→F.

Decided: local projects execute via a **local runner agent** (F), not a cloud tunnel — a
cloud worker cannot reach a user's `localhost`, and the engine is already a local CLI, so the
agent is a thin loop that runs the same `plan`/`run` and uploads results.

| # | Item | Effort | Notes |
|---|------|--------|-------|
| 6.A | **GitHub App + login + read-only dashboard** | L | Install = user/org identity + repo list + webhooks + issue identity in one; replaces the operator `add-tenant --github-token` flow. Dashboard lists repos + past runs (add `GET /runs`) and serves the existing HTML report. Other VCS deferred — GitHub only until a real GitLab/Bitbucket user asks. |
| 6.B | **Per-repo config + persisted plan + area toggles** | M | New `repos`/`plans` tables. Plan **once**, store it, show its areas, let users select/unselect areas the run honors (`[plan] areas` allowlist — ~2-line engine change). Stops re-planning every run (was ~$0.08 each) and is what makes area-selection meaningful. |
| 6.C | **Commit trigger + branch selection** | M | GitHub App `push` webhook → per-repo "these branches / all" → enqueue a run pinned to the commit. Engine tweak: `gh_tools` reads a passed ref, not always `default_branch`. Same enqueue path as today; only the trigger is new. |
| 6.F | **Local runner agent** | M | `qwatch agent` device-code login → long-polls the control plane for this account's local jobs → runs the engine vs `localhost` + a local repo path → uploads results/report/shots. Reuses `worker._collect` metering on the upload side. Unlocks localhost targets **and** commit-triggered QA against local dev servers. |
| 6.D | **Live progress** | M | Capture engine stdout per job to a log (it already prints `[done/total] id: VERDICT`). v1 = poll status + log; SSE tail is the upgrade. Per-test streaming deferred until polling feels slow. |
| 6.E | **Channels from the UI** | S | Store per-account channel config + secrets (reuse Fernet), inject into the run exactly like the worker already does for the GitHub token. Engine sends telegram/slack/discord (email cut, see 0.3). |
| 6.G | **Stripe subscriptions from the UI** | M | Checkout + webhook → `accounts.tier`. Tier enforcement (quota, cost cap, depth, features, custody) already exists — this is just the wiring (roadmap 5.7). |

Data model: `tenants`→`accounts` (+`kind: user|org`, `github_installation_id`,
`stripe_customer_id`); new `repos` (target_url, branches, qa_on_commit, enabled_areas,
`execution: hosted|local`), `plans` (repo_id, plan_json), `channels`, `runners`; `jobs`
gains `repo_id`/`commit_sha`/`log`. SQLite stays until write concurrency demands Postgres.

Still deferred (each added when a real user forces it): other-VCS abstraction, container
egress isolation (the real SSRF defense before untrusted customers), durable queue.

---

## Suggested order

Phase 0 now. Then 1.1 → 1.2 → 1.3 → 2.1 → 2.2 — that sequence alone turns "browser
agent that says pass/fail" into "analyst that hands you an evidence-backed, severity-rated,
history-aware bug report," which is the sellable difference. Exploratory mode (3.1) is the
best demo feature for landing pages. Start Phase 5 only once 1.3 says what a run costs.

Phase 6 is the product on top of the Phase 5 control plane: ship the spine 6.A → 6.B → 6.C →
6.F (connect · pick repo · choose areas · QA per commit, hosted and local) before touching
live-progress polish (6.D/6.E) or billing (6.G).
