from qwatch_action import report
from qwatch_action.github_api import MARKER

PASS = {"id": "home", "title": "Home loads", "verdict": "pass"}
FAIL = {"id": "checkout", "title": "Checkout completes", "verdict": "fail", "severity": "blocker",
       "reason": "500 on submit", "expected": "order confirmation", "actual": "error page",
       "repro": ["Add an item", "Go to checkout", "Submit"], "evidence": ["HTTP 500: POST /api/order"],
       "status": "new failure"}
KNOWN_FAIL = {**FAIL, "id": "known-bug", "known": "filed #12"}


def test_format_comment_includes_marker_and_summary():
    body = report.format_comment({"results": [PASS, FAIL]}, "https://pr-1.example.com")
    assert body.startswith(MARKER)
    assert "1/2 passed" in body
    assert "checkout" in body and "blocker" in body and "error page" in body
    assert "Add an item" in body and "HTTP 500" in body


def test_format_comment_omits_known_failures_from_the_failure_list():
    body = report.format_comment({"results": [PASS, KNOWN_FAIL]}, "https://x")
    assert "known-bug" not in body
    assert "No new failures." in body


def test_format_comment_flags_auth_expired_distinctly():
    body = report.format_comment({"results": [FAIL], "auth_expired": True}, "https://x")
    assert "session appears to have expired" in body


def test_conclusion_success_when_no_failures():
    assert report.conclusion_for({"results": [PASS]}) == "success"


def test_conclusion_failure_when_a_new_failure_exists():
    assert report.conclusion_for({"results": [PASS, FAIL]}) == "failure"


def test_conclusion_ignores_known_failures():
    assert report.conclusion_for({"results": [PASS, KNOWN_FAIL]}) == "success"


def test_conclusion_neutral_when_auth_expired():
    assert report.conclusion_for({"results": [FAIL], "auth_expired": True}) == "neutral"


def test_conclusion_neutral_with_no_results():
    assert report.conclusion_for({"results": []}) == "neutral"
