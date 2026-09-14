# Compatibility Surface

Written before the engine is published (`docs/IMPL-5-SECONDARY-ISSUES.md` 5.8), because a
compatibility surface written after publication is written too late: once `qwatch.toml`'s schema,
`.qwatch/`'s file formats, and the CLI's exit codes stop being internal details, changing them
without notice breaks strangers who never saw this repository's history.

**Scope:** the engine (`qwatch/`) only. `cloud/`, `web/`, and `action/` are not published
artifacts — their HTTP APIs, internal modules, and Python functions can change on any commit.

## What's covered (breaking changes require a version bump and a migration note)

### `qwatch.toml`

Every key documented in [`qwatch.toml.example`](../qwatch.toml.example) — `[target]`, `[llm]`,
`[browser]`, `[matrix]`, `[hooks]`, `[run]`, `[plan]`, `[report]`, `[notify.*]`, `[issues]`. A key
present there is public: renaming or repurposing it is a breaking change. A key absent from the
example file is internal even if some code path reads it. Adding a new *optional* key (with a
backward-compatible default) is not breaking.

### Artifact file formats, in `.qwatch/`

| File | Written by | Format | Versioned |
|---|---|---|---|
| `testplan.json` | `qwatch plan` | `{"version": N, "cases": [...]}`. A bare JSON array (no `version` key) is the pre-version format and is still read. | ✅ (`planner.PLAN_VERSION`) |
| `history.json` | `qwatch run`/`retest` | `{test_id: [{run, verdict, duration, cost, commit, error?}, ...], "__version__": N}`. `__version__` is a reserved key, never a test id. | ✅ (`history.VERSION`) |
| `known-issues.json` | the human | `[{"id": ..., "note": ...}]` | not yet — small and hand-edited; add if it ever grows a second field |
| `appnotes.md` | `qwatch plan` | Markdown, no schema — also carries an "Anomalies found while crawling" section when the crawl (§IMPL-3 stage 4) notices any | n/a |
| `routes.json` | `qwatch plan` (crawl phase) | `{"version": N, "routes": [...]}` — the crawl-discovered route inventory `report.py` diffs a run's exercised paths against for the coverage gap | ✅ (`planner.ROUTES_VERSION`) |
| `results.json` | `qwatch run`/`retest` | `{time, target, model, browser, results: [...], auth_expired?: true}`. Each result carries `id`, `verdict`, `reason`, and on failure `severity`/`actual`/`repro`/`evidence`; environment/auth-expired outcomes carry `error: true` instead of a severity. | not yet — additive so far; add a version field before the first breaking change |
| `progress.json` | `qwatch run` (live, per run dir) | `{cases: [{id, status, ...}]}`, mutated in place while a run executes | n/a — ephemeral, mid-run only, never read after the run ends |
| `report.md`/`report.html`/`junit.xml` | `qwatch run`/`retest` | Rendered output for humans and CI systems (JUnit is the stable one, by definition of the format it implements) | n/a — presentation, not a contract |
| `crawl-shots/` | `qwatch plan` (crawl phase) | Per-step screenshots the crawl captured — gitignored by `qwatch init`, same as `runs/` | n/a — scratch, never read after the crawl |
| `auth.json` | `qwatch auth` (or the cloud worker, decrypted) | Playwright's own `storage_state` format (`{cookies, origins}`) | owned by Playwright, not this project |

A version field's job is narrow: let a future incompatible shape change be migrated (`if "version"
not in data: migrate_v0_to_v1(data)`) instead of guessed at from what's on disk. It is not a
promise that the shape never changes — only that a change is detectable.

### CLI exit codes (`qwatch run` / `qwatch retest`)

| Code | Meaning |
|---|---|
| `0` | Every case passed (or was skipped as a known issue) |
| `1` | At least one case failed and is not a known issue |
| `3` | The run stopped early: too many pre-authenticated cases hit an expired session (`docs/IMPL-2-BLOCKING-DEFECTS.md` 2B.2). Not a build failure in the sense `1` is — treat it as "re-run after fixing auth," not "the app regressed." |
| anything else | An unhandled error (bad config, crashed subprocess, etc.) — not a stable, enumerated set; do not pattern-match on a specific other value |

`qwatch plan` and `qwatch init` exit `0` on success and a non-zero code from an unhandled
exception on failure; there is no enumerated non-zero set for them the way there is for `run`.

### CLI subcommands and their flags

`plan [--review]`, `run [--area|--test|--tag|--changes|--history-only-read]`, `retest
[--history-only-read]`, `auth`, `init`, `agent [--server --token --path --map --once --poll]`.
`explore` was retired (§IMPL-3 stage 4, folded into `plan`'s crawl phase) — removing a subcommand
is exactly the kind of change this document exists to make deliberate rather than incidental, and
it happened before the first public release. Adding a new optional flag is not breaking; removing
one, or changing what an existing flag does, is.

## What's explicitly not covered (free to change without notice)

- Everything under `cloud/`, `web/`, `action/` — HTTP endpoints, request/response shapes, database
  schema, environment variables. None of it is published; all of it can change on any commit.
- Internal Python functions and module structure inside `qwatch/` (e.g. `runner.run_case`,
  `browser.Browser`'s constructor signature, `llm.tool_loop`'s parameters). Only the CLI surface,
  config keys, and artifact file formats above are the contract — not how the engine gets there.
- The exact wording of LLM prompts (`RUN_SYSTEM`, `CRAWL_SYSTEM`, etc.) and the browser tool
  schema exposed to the model. These change as verdict quality work lands
  (`docs/IMPL-5-SECONDARY-ISSUES.md` 5.1, 5.2) and are not something a caller should depend on.
- `report.md`/`report.html`'s exact HTML/Markdown structure — read `results.json` or `junit.xml`
  programmatically instead if you need to parse output; the human-facing reports are free to be
  redesigned.

## Passing this document is not a promise of stability forever

It is the line between "changing this needs a version bump and a note in the changelog" and
"changing this needs nothing." Both categories can still change — the point is that a stranger
depending on the covered surface finds out from a version field or a documented exit code, not
from a silently different file landing on their disk.
