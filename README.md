# QWatch

LLM-powered Quality Assurance bot: reads your app's codebase, writes a test plan, then drives a real
Chromium browser (Playwright) with DeepSeek to execute it against the live site, and
sends the results wherever you want.

**The primary path is CI-first**, not hosted: the **engine** is this CLI, runs entirely on its
own, and its memory — the plan, run history, the known-issues ledger — lives and is committed in
*your* repository (`.qwatch/`), never uploaded anywhere. [`action/`](action/README.md) runs it in
your own CI against a pull request's preview URL. `cloud/` is a control plane moving toward being
a **lens** over those repo-owned artifacts rather than their custodian; it still also offers an
interim hosted/local dispatch path (`worker.py`) that predates that shift and is scheduled to
retire once the lens (ingestion of CI-produced results) ships. `web/` is the dashboard on top of
`cloud/`. The rationale for this shape is [docs/ASSESSMENT.md](docs/ASSESSMENT.md) §7; the current
staged build order and its market gates are the live plan,
[docs/IMPL-3-PHASED-PLAN.md](docs/IMPL-3-PHASED-PLAN.md). Feature history lives in
[ROADMAP.md](ROADMAP.md).

## Setup

```sh
uv sync
uv run playwright install chromium
copy qwatch.toml.example qwatch.toml   # then edit target repo + url
set DEEPSEEK_API_KEY=sk-...
```

## Use

```sh
uv run qwatch plan                     # read the repo, write .qwatch/testplan.json
uv run qwatch plan --review            # write a .proposed.json to review instead of overwriting
uv run qwatch run                      # run every test, write .qwatch/runs/<ts>/report.md
uv run qwatch run --area auth          # only one area
uv run qwatch run --test login-works   # only one test
uv run qwatch run --tag smoke          # only the critical-path cases
uv run qwatch retest                   # re-run only what's currently failing
uv run qwatch auth                     # log in once (Google/SSO) in a real browser; tests reuse it
uv run qwatch init                     # scaffold qwatch.toml + .qwatch/ in a new repo
uv run qwatch run --area checkout --changes "rewrote coupon validation to server-side"
                                       # update plan for that area first, then run it
```

`qwatch plan` also crawls the live app breadth-first to build a route inventory
(`.qwatch/routes.json`) and flag anomalies it notices along the way — the old standalone
`qwatch explore` command is gone; wandering the app for anomalies is now part of planning, not
a separate step to remember. Anomalies land in `appnotes.md` and print at plan time; the route
inventory turns the report's coverage section into a real gap — untested routes, not just
exercised ones.

Reports: `report.md` + `results.json` + screenshots always; add `"html"`, `"telegram"`,
`"slack"`, `"discord"` to `channels` in qwatch.toml for more (secrets via env
vars — see qwatch.toml.example). Edit `.qwatch/testplan.json` by hand freely; it's yours.

A run dir also carries `progress.json`: the **full planned case set** written before anything
executes, then mutated in place as each case moves queued → running → its verdict. `results.json`
only lands at the end, so this is the file to watch (or tail) while a run is still going — it's
what the dashboard's verdict stream reads, denominator and all.

While planning, QWatch also writes `.qwatch/appnotes.md` — the operational behaviour it found
in your code (rate limits, quotas, fire-and-forget endpoints, tolerated failures). Every run
reads it, so a 429 from test load is reported as an environment condition instead of a bug.
It's a plain file; edit it when QWatch missed something about your app.

Failures come with **portable repro steps** written for a fresh account — never the session or
content ids from the test user's run, which nobody else can open.

**Auth:** third-party logins (Google, SSO) can't be scripted — Google deliberately blocks
automated browsers. So run `qwatch auth` once: a real browser opens, you log in by hand, and
the session (cookies + localStorage) is saved to `.qwatch/auth.json`; point `[browser]
auth_state` at it and every test starts logged in. For apps where a token in localStorage is
enough, `[browser] init_script` is the simpler option. Login/logout tests set `"preauth":
false` to get a clean, logged-out browser regardless.

QWatch remembers past runs in `.qwatch/history.json` and labels every failure
*new failure*, *still failing (n runs)*, or *flaky* — and, for new failures on a local
git repo, adds a suspected cause from the diff since the test last passed. To silence a
failure you've already filed, list it in `.qwatch/known-issues.json`:
`[{"id": "checkout-works", "note": "filed #123"}]` — it stays in reports but stops
alerting and no longer fails the exit code.

Optional analyst extras (all in qwatch.toml): point `[target] requirements` at a spec file
and the plan links each case to a requirement with a coverage matrix in the report; set
`[report] signoff = true` for an LLM-written ship / no-ship memo; set `[issues] repo =
"owner/name"` (with a `GITHUB_TOKEN`) to auto-file a GitHub issue for each new failure,
deduped against ones QWatch already opened.

Coverage extras: `[matrix]` fans every test across browser engines (chromium/firefox/webkit)
and viewports (desktop/mobile); `[browser] a11y = true` flags basic accessibility issues on
each page; `[hooks] setup`/`teardown` run shell commands to seed and reset test data around a
run. The report lists which URL paths were exercised.

## Check

```sh
uv run pytest        # browser/e2e tests auto-skip if chromium isn't installed
```

## Compatibility

`qwatch.toml`'s keys, `.qwatch/`'s file formats, and the CLI's exit codes are a public surface
once this engine is published (not yet — see `action/README.md`'s "Not done here"). What's
covered, what's versioned, and what's free to change without notice:
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

## CI (GitHub Action)

`action/` runs QWatch in your own CI against a pull request's preview URL, posting a Check Run
and one PR comment (updated in place) with severity-rated, evidence-backed failures — `.qwatch/`
stays committed in your repository, never uploaded to a control plane. See
[action/README.md](action/README.md).

## Cloud

`cloud/` is a multi-tenant control plane (FastAPI) sitting behind auth, secrets custody, and
SSRF-guarded targets — see [cloud/README.md](cloud/README.md). It is **not** where runs are
meant to execute long-term: that's the CI Action above. Today it still also offers an interim
hosted/local dispatch path (connect a repo, the platform runs the CLI for you against a URL it
can reach, or a local runner agent does), kept only until the lens — ingesting the Action's own
results instead of dispatching runs itself — ships. The engine stays a plain CLI either way; the
service shells out to it, never imports its internals.

## Dashboard

`web/` is the console on top of that control plane — Next.js (App Router) + TypeScript +
Tailwind + shadcn/ui. See [web/README.md](web/README.md) to run it, and
[docs/frontend-plan.md](docs/frontend-plan.md) for the design direction and the build record
(what each phase decided, and what only showed up once it was on screen).

Connect GitHub, pick a repo, and — on the interim hosted/local path above — choose **hosted** (we
drive a URL we can reach) or **local**, read the generated plan and toggle which areas run, arm
**QA on commit** for the branches you choose, then watch a run resolve case by case, each verdict
docking its evidence: reason, severity, console and network, portable repro steps. Plus
notification channels, plan limits and billing, and runner tokens.

```sh
# a repo whose app only exists on localhost: run it on your own machine
uv run qwatch agent --server https://api.qwatch.dev --token qw_… --path /path/to/repo
```

The agent claims that account's queued local runs and streams `progress.json` and log lines back
as it goes, so a local run reads live in the dashboard exactly like a hosted one — and those posts
double as its heartbeat, so a runner that dies is reported instead of leaving a run stuck at
*running* forever.

## Run it all locally

Two long-running processes: the API on `:8000` and the dashboard on `:3000`.

> **Use `localhost` for both, never `127.0.0.1`.** The session cookie is host-scoped and cookies
> ignore the port, so one `localhost` cookie covers `:3000` and `:8000` — but `127.0.0.1` is a
> different host to the cookie jar, and mixing the two means every request comes back `401`.
>
> Shell syntax below is `sh`. In PowerShell, `export A=b` is `$env:A = "b"`.

**1 — the API** (terminal 1). `uv sync` here also installs the engine (editable), which is what
the worker shells out to.

```sh
cd cloud
uv sync
uv run playwright install chromium                              # only needed to execute real runs

export QWATCH_CLOUD_SECRET_KEY=$(uv run qwatch-cloud gen-key)   # keep it: it decrypts everything
export QWATCH_CLOUD_LLM_KEY=sk-...                              # DeepSeek; runs cost real money
export QWATCH_CLOUD_CORS_ORIGINS=http://localhost:3000          # credentialed CORS: no wildcard
export QWATCH_CLOUD_DASHBOARD_URL=http://localhost:3000/app     # where login lands
export QWATCH_CLOUD_ALLOW_PRIVATE=1                             # dev only: lets runs hit your own localhost

uv run qwatch-cloud init-db
uv run qwatch-cloud serve                                       # http://localhost:8000
```

**2 — the dashboard** (terminal 2):

```sh
cd web
cp .env.example .env.local     # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                    # http://localhost:3000
```

**3 — get logged in.** Real login is a GitHub App install, which is a lot of setup before you can
even look at the dashboard — so for local work mint a session directly (same shell as the API, so
it sees `QWATCH_CLOUD_SECRET_KEY`):

```sh
cd cloud
uv run qwatch-cloud dev-login --login you --tier pro   # prints a qw_session cookie to paste
```

That signs an ordinary session with the server's own key — running it already requires the key, so
it grants nothing an operator doesn't have. Paste the printed cookie into DevTools → Application →
Cookies for `http://localhost:3000` (`domain: localhost`, `path: /`) and open `/app`. For the real
flow instead, register a GitHub App and set its env vars — see [cloud/README.md](cloud/README.md).

**4 — connect something.** In the dashboard: *Connect a repository* → a target URL. Connecting
means adding the Action to that repository: mint an **ingest** token on **Tokens**, put it in the
repo's secrets, and results appear here once the workflow runs. Repositories connected before the
CI-first pivot keep their hosted/local execution and their switch on the repo page; new ones are
CI (`docs/IMPL-1-CUTS-AND-HOLDS.md` hold B.2). For a local runner on the interim path, mint an
**admin** token instead and run `qwatch agent` — `QWATCH_CLOUD_ALLOW_PRIVATE=1` above is what lets
a hosted target point at your own machine, and it should never be set in production.

Note that `GET /github/repos` will fail without a real GitHub App; the connect form falls back to
typing `owner/name` by hand, which is all a local run needs.

## Licence

The engine (`qwatch/`) is **Apache-2.0** — [LICENSE](LICENSE) — and is the piece intended for
publication: a portable CLI you can run anywhere, over artifacts your repository owns. That is the
whole positioning (`docs/ASSESSMENT.md` §7), so the claim has to be verifiable rather than
asserted.

`cloud/` and `web/` are in this tree under the same root licence today, but they are not published
packages and carry no compatibility promise (`docs/COMPATIBILITY.md`). The plan is that only the
engine ships (`docs/IMPL-3-PHASED-PLAN.md` stage 2, item 6); **separating them, or deciding the
root licence covers all three, is a call to make before this repository goes public.**
