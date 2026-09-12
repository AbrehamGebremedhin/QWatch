"""Auto-filed GitHub issues on ingestion (§IMPL-3 stage 3) — dedupe, body formatting, never raises."""

import json

from qwatch_cloud import issues


class _Resp:
    def __init__(self, data=b""):
        self._d = data

    def __enter__(self):
        return self

    def __exit__(self, *e):
        return False

    def read(self):
        return self._d


NEW_FAILURE = {"id": "checkout-works", "title": "Checkout completes", "reason": "500 on submit",
              "expected": "order confirmation", "actual": "error page", "severity": "blocker",
              "repro": ["Add an item", "Checkout"], "evidence": ["HTTP 500: POST /api/order"]}


def test_files_a_new_failure_and_dedupes_by_title(monkeypatch):
    monkeypatch.setattr(issues, "_open_issue_titles", lambda repo, token: set())
    posted = []

    def fake_urlopen(req, timeout=None):
        posted.append(json.loads(req.data))
        return _Resp(b'{"number": 42}')

    monkeypatch.setattr(issues.urllib.request, "urlopen", fake_urlopen)
    issues.file_new_failures("999", "o/r", [NEW_FAILURE], token_fn=lambda iid: "ghs_tok")
    assert len(posted) == 1
    assert posted[0]["title"] == "[QWatch] checkout-works: Checkout completes"
    assert posted[0]["labels"] == ["qwatch"]
    assert "blocker" in posted[0]["body"] and issues.MARKER in posted[0]["body"]


def test_skips_a_failure_already_filed(monkeypatch):
    monkeypatch.setattr(issues, "_open_issue_titles",
                        lambda repo, token: {"[QWatch] checkout-works: Checkout completes"})
    posted = []
    monkeypatch.setattr(issues.urllib.request, "urlopen",
                        lambda req, timeout=None: posted.append(1) or _Resp(b"{}"))
    issues.file_new_failures("999", "o/r", [NEW_FAILURE], token_fn=lambda iid: "ghs_tok")
    assert posted == []


def test_noop_without_new_failures_or_installation():
    issues.file_new_failures("999", "o/r", [], token_fn=lambda iid: 1 / 0)  # never called
    issues.file_new_failures(None, "o/r", [NEW_FAILURE], token_fn=lambda iid: 1 / 0)  # never called


def test_survives_search_failure(monkeypatch, capsys):
    def boom(repo, token):
        raise OSError("403")

    monkeypatch.setattr(issues, "_open_issue_titles", boom)
    issues.file_new_failures("999", "o/r", [NEW_FAILURE], token_fn=lambda iid: "ghs_tok")
    assert "could not read existing issues" in capsys.readouterr().out


def test_survives_a_post_failure_for_one_case_and_continues(monkeypatch, capsys):
    monkeypatch.setattr(issues, "_open_issue_titles", lambda repo, token: set())
    second = {**NEW_FAILURE, "id": "second-case"}

    def flaky_urlopen(req, timeout=None):
        if "checkout-works" in req.data.decode():
            raise OSError("rate limited")
        return _Resp(b'{"number": 7}')

    monkeypatch.setattr(issues.urllib.request, "urlopen", flaky_urlopen)
    issues.file_new_failures("999", "o/r", [NEW_FAILURE, second], token_fn=lambda iid: "ghs_tok")
    out = capsys.readouterr().out
    assert "checkout-works failed" in out and "filed #7 for second-case" in out
