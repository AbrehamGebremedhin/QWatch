# QWatch

LLM-powered QA bot: reads your app's codebase, writes a test plan, then drives a real
Chromium browser (Playwright) with DeepSeek to execute it against the live site, and
sends the results wherever you want.

Three pieces, in dependency order: the **engine** is this CLI and works entirely on its own;
`cloud/` runs it multi-tenant behind auth; `web/` is the dashboard on top of that. Plans and
history live in [ROADMAP.md](ROADMAP.md).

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
uv run qwatch explore                  # scriptless exploratory testing — hunt for anomalies, no plan
uv run qwatch explore --area checkout  # ...focused on one area
uv run qwatch run --area checkout --changes "rewrote coupon validation to server-side"
                                       # update plan for that area first, then run it
```

Reports: `report.md` + `results.json` + screenshots always; add `"html"`, `"telegram"`,
`"slack"`, `"discord"`, `"email"` to `channels` in qwatch.toml for more (secrets via env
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

## Cloud

`cloud/` is a multi-tenant SaaS wrapper (FastAPI) that runs this CLI per tenant behind auth,
a job queue, encrypted secrets, and SSRF-guarded targets — see [cloud/README.md](cloud/README.md).
The engine stays a plain CLI; the service shells out to it.

## Dashboard

`web/` is the console on top of that control plane — Next.js (App Router) + TypeScript +
Tailwind + shadcn/ui. See [web/README.md](web/README.md) to run it, and
[docs/frontend-plan.md](docs/frontend-plan.md) for the design direction and the build record
(what each phase decided, and what only showed up once it was on screen).

Connect GitHub, pick a repo, choose **hosted** (we drive a URL we can reach) or **local**, read
the generated plan and toggle which areas run, arm **QA on commit** for the branches you choose —
then watch a run resolve case by case, each verdict docking its evidence: reason, severity,
console and network, portable repro steps. Plus notification channels, plan limits and billing,
and runner tokens.

```sh
# a repo whose app only exists on localhost: run it on your own machine
uv run qwatch agent --server https://api.qwatch.dev --token qw_… --path /path/to/repo
```

The agent claims that account's queued local runs and streams `progress.json` and log lines back
as it goes, so a local run reads live in the dashboard exactly like a hosted one — and those posts
double as its heartbeat, so a runner that dies is reported instead of leaving a run stuck at
*running* forever.
