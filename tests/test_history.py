"""Classification matrix, history persistence, known-issues ledger."""

import json

import pytest

from qwatch import history


def _past(*verdicts):
    return [{"run": str(i), "verdict": v, "commit": f"c{i}"} for i, v in enumerate(verdicts)]


@pytest.mark.parametrize("verdict,error,past,expected", [
    ("pass", False, [], ""),
    ("fail", False, [], "new failure"),
    ("fail", True, _past("pass"), "infra"),
    ("fail", False, _past("pass", "pass"), "new failure"),
    ("fail", False, _past("pass", "fail"), "still failing (2 runs)"),
    ("fail", False, _past("fail", "fail", "fail"), "still failing (4 runs)"),
    ("pass", False, _past("fail"), "recovered"),
    ("pass", False, _past("pass"), ""),
    ("fail", False, _past("pass", "fail", "pass", "fail"), "flaky"),
    ("pass", False, _past("pass", "fail", "fail"), "recovered"),  # break-and-recover is not flaky
])
def test_classify(verdict, error, past, expected):
    assert history.classify(verdict, error, past) == expected


def test_classify_ignores_infra_entries():
    past = _past("pass") + [{"run": "1", "verdict": "fail", "error": True, "commit": "c1"}]
    assert history.classify("fail", False, past) == "new failure"


def test_record_roundtrip_and_cap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(history, "KEEP", 2)
    for i, verdict in enumerate(["pass", "fail", "fail"]):
        history.record([{"id": "t1", "verdict": verdict, "duration": 1.0, "cost": 0.01}],
                       f"run{i}", commit=f"c{i}")
    entries = history.load()["t1"]
    assert [e["run"] for e in entries] == ["run1", "run2"]  # capped at KEEP
    assert entries[-1] == {"run": "run2", "verdict": "fail", "duration": 1.0,
                           "cost": 0.01, "commit": "c2"}


def test_last_green_and_last_failing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert history.last_green(_past("pass", "fail")) == "c0"
    assert history.last_green(_past("fail")) == ""
    history.record([{"id": "a", "verdict": "pass"}, {"id": "b", "verdict": "fail"}], "r1")
    assert history.last_failing() == {"b"}


def test_known_issues_ledger(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert history.known_issues() == {}
    history.KNOWN_PATH.parent.mkdir(parents=True)
    history.KNOWN_PATH.write_text(json.dumps([{"id": "checkout", "note": "filed #123"}, {"id": "bare"}]))
    assert history.known_issues() == {"checkout": "filed #123", "bare": ""}
