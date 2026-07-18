"""Self-check for retry logic — no browser or API key needed. Run: uv run python test_queue.py"""

from unittest.mock import patch

from qwatch import runner

CFG = {"run": {"retries": 2}}


def demo():
    # infra errors are retried until they clear
    calls = []

    def flaky(case, cfg, run_dir):
        calls.append(1)
        if len(calls) < 3:
            return {"verdict": "fail", "error": True, "reason": "Runner error: boom"}
        return {"verdict": "pass", "reason": "ok"}

    with patch.object(runner, "run_case", flaky), patch("time.sleep"):
        r = runner.run_case_with_retry({}, CFG, None)
    assert r["verdict"] == "pass" and r["attempts"] == 3, r

    # a genuine test failure is never retried
    calls.clear()

    def real_fail(case, cfg, run_dir):
        calls.append(1)
        return {"verdict": "fail", "reason": "button missing"}

    with patch.object(runner, "run_case", real_fail):
        r = runner.run_case_with_retry({}, CFG, None)
    assert r["verdict"] == "fail" and r["attempts"] == 1 and len(calls) == 1, r

    # retries exhaust, last result comes back
    calls.clear()

    def always_error(case, cfg, run_dir):
        calls.append(1)
        return {"verdict": "fail", "error": True, "reason": "Runner error: down"}

    with patch.object(runner, "run_case", always_error), patch("time.sleep"):
        r = runner.run_case_with_retry({}, CFG, None)
    assert r["verdict"] == "fail" and r["attempts"] == 3 and len(calls) == 3, r
    print("all checks passed")


if __name__ == "__main__":
    demo()
