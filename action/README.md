# QWatch Action

The CI-first execution path from `docs/ASSESSMENT.md` §7 and `docs/IMPL-3-PHASED-PLAN.md` Stage 2:
the engine runs on your own CI, against your own preview URL, with your own repository secrets.
`.qwatch/` — the plan, the history, the known-issues ledger — lives and is committed in your
repository. The control plane never sees it, and never needs to.

This directory is the CI-specific layer on top of the engine (`qwatch/`), in the same relationship
`cloud/` has to it: it shells out to the `qwatch` CLI and never imports its internals, so it can
move to its own repository later without a code change.

## What it does

1. Installs `qwatch` and its Playwright browser.
2. Resolves the URL to test — an explicit `target-url` input, a `target-url-template` with
   `{repo}`/`{pr}`/`{sha}` substitution, or (opt-in) polling GitHub's `deployment_status` for the
   ref being tested.
3. If no `.qwatch/testplan.json` is committed yet, runs `qwatch plan` — which also crawls the
   live app for a route inventory and any anomalies it notices along the way
   (`docs/IMPL-3-PHASED-PLAN.md` Stage 4) — then commits the result to a `qwatch/plan` branch
   and opens (or updates) a pull request against your default branch, linked from a neutral Check
   Run. Set `replan: true` to do the same deliberately later, on the default branch: a re-plan is
   a *reviewable diff* too, never a silent overwrite of the suite you already agreed to. The same
   branch and the same PR are reused, so re-planning three times leaves one PR showing the current
   proposal. Needs
   `contents: write` on the workflow token; without it, the Check Run falls back to naming the
   file for you to commit by hand. This covers the first-ever plan on a fresh repo — the Action
   has no input yet for triggering a `--changes`-driven re-plan of an *existing* plan; that stays
   a local `qwatch run --changes "..."` workflow.
4. Otherwise runs `qwatch run`. On a pull request this adds `--history-only-read`
   (`docs/IMPL-2-BLOCKING-DEFECTS.md` 2C): a PR's results are classified against the committed
   history, but never written back to it — that write belongs to default-branch runs only, which
   commit the updated `history.json` with a `[skip ci]` marker so it doesn't trigger itself.
5. Posts one Check Run (pass/fail/neutral) and updates a single PR comment in place across pushes
   — never appends a second one.
6. A pull request from a fork is a silent no-op: no Check Run, no PR comment, no attempt to read a
   secret. This matches the read-only `GITHUB_TOKEN` and secret-withholding GitHub itself applies
   to fork PRs under the default `pull_request` trigger — it isn't a workaround for that model,
   it's just not fighting it.
7. **Optional:** if `lens-url` and `lens-token` are both set, uploads this run's `.qwatch/` to a
   QWatch Cloud control plane afterwards (`docs/IMPL-3-PHASED-PLAN.md` Stage 3 — "the lens"), for
   cross-run history/trends, auto-filed GitHub issues, and Slack notifications the control plane
   adds on top of what a single CI run can show. A lens outage never fails the build — the Check
   Run and PR comment already happened; losing the lens view for that one run is a degradation,
   not a failure. Nothing here changes if you never set these two inputs.

## Example workflow

```yaml
name: QWatch
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: write    # push the qwatch/plan branch, and default-branch runs' history.json commit
  checks: write
  pull-requests: write   # the PR comment, and opening/updating the plan review PR

jobs:
  qwatch:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: true   # needed to push the plan-review / history-commit branches

      # Point this at wherever your own deploy step publishes a preview URL —
      # target-url-template or wait-for-deployment are the alternatives to a literal value.
      - uses: <path-to-this-action>
        with:
          target-url: ${{ steps.deploy.outputs.preview_url }}
          llm-api-key: ${{ secrets.DEEPSEEK_API_KEY }}
          # optional — see "the lens" below; omit both to run standalone
          lens-url: https://api.your-qwatch-cloud.example.com
          lens-token: ${{ secrets.QWATCH_INGEST_TOKEN }}
```

`<path-to-this-action>` is deliberately not filled in: this action currently lives inside the
`qwatch` engine repository (`action/`), not published as its own marketplace listing. Point it at
this directory with `uses: ./action` from a workflow in the same repo, or `uses: owner/qwatch@ref`
+ `with: { }` if `action.yml` is moved to a repo root, whichever your fork ends up doing — see
"Not done here" below.

## Inputs

| Input | Required | Default | Notes |
|---|---|---|---|
| `llm-api-key` | yes | — | The secret value; env var name is `llm-api-key-env` |
| `llm-api-key-env` | no | `DEEPSEEK_API_KEY` | Must match your `qwatch.toml`'s `[llm] api_key_env` |
| `target-url` | no | `""` | Wins over the template and deployment_status |
| `target-url-template` | no | `""` | `{repo}`, `{pr}`, `{sha}` placeholders |
| `wait-for-deployment` | no | `false` | Poll `deployment_status` for this ref when neither URL input is set |
| `github-token` | no | `${{ github.token }}` | Needs `checks: write` + `pull-requests: write`; default-branch history commits also need `contents: write` |
| `replan` | no | `false` | Re-generate the plan and open it as a PR instead of running the suite. Default-branch runs only |
| `qwatch-version` | no | `""` (latest) | Pin with `pip install qwatch==X.Y.Z` |
| `lens-url` | no | `""` | Base URL of a QWatch Cloud control plane — "the lens" (Stage 3). Omit to run standalone |
| `lens-token` | no | `""` | An `ingest`-scoped token for the account `lens-url` points at — mint it on the dashboard's **Tokens** page. Required if `lens-url` is set |

## Not done here

This is the CI **technical** scope of Stage 2 — the parts that are pure engineering and reversible.
Three things the phased plan bundles into the same stage are explicitly **not** part of this
change, because they are one-way business/distribution decisions that belong to whoever owns the
project, not to an autonomous coding pass:

- **Publishing `qwatch` to PyPI.** `action.yml` assumes `pip install qwatch` resolves — it will not
  until that publish happens. Point `qwatch-version` at a pre-release, or vendor the engine, until
  it does. The prep work for that publish *is* done: [docs/COMPATIBILITY.md](../docs/COMPATIBILITY.md)
  documents the config/artifact/exit-code surface that becomes a promise to strangers the moment
  this ships, and `testplan.json`/`history.json` already carry a version field.
- **Making the repository public.** The licence is settled — the engine is Apache-2.0
  ([LICENSE](../LICENSE)), and `pyproject.toml` carries the metadata a publish needs. What is left
  is the owner's call on visibility, and on whether `cloud/` and `web/` move to a separate private
  repository first: the root licence covers this tree, and the plan is that only `qwatch/` is
  published (`docs/IMPL-3-PHASED-PLAN.md` stage 2, item 6).
- **Registering a real GitHub App / marketplace listing**, and moving this directory to its own
  repository (`qwatch-ai/qwatch-action` in the plan's own example naming — a placeholder, not a
  claim that such an org exists).

The 60-day market gate in `docs/IMPL-3-PHASED-PLAN.md` Stage 2 obviously can't be evaluated by a
coding pass either — it needs the above to happen first, then real installs.

## Test

Unit tests cover preview-URL resolution, Check-Run/PR-comment upsert semantics (fake HTTP
transport, no network), fork-PR detection, and the bootstrap/PR/default-branch orchestration
branches in `main.py` (subprocess and GitHub calls faked, same style as `cloud/tests/test_worker.py`):

```sh
uv run pytest action/tests
```
