"""Cross-run memory: history index, failure classification, known-issues ledger."""

import json
from pathlib import Path

HISTORY_PATH = Path(".qwatch/history.json")
KNOWN_PATH = Path(".qwatch/known-issues.json")
KEEP = 20  # runs remembered per test — the cap docs/IMPL-2-BLOCKING-DEFECTS.md 2A sets.
# history.json is a committed file in the customer's repo, so growth is their problem to
# live with: at 20 a 40-case suite settles around 165 KB, against 5.5's 500 KB ceiling.

# A reserved top-level key, not a test id — history.json is a public artifact format once the
# engine is published (docs/IMPL-5-SECONDARY-ISSUES.md 5.8), so a future incompatible change to
# its shape can be migrated instead of guessed at. Every consumer that iterates load()'s keys as
# test ids must skip this one; `.get(test_id, [])` call sites (the common case) need no change.
VERSION_KEY = "__version__"
VERSION = 1


def load():
    return json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else {}


def record(results, run_name, commit=""):
    h = load()
    for r in results:
        entry = {"run": run_name, "verdict": r["verdict"], "duration": r.get("duration", 0),
                 "cost": r.get("cost", 0), "commit": commit}
        if r.get("error"):
            entry["error"] = True
        h[r["id"]] = (h.get(r["id"], []) + [entry])[-KEEP:]
    h[VERSION_KEY] = VERSION
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(h, indent=2), encoding="utf-8")


def classify(verdict, error, past):
    """Analyst's read of a result against the test's prior genuine (non-infra) verdicts:
    'new failure' | 'still failing (n runs)' | 'flaky' | 'recovered' | 'infra' | ''."""
    if error:
        return "infra"
    prior = [p["verdict"] for p in past if not p.get("error")]
    if not prior:
        return "" if verdict == "pass" else "new failure"
    window = prior[-5:] + [verdict]
    # ponytail: >=3 verdict flips in the recent window = flaky; a single break-and-recover is not
    if sum(a != b for a, b in zip(window, window[1:])) >= 3:
        return "flaky"
    if verdict == "pass":
        return "recovered" if prior[-1] == "fail" else ""
    if prior[-1] == "pass":
        return "new failure"
    streak = next((i for i, v in enumerate(reversed(prior)) if v != "fail"), len(prior))
    return f"still failing ({streak + 1} runs)"


def last_green(past):
    """Commit hash recorded at the most recent passing run, or ''."""
    return next((p.get("commit", "") for p in reversed(past) if p["verdict"] == "pass"), "")


def last_failing():
    """Ids whose most recent run did not pass — what `qwatch retest` re-runs."""
    return {tid for tid, ent in load().items()
            if tid != VERSION_KEY and ent and ent[-1]["verdict"] != "pass"}


def known_issues():
    """User-maintained ledger [{"id": ..., "note": ...}] -> {id: note}. Known failures
    are reported but don't alert or fail the exit code."""
    if not KNOWN_PATH.exists():
        return {}
    return {k["id"]: k.get("note", "") for k in json.loads(KNOWN_PATH.read_text(encoding="utf-8"))}
