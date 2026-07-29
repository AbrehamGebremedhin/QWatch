# QWatch Cloud

Multi-tenant SaaS wrapper around the QWatch engine. The engine stays a plain CLI; this
service adds auth, a job queue, per-tenant isolation, secrets custody, and hosted reports.
It shells out to `qwatch` in a per-tenant working directory — it does not import engine
internals, so the two can split into separate repos later without code changes.

## Architecture (MVP)

```
POST /runs ──auth──▶ SSRF-validate url ──▶ jobs table ──▶ queue ──▶ worker
                                                                      │ per-tenant workdir
                                                                      │ qwatch plan && qwatch run
                                                                      ▼
GET /runs/{id}          ◀── status + metered cost ◀── results.json
GET /runs/{id}/report   ◀── report.html (auth-gated)
```

- **`security.py`** — the load-bearing module. SSRF target-URL validation, Fernet
  encryption of tenant secrets at rest, SHA-256 API-key hashing.
- **`db.py`** — tenants + jobs in SQLite (stdlib).
- **`worker.py`** — in-process `queue.Queue` + one daemon thread; runs the CLI per tenant,
  meters cost from the engine's `results.json`.
- **`api.py`** — FastAPI: bearer auth, create/poll runs, serve reports. Tenant-scoped so no
  tenant can read another's jobs.
- **`github.py`** — GitHub App: user login (OAuth), app-JWT → installation tokens for
  private-repo reads / issue filing, webhook signature verification.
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

## Notification channels (6.E)

Accounts connect their own telegram/slack/discord/email from the UI: `GET/POST/DELETE
/channels`. A channel's secret (bot token / webhook URL / SMTP password) is Fernet-encrypted
and never returned; the plan tier gates which kinds are allowed. Each run resolves the
account's channels into the engine's channel list, `[notify.*]` config, and secret env vars
([`channels.py`](qwatch_cloud/channels.py)) — the engine already sends to all four.

## Local runner agent (6.F)

Repos with `execution = "local"` (localhost dev servers) run through a local runner. On the
user's machine: `POST /agent/tokens` (from the dashboard) mints a token, then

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
| Browser matrix | chromium | + mobile | 3 engines × 2 viewports |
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
| Tenant isolation (network/compute) | ⚠️ **Deferred** — see below |

## Deferred (deliberately not built yet)

Scaffolding stops at the honest line. These are real and required before taking untrusted
customers, and each is called out where it bites:

- **Container isolation + egress filtering** — the URL check is TOCTOU-vulnerable to DNS
  rebinding; the actual defense is running each job's browser in a sandboxed container whose
  network egress is filtered to public IPs. The in-process worker is a stand-in; swap
  `worker.py` for a container-dispatching one, keep everything else.
- **Proof of site ownership** — nothing yet stops a tenant pointing runs at a site they don't
  own. The GitHub App install is the intended ownership signal.
- **GitHub App onboarding** ◑ — login, repo list, installation-token repo access, and webhook
  signature verification are in (`github.py`); **proof of repo/site ownership** on connect is
  still open — a tenant can connect a `full_name`/`target_url` pair without a check (SSRF still
  guards hosted URLs; the installation token only reaches installed repos).
- **Stripe** ◑ — subscription billing is in (`billing.py`: Checkout + tier-moving webhook);
  **metered usage** billing (charging by actual `jobs.cost` beyond the flat tier) is still open.
- **Signed report URLs** — reports are auth-gated today; signed expiring URLs are the upgrade.
- **Durable queue + crash recovery** — `queue.Queue` is in-memory; stale jobs are failed on
  restart rather than resumed. A broker (or a DB-polling worker) is the upgrade.
- **Multi-provider LLM keys** — the worker hardcodes the engine's DeepSeek env var; per-tenant
  or per-plan provider routing comes with billing.

## Test

```sh
uv run pytest
```
