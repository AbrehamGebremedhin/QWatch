# Implementation Plan 1 — Cuts and Holds

**Prerequisite for:** everything. Nothing else should touch these surfaces first.
**Depends on:** nothing.
**Effort:** S–M total (one to two sessions).
**Reference:** `ASSESSMENT.md` §6.1.

## Why this goes first

Every later document refactors surfaces that these cuts touch — `tiers.py`, `TierInfo`,
`GET /tiers`, `notify.py`, `channels.py`. Deleting before refactoring means the refactor is
smaller and there is no dead code carried through it. Nothing depends on this landing, so it
can be done in isolated commits with no coordination.

A **cut** is removed from the product and the pricing surface. A **hold** is left in the tree,
untouched and unexposed, with a recorded reason and a stated condition for reviving it. The
distinction matters: half the value of this document is that six months from now nobody
re-litigates a decision that was already made deliberately.

---

## Part A — Cuts

### A.1 Multi-engine browser matrix `S`

**Rationale.** The agent reads an accessibility tree, not pixels. Firefox and WebKit produce
near-identical aria snapshots at three times the cost and three times the flake surface. This is
a pricing-page feature that does not test anything. The mobile **viewport** stays — different
viewports produce genuinely different accessibility trees (responsive nav, collapsed menus).

**Keep the mechanism, remove the offering.** `Browser(engine=...)` and `expand_matrix` stay
exactly as they are; only the configured engine set narrows. This costs nothing and means
reviving multi-engine later is a one-line config change, not a re-implementation.

| File | Change |
|---|---|
| `cloud/qwatch_cloud/tiers.py` | `max` tier: `matrix.browsers` → `["chromium"]` |
| `cloud/tests/test_tiers.py` | `test_max_removes_all_depth_limits` asserts a three-engine set — update |
| `qwatch.toml.example` | `[matrix]` comment: document viewports as the supported axis; note engines are single-value |
| `ROADMAP.md` | 4.1 → status **cut (engines)** / **shipped (viewports)** |

`GET /tiers` keeps the `browsers` key and its array shape, so `web/lib/types.ts` and
`components/marketing/pricing.tsx` need no change — the pricing line simply renders
`chromium · desktop, mobile`.

**Acceptance:** `uv run pytest` green in both packages. `GET /tiers` returns `browsers:
["chromium"]` for all three tiers. Pricing page renders without a layout break on the shorter
string.

---

### A.2 Visual regression (4.4) `S`

Nothing to delete — it was never built. This cut is a **status change**, and it exists so the
item stops appearing as pending work.

**Rationale.** Pixel-diffing tests driven by aria snapshots is architecturally incoherent: the
agent cannot see what the differ compares. It is Applitools' category, and buying-guide coverage
consistently treats visual regression as a specialist bolt-on rather than part of an autonomous
agent's scope.

| File | Change |
|---|---|
| `ROADMAP.md` | 4.4 → **cut, out of architecture**, replacing "Deferred… Revisit post-launch" |

**Acceptance:** no roadmap row implies future work here.

---

### A.3 Accessibility as a sellable feature `S`

**Rationale.** Three heuristics (missing `alt`, unlabelled form controls, nameless buttons) is a
useful free signal and is not an accessibility product. It cannot be defended against axe,
BrowserStack or Applitools in a comparison, and putting it on a pricing page invites exactly that
comparison.

**Cut the gate, keep the check, and make it always-on.** It costs one `page.evaluate` per snapshot
and already fails soft.

| File | Change |
|---|---|
| `qwatch/browser.py` | No change. `_A11Y_JS` and the `a11y` flag stay |
| `qwatch.toml.example` | `[browser] a11y` stays, documented as a free diagnostic, not a feature |
| `cloud/qwatch_cloud/tiers.py` | Remove `"a11y"` from all three tier rows; `engine_config` sets `browser.a11y = True` unconditionally |
| `cloud/qwatch_cloud/api.py` | Remove `"a11y"` from the `GET /tiers` payload |
| `cloud/tests/test_tiers.py` | Update any assertion on `a11y` gating |
| `web/lib/types.ts` | Remove `a11y` from `TierInfo` |
| `web/app/app/billing/*` | Remove the a11y row from the tier comparison |
| `ROADMAP.md` | 4.3 → **shipped, ungated** |

**Risk.** `GET /tiers` is consumed by both the public pricing page and the authenticated billing
page. This is a breaking payload change — ship the backend and web edits in the same commit.

**Acceptance:** every tier's runs produce a11y findings. No pricing or billing surface mentions
accessibility. `GET /tiers` has no `a11y` key and the web type matches.

---

### A.4 Email / SMTP notification channel `M`

**Rationale.** Four channel implementations to maintain, each with its own secret shape and
failure mode, for a delivery mechanism no engineering team wants QA results in. Slack and GitHub
are the pair that matter; Telegram and Discord are already built and cost nothing further. Email
is the one carrying real weight — SMTP host, port, from, to, user, TLS, and a password to custody
— for the least value.

| File | Change |
|---|---|
| `qwatch/notify.py` | Remove the email branch in `send()`, the `smtplib` / `EmailMessage` imports, and the `SMTP_PASSWORD` secret lookup |
| `qwatch.toml.example` | Remove `[notify.email]` and the `SMTP_PASSWORD` line from the secrets header |
| `tests/test_notify.py` | Remove `test_email` |
| `cloud/qwatch_cloud/channels.py` | Remove `email` from `KINDS`; make `resolve()` skip any stored row whose kind is not in `KINDS` |
| `cloud/qwatch_cloud/tiers.py` | Remove `"email"` from every tier's `channels` list |
| `web/lib/types.ts` | Remove `email` from `CHANNEL_KINDS` |
| `web/app/app/channels/page.tsx` | Remove the `email` entry from the `KINDS` label/blurb map |
| `README.md`, `cloud/README.md` | Remove email from the channel lists |

**Data.** No production rows exist (no users), so no migration is required. The
`resolve()` guard is defensive only, and it is worth having permanently: it means an unknown
`kind` in the table can never crash a run.

**Note.** `ROADMAP.md` 0.3 fixed the SMTP username bug. Leave the row as shipped and add a
pointer that the channel was subsequently cut — the history is more useful than a clean table.

**Acceptance:** `POST /channels {kind: "email"}` returns 400. No tier lists email. The channels
page shows three kinds. Both test suites green.

---

## Part B — Holds

Recorded so they are not rebuilt by accident and not re-argued from scratch. Each carries the
condition that revives it.

### B.1 Deferred security work — now permanently unnecessary on the primary path

Adopting the CI-first, repo-owned-artifacts architecture (`ASSESSMENT.md` §7) means the engine
runs on the customer's infrastructure against the customer's target, with the customer's
credentials. These items do not become "later"; they become **not applicable**, and only return
if hosted execution returns at stage 6.

| Item | Status | Revives if |
|---|---|---|
| Container egress isolation | Not applicable on primary path | Stage 6 hosted tier ships on self-run browsers |
| SSRF hardening beyond `security.validate_target_url` | Not applicable | Same |
| Proof of site ownership | Not applicable — the GitHub App install on the repo is the proof | Non-GitHub execution path appears |
| Secret custody as a paid entitlement (`tiers.secrets`) | Not applicable — credentials live in the customer's CI secrets | Stage 6 |
| Durable queue / broker | Not applicable — the customer's CI is the queue | Stage 6 |
| Signed report URLs, report-origin isolation | Held | The lens (stage 3) serves customer-authored HTML from a cookie-scoped origin |

**Do not delete the code.** `security.py`, `worker.py` and the `secrets` tier flag stay in the
tree and stay tested. They are the stage-6 foundation, and stage 6 is a decision made from
strength, not a deletion to be undone.

### B.2 Held for a later document

| Item | Held until | Why not now |
|---|---|---|
| `explore` as a standalone mode | Doc 3, stage 4 | Folded into crawl-based planning; deleting it now loses working code |
| The `hosted \| local` execution split in the UI | Doc 3, stage 2 | Removing it before the Action exists leaves no execution path at all |
| Free tier at 5 runs/month | Doc 5 (pricing) | Under CI-first the free tier becomes the engine plus the Action, with different economics — repricing it now is wasted |
| Metered billing on `jobs.cost` | Doc 5, stage 5 | Deferred, not cut. `[Likely]` `max` with `cost_cap: 0.0` on flat billing is unbounded exposure, but there is nobody to bill yet |
| SOC 2 Type II | After paying customers | 3–12 month observation window plus five figures; worthless at zero revenue |
| Other-VCS abstraction | A real GitLab or Bitbucket user | Unchanged from the original roadmap |
| Per-area `[hooks]` | A customer needing it | Global hooks are sufficient; the upgrade path is clear |
| SSE log tail | Polling feels slow | Unchanged |

---

## Part C — Bookkeeping

`ROADMAP.md` gains a status vocabulary so a reader can tell the three states apart:

- **shipped** — built and exposed
- **cut** — removed deliberately; the row records why
- **held** — in the tree, unexposed; the row records the reviving condition

Rows to update: 4.1 (partial cut), 4.3 (ungated), 4.4 (cut), 3.1 (held), 5.3 (not applicable),
5.7 (held to stage 5), plus the `Deferred` list in `docs/platform.md` and the security posture
table in `cloud/README.md`.

---

## Acceptance criteria for Document 1

1. `uv run pytest` green in both the engine and cloud packages.
2. `GET /tiers` no longer exposes `a11y`; `browsers` is `["chromium"]` on every tier; `channels`
   contains no `email`. `web/lib/types.ts` matches the payload exactly.
3. The public pricing page and the billing comparison render without a missing-field error and
   without mentioning accessibility, multiple browser engines, or email.
4. `POST /channels {kind: "email"}` returns 400; `channels.resolve()` silently ignores an unknown
   stored kind rather than raising.
5. No configuration key remains in `qwatch.toml.example` that the engine no longer reads.
6. `ROADMAP.md`, `docs/platform.md` and `cloud/README.md` carry no row implying future work on a
   cut item, and every held item names its reviving condition.
7. No file under `cloud/qwatch_cloud/` that supports stage-6 hosted execution has been deleted.

## Out of scope

Anything touching `history.py`, `worker.execute_job`'s working-directory model, or
`tiers.engine_config`'s `browser` section. Those are Document 2 (blocking defects) and changing
them here would entangle two independent commits.
