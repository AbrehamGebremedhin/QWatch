"""Execute test cases: one agentic browser session per case. Plus post-run analysis
(root-cause hints) that needs the same LLM + target-repo access."""

import json
import subprocess
import time

from . import llm, planner
from .browser import Browser

RUN_SYSTEM = """You are a QA engineer executing one test case against a live website using browser tools.
The page is given to you as an accessibility tree (roles + accessible names). You cannot see pixels.

Execute the steps, verifying as you go. If an element is missing, take one snapshot to re-check,
then judge. Be decisive — do not wander off the test case.

Console errors, page errors, and failed network requests appear in snapshots under
ISSUES DETECTED. Weigh them in your verdict and cite them in the reason when relevant —
a page can look correct while a request behind it failed.

RATE LIMITING IS NOT A BUG. HTTP 429, 503, or "too many requests" responses are caused by
test load, not by the product. Never fail a test on them alone: wait and retry the action.
If they persist, say so plainly in the reason and set "environment": true — that marks the
result as an environment condition rather than a product defect, and the whole test is re-run
after a cool-off. Set "retry_after" to how many seconds that cool-off should be, taken from
the evidence rather than guessed: the Retry-After value shown in ISSUES DETECTED if there is
one, otherwise the limit window documented in the app-behaviour notes above (a "5 requests per
minute" limit means 60). Only omit it if neither source says anything.

A SESSION CAN EXPIRE. If this test was told the browser starts pre-authenticated, but a page
that should show the signed-in app instead shows a login/sign-in form, that is a stale session,
not a product defect: set "auth_expired": true and describe what you saw in "reason" — do not
fail the case on it.

When done, reply (no tool call) with ONLY JSON:
{"verdict": "pass" | "fail", "reason": "one or two sentences citing what you observed",
 "severity": "blocker" | "major" | "minor" | "cosmetic",
 "actual": "what actually happened, contrasted with the expected outcome",
 "environment": false, "retry_after": 0, "auth_expired": false,
 "repro": ["numbered steps a developer can follow on a FRESH account"]}
severity and actual are for failures only — severity rates user impact: blocker = core flow
unusable, major = feature broken, minor = wrong but usable, cosmetic = visual/text only.

"repro" (failures only) must be PORTABLE. The ids you saw — session ids, chat ids, generated
content ids, URLs containing them — belong to this test user and are worthless to anyone else.
Never cite them. Describe how to create the state instead: "create a new chat session and send
any question", not "open /chat/07f04a64-...". Start from a fresh login and keep it to the
shortest path that triggers the bug."""


def expand_matrix(cases, cfg):
    """Fan each case out across the configured browser engines × viewports. A single-combo
    matrix (the default) returns the cases untouched with bare ids; multi-combo runs suffix
    the id with @engine-viewport so history, shots, and reports stay distinct per variant."""
    m = cfg.get("matrix", {})
    engines, viewports = m.get("browsers") or ["chromium"], m.get("viewports") or ["desktop"]
    if len(engines) == 1 and len(viewports) == 1:
        return [dict(c, _engine=engines[0], _viewport=viewports[0]) for c in cases]
    out = []
    for c in cases:
        for e in engines:
            for v in viewports:
                out.append(dict(c, id=f"{c['id']}@{e}-{v}", _engine=e, _viewport=v))
    return out


def run_case(case, cfg, run_dir):
    shots = run_dir / "shots" / case["id"]
    shots.mkdir(parents=True, exist_ok=True)
    notes = planner.load_notes()  # rate limits, quotas, tolerated failures found in the codebase
    user = (f"Site base URL: {cfg['target']['url']}\n\n"
            + (f"How this app behaves (from its codebase):\n{notes[:4000]}\n\n" if notes else "")
            + f"Test case:\n{json.dumps(case, indent=2)}\n\nExecute it now, starting with goto.")
    # cases with "preauth": false get a clean, logged-out browser (no token, no saved session)
    preauth = case.get("preauth", True)
    init_script = cfg["browser"].get("init_script", "") if preauth else ""
    auth_state = cfg["browser"].get("auth_state", "") if preauth else ""
    if init_script or auth_state:
        user += ("\nNote: the browser session is pre-authenticated — treat any 'log in' step as "
                 "already satisfied. If a page shows a login/sign-in form instead of the signed-in "
                 "app, the saved session has likely expired — set \"auth_expired\": true rather "
                 "than failing the case.")
    result = dict(case, steps=[])
    usage = {}
    t0 = time.monotonic()
    try:
        with Browser(cfg["target"]["url"], shots, headless=cfg["browser"]["headless"],
                     init_script=init_script, engine=case.get("_engine", "chromium"),
                     viewport=case.get("_viewport") if case.get("_viewport") != "desktop" else None,
                     a11y=cfg["browser"].get("a11y", False), storage_state=auth_state) as b:
            try:
                reply = llm.tool_loop(RUN_SYSTEM, user, b.tools(), cfg["llm"], usage=usage)
                if reply is None:
                    result.update(verdict="fail", error=True,
                                  reason=f"Step cap ({cfg['llm']['max_steps']}) hit — test never concluded.")
                else:
                    try:
                        verdict = llm.parse_json_reply(reply)
                    except Exception:  # malformed final answer — restating it is cheap, a full re-run is not
                        verdict = llm.parse_json_reply(
                            llm.retry_json(reply, cfg["llm"], usage=usage))
                    result["verdict"] = verdict.get("verdict", "fail")
                    result["reason"] = verdict.get("reason", str(verdict))
                    if result["verdict"] != "pass":
                        if verdict.get("environment"):
                            # throttled by test load, not a product defect: retry after the
                            # app's own cool-off, and don't dress it up as a severity-rated bug
                            result["error"] = result["environment"] = True
                            result["retry_after"] = verdict.get("retry_after") or 0
                        elif verdict.get("auth_expired"):
                            # a stale saved session, not a product defect: no severity, no repro,
                            # no filed issue — history.classify treats error=True as infra, which
                            # is exactly the "not a new failure" read this needs
                            result["error"] = result["auth_expired"] = True
                        else:
                            result["severity"] = verdict.get("severity", "major")
                            result["actual"] = verdict.get("actual", "")
                            result["repro"] = verdict.get("repro", [])
            finally:
                result["steps"] = b.steps
                result["evidence"] = b.evidence
                result["browser"] = b.version
                result["visited"] = b.visited
    except Exception as e:
        result.update(verdict="fail", error=True, reason=f"Runner error: {e}")
    result["duration"] = round(time.monotonic() - t0, 1)
    result["tokens"], result["cost"] = usage, llm.cost(usage, cfg["llm"])
    return result


HINT_SYSTEM = """You are a QA engineer investigating a newly-failing test. Given the failure
details and the code diff since the test last passed, name the most likely cause in one or
two sentences, citing files from the diff. If the diff doesn't plausibly explain the
failure, say exactly that."""


def _git(repo, *args):
    try:
        out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""  # git missing, repo is a URL, timeout — all mean "no git info"


def repo_commit(repo):
    return _git(repo, "rev-parse", "HEAD")


def add_root_cause(result, cfg):
    """Attach a suspected-cause note to a new failure by diffing since its last green commit."""
    diff = _git(cfg["target"]["repo"], "diff", f"{result['last_green']}..HEAD")
    if not diff:
        return
    u = {}
    hint = llm.tool_loop(
        HINT_SYSTEM,
        f"Test: {result['id']} — {result['title']}\nReason: {result['reason']}\n"
        f"Actual: {result.get('actual', '')}\nIssues detected: {result.get('evidence', [])}\n\n"
        f"Diff since last green:\n{diff[:30000]}",
        {}, cfg["llm"], max_steps=1, usage=u)
    if hint:
        result["suspect"] = hint.strip()
        for k, v in u.items():
            result["tokens"][k] = result["tokens"].get(k, 0) + v
        result["cost"] = llm.cost(result["tokens"], cfg["llm"])


SIGNOFF_SYSTEM = """You are a senior QA analyst writing a release sign-off after a test run.
Given this run's results (verdict, status vs history, severity) write a short markdown memo:
build health in a sentence, the notable failures and their risk, any flaky/known noise to
discount, and end with a bold **Recommendation: SHIP** or **Recommendation: DO NOT SHIP** and
one line of why. Be concise — a busy lead reads this in 20 seconds. No preamble."""


def signoff(results, cfg, usage=None):
    """One-call QA sign-off memo over the run's results. Returns markdown text."""
    rows = [{k: r.get(k) for k in ("id", "area", "verdict", "status", "severity", "reason")
             if r.get(k)} for r in results]
    return llm.tool_loop(
        SIGNOFF_SYSTEM,
        f"Target: {cfg['target']['url']}\nResults:\n{json.dumps(rows, indent=2)}",
        {}, cfg["llm"], max_steps=1, usage=usage) or ""


MAX_COOLOFF = 300  # a worker thread is blocked while it waits; don't hang a run on a silly header


def run_case_with_retry(case, cfg, run_dir):
    """Retry infrastructure failures (error=True: crashes, step-cap, rate limits) — never
    genuine test fails. Each attempt is a fresh run, so a retry that passes is returned as a
    pass: a rate-limited test that succeeds once the limit clears is simply green."""
    retries = cfg["run"]["retries"]
    for attempt in range(1, retries + 2):
        result = run_case(case, cfg, run_dir)
        result["attempts"] = attempt
        if not result.get("error") or attempt > retries:
            return result
        if result.get("environment"):
            # wait what the app actually asked for (Retry-After header, or the limit window
            # the planner read out of the code); only guess if neither told us anything
            wait = result.get("retry_after") or cfg["run"].get("rate_limit_backoff", 30) * 2 ** (attempt - 1)
            time.sleep(min(wait, MAX_COOLOFF))
        else:
            time.sleep(5 * attempt)  # ponytail: linear backoff for crashes/step-cap
