# Implementation Plan 4 — Divergences from the Original Plan

**Depends on:** Documents 2 and 3. **Provisional** — see the caveat below.
**Reference:** `ASSESSMENT.md` §2.

## Caveat

This document was written before Documents 2 and 3 were implemented, and it is pruned against
the assumption that they land as specified. Re-verify it after stage 3 ships. `[Likely]` a
further one or two rows will have dissolved by then, and one or two new divergences will have
appeared from the Action work.

The original `ASSESSMENT.md` §2 table had eleven divergences. Four are handled by Document 2, and
five stop being divergences at all once execution moves to the customer's CI. **Three survive**,
plus a documentation problem the pivot itself created.

## Dissolved — no work required

These are not deferred. Under the adopted architecture they are **not applicable**, because the
engine runs on the customer's infrastructure against the customer's target with the customer's
credentials. Document 1 Part B records them with their reviving conditions; stage 6 is the only
condition that revives any of them.

| Original divergence | Why it dissolves |
|---|---|
| Container egress isolation (5.3) | No browser fleet to isolate |
| SSRF hardening beyond the current URL check | No target we reach |
| Proof of site ownership | The App install on the repository is the proof |
| Secret custody as a paid entitlement | Credentials live in the customer's CI secrets |
| Durable queue and crash recovery | The customer's CI is the queue |

## Handled elsewhere

| Original divergence | Handled by |
|---|---|
| Auth and hooks absent from hosted runs | Document 2, phase 2B |
| No cross-run memory | Document 2, phases 2A and 2C |
| GitHub Action / trigger surface (5.5) | Document 3, stage 2 |
| Analyst features unreachable from the platform | Document 3, stage 2 — the CLI runs in CI, so `--tag`, `retest`, `--review` and `[issues]` are all available by construction |
| Coverage gap (4.2) | Document 3, stage 4 |
| `explore` unreachable (3.1) | Document 3, stage 4 — folded into planning |
| Signed report URLs | Document 3, stage 3 |

---

## Surviving divergence 1 — The token model `M`

**Planned.** A `runners` table with per-runner tokens, `token_hash` and `last_seen`.

**Actual.** `mint_agent_token` calls `security.new_api_key()` then `db.set_api_key_hash()`,
replacing the account's single key hash. Minting a token invalidates whatever bearer token was
already in use. `[Certain]` No `runners` table exists, so any holder of the account key can claim
any of the account's local jobs.

**Reshaped by the pivot.** The consumer is no longer a laptop agent; it is a GitHub Actions
workflow holding a secret. The requirement is the same and the naming should change: not runners,
**tokens**.

**Build.**

- New `tokens` table: `id`, `tenant_id`, `name`, `token_hash`, `scope`, `repo_id` (nullable),
  `created`, `last_used`, `revoked`.
- `POST /tokens` mints and returns the plaintext **once**; `GET /tokens` lists metadata only;
  `DELETE /tokens/{id}` revokes.
- `auth()` in `api.py` resolves a bearer token through `tokens` first, then falls back to the
  legacy `tenants.api_key_hash` during a deprecation window.
- Scope at minimum `ingest` (post results) versus `admin` (everything). A CI secret should not be
  able to delete repositories or start a Stripe checkout. This is the part that matters most —
  the Action's token will sit in dozens of repository secret stores.
- `last_used` updated on each authenticated request, so the tokens page can show a stale token.
- Retire `POST /agent/tokens` once the Action uses the new endpoint.

**Passing criteria.** Minting a second token does not invalidate the first. A revoked token 401s
immediately. An `ingest`-scoped token can post results and cannot `PATCH /repos/{id}`,
`DELETE /channels/{id}` or `POST /billing/checkout`. The plaintext appears in exactly one
response and is never stored.

**Where it lands.** Document 3, stage 2 — the Action needs it on day one.

---

## Surviving divergence 2 — Org accounts and members `L`

**Planned.** `tenants` → `accounts` with `kind: user|org`.

**Actual.** Never renamed; no `kind`, no members table, no roles. `[Certain]` One GitHub
installation maps to one account and one login.

**Why it survives.** A team plan where only one person can sign in is not sellable. The rename
itself was correctly judged as churn-only and remains so — do the membership model without
renaming the table, since the cost of the rename is migration risk with no functional return.

**Build.**

- `tenants` gains `kind` (`user` | `org`) and `github_org_login`, populated from the installation
  payload's account type on login and on reinstall.
- New `members` table: `tenant_id`, `github_login`, `github_user_id`, `role` (`owner` | `member`),
  `added`.
- The OAuth callback resolves the authenticating user against the installation's members. A user
  who authenticates and belongs to the org's installation joins as `member`; the installer is
  `owner`.
- Authorization: `member` reads everything and triggers runs; `owner` additionally manages
  billing, tokens, channels and repository deletion.
- UI: a members list on the settings page, showing who has access and their role, sourced from the
  installation rather than an invite flow. Building an invite system when GitHub already knows who
  is in the org would be inventing a second source of truth.

**Passing criteria.** Three GitHub users in one org installation each log in and see the same
repositories and runs. A `member` receives 403 on billing checkout and on token minting. Removing
a user from the GitHub org removes their access on next login. Existing single-user accounts
migrate to `kind: user` with the login as sole `owner`, and nothing about their experience
changes.

**Where it lands.** Document 3, stage 5. Not before — it has no value until someone is paying for
a team.

---

## Surviving divergence 3 — Metered billing `M`

**Planned.** Stripe metered billing on `jobs.cost` (roadmap 5.7).

**Actual.** Flat tiers only. `max` carries `cost_cap: 0.0`, so a flat-priced account has unbounded
inference exposure. `[Certain]` the cap is absent; `[Likely]` the exposure matters only once
someone is on that tier.

**Build.** Report usage to a Stripe metered price on run completion, keyed on summed `jobs.cost`
plus a margin multiplier. Show current-period usage against the included allowance on the billing
page. Alert the account at 80% and 100% of allowance. Retain the per-run `cost_cap` as a
safety limit even on metered tiers — an agent in a loop against a slow application should not be
able to generate an unbounded invoice, and a customer who receives one will not be a customer.

**Passing criteria.** Metered overage reconciles against summed `jobs.cost` to within a cent over
a 30-run period. The billing page's usage figure matches the Stripe dashboard. Removing an
account's payment method halts runs rather than accruing debt.

**Where it lands.** Document 3, stage 5, alongside published pricing.

---

## Surviving divergence 4 — The documents themselves `S`

Not a code divergence, but it will cause real confusion. `docs/platform.md` describes an
architecture that is no longer being built: hosted cloud worker as the primary path, local runner
as the special case, a `runners` table, hosted execution as the default. `ROADMAP.md` Phase 6
describes the same. Left as they are, they will be read as the plan and quietly steer decisions
back toward the abandoned shape.

**Build.**

- `docs/platform.md` — rewrite the architecture diagram and the execution-mode section around
  CI-first with repo-owned artifacts. Keep the hosted-execution design as a clearly labelled
  **stage 6, pulled by demand** appendix rather than deleting it; the analysis in it is still good.
- `ROADMAP.md` — Phase 6 marked superseded, with a pointer to `IMPL-3-PHASED-PLAN.md` as the live
  plan. Apply Document 1's status vocabulary (shipped / cut / held) throughout.
- `cloud/README.md` — the security posture table's deferred rows become **not applicable on the
  primary path**, with the stage-6 condition named.
- `README.md` — the three-piece description (engine, cloud, web) still holds, but the relationship
  changes: the cloud is a lens over artifacts it does not own. Say so, since it is the product's
  differentiator and the thing buyers are currently anxious about.
- Fix the typo in `README.md`: "multi-tenant bQehind auth".

**Passing criteria.** No document in the repository describes hosted cloud execution as the
primary path. A reader arriving cold can identify the live plan in one hop from the README.

**Where it lands.** Document 3, stage 2, shipped with the open-sourcing — the moment the
repository becomes public is the moment its documentation starts being read by strangers.

---

## Summary

| Divergence | Effort | Stage |
|---|---|---|
| Token model | M | 2 |
| Documentation realignment | S | 2 |
| Metered billing | M | 5 |
| Org accounts and members | L | 5 |

Four items, against eleven in the original assessment. That reduction is the direct return on
adopting the CI-first architecture, and it is worth checking against your original ordering: had
divergences been planned before the blocking defects, seven of the eleven would have been
specified, and five of those seven built, before the architecture removed the need for them.
