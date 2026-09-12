"""run_case with Browser and the LLM loop faked; the retry policy."""

from unittest.mock import patch

import pytest

from qwatch import planner, runner

CASE = {"id": "t1", "area": "auth", "title": "t", "steps": ["go"], "expected": "ok"}


class FakeBrowser:
    def __init__(self, *a, **kw):
        self.steps = [{"action": "goto", "args": "/", "result": "URL: /", "screenshot": None}]
        self.evidence = ["HTTP 500: GET /api/x"]
        self.visited = ["/", "/api/x"]
        self.version = "chromium fake"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def tools(self):
        return {}


@pytest.fixture
def browserless(monkeypatch):
    monkeypatch.setattr(runner, "Browser", FakeBrowser)


def test_pass_verdict_parsed(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop",
                        lambda *a, **kw: '{"verdict": "pass", "reason": "saw it"}')
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "pass" and r["reason"] == "saw it"
    assert r["steps"][0]["action"] == "goto"
    assert r["evidence"] == ["HTTP 500: GET /api/x"]
    assert r["browser"] == "chromium fake"
    assert "severity" not in r  # pass verdicts carry no bug fields
    assert "duration" in r and not r.get("error")


def test_fail_verdict_carries_severity_and_actual(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw:
                        '{"verdict": "fail", "reason": "500 on submit", '
                        '"severity": "blocker", "actual": "error page instead of receipt"}')
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "fail"
    assert r["severity"] == "blocker" and r["actual"] == "error page instead of receipt"


def test_malformed_verdict_is_restated_not_retried(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw: "Sure thing! verdict is pass")
    monkeypatch.setattr(runner.llm, "retry_json",
                        lambda bad, c, usage=None: '{"verdict":"pass","reason":"restated"}')
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "pass" and r["reason"] == "restated"
    assert not r.get("error")  # no longer burns three full re-runs on a parse failure


def test_repro_captured_on_failure(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw:
                        '{"verdict":"fail","reason":"r","severity":"major",'
                        '"repro":["Log in","Create a new chat session","Send any question"]}')
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["repro"] == ["Log in", "Create a new chat session", "Send any question"]


def test_rate_limited_result_is_environment_not_defect(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw:
                        '{"verdict":"fail","reason":"429 on every attempt",'
                        '"severity":"blocker","environment":true,"retry_after":60}')
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["environment"] and r["error"]  # retried like infra, never filed as a bug
    assert r["retry_after"] == 60  # cool-off taken from the app, not guessed
    assert "severity" not in r and "repro" not in r  # not a rated product defect


def test_auth_expired_result_is_environment_like_not_defect(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw:
                        '{"verdict":"fail","reason":"login page instead of dashboard",'
                        '"severity":"blocker","auth_expired":true}')
    cfg["browser"] = {"headless": True, "auth_state": ".qwatch/auth.json"}
    r = runner.run_case(dict(CASE), cfg, tmp_path)
    assert r["auth_expired"] and r["error"]  # not filed, not severity-rated
    assert "severity" not in r and "repro" not in r and "actual" not in r


def test_auth_state_passed_for_preauth_but_not_for_logged_out_cases(monkeypatch, cfg, tmp_path):
    seen = {}

    class CapturingBrowser(FakeBrowser):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            seen.update(kw)

    monkeypatch.setattr(runner, "Browser", CapturingBrowser)
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw: '{"verdict":"pass","reason":"ok"}')
    cfg["browser"] = {"headless": True, "auth_state": ".qwatch/auth.json", "init_script": "seed"}

    runner.run_case(dict(CASE), cfg, tmp_path)  # default preauth=True
    assert seen["storage_state"] == ".qwatch/auth.json" and seen["init_script"] == "seed"

    seen.clear()
    runner.run_case(dict(CASE, preauth=False), cfg, tmp_path)  # a login test
    assert seen["storage_state"] == "" and seen["init_script"] == ""  # clean, logged-out browser


def test_app_notes_injected_into_prompt(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.chdir(tmp_path)
    planner.NOTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    planner.NOTES_PATH.write_text("/api/mistakes is rate limited to 5/s", encoding="utf-8")
    seen = {}
    monkeypatch.setattr(runner.llm, "tool_loop", lambda system, user, *a, **kw:
                        seen.update(user=user) or '{"verdict":"pass","reason":"ok"}')
    runner.run_case(CASE, cfg, tmp_path)
    assert "rate limited to 5/s" in seen["user"]


def test_fail_without_severity_defaults_major(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop",
                        lambda *a, **kw: '{"verdict": "fail", "reason": "gone"}')
    assert runner.run_case(CASE, cfg, tmp_path)["severity"] == "major"


def test_step_cap_is_infra_failure(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw: None)
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "fail" and r["error"] and "Step cap" in r["reason"]


def test_browser_crash_is_runner_error(monkeypatch, cfg, tmp_path):
    def boom(*a, **kw):
        raise RuntimeError("no chromium")
    monkeypatch.setattr(runner, "Browser", boom)
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "fail" and r["error"] and "Runner error: no chromium" in r["reason"]


def test_steps_survive_loop_crash(browserless, monkeypatch, cfg, tmp_path):
    def die(*a, **kw):
        raise RuntimeError("api down")
    monkeypatch.setattr(runner.llm, "tool_loop", die)
    r = runner.run_case(CASE, cfg, tmp_path)
    assert r["verdict"] == "fail" and r["error"]
    assert r["steps"][0]["action"] == "goto"


# -- browser/viewport matrix --------------------------------------------------

def test_expand_matrix_single_combo_is_passthrough(cfg):
    out = runner.expand_matrix([{"id": "a", "area": "x"}, {"id": "b", "area": "y"}], cfg)
    assert [c["id"] for c in out] == ["a", "b"]  # ids stay bare -> history unchanged
    assert out[0]["_engine"] == "chromium" and out[0]["_viewport"] == "desktop"


def test_expand_matrix_fans_out_and_suffixes_ids(cfg):
    cfg["matrix"] = {"browsers": ["chromium", "firefox"], "viewports": ["desktop", "mobile"]}
    out = runner.expand_matrix([{"id": "a", "area": "x"}], cfg)
    assert {c["id"] for c in out} == {"a@chromium-desktop", "a@chromium-mobile",
                                      "a@firefox-desktop", "a@firefox-mobile"}
    assert {(c["_engine"], c["_viewport"]) for c in out} == {
        ("chromium", "desktop"), ("chromium", "mobile"),
        ("firefox", "desktop"), ("firefox", "mobile")}


# -- exploratory mode ---------------------------------------------------------

def test_explore_maps_findings_to_results(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw:
                        '[{"title": "Broken link", "severity": "minor", '
                        '"detail": "About page 404s", "url": "/about"}]')
    results = runner.explore(cfg, tmp_path)
    assert len(results) == 1
    r = results[0]
    assert r["id"] == "explore-1" and r["verdict"] == "fail" and r["severity"] == "minor"
    assert "About page 404s" in r["reason"]
    assert r["evidence"] == ["HTTP 500: GET /api/x"]  # carried from the browser session


def test_explore_clean_sweep_is_a_pass(browserless, monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(runner.llm, "tool_loop", lambda *a, **kw: "[]")
    results = runner.explore(cfg, tmp_path)
    assert len(results) == 1 and results[0]["verdict"] == "pass"
    assert results[0]["id"] == "explore-clean"


def test_explore_area_focuses_prompt(browserless, monkeypatch, cfg, tmp_path):
    seen = {}
    monkeypatch.setattr(runner.llm, "tool_loop",
                        lambda system, user, *a, **kw: seen.update(user=user) or "[]")
    runner.explore(cfg, tmp_path, area="checkout")
    assert "checkout" in seen["user"]


# -- sign-off memo ------------------------------------------------------------

def test_signoff_returns_memo(monkeypatch, cfg):
    seen = {}
    monkeypatch.setattr(runner.llm, "tool_loop",
                        lambda system, user, *a, **kw: seen.update(user=user) or "**Recommendation: SHIP**")
    memo = runner.signoff([{"id": "t1", "verdict": "pass", "status": "recovered"}], cfg)
    assert "SHIP" in memo and "recovered" in seen["user"]


# -- root-cause hints ---------------------------------------------------------

def test_add_root_cause_feeds_diff_and_merges_usage(monkeypatch, cfg):
    r = {"id": "t1", "title": "T", "reason": "broke", "last_green": "abc",
         "tokens": {"prompt": 1}, "cost": 0, "evidence": ["HTTP 500: POST /api/coupon"]}
    monkeypatch.setattr(runner, "_git", lambda repo, *a: "diff --git a/coupon.py b/coupon.py")
    seen = {}

    def fake_loop(system, user, tools, c, max_steps=None, usage=None):
        seen["user"] = user
        usage.update(prompt=10, completion=2)
        return "Coupon validation moved server-side in coupon.py."

    monkeypatch.setattr(runner.llm, "tool_loop", fake_loop)
    runner.add_root_cause(r, cfg)
    assert r["suspect"].startswith("Coupon validation")
    assert r["tokens"] == {"prompt": 11, "completion": 2}
    assert "diff --git" in seen["user"] and "HTTP 500" in seen["user"]


def test_root_cause_skipped_without_diff(monkeypatch, cfg):
    monkeypatch.setattr(runner, "_git", lambda *a: "")
    r = {"id": "t1", "title": "T", "reason": "broke", "last_green": "abc", "tokens": {}, "cost": 0}
    runner.add_root_cause(r, cfg)
    assert "suspect" not in r


def test_repo_commit_empty_for_non_git(tmp_path):
    assert runner.repo_commit(str(tmp_path)) == ""
    assert runner.repo_commit("https://github.com/o/r") == ""


# -- retry policy (migrated from the old test_queue.py self-check) -----------

def test_retry_clears_infra_errors(cfg):
    calls = []

    def flaky(case, c, run_dir):
        calls.append(1)
        if len(calls) < 3:
            return {"verdict": "fail", "error": True, "reason": "Runner error: boom"}
        return {"verdict": "pass", "reason": "ok"}

    with patch.object(runner, "run_case", flaky), patch("time.sleep"):
        r = runner.run_case_with_retry({}, cfg, None)
    assert r["verdict"] == "pass" and r["attempts"] == 3


def test_rate_limited_retry_that_passes_is_recorded_as_pass(cfg):
    calls = []

    def throttled_then_ok(case, c, run_dir):
        calls.append(1)
        if len(calls) == 1:
            return {"verdict": "fail", "error": True, "environment": True,
                    "retry_after": 60, "reason": "429"}
        return {"verdict": "pass", "reason": "worked once the limit cleared"}

    slept = []
    with patch.object(runner, "run_case", throttled_then_ok), patch("time.sleep", slept.append):
        r = runner.run_case_with_retry({}, cfg, None)
    assert r["verdict"] == "pass" and r["attempts"] == 2  # recovered run wins
    assert slept == [60]  # the app's own window, not a guess


def test_cooloff_falls_back_only_when_app_says_nothing(cfg):
    cfg["run"] = dict(cfg["run"], retries=2, rate_limit_backoff=10)
    slept = []
    with patch.object(runner, "run_case", lambda *a: {"verdict": "fail", "error": True,
                                                      "environment": True, "reason": "429"}), \
         patch("time.sleep", slept.append):
        runner.run_case_with_retry({}, cfg, None)
    assert slept == [10, 20]  # no Retry-After and no documented limit -> escalating guess


def test_cooloff_capped_so_a_bad_header_cannot_hang_the_run(cfg):
    slept = []
    with patch.object(runner, "run_case", lambda *a: {"verdict": "fail", "error": True,
                                                      "environment": True, "retry_after": 99999}), \
         patch("time.sleep", slept.append):
        runner.run_case_with_retry({}, cfg, None)
    assert slept == [runner.MAX_COOLOFF, runner.MAX_COOLOFF]


def test_crash_retry_keeps_short_backoff(cfg):
    slept = []
    with patch.object(runner, "run_case", lambda *a: {"verdict": "fail", "error": True,
                                                      "reason": "Runner error: boom"}), \
         patch("time.sleep", slept.append):
        runner.run_case_with_retry({}, cfg, None)
    assert slept == [5, 10]  # crashes clear fast; no need for a rate-limit cool-off


def test_genuine_failure_never_retried(cfg):
    calls = []

    def real_fail(case, c, run_dir):
        calls.append(1)
        return {"verdict": "fail", "reason": "button missing"}

    with patch.object(runner, "run_case", real_fail):
        r = runner.run_case_with_retry({}, cfg, None)
    assert r["verdict"] == "fail" and r["attempts"] == 1 and len(calls) == 1


def test_retries_exhaust_and_last_result_returned(cfg):
    calls = []

    def always_error(case, c, run_dir):
        calls.append(1)
        return {"verdict": "fail", "error": True, "reason": "Runner error: down"}

    with patch.object(runner, "run_case", always_error), patch("time.sleep"):
        r = runner.run_case_with_retry({}, cfg, None)
    assert r["verdict"] == "fail" and r["attempts"] == 3 and len(calls) == 3
