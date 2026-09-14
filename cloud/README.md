# QWatch Cloud

> **The primary execution path is [`action/`](../action/README.md) (CI-first), not this
> service.** This control plane is two things layered on the same `jobs` table: **the lens**
> (`POST /ingest` — Stage 3, shipped) receives a finished CI run's artifacts after the fact and
> adds cross-run history, auto-filed issues and Slack notifications on top; the **interim
> hosted/local dispatch** model (`POST /runs`, `worker.py`, the local runner agent) is what
> connected repos used before the Action existed, kept running until it's safe to retire (Document
> 1, hold B.2) but not the path new integrations should build against. See `docs/ASSESSMENT.md`
> §7 for why, and `docs/IMPL-3-PHASED-PLAN.md` Stage 3 for the lens's own scope.

Multi-tenant SaaS wrapper around the QWatch engine. The engine stays a plain CLI; this
service adds auth, a job queue, per-tenant isolation, secrets custody, and hosted reports.
It shells out to `qwatch` in a working directory scoped to the repo, not the job (§IMPL-2 2A)
— it does not import engine internals, so the two can split into separate repos later without
code changes.

## Architecture (MVP)

```
POST /runs ──auth──▶ SSRF-validate url ──▶ jobs table ──▶ queue ──▶ worker
                                                                      │ per-repo workdir
                                                                      │ qwatch plan && qwatch run
                                                                      ▼
GET /runs/{id}          ◀── status + metered cost ◀── results.json
GET /runs/{id}/report   ◀── report.html (auth-gated)
```

A repo-linked job's working directory is `storage/<tenant>/<repo_id>/` — shared across every run
of that repo, so `.qwatch/history.json` accumulates instead of starting blank each time (the
amnesia `docs/ASSESSMENT.md` §3.2 described). An ad-hoc run with no `repo_id` keeps a private
per-job directory and stays stateless, correctly: it has no repo to remember. A lock keyed on the
repo id serializes access to that shared directory, and a retention sweep caps `.qwatch/runs/` at
the last 20 run directories per repo (never deleting one a `jobs.run_dir` still points at).
Per-repo auth (`auth_state_enc`, `init_script` on `repos`) lets a hosted run execute
pre-authenticated cases (§IMPL-2 2B.1) — see [docs/IMPL-2-BLOCKING-DEFECTS.md](../docs/IMPL-2-BLOCKING-DEFECTS.md).

- **`security.py`** — the load-bearing module. SSRF target-URL validation, Fernet
  encryption of tenant secrets at rest, SHA-256 API-key hashing.
- **`db.py`** — tenants + jobs in SQLite (stdlib).
- **`worker.py`** — in-process `queue.Queue` + one daemon thread; runs the CLI per tenant,
  meters cost from the engine's `results.json`.
- **`api.py`** — FastAPI: bearer auth, create/poll runs, serve reports. Tenant-scoped so no
  tenant can read another's jobs.
- **`github.py`** — GitHub App: user login (OAuth), app-JWT → installation tokens for
  private-repo reads / issue filing, webhook signature verification.
- **`issues.py`** — auto-files a GitHub issue per new failure ingested from CI, using the App's
  installation token (§IMPL-3 stage 3).
- **`__main__.py`** — operator CLI: `gen-key`, `init-db`, `add-tenant`, `dev-login`, `serve`.

## Self-serve onboarding (GitHub App)

Accounts connect via a GitHub App install instead of the operator handing out tokens:
`GET /auth/github` → install/authorize → `/auth/github/callback` creates the account (keyed by
installation id) and sets a session cookie. The dashboard then connects repos (`POST /repos`),
configures them (`PATCH /repos/{id}`: `branches`, `enabled_areas`, `qa_on_commit`, `execution`),
views the persisted plan and its areas (`GET /repos/{id}/plan`), and runs them
(`POST /repos/{id}/runs`). Endpoints accept either the session cookie or a bearer API key (CI).

The App needs these env vars (register the app on GitHub, then set them):

```sh
export GITHUB_APP_ID=...            GITHUB_APP_SLUG=your-app-slug
export GITHUB_CLIENT_ID=...         GITHUB_CLIENT_SECRET=...
export GITHUB_APP_PRIVATE_KEY=...   # the .pem contents, or a path to it
export GITHUB_WEBHOOK_SECRET=...    # shared secret for push-webhook verification
export QWATCH_CLOUD_DASHBOARD_URL=https://app.example.com   # post-login redirect
```

## CI ingestion — "the lens" (§IMPL-3 stage 3)

`POST /ingest?full_name=owner/repo&commit_sha=...` — the Action's own opt-in upload path
(`action/`'s `lens-url`/`lens-token` inputs), authenticated with an `ingest`-scoped token
(`POST /tokens`). There is no platform-dispatched job to attach the upload to, unlike the local
runner's `/agent/jobs/{id}/result` — the platform never drove this execution, so the repo is
resolved (or auto-connected, `execution: 'ci'`, on first sight) by `full_name` alone, which is all
the Action knows natively from `GITHUB_REPOSITORY`. An ingest token minted with a `repo_id` can
only post for that one repo.

Shares the same extraction/collection path as the local-agent upload (`_safe_extract`,
`worker._collect`/`_persist_plan`/`_sweep_runs`, the per-repo lock) — reused, not reimplemented,
"with the dispatch half removed." Hardened beyond the zip-slip guard alone
(`docs/IMPL-5-SECONDARY-ISSUES.md` 5.6): a per-file/total uncompressed-byte cap enforced against
bytes actually streamed out (not the zip's own declared, spoofable size metadata), an entry-count
cap, `results.json` shape validation, a per-case cost sanity bound, and a per-token rate limit.

On a successful ingestion with new failures (`status == "new failure"`, read verbatim from the
engine's own history-computed classification — the lens never recomputes it,
`docs/IMPL-5-SECONDARY-ISSUES.md` 5.7): auto-files a GitHub issue per failure if the repo has
`auto_file_issues` on (`issues.py`, using the App's installation token — works even when the
customer's own CI workflow doesn't grant `issues:write`, unlike the engine's own `[issues]` config
path), and posts a Slack summary if the account has a Slack channel configured
(`channels.send_slack`).

Reports served from the lens use a signed, time-limited link rather than the dashboard's session
cookie (`GET /runs/{id}/report` mints one and redirects; `GET /reports/{id}?token=...` serves the
file, unauthenticated by cookie/bearer — the token is the authorization) — a report is
customer-authored HTML (Document 1, hold B.1), and the signed link is also what lets a report open
from Slack or an auto-filed issue for someone with no dashboard session at all.

## Notification channels (6.E)

Accounts connect their own telegram/slack/discord from the UI: `GET/POST/DELETE
/channels`. A channel's secret (bot token / webhook URL) is Fernet-encrypted
and never returned; the plan tier gates which kinds are allowed. Each run resolves the
account's channels into the engine's channel list, `[notify.*]` config, and secret env vars
([`channels.py`](qwatch_cloud/channels.py)) — the engine already sends to all three.
(Email/SMTP was cut — see `ROADMAP.md` 0.3.)

## Local runner agent (6.F)

Repos with `execution = "local"` (localhost dev servers) run through a local runner. On the
user's machine: mint an admin-scoped token on the dashboard's Tokens page (`POST /tokens`,
`scope: "admin"` — additive, so it never invalidates another credential), then

```sh
qwatch agent --server https://app.example.com --token qw_... --path /path/to/repo
# or map several: --map owner/site=/code/site --map owner/api=/code/api
```

The agent claims the account's queued local jobs, runs the same engine against `localhost`,
and uploads the results — localhost never touches the cloud's SSRF guard.

## Subscriptions (6.G)

`POST /billing/checkout {tier}` returns a Stripe Checkout URL; `POST /webhooks/stripe`
(HMAC-verified) moves the account between tiers on `checkout.session.completed` /
`customer.subscription.updated|deleted`. Tier enforcement already exists in `tiers.py`. Env:

```sh
export STRIPE_SECRET_KEY=sk_...      STRIPE_WEBHOOK_SECRET=whsec_...
export STRIPE_PRICE_PRO=price_...    STRIPE_PRICE_MAX=price_...
export QWATCH_CLOUD_BILLING_SUCCESS_URL=...  QWATCH_CLOUD_BILLING_CANCEL_URL=...   # optional
```

## Run it

```sh
uv sync
export QWATCH_CLOUD_SECRET_KEY=$(uv run qwatch-cloud gen-key)   # persist this
export QWATCH_CLOUD_LLM_KEY=sk-...                              # the platform's own LLM key
uv run qwatch-cloud init-db
uv run qwatch-cloud add-tenant acme --github-token ghp_...      # prints the API key ONCE
uv run qwatch-cloud serve

curl -XPOST localhost:8000/runs -H "Authorization: Bearer qw_..." \
  -H 'content-type: application/json' -d '{"repo":"owner/name","url":"https://staging.acme.com"}'
```

To drive the dashboard locally without registering a GitHub App, `qwatch-cloud dev-login` signs an
ordinary session with this server's own key and prints the cookie to set. Full walkthrough
(API + dashboard together): [Run it all locally](../README.md#run-it-all-locally).

## Plan tiers

Each tenant has a tier (`free` / `pro` / `max`) that maps to engine limits and account quotas
in `tiers.py`. The worker derives every run's `qwatch.toml` from the tier, so depth and feature
gating flow through config values with no per-feature branches.

| | Free | Pro | Max |
|---|---|---|---|
| Plan depth (cases) | ≤15, smoke-first | ≤40 | unlimited |
| max_steps / retries | 25 / 1 | 45 / 2 | 80 / 3 |
| Browser matrix | chromium, desktop | + mobile viewport | + mobile viewport (engines: chromium only, all tiers) |
| Analyst features | report only | all | all |
| Secret custody | ✕ | ✓ | ✓ |
| Per-run cost cap | $0.30 | $2 | none (metered) |
| Runs / month | 5 | 100* | unlimited* |

\* placeholders — set the real numbers (and prices) in `tiers.py`. Enforced today: monthly-run
quota (`429` at the API), per-run cost cap (engine skips remaining tests), plan depth, feature
set, and secret custody (a no-custody tier never decrypts a token into a process — even if one
is stored). `workers` stays low on every tier on purpose: it's our concurrency against the
customer's site, so it's a safety limit, not a premium dial.

## Security posture

| Concern | Status |
|---|---|
| Secrets at rest | ✅ Fernet-encrypted; decrypted only into the worker subprocess env, never logged or returned |
| API keys | ✅ Only the hash is stored; the key is shown once at provisioning |
| SSRF on target URLs | ✅ Public-IP-only validation (blocks loopback/private/link-local incl. cloud metadata) |
| Tenant isolation (data) | ✅ Every job read is tenant-scoped; each run gets its own working directory |
| Tenant isolation (network/compute) | **Not applicable on the primary path** — see below |

## Deferred / held (see `docs/ASSESSMENT.md` §7–8 and `docs/IMPL-1-CUTS-AND-HOLDS.md`)

The primary path is CI-first execution (`action/`): the engine runs on the customer's own
infrastructure, against the customer's target, with the customer's credentials (repo-owned
`.qwatch/`, GitHub Action, PR check). Under that architecture the items below are not
"later" — they are **not applicable** to the primary path, and only revive if the stage-6
hosted-execution tier ships on a self-run (or managed) browser fleet:

- **Container isolation + egress filtering** — not applicable; there is no cloud-run browser
  on the primary path for a TOCTOU/DNS-rebinding attack to target. Revives at stage 6.
- **Proof of site ownership** — not applicable; the GitHub App install on the repo is the proof.
  Revives if a non-GitHub execution path appears.
- **Secret custody as a paid entitlement** (`tiers.secrets`) — not applicable; credentials live
  in the customer's own CI secrets, never in our database. Revives at stage 6. Code and tests
  stay in the tree as the stage-6 foundation.
- **Durable queue + crash recovery** — not applicable; the customer's CI is the queue.
  `queue.Queue` stays as-is. Revives at stage 6.
- **Signed report URLs, report-origin isolation** — **held**. Revives once the control-plane
  "lens" (stage 3) serves customer-authored HTML from a cookie-scoped origin.
- **GitHub App onboarding** ◑ — login, repo list, installation-token repo access, and webhook
  signature verification are in (`github.py`); **proof of repo/site ownership** on connect is
  still open — a tenant can connect a `full_name`/`target_url` pair without a check (SSRF still
  guards hosted URLs; the installation token only reaches installed repos).
- **Stripe** ◑ — subscription billing is in (`billing.py`: Checkout + tier-moving webhook);
  **metered usage** billing (charging by actual `jobs.cost` beyond the flat tier) is **held**
  to the commercial stage (5) — deferred, not cut; there is nobody to bill yet.
- **Multi-provider LLM keys** — the worker hardcodes the engine's DeepSeek env var; per-tenant
  or per-plan provider routing comes with billing.

**Do not delete** `security.py`, `worker.py`, or the `secrets` tier flag — they are the
stage-6 foundation, not dead code.

## Test

```sh
uv run pytest
```
