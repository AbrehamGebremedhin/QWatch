"""Execute test cases: one agentic browser session per case. Plus post-run analysis
(root-cause hints) that needs the same LLM + target-repo access."""

import json
import subprocess
import time

from . import llm
from .browser import Browser

RUN_SYSTEM = """You are a QA engineer executing one test case against a live website using browser tools.
The page is given to you as an accessibility tree (roles + accessible names). You cannot see pixels.

Execute the steps, verifying as you go. If an element is missing, take one snapshot to re-check,
then judge. Be decisive — do not wander off the test case.

Console errors, page errors, and failed network requests appear in snapshots under
ISSUES DETECTED. Weigh them in your verdict and cite them in the reason when relevant —
a page can look correct while a request behind it failed.

When done, reply (no tool call) with ONLY JSON:
{"verdict": "pass" | "fail", "reason": "one or two sentences citing what you observed",
 "severity": "blocker" | "major" | "minor" | "cosmetic",
 "actual": "what actually happened, contrasted with the expected outcome"}
severity and actual are for failures only — severity rates user impact: blocker = core flow
unusable, major = feature broken, minor = wrong but usable, cosmetic = visual/text only."""


def run_case(case, cfg, run_dir):
    shots = run_dir / "shots" / case["id"]
    shots.mkdir(parents=True, exist_ok=True)
    user = (f"Site base URL: {cfg['target']['url']}\n\nTest case:\n{json.dumps(case, indent=2)}\n\n"
            "Execute it now, starting with goto.")
    # cases with "preauth": false get a clean, logged-out browser
    init_script = cfg["browser"].get("init_script", "") if case.get("preauth", True) else ""
    if init_script:
        user += "\nNote: the browser session is pre-authenticated — treat any 'log in' step as already satisfied."
    result = dict(case, steps=[])
    usage = {}
    t0 = time.monotonic()
    try:
        with Browser(cfg["target"]["url"], shots, headless=cfg["browser"]["headless"],
                     init_script=init_script) as b:
            try:
                reply = llm.tool_loop(RUN_SYSTEM, user, b.tools(), cfg["llm"], usage=usage)
                if reply is None:
                    result.update(verdict="fail", error=True,
                                  reason=f"Step cap ({cfg['llm']['max_steps']}) hit — test never concluded.")
                else:
                    verdict = llm.parse_json_reply(reply)
                    result["verdict"] = verdict.get("verdict", "fail")
                    result["reason"] = verdict.get("reason", str(verdict))
                    if result["verdict"] != "pass":
                        result["severity"] = verdict.get("severity", "major")
                        result["actual"] = verdict.get("actual", "")
            finally:
                result["steps"] = b.steps
                result["evidence"] = b.evidence
                result["browser"] = b.version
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


def run_case_with_retry(case, cfg, run_dir):
    """Retry infrastructure failures (error=True: crashes, step-cap) — never genuine test fails."""
    retries = cfg["run"]["retries"]
    for attempt in range(1, retries + 2):
        result = run_case(case, cfg, run_dir)
        result["attempts"] = attempt
        if not result.get("error") or attempt > retries:
            return result
        time.sleep(5 * attempt)  # ponytail: linear backoff, enough for LLM rate limits
