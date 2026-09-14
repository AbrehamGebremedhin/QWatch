# Implementation Plan 3 — Phased Build with Passing Criteria

**Depends on:** Documents 1 and 2.
**Governs:** Documents 4 and 5 — anything in those that does not serve a stage here is not built.
**Reference:** `ASSESSMENT.md` §5, §7, §8.

## How to read this document

Each stage has a **goal**, a **scope**, a **technical gate** (does it work) and a **market gate**
(does anyone want it). The market gates exist because the closest analog to this product —
Octomind, same category, same buyer, same price band — shut down in May 2026 after building
something technically competent. The failure mode this document is designed to prevent is
building all six stages and discovering at the end that stage 2 had no demand.

**A stage that fails its market gate stops the sequence.** Not "iterate and try again
indefinitely" — stop, and either change the offer or stop the project. Numbers below are
`[Guessing]` in their exact values and `[Likely]` in their order of magnitude; the point is that
they are written down before the data arrives, so they cannot be rationalized afterward.

Constraint assumed throughout: solo, roughly ten hours per week.

---

## Stage 1 — Artifact ownership

**Goal.** The engine's memory lives in the customer's repository, and the hosted path stops
being amnesiac.

**Scope.** Document 2, phases 2A and 2C's engine-side changes (history cap, `qwatch init`,
read-only history flag).

**Technical gate.** Document 2's 2A and 2C passing criteria.

**Market gate.** None. This is a correctness fix; gating it on demand would be gating a bug fix.

**Estimated span.** 2–3 weeks at ten hours.

---

## Stage 2 — CI execution, PR check, and open source

**Goal.** A developer installs a GitHub App and an Action, opens a pull request, and gets a
verdict with evidence on the PR before review. This is the product.

**Scope.**

1. `qwatch-ai/qwatch-action` — installs the CLI, resolves the target URL, runs `plan` if no
   committed plan exists and `run` otherwise, uploads artifacts.
2. **Preview-URL resolution**, in priority order: an explicit `target-url` input; a template with
   `{repo}`, `{pr}`, `{sha}` substitution; or the URL from GitHub's `deployment_status` event. The
   Action waits for the deployment to report ready before running. Without this, PR testing has
   nothing to point at.
3. **GitHub Check Run** — pass/fail/neutral, with the summary as the check output.
4. **One PR comment**, updated in place rather than appended, carrying failures with severity,
   expected-versus-actual, portable repro steps, and captured console and network evidence.
5. Document 2 phase 2B (auth via repo secrets) and 2C (repo-owned artifacts) validated end to end.
6. **Open-source the engine** under a permissive licence, published to PyPI, simultaneously with
   the Action launch. `cloud/` stays closed. The two already separate cleanly — the control plane
   shells out to the CLI and does not import engine internals.
7. Remove the `hosted | local` execution split from the UI (Document 1, hold B.2).

**Why open source lands here and not earlier.** Before the Action there is no adoption surface, so
publishing is a donation with no channel attached. At launch it becomes the channel — and it makes
the portability claim verifiable at exactly the moment buyers are asking the question, given that
competitors now cite Octomind's wind-down as the case study for vendor risk.

**Technical gate.**

1. A fresh repository goes from `qwatch init` to a green Check Run on a PR in under 15 minutes of
   human time, following only the README.
2. An authenticated application is tested authenticated, with the session supplied from repository
   secrets, and no session material reaches the control plane.
3. The PR comment updates in place across three pushes to the same PR — one comment, not three.
4. A run against a fork PR degrades safely: no write access attempted, no secret exposure, and
   no failed check. **Amended after implementation:** this originally said "a clear neutral check".
   It cannot — GitHub hands a fork PR a read-only `GITHUB_TOKEN` and withholds secrets, so posting
   a check run is itself a write the trigger has no permission for. The Action exits 0 with an
   explanatory log line instead. `action/README.md` documents the behaviour.
5. A failing run's PR comment contains repro steps that a second person can follow on a fresh
   account without access to the original run.

**Market gate — measured over 60 days from public launch.**

| Metric | Threshold | Why this number |
|---|---|---|
| Repositories with at least one completed run | **50** | Below this there is no signal, only noise from curiosity installs |
| Of those, ran again within 7 days | **25%** | The difference between a demo and a workflow |
| Repositories still running after 30 days | **15** | Retention, not installs, is what stage 3 monetizes |
| Unsolicited inbound (issue, email, DM) asking for something specific | **10** | Evidence that someone is using it seriously enough to want more |

**If the gate fails.** Do not proceed to stage 3. The lens is only worth building for repositories
that run repeatedly, and the counts above are already low. The most likely diagnoses in order:
`[Guessing]` the setup is too slow; preview-URL resolution does not match how the target buyers
deploy; or the verdicts are not trusted. Diagnose from the 10 inbound conversations before
changing anything.

**Estimated span.** 6–8 weeks at ten hours, plus the 60-day measurement window.

---

## Stage 3 — The lens

**Goal.** The control plane ingests results and renders what a single Action run cannot: history
across runs, flake and regression classification, trends, and the sign-off memo.

**Scope.**

1. Result ingestion — reuse `POST /agent/jobs/{id}/result` with the dispatch half removed;
   `worker._collect` already does the metering. The Action posts `results.json`, `progress.json`,
   `report.html` and screenshots.
2. Dashboard as a read surface over ingested runs. Most of `web/` already does this.
3. **Auto-file GitHub issues** for new failures. The App has `issues:write`, `notify.file_issues`
   exists, the dedupe marker exists. Highest value per hour in the codebase.
4. Slack channel wired to the ingest path.
5. Signed, expiring URLs for `report.html`, since the lens serves customer-authored HTML
   (Document 1, hold B.1).

**Technical gate.**

1. A run in CI appears in the dashboard within 30 seconds of completion.
2. Flake classification shown in the dashboard matches the classification the engine computed from
   the committed history — the lens never recomputes and never disagrees.
3. A new failure files exactly one issue; the same failure on the next run files none.
4. A report served from the lens cannot read a session cookie.

**Market gate — 45 days after the lens ships.**

| Metric | Threshold |
|---|---|
| Share of active repositories whose owner opened the dashboard in the last 7 days | **30%** |
| People who state, unprompted or when asked directly, that they would pay for it | **10** |
| Issues auto-filed that were not closed as noise | **60%** |

The third metric is the honest one. If most auto-filed issues get closed as invalid, the analyst
layer is not working and no amount of dashboard polish fixes it.

**If the gate fails.** Do not build stage 4. Either the analyst layer is not accurate enough — in
which case the work is verdict quality, not features — or it is accurate and people do not value
it separately from the PR comment, in which case the product is the Action and there is no SaaS.
Both are worth knowing before spending another quarter.

**Estimated span.** 5–6 weeks, plus the 45-day window.

---

## Stage 4 — Depth

**Goal.** Coverage becomes a claim you can defend, and exploration stops being a separate mode.

**Scope.**

1. **Crawl-persisted route inventory** during the planning phase.
2. **Real coverage gap** — diff exercised paths against the inventory, completing roadmap 4.2,
   which was shipped only in its exercised-set half.
3. **Exploration folded into planning** — anomalies found during the crawl surface as findings.
   Absorbs roadmap 3.1 and retires `explore` as a standalone command (Document 1, hold B.2).
4. Plan review as a pull request — `plan --review` output opened as a PR against `.qwatch/`.

**Technical gate.**

1. The crawl finds at least 90% of the routes a manual reading of the repo's router identifies,
   on three test applications.
2. The coverage report names untested routes, not just exercised ones.
3. Crawl anomalies appear as findings without a separate command.
4. A re-plan arrives as a reviewable PR diff, never a silent overwrite.

**Market gate — 45 days.** Coverage is the classic feature that demos well and changes nothing.
The gate is behavioural, not verbal: **25% of active repositories act on a coverage gap** — adding
a case, running `plan` again, or editing the plan — within 30 days of it being surfaced. Asking
people whether they like the coverage view will produce a yes and no information.

**If the gate fails.** Keep the crawl, since it improves planning regardless, and drop the
coverage report from the product surface. Do not build more of it.

**Estimated span.** 4–5 weeks.

---

## Stage 5 — Commercial

**Goal.** Charge money.

**Scope.** Org accounts and members (the deferred `kind: user|org`); Stripe, already written and
dark; metered overage on real `jobs.cost`; published pricing.

**Pricing.** Published, not quote-gated — tools with public prices cluster at the bottom of the
market and a missing pricing page reads to buyers as a signal to budget weeks for evaluation.

| Tier | Price | Contents |
|---|---|---|
| Free | $0 | Open-source engine, Action, PR check, bring your own LLM key. Distribution, not a product |
| Team | $29 / repo / month | Hosted history, flake and regression classification, sign-off, issue filing |
| Org | $149 / month | Unlimited repositories, LLM key included, Slack, org accounts |
| Metered | usage | Beyond the included allowance, billed on real `jobs.cost` |

This lands in the $100–$600/month band where small teams with a running regression suite actually
sit, without competing at the $9.99 flat-tier floor or requiring the enterprise sales motion the
quote-only vendors run.

**Technical gate.** A team of three shares one org and its repositories with correct scoping;
Stripe checkout and the tier webhook move an account both ways; metered overage reconciles against
summed `jobs.cost` to within a cent; `jobs_this_month`'s rolling window is replaced by calendar
months so invoices reconcile (Document 5).

**Market gate — 90 days after pricing goes live.**

| Metric | Threshold |
|---|---|
| Paying customers | **10** |
| MRR | **$500** |
| Free-to-paid conversion among repositories active over 30 days | **5%** |
| Logo churn over the window | **under 20%** |

**If the gate fails.** This is the project's decision point, and it should be treated as one. Ten
customers and $500 is a deliberately low bar — it is the minimum that distinguishes a business
from a well-built portfolio piece. Missing it after four stages of building is information, not a
prompt to keep going on the same plan. The realistic options at that point are: convert to an
open-source project with no commercial layer; pivot the offer, most plausibly toward the managed
model that is visibly working for others in this category; or stop.

**Estimated span.** 5–6 weeks, plus the 90-day window.

---

## Stage 6 — Hosted execution returns

**Goal.** Teams who do not want to spend CI minutes can have runs executed for them.

**Scope.** Revive the held code from Document 1 (`worker.py`, `security.py`, the `secrets` tier
flag) on a **managed browser service** — Browserbase, Steel or equivalent — not a self-run fleet.
This converts a permanent on-call obligation into a per-run line item, which is the only version
of hosted execution that is compatible with a small team. `[Likely]`

**Entry condition, not a schedule.** Build this when **at least 5 paying customers ask for it**.
Not before. The deferred security list — container egress isolation, SSRF hardening, ownership
proof, durable queue — becomes live work again the moment this starts, which is precisely why it
needs to be pulled by demand rather than pushed by the roadmap.

**Market gate.** Hosted-tier revenue exceeds its browser-service and inference cost within 60 days
of launch. If it does not, price it up or withdraw it.

---

## Summary

| Stage | Span | Market gate | Consequence of failure |
|---|---|---|---|
| 1 Artifact ownership | 2–3 wk | none | — |
| 2 CI + PR check + OSS | 6–8 wk + 60 d | 50 repos, 25% repeat, 15 retained, 10 inbound | Stop; diagnose before changing |
| 3 The lens | 5–6 wk + 45 d | 30% weekly, 10 would-pay, 60% issue validity | No stage 4; fix verdicts or accept there is no SaaS |
| 4 Depth | 4–5 wk + 45 d | 25% act on a coverage gap | Keep the crawl, drop the surface |
| 5 Commercial | 5–6 wk + 90 d | 10 customers, $500 MRR, 5% conversion, <20% churn | Project decision point |
| 6 Hosted | pulled | covers its own COGS in 60 d | Price up or withdraw |

Roughly nine months of build at ten hours a week, with measurement windows overlapping the next
stage's build. The first honest read on whether this is a business arrives at the end of stage 2 —
about four months in — which is the earliest it can arrive without guessing.
