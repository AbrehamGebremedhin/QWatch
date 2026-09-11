# Implementation Plan 5 — Secondary Engineering Issues

**Depends on:** Documents 2 and 3. **Provisional**, for the same reason as Document 4 — written
before the refactor, pruned against the assumption that it lands as specified.
**Reference:** `ASSESSMENT.md` §4.

## What survived

`ASSESSMENT.md` §4 listed six items. Two dissolve under the CI-first architecture and one moves
to Document 3. Three survive, and the refactor introduces four new ones that did not exist when
the assessment was written.

| Original §4 item | Disposition |
|---|---|
| Concurrency ceiling and isolation | **Dissolved** — no fleet on the primary path. Revives only at stage 6 |
| Pricing does not close on Pro | **Moved** to Document 3, stage 5 |
| `KEEP_FULL = 3` truncation | Survives — §5.1 |
| Evidence deduped per-`Browser` | Survives — §5.2 |
| `jobs_this_month` rolling window | Survives — §5.3 |
| SQLite plus threads | Survives as a watch item — §5.6 |

None of these is urgent. All are correctness or quality issues that will bite once the product has
real usage, and each is small enough to slot into a stage rather than needing its own window.

---

## 5.1 `KEEP_FULL = 3` is a silent correctness knob `S`

**Problem.** `llm._elide_stale` replaces all but the last three tool results with the first 200
characters plus an elision marker. The elision itself is correct and important — without it a
45-step test pays for roughly 45 full page snapshots on its final call and cost grows
quadratically with depth. But a case that must compare the current page against one seen five
steps earlier now fails for a reason unrelated to the product under test, and it fails silently,
presenting as a genuine defect. `[Likely]` this affects a small share of cases and is
disproportionately likely to hit exactly the multi-step flows worth testing — checkout totals,
before-and-after states, list contents after a mutation.

**Fix.** Replace blind truncation with a structured residue. When eliding a browser tool result,
keep the `URL:` and `TITLE:` lines and any `ISSUES DETECTED` block verbatim, then summarize the
tree as a count of interactive elements rather than its first 200 characters. Those are the parts
a later comparison actually references; the raw tree prefix is the part that is genuinely dead
weight.

Do **not** raise `KEEP_FULL`. That trades a rare correctness problem for a guaranteed cost
increase on every run.

**Passing criteria.** A synthetic test that navigates away and back and asserts on content seen
earlier passes. Median tokens per case does not rise more than 5% across a ten-case regression
run.

**Stage.** 3 — verdict quality directly feeds stage 3's issue-validity gate.

---

## 5.2 Evidence is deduped per-session, not per-step `S`

**Problem.** `Browser._note` skips exact duplicates against the whole session and caps at 100
entries; `_snapshot` surfaces only entries not yet seen via `_evi_seen`. So a 500 that fires
during step 2 appears once and never again, even if it remains the reason step 7 is failing. The
model may well have moved past it by the time it matters. `[Certain]` on the mechanism;
`[Likely]` on the impact.

**Fix.** Keep the append-only dedupe, but when a step's result is an error or the model requests a
snapshot after a failed action, re-surface any evidence recorded during the current step **and**
a one-line summary of the session's most severe prior evidence — for example, *3 earlier failed
requests, most recent: HTTP 500 POST /api/checkout*. Cheap, and it puts the relevant fact back in
front of the model at the moment of judgment.

**Passing criteria.** A page that 500s early and renders a broken state later produces a verdict
whose reason cites the 500. Evidence lines added per run do not increase materially.

**Stage.** 3.

---

## 5.3 `jobs_this_month` is a rolling 30-day window `S`

**Problem.** `db.jobs_this_month` counts jobs created in the last 30 days. Quota enforcement is
fine on that basis, but it will not reconcile with a calendar-month Stripe invoice, and a customer
comparing the two will find a discrepancy they cannot explain. The code already flags this as a
choice to revisit when billing needs it. Billing now needs it.

**Fix.** Switch to a calendar month anchored on the account's billing period start where one
exists, falling back to the calendar month otherwise. Surface the reset date in `GET /account` so
the dashboard can say when the allowance renews rather than leaving it implicit.

**Passing criteria.** Runs counted in a period match the invoice's line count exactly. The
dashboard shows a reset date that matches Stripe's period end.

**Stage.** 5, with metered billing.

---

## 5.4 SQLite plus threads — watch item, not a task `—`

Adequate at current scale and correctly labelled as such in the code. Under CI-first the write
volume drops further, because the control plane records ingested results rather than orchestrating
executions.

**Trigger for action:** sustained `database is locked` errors in logs, or p95 write latency above
100 ms. At that point migrate to Postgres — the schema is plain and the queries are simple, so
this is a mechanical port rather than a redesign. Do not pre-migrate.

---

## New issues introduced by the refactor

These did not exist when the assessment was written. They are consequences of Documents 2 and 3
and should be tracked from the moment those land.

### 5.5 History file growth `S`

`.qwatch/history.json` becomes a committed file read and rewritten on every run. Uncapped, a
40-case suite over a year of daily runs produces a large file in the customer's repository and a
noisy diff on every default-branch run.

**Fix.** Cap at the most recent 20 entries per test id (Document 2, phase 2A). Additionally, write
the file with stable key ordering so the diff on each run shows only the entries that actually
changed. A churning diff on every commit is the kind of small annoyance that gets a tool removed.

**Passing criteria.** A 40-case suite over 100 runs produces a file under 500 KB. A run in which
one test changed verdict produces a diff touching one test's entries.

**Stage.** 1.

### 5.6 Ingest is now an unauthenticated-shaped attack surface `M`

The lens accepts uploaded `results.json`, `progress.json`, `report.html` and a screenshot archive
from anything holding a token. The existing `_safe_extract` zip-slip guard is the right start and
is not sufficient on its own.

**Fix.** Enforce a total uncompressed size limit and a compression-ratio limit — a zip bomb is
otherwise a trivial way to fill the volume. Validate that `results.json` parses and matches the
expected shape before `_collect` reads it. Cap screenshot count and per-file size. Rate-limit
ingest per token. Reject an upload whose declared cost is implausible for its case count, since
`jobs.cost` will become a billing input at stage 5 and a client-supplied billing input needs a
sanity bound.

**Passing criteria.** A zip bomb is rejected without filling the disk. A malformed `results.json`
fails the ingest cleanly rather than corrupting the run row. A token exceeding the rate limit
receives 429.

**Stage.** 3, with ingestion.

### 5.7 Two sources of truth for classification `S`

After Document 2, the engine computes flake and regression status from committed history, and the
lens displays it. If the lens ever recomputes from its own store, the two will disagree, and the
dashboard will contradict the PR comment the developer already read.

**Fix.** Establish it as an invariant, in code and in a test: the lens renders `status` as
received and never derives it. If the lens needs a cross-repo aggregate later, compute it under a
different name so it cannot be confused with the per-run verdict.

**Passing criteria.** A test asserts that no code path in `cloud/` writes a `status` value onto an
ingested case.

**Stage.** 3.

### 5.8 The engine becomes a public API `S`

Once the engine is open-sourced at stage 2, `qwatch.toml`'s schema, the `.qwatch/` file formats and
the CLI's exit codes stop being internal details. Changing them breaks strangers.

**Fix.** Before publishing, write down the compatibility surface: config keys, artifact formats,
exit codes (0 = all pass, 1 = failures, other = error). Version `history.json` and
`testplan.json` with a `version` field so a future format change can be migrated rather than
guessed at. Everything not on that list is explicitly internal and free to change.

**Passing criteria.** A documented compatibility surface exists in the repository before the first
public release. Both artifact formats carry a version field.

**Stage.** 2, before publication.

---

## Summary

| Item | Effort | Stage |
|---|---|---|
| 5.5 History file growth | S | 1 |
| 5.8 Engine compatibility surface | S | 2 |
| 5.1 `KEEP_FULL` structured residue | S | 3 |
| 5.2 Evidence re-surfacing | S | 3 |
| 5.6 Ingest hardening | M | 3 |
| 5.7 Single source of classification | S | 3 |
| 5.3 Calendar-month quota | S | 5 |
| 5.4 SQLite | — | watch |

No item here justifies its own work window. Each attaches to a stage in Document 3, and the two
worth protecting from being skipped are **5.6**, because ingest hardening is the one place where
the CI-first architecture does not remove the attack surface, and **5.8**, because a
compatibility surface written after publication is written too late.
