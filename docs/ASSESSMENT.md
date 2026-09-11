# QWatch — Assessment and Direction

**Date:** 2026-09-08
**Scope:** engine (`qwatch/`), control plane (`cloud/`), dashboard (`web/`), against `ROADMAP.md`,
`docs/platform.md`, and `docs/frontend-plan.md`.
**Status of claims:** `[Certain]` = read directly in the code. `[Likely]` = strong inference.
`[Guessing]` = filling a gap.

---

## 0. Verdict

The engine is good. The control plane is competent plumbing. The dashboard is finished and
well-crafted. But **the product assembled from those three parts does not do what the engine
does**, because two load-bearing capabilities are severed at the seam between engine and cloud:

1. Hosted runs **cannot authenticate** against the target app.
2. Hosted runs **have no cross-run memory**, so the entire analyst layer is inert.

What the hosted product actually delivers today is a logged-out smoke test with amnesia. That is
not QWatch missing features; it is a different and much worse product wearing QWatch's UI.

Both defects have the same root cause and the same fix: the cloud treats `.qwatch/` as its own
ephemeral scratch space instead of as artifacts belonging to the customer's repository. Correcting
that is also the strongest commercial position available in this market (§7).

---

## 1. What is actually built

### 1.1 Engine (`qwatch/`) — the strong part

| Module | What it does well |
|---|---|
| `llm.py` | Provider-agnostic OpenAI-compatible client. Generic `tool_loop`. Token metering and per-run cost. `_elide_stale` collapses superseded page snapshots — without it a 45-step test pays for ~45 snapshots on its final call and cost grows quadratically with depth. One corrective JSON round-trip instead of a full re-run on a malformed verdict. |
| `browser.py` | Aria-snapshot page model, so there are no selectors to break. Passive evidence capture: console errors, page errors, 4xx/5xx responses, failed requests, `Retry-After`. Per-step screenshots. Visited-path tracking. Saved `storage_state` and `init_script` for pre-authenticated sessions. |
| `planner.py` | Two-phase: survey the repo for areas, then one focused planning call per area, fanned out across threads. A single reply cannot hold a thorough plan for a real app — this is the right decomposition. Writes `appnotes.md` (rate limits, quotas, tolerated failures) so the runner does not report an environment condition as a defect. Requirements ingestion, depth caps with smoke-first truncation, id dedupe, non-clobbering `--review` flow. |
| `runner.py` | Structured verdict schema with severity, expected-vs-actual, and portable repro steps that never cite the test user's session or content ids. Environment-vs-defect discrimination with cool-off taken from the app's own `Retry-After` rather than guessed. Retry policy retries infrastructure failures and never genuine ones, and counts a recovered run as a pass. Exploratory mode. Root-cause hints from `git diff` since last green. Sign-off memo. |
| `history.py` | Cross-run index; classification into new failure / still failing / flaky / infra; known-issues ledger; `last_green`. |
| `report.py` | Markdown, JSON, JUnit, HTML with budgeted inline screenshots, traceability matrix, coverage of exercised paths. |
| `progress.py` | Full planned case set written before execution and mutated in place — the file the dashboard's verdict stream reads, denominator included. |

Design judgments worth preserving: artifacts are plain files the customer owns; the LLM is
pluggable so COGS is controllable; the cost cap stops a run mid-flight rather than after the fact;
`workers` is deliberately low on every tier because it is *our* concurrency against the
*customer's* site.

### 1.2 Control plane (`cloud/`)

Tenant-scoped reads throughout. Fernet encryption at rest, hashed API keys, SSRF validation on
hosted target URLs. GitHub App: OAuth login, installation tokens, signed `push` and `installation`
webhooks. Stripe Checkout and a tier-moving webhook. Per-account notification channels with
encrypted secrets. Tier table that derives every run's `qwatch.toml` — feature gating flows through
config values with no per-feature branches, which is the right shape.

Operational detail that is genuinely well done: ETag on the 2-second-polled run endpoint; a
byte-cursor log endpoint that reports `gap: true` rather than splicing text that doesn't join;
agent lease plus reaper so a dead runner's job fails instead of hanging at `running`; cancel as its
own terminal state rather than a failure.

### 1.3 Dashboard (`web/`)

All six planned phases built. Measured WCAG contrast in both themes (the light palette failed on
first measurement and was corrected). One aggregate liveness poll instead of per-repo fan-out.
Reduced-motion handling verified on real pixels. Status colour quarantined to verdicts. This is the
most finished surface in the project.

---

## 2. Divergences from the plan

| Planned (`docs/platform.md`, `ROADMAP.md`) | Actual | Consequence |
|---|---|---|
| Auth state / init script / hooks available to runs | Not emitted by `tiers.engine_config` | **Blocking.** See §3.1 |
| Cross-run history available to runs | Per-job workdir, history never written in or out | **Blocking.** See §3.2 |
| `tenants` → `accounts` with `kind: user\|org` | Never renamed; no org model | No teams, no members, no RBAC |
| `runners` table with per-runner tokens | `POST /agent/tokens` rotates the **account API key** | Onboarding a laptop silently breaks any CI bearer token |
| Container egress isolation (5.3) | Deferred | Cannot take untrusted customers |
| Metered billing on `jobs.cost` (5.7) | Flat tiers only | `max` has `cost_cap: 0.0` and unbounded exposure |
| GitHub Action / trigger surface (5.5) | Deferred | No CI gate, no PR check |
| Durable queue | In-process `queue.Queue`, one daemon thread | Single point of failure; no horizontal scale |
| Signed report URLs | Auth-gated only | Untrusted customer HTML served from a cookie-scoped origin |
| Coverage gap (4.2) | Exercised paths only | No route inventory to diff against |
| Visual regression (4.4) | Deferred | Correct call — see §5 |

**Largest product-level divergence:** `worker.execute_job` only ever runs `plan` then `run`.
`[Certain]` `explore`, `retest`, `--tag smoke`, `plan --review`, `[issues]` auto-filing and
`[hooks]` are reachable from the CLI and invisible from the SaaS. Exploratory mode is named in
`ROADMAP.md` as "competitors' headline feature" and is not in the product being sold. The GitHub
App already requests `issues:write` and never files an issue.

---

## 3. Blocking defects

### 3.1 Hosted runs cannot log in `[Certain]`

`tiers.engine_config` emits `browser = {headless, a11y}` and nothing more — no `auth_state`, no
`init_script`, no `[hooks]`. Meanwhile `planner.CASE_RULES` instructs the model to assume
`preauth: true` by default and set `preauth: false` only for login, logout and
unauthenticated-redirect cases.

So a hosted run against a real SaaS product plans an authenticated suite and executes it logged
out. Every case past the login wall fails, and `runner.py` presents those failures as severity-rated
product defects with repro steps. The engine solved this correctly (`qwatch auth` → saved
`storage_state`, or `init_script` for token-in-localStorage apps). The platform dropped the wiring.

### 3.2 Hosted runs have no memory `[Certain]`

`worker.execute_job` sets `workdir = config.storage_root() / job["tenant_id"] / jid` — a fresh
directory per job. `history.record()` writes `.qwatch/history.json` relative to that working
directory. `_write_plan` writes `testplan.json` and `appnotes.md` in; nothing writes `history.json`
or `known-issues.json` in, and nothing reads them back out.

Every hosted run therefore starts amnesiac. Consequences:

- `history.classify` can never return *still failing* or *flaky*
- `last_green` never exists, so `add_root_cause` never fires and no failure ever carries a suspected cause
- the known-issues ledger never suppresses an alert
- `retest` has nothing to retest
- the dashboard's `VerdictChip` renders a `flaky` state the hosted path cannot produce

Phase 2 of the roadmap — described in the project's own positioning as the most analyst-like
judgment QWatch makes — is dead code in the hosted product.

### 3.3 Runner tokens rotate the account key `[Certain]`

`mint_agent_token` calls `security.new_api_key()` and `db.set_api_key_hash()`, replacing the
account's existing key hash. Minting a token for a local runner invalidates whatever bearer token
CI was using. The `runners` table specified in `docs/platform.md` was never built, so any agent
holding the account key can also claim any of the account's local jobs.

---

## 4. Secondary engineering issues

Ordered by consequence, and only worth acting on if the affected path survives §7.

1. **Concurrency ceiling and isolation are the same problem.** One worker thread, `workers: 4` per
   run, Chromium launched inside the API process's container. Two concurrent Pro customers
   serialize. `[Certain]` The container-dispatch fix addresses throughput and SSRF together.
2. **Pricing does not close on Pro.** `[Likely]` Stated COGS: ~$0.08 to plan, ~$0.025 per test.
   Pro allows 40 cases × 100 runs/month ≈ $100/month of inference alone, before browser compute.
   Any Pro price under roughly $200 is thin or negative for a heavy user. `max` with
   `cost_cap: 0.0` on flat billing is unbounded.
3. **`KEEP_FULL = 3` is a silent correctness knob.** Eliding to 200 characters means a test that
   must compare the current page against one seen five steps earlier fails for the wrong reason.
   A compact structured summary would be safer than truncation.
4. **Evidence is deduped per-`Browser`, not per-step.** `_evi_seen` surfaces each issue once; a 500
   that fires during step 2 never reappears in a later snapshot even if it remains relevant.
5. **`jobs_this_month` is a rolling 30-day window.** It will not reconcile with a calendar-month
   Stripe invoice.
6. **SQLite plus threads** is fine at current scale and is correctly flagged in the code as such.

---

## 5. Market research

Sources checked September 2026. Pricing figures are listed public prices as surveyed by
Test-Lab (July 2026) unless noted.

### 5.1 The closest analog to QWatch shut down

Octomind — Berlin, AI agent that discovered a web app from its URL, generated and self-healed
portable Playwright, explicitly targeted at early-stage and fast-growing SaaS teams with small
engineering teams and no dedicated QA — **was discontinued in May 2026** and is no longer
available to new customers. Its plans had been $89/month Basic and $589/month Pro. The brand
pivoted to OctoClaw, AI agents for marketing, sales and support, listed from $9.99/month.

Sources: stackpick.net/tools/octomind, testguild.com/tools/octomind, vostride.com/octomind-alternative,
producthunt.com/products/octomind

This is the single most decision-relevant fact available. A funded, technically credible team built
substantially this product, priced it in the band QWatch was heading for, and left the category.
The failure was not technical — their engineering blog is strong — which points at distribution
and unit economics rather than capability.

### 5.2 The pricing barbell, and the thin middle

| Tool | Listed pricing | Model |
|---|---|---|
| QA Wolf | $60K–$250K+/year | Managed service, per test per month, no free tier |
| Momentic, mabl, Testim, Functionize | Enterprise quote only | Seats + execution volume |
| Rainforest QA | From $200/mo | Credits, 5 free hours/mo |
| Katalon | ~$84/mo per user | Per-user tiers, free forever tier |
| Test-Lab | $0 pay-as-you-go, $149/mo Scale | Per-test, no seats |
| TestDriver | Free / $20 Pro / $600 Team | Minutes-based |
| Octomind (former) | $89 / $589 | Flat tiers — **discontinued** |

Where teams land: solo developers and early startups between $0 and about $50/month; small teams
with a regression suite running on schedules and PRs between roughly $100 and $600/month;
enterprises in five to six figures a year, mostly paying for people and guarantees rather than
software.

Tools with public prices cluster at the bottom of the range. A missing pricing page reads to buyers
as a signal to budget weeks for evaluation.

Source: test-lab.ai/blog/ai-testing-pricing

### 5.3 What buyers actually optimize for

**Maintenance time is the largest cost that is not on the pricing page.** If tests break on every
UI change, engineers pay for the tool a second time in hours. Self-healing is therefore worth more
to a buyer than any tier discount.

This is QWatch's strongest unclaimed advantage. It re-derives intent from the accessibility tree on
every run, so there are no selectors to heal — the maintenance cost buyers fear does not exist in
this architecture. Nothing in the current positioning says so.

**Portability is a named buying criterion.** Vendors are compared explicitly on whether tests are
portable code the team keeps versus a proprietary format inside a platform. Octomind's wind-down
is now cited in competitor marketing as the case study for that risk.

**"PR testing" is a product line, not a feature.** QA.tech sells it alongside API, mobile and voice
testing. Its taxonomy of the category is worth internalizing:

| Category | Definition | Examples |
|---|---|---|
| Autonomous AI | Tests by goal, no selectors, no maintenance queue | QA.tech, testRigor |
| AI-assisted | AI speeds authoring and healing; humans define every step | mabl, Momentic, Katalon, Virtuoso, Functionize |
| AI script generation | AI writes and maintains scripts; output is portable code | Octomind (former) |
| AI + agency | External team owns testing as an outcome | QA Wolf, Bug0 |
| Specialist | One slice done extremely well | Applitools, BrowserStack, Sauce Labs |

QWatch sits in category one by execution model but category three by artifact ownership. **No
listed vendor occupies both.** That intersection is the position (§7).

Sources: qa.tech/blog/the-13-best-ai-testing-tools-in-2026, bug0.com/blog/best-qa-automation-tools-2026

### 5.4 Gates and threats

- **SOC 2 Type II** is required by most enterprise buyers — design plus operating effectiveness over
  a 3–12 month observation window, platform licence $7K–$30K/year mid-market plus audit fees.
  Worthless before revenue; unavoidable after. (strac.io/blog/soc-2-compliance-software)
- **The structural threat is Playwright MCP.** `[Likely]` A developer can now put a browser-driving
  QA agent in a GitHub Action for the cost of tokens, inside the coding tool they already have open.
  That is most of QWatch's execution layer, free. The defensible remainder is the **analyst** layer:
  memory, flake-versus-regression discrimination, environment-versus-defect judgment, evidence, and
  sign-off — precisely the layer that §3.2 shows is currently inert in the hosted product.

---

## 6. Cut and add

### 6.1 Cut — correctness, not capacity

These stay cut regardless of how much time is available, because more effort does not make them
right.

- **Multi-engine browser matrix (4.1).** `[Likely]` The agent reads an accessibility tree, not
  pixels. Firefox and WebKit produce near-identical aria snapshots: three times the cost, three
  times the flake surface, no additional defects found. Keep the mobile *viewport*; drop the second
  and third engines.
- **Visual regression (4.4).** Incompatible with a text-only agent and squarely Applitools'
  category.
- **Accessibility as a sellable feature (4.3).** Three heuristics is not an a11y product and cannot
  be defended against axe or BrowserStack. Keep the code as a free signal inside the report; remove
  it from tiers and the pricing page.
- **Email/SMTP channel.** A config surface and a support burden for a delivery mechanism no
  engineering team wants. Slack plus GitHub is the pair that matters.
- **`explore` as a standalone mode.** Not deleted — folded into planning (§6.2, item 8). A separate
  "explore" button is a demo, not a workflow.
- **The `hosted | local` execution split in the UI.** One mode until hosted returns as a deliberate
  convenience tier (§8, stage 6).

### 6.2 Add

1. **Repo-owned artifacts.** `.qwatch/` — `testplan.json`, `history.json`, `known-issues.json`,
   `appnotes.md` — lives in the customer's repository and is committed. Fixes §3.2 at the root and
   makes the plan reviewable in a pull request.
2. **Auth and hooks in every execution path.** `auth_state` and `init_script` from the customer's
   own secrets; `[hooks]` setup/teardown for test data. Fixes §3.1.
3. **GitHub Action + PR check.** Listen to `pull_request`, run against the PR's preview URL, post a
   **Check Run** plus one PR comment with failures, severity and portable repro. This is where
   developers already look and it turns a run into a merge gate rather than a notification.
4. **Preview-environment URL resolution.** Template substitution, or read the URL off GitHub's
   `deployment_status` event. Without it, PR testing has nothing to point at.
5. **Runners table and per-runner tokens.** Removes the §3.3 footgun.
6. **Auto-file issues from the platform.** The App has `issues:write`; `notify.file_issues` and the
   dedupe marker already exist. Pure wiring, highest value per hour in the codebase.
7. **Metered overage on `jobs.cost`.** Cost is already captured per run.
8. **Crawl-persisted route inventory.** Have the planning phase crawl and persist the route set,
   then diff exercised-versus-known for a real coverage gap (completes 4.2) and surface crawl
   anomalies as findings (absorbs 3.1's exploratory mode). One mechanism, two roadmap items.
9. **Org accounts and members.** The deferred `kind: user|org`. A seat-less team plan where only one
   person can log in is not sellable.
10. **SOC 2 Type II** — after paying customers, not before.

---

## 7. Position

The category splits into script generators (portable artifacts, brittle selector-based execution)
and platform agents (adaptive execution, proprietary storage, and a vendor that can disappear — as
one just did). **Nobody occupies the intersection: adaptive execution with artifacts the customer
owns.**

QWatch's architecture already points there and its documentation already names the edge — tiny
portable engine, artifacts the customer owns, any OpenAI-compatible LLM. The failure is that the
SaaS design inverted it, making the cloud the owner of state and the engine a subprocess.

Corrected, the thesis is one sentence: **the engine is stateless and portable, the memory lives in
the customer's repository, and the control plane is a lens over artifacts it does not own.**

Everything follows from that:

- Cross-run history works, because history is versioned with the code it describes and branches with it
- Auth works, because credentials come from the customer's secrets and never enter our database
- Test-data hooks work, for the same reason
- The plan is reviewed in a pull request, which is what "human-in-the-loop planning" was always meant to be
- A customer who cancels keeps everything, which is the exact fear the Octomind wind-down created
- The deferred security list — egress isolation, SSRF, ownership proof, secret custody, durable queue — stops being pending work and becomes permanently unnecessary for the primary path

---

## 8. Sequence

Each stage is complete and useful on its own.

| Stage | Content | Closes |
|---|---|---|
| 1 | **Artifact ownership.** Engine reads and writes `.qwatch/` from the repo; the runner commits updated history back. | §3.2 |
| 2 | **CI execution + PR check.** GitHub Action, Check Run, PR comment. Auth and hooks from repo secrets. | §3.1, add-3, add-4 |
| 3 | **The lens.** Control plane ingests results; dashboard renders history, trends, flake classification, sign-off. Issue filing wired. | add-6 |
| 4 | **Depth.** Crawl-persisted route inventory, coverage gap, exploration as a planning phase. | 4.2, 3.1 |
| 5 | **Commercial.** Org accounts, Stripe, metered usage, published pricing. | add-7, add-9 |
| 6 | **Hosted execution returns** as a convenience tier, on a managed browser service rather than a self-run fleet. | 5.3 |

Stage 3 reuses `POST /agent/jobs/{id}/result` with the dispatch half removed; `worker._collect`
already does the metering. Stage 6 is a product decision made from strength, not the foundation.

**Do not** fix the §4 items before deciding on this sequence. Items 1 and 2 dissolve under stage 2;
the isolation and concurrency work becomes unnecessary for the primary path. Fixing them would feel
like progress and produce none.

---

## 9. Pricing

Publish the numbers. The market data on hidden pricing is unambiguous.

| Tier | Price | Contents |
|---|---|---|
| Free | $0 | Action, PR check, BYO LLM key, no hosted history. This is distribution, not a product. |
| Team | $29 / repo / month | Hosted history, flake and regression classification, sign-off memo, issue filing. |
| Org | $149 / month | Unlimited repos, LLM key included, Slack, org accounts. |
| Metered | usage | Beyond the included allowance, on real `jobs.cost`. |

Rationale: this lands in the $100–$600/month band where small teams with a regression suite
actually sit, without competing on the $9.99 flat-tier floor or requiring the enterprise sales
motion the quote-only vendors run.

---

## 10. What would change these recommendations

Stated in advance so that repetition alone does not move them.

| Position | What would overturn it |
|---|---|
| Hosted execution should not be the primary path | A decision to run it on a managed browser service (Browserbase, Steel or similar), converting a permanent on-call tax into a per-run line item. That is a different proposition and a supportable one. |
| Multi-engine matrix should be cut | Evidence from real runs that a Firefox or WebKit variant caught a defect Chromium did not. |
| CI-first execution | Evidence that the intended buyers will not add a GitHub Action — not on GitHub, or preview environments unreachable from a hosted runner. |
| The dashboard is a lens, not the product | Design-partner evidence that someone would pay specifically for the hosted dashboard rather than the PR gate. |
| SOC 2 comes after revenue | A named enterprise buyer blocking on it. |

Two open items not yet resolved, both of which affect stage ordering:

1. Whether the engine (`qwatch/`) will be open-sourced. If yes, publish the CLI alongside the Action
   in stage 2 — distribution gets materially cheaper and the portability claim becomes verifiable
   rather than asserted. The engine is also the layer Playwright MCP commoditizes regardless.
2. Whether any prior QWatch runs against authenticated apps went through the *cloud* path rather
   than the CLI. If so, there is a configuration route not visible in `tiers.engine_config` and §3.1
   should be re-verified — though it would change the urgency, not the direction.
