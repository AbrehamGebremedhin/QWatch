"""Execute test cases: one agentic browser session per case."""

import json
import time

from . import llm
from .browser import Browser

RUN_SYSTEM = """You are a QA engineer executing one test case against a live website using browser tools.
The page is given to you as an accessibility tree (roles + accessible names). You cannot see pixels.

Execute the steps, verifying as you go. If an element is missing, take one snapshot to re-check,
then judge. Be decisive — do not wander off the test case.

When done, reply (no tool call) with ONLY JSON:
{"verdict": "pass" | "fail", "reason": "one or two sentences citing what you observed"}"""


def run_case(case, cfg, run_dir):
    shots = run_dir / "shots" / case["id"]
    shots.mkdir(parents=True, exist_ok=True)
    user = (f"Site base URL: {cfg['target']['url']}\n\nTest case:\n{json.dumps(case, indent=2)}\n\n"
            "Execute it now, starting with goto.")
    result = dict(case, steps=[])
    t0 = time.monotonic()
    try:
        with Browser(cfg["target"]["url"], shots, headless=cfg["browser"]["headless"]) as b:
            try:
                reply = llm.tool_loop(RUN_SYSTEM, user, b.tools(), cfg["llm"])
                if reply is None:
                    result.update(verdict="fail", reason=f"Step cap ({cfg['llm']['max_steps']}) hit — test never concluded.")
                else:
                    verdict = llm.parse_json_reply(reply)
                    result["verdict"] = verdict.get("verdict", "fail")
                    result["reason"] = verdict.get("reason", str(verdict))
            finally:
                result["steps"] = b.steps
    except Exception as e:
        result.update(verdict="fail", reason=f"Runner error: {e}")
    result["duration"] = round(time.monotonic() - t0, 1)
    return result
