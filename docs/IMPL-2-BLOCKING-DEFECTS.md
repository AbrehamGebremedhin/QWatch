# Implementation Plan 2 — Blocking Defects

**Depends on:** Document 1 (cuts land first so this refactor is smaller).
**Blocks:** everything in Document 3.
**Effort:** L. This is the largest of the five documents and the real refactor.
**Reference:** `ASSESSMENT.md` §3.1, §3.2, §7.

## What is broken

Two defects, one root cause. The cloud treats `.qwatch/` as its own ephemeral scratch space
rather than as artifacts belonging to the customer's repository.

- **§3.2 Amnesia.** `worker.execute_job` sets `workdir = config.storage_root() / tenant_id / jid`
  — a fresh directory per job. `history.record()` writes `.qwatch/history.json` relative to that
  directory. Nothing writes `history.json` or `known-issues.json` in, and nothing reads them out.
  Every hosted run starts blank, so `classify()` can never return *still failing* or *flaky*,
  `last_green` never exists, `add_root_cause` never fires, the ledger never suppresses an alert,
  and `retest` has nothing to retest. `[Certain]`
- **§3.1 Logged out.** `tiers.engine_config` emits `browser = {headless, a11y}` and nothing more.
  No `auth_state`, no `init_script`, no `[hooks]`. Meanwhile `planner.CASE_RULES` tells the model
  to assume `preauth: true` by default. Hosted runs therefore plan an authenticated suite and
  execute it logged out, then report the wall of failures as severity-rated product defects.
  `[Certain]`

## Shape of the fix

`.qwatch/` lives in the customer's repository. The engine reads it from the working tree at run
start and writes it back at run end. The control plane ingests a copy for the lens (Document 3,
stage 3) but never owns the original.

Delivered in three phases, each shippable:

- **2A — interim workdir fix.** One line, restores memory to the current hosted path immediately.
- **2B — auth, hooks, and staleness.** Makes the product work against a real application.
- **2C — repo-owned artifacts.** The architectural fix; supersedes 2A.

2A exists because 2C depends on the Action (Document 3, stage 2) and there is no reason to leave
the product amnesiac in the meantime. It is deliberately throwaway.

---

## Phase 2A — Interim workdir fix `S`

### The change

```
# cloud/qwatch_cloud/worker.py, execute_job
workdir = config.storage_root() / job["tenant_id"] / (job.get("repo_id") or jid)
```

The working directory becomes per-**repo** rather than per-job, so `.qwatch/history.json`,
`.qwatch/known-issues.json` and `.qwatch/runs/` accumulate across runs of the same repository.
Ad-hoc runs with no `repo_id` keep the per-job directory and stay stateless, which is correct —
they have no repo to remember.

Apply the same change to the agent upload path in `api.py::upload_agent_result`, where `dest`
is currently `storage_root() / tenant_id / jid`.

### Three consequences to handle

**Concurrency.** Two runs of the same repo now share a directory and will corrupt each other's
history. Serialize per repo: hold a lock keyed on `repo_id` for the duration of `execute_job`,
and if a second run arrives while one is in flight, leave it queued rather than starting it. This
is a real constraint worth surfacing in the UI as *waiting for the previous run*.

**Disk growth.** `.qwatch/runs/<ts>/` now accumulates forever per repo, including screenshots.
Add a retention sweep: keep the last N run directories (N = 20 is reasonable), delete older ones,
but never delete a run directory that a `jobs` row still points at via `run_dir`. Run it at the
end of `execute_job`.

**History file growth.** Verify `history.py` caps the per-test-id record. If it does not, add a
cap — keep the most recent 20 entries per test id. An uncapped rolling record becomes a
multi-megabyte file that is read and rewritten on every run, and in 2C it becomes a committed
file in the customer's repository, where unbounded growth is unacceptable.

### Passing criteria

1. Two consecutive hosted runs of the same repo, where a test fails both times, produce
   `status == "still failing"` on the second. `[This is the whole point — verify it directly]`
2. A test that fails, then passes, then fails produces `status == "flaky"`.
3. A test that was green in run 1 and fails in run 2 carries `last_green` and, if the repo is a
   local git checkout, a `suspect` line from `add_root_cause`.
4. A `known-issues.json` entry placed in the repo workdir suppresses the alert and flips the run's
   exit code green.
5. Two runs of one repo queued simultaneously execute one after the other, not concurrently, and
   neither history file is corrupted.
6. An ad-hoc `POST /runs` with no `repo_id` still works and is stateless.
7. The dashboard renders a `flaky` `VerdictChip` from real data for the first time.

---

## Phase 2B — Authentication, hooks, and staleness `M`

### 2B.1 Per-repo authentication configuration

The engine already solved this. `qwatch auth` opens a headed browser, the human logs in however
the app requires — Google, SSO, magic link — and the resulting cookies plus localStorage are saved
as a Playwright storage state. `Browser(storage_state=...)` consumes it, and cases marked
`preauth: false` get a clean context. Only the platform wiring is missing.

**Schema.** `repos` gains four columns:

| Column | Type | Notes |
|---|---|---|
| `auth_state_enc` | blob/text | Fernet-encrypted storage-state JSON |
| `auth_state_updated` | real | When it was last uploaded — drives staleness warnings |
| `init_script` | text | JS run before app code on every navigation |
| `hook_setup`, `hook_teardown` | text | Shell commands, **CI execution only** — see 2B.3 |

**API.** `PATCH /repos/{id}` accepts `init_script`. Authentication state gets its own endpoint
because it is a file and because it must never round-trip:

- `PUT /repos/{id}/auth` — accepts the storage-state JSON body, validates it parses and contains
  `cookies` or `origins`, encrypts, stores, sets `auth_state_updated`
- `DELETE /repos/{id}/auth`
- `GET /repos/{id}` reports `has_auth: bool` and `auth_state_updated` and **never** the state
  itself

Add `auth_state_enc`, `init_script`, `hook_setup` and `hook_teardown` to the exclusion list behind
`PUBLIC_REPO_FIELDS` so none of them can leak through the existing repo serializer.

**Config emission.** `tiers.engine_config` gains a `browser` section that carries what the repo
configured:

```
"browser": {
    "headless": True,
    "a11y": True,                        # ungated after Document 1
    "auth_state": ".qwatch/auth.json" if has_auth else "",
    "init_script": init_script or "",
}
```

The worker writes the decrypted state to `workdir/.qwatch/auth.json` before invoking the engine,
with `0600` permissions, and deletes it in a `finally` block.

**UI.** Repo settings gains an Authentication section: current status (configured / not
configured / last updated), the exact `qwatch auth` command to run locally, a file upload for the
resulting `auth.json`, and a remove control. Copy should state plainly that the file is a live
session and is encrypted at rest.

### 2B.2 Stale sessions must be an environment condition, not a defect

A saved session expires. When it does, every `preauth` case lands on a login page and the current
prompt will faithfully report a wall of blocker-severity product defects. That is worse than the
original bug, because it looks like a catastrophic regression.

`runner.py` needs a third outcome alongside pass and environment-throttled. Extend `RUN_SYSTEM`:
if the session was declared pre-authenticated and the page presents a login or sign-in surface
instead of the expected authenticated view, set `"auth_expired": true` rather than failing the
case. Handle it like `environment`: set `error`, do not assign severity, do not emit repro steps,
do not file an issue.

At the run level, if more than a threshold share of `preauth` cases come back `auth_expired`,
stop the run rather than burning the remaining budget, and surface it as a distinct run status —
**auth expired**, with a link to re-upload. `[Likely]` this will be the single most common support
issue once the product has users, so it is worth building the good version now.

### 2B.3 Hooks

`[hooks] setup` and `teardown` are arbitrary shell commands. They run safely on the customer's CI
runner and unsafely in our container.

- **CI execution (2C onward):** hooks are read from the repo's own `qwatch.toml`. No platform
  storage, no emission from `engine_config`. This is the intended home.
- **Interim hosted path:** do not implement. Store the columns, ignore them, and have the UI say
  hooks are available in CI runs. Executing customer-supplied shell in the shared worker container
  is exactly the isolation problem Document 1 recorded as not-applicable, and it would revive it.

### Passing criteria

1. A repo with a valid uploaded session runs authenticated cases against a real logged-in
   application and passes them.
2. `GET /repos/{id}` never returns `auth_state_enc` or its contents under any query. Verified by
   a test that asserts on the serialized key set, not on a sampled response.
3. A case with `preauth: false` receives a clean context with no cookies, on a repo that has
   authentication configured.
4. An expired or corrupted session yields `auth_expired` results, no severity, no repro, no filed
   issues, and a run status of **auth expired** — not a set of blocker defects.
5. Deleting the auth state reverts the emitted config to `auth_state: ""` on the next run.
6. `workdir/.qwatch/auth.json` does not exist after `execute_job` returns, on both the success and
   exception paths.
7. The plaintext session never appears in `jobs.log`, the run log file, or any API response.

---

## Phase 2C — Repo-owned artifacts `M`

This is the architectural fix and it supersedes 2A. It lands with, and is validated by, the Action
in Document 3 stage 2.

### The contract

`.qwatch/` is a directory in the customer's repository, committed:

| File | Written by | Read by |
|---|---|---|
| `testplan.json` | `qwatch plan`, reviewed in a PR | every run |
| `appnotes.md` | `qwatch plan`, editable by hand | every run |
| `known-issues.json` | the human | every run |
| `history.json` | default-branch runs only | every run |
| `runs/` | every run | nothing — gitignored |

`runs/` is added to `.gitignore` by the Action's init command. Screenshots and per-run artifacts
are uploaded to the lens, never committed.

### Read and write asymmetry

This is the load-bearing design decision.

**Every run reads `history.json` from the checked-out tree.** No change to `history.py` is
required for this — it already resolves `.qwatch/history.json` relative to the working directory,
and under CI the working directory is the repository root. The defect was never in the engine.

**Only runs on the default branch write it back.** A pull-request run reads history and does not
update it. Three reasons: committing to a PR branch on every run creates noise and can trigger CI
loops; a PR's history should be judged against the state of `main`, which is what "was this test
green before your change" actually means; and write access from PR-triggered workflows is a
permissions hazard, particularly for forks.

Default-branch runs commit the updated `history.json` with a `[skip ci]` marker in the message,
using the GitHub App installation token. If the commit fails — protected branch, no write
permission — the run still succeeds and the Action emits a warning. History is valuable, not
critical, and a failed commit must never fail a build.

### Engine changes

Small, because the engine was already right.

1. **History cap**, if 2A did not already add it.
2. **`qwatch init`** — a new subcommand that writes a starter `qwatch.toml`, creates `.qwatch/`,
   and appends `runs/` to `.gitignore`. The Action calls it on first use.
3. **`--history-only-read` flag** on `run`, so PR runs load history and skip `history.record()`.
   Alternatively express it in config; a flag is simpler for the Action to set.

### Control-plane changes

The worker's per-repo workdir from 2A stays for the interim hosted path. Nothing else changes here
— ingestion of results into the lens is Document 3, stage 3.

### Passing criteria

1. A repository with a committed `.qwatch/history.json` produces correct *still failing* and
   *flaky* classifications on a fresh checkout with no prior state on the machine.
2. A PR-triggered run reads history and leaves `history.json` byte-identical.
3. A default-branch run updates and commits `history.json`; the commit message prevents a CI loop.
4. A run on a repository with a protected default branch fails the commit, warns, and still exits
   with the verdict-derived code.
5. `.qwatch/runs/` is gitignored; no screenshot is ever committed.
6. `qwatch init` on an empty repository produces a tree that `qwatch plan` then `qwatch run` can
   use without further edits.
7. `history.json` for a 40-case suite over 100 runs stays under 500 KB.

---

## Sequencing and risk

Ship 2A first and alone — it is one line plus three consequences, and it makes the current product
stop lying about flakiness. Ship 2B second; it is what makes the product work on any real
application. Ship 2C with Document 3 stage 2, because the Action is what exercises it.

The one genuinely uncomfortable interval is between 2B and 2C, during which the platform holds
encrypted live session states for customer applications in a SQLite database on a single host.
`[Likely]` that is the most sensitive data the project will ever custody, and it is more valuable
to an attacker than a GitHub token because it is already-authenticated access. Two mitigations
while it lasts: keep the interval short by not deferring stage 2, and do not onboard a customer
whose application you would not want to be responsible for. Under 2C and CI execution this
category of risk disappears entirely, which is a substantial part of why the architecture is
worth the refactor.

## Out of scope

The GitHub Action itself, PR checks, preview-URL resolution, and result ingestion into the lens.
All Document 3.
