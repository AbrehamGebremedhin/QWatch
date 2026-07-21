# QWatch

LLM-powered QA bot: reads your app's codebase, writes a test plan, then drives a real
Chromium browser (Playwright) with DeepSeek to execute it against the live site, and
sends the results wherever you want.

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
uv run qwatch run                      # run every test, write .qwatch/runs/<ts>/report.md
uv run qwatch run --area auth          # only one area
uv run qwatch run --test login-works   # only one test
uv run qwatch run --tag smoke          # only the critical-path cases
uv run qwatch run --area checkout --changes "rewrote coupon validation to server-side"
                                       # update plan for that area first, then run it
```

Reports: `report.md` + `results.json` + screenshots always; add `"html"`, `"telegram"`,
`"slack"`, `"discord"`, `"email"` to `channels` in qwatch.toml for more (secrets via env
vars — see qwatch.toml.example). Edit `.qwatch/testplan.json` by hand freely; it's yours.

## Check

```sh
uv run pytest        # browser/e2e tests auto-skip if chromium isn't installed
```
