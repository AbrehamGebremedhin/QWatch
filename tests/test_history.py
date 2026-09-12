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


def test_record_produces_a_minimal_diff_for_an_unrelated_test(tmp_path, monkeypatch):
    """§IMPL-5 5.5 — history.json is committed and rewritten every run; an unrelated test's
    entries must not shift or reformat just because another test changed, or every commit gets a
    noisy diff. Dict insertion order (preserved by json.load/dump) is what keeps this stable —
    this test locks that behavior in."""
    monkeypatch.chdir(tmp_path)
    history.record([{"id": "a", "verdict": "pass", "duration": 1.0, "cost": 0.01},
                    {"id": "b", "verdict": "pass", "duration": 1.0, "cost": 0.01}], "run1", commit="c1")
    before = history.HISTORY_PATH.read_text(encoding="utf-8")
    history.record([{"id": "b", "verdict": "fail", "duration": 1.0, "cost": 0.01}], "run2", commit="c2")
    after = history.HISTORY_PATH.read_text(encoding="utf-8")
    # "a"'s block is byte-identical: it appears verbatim, unmoved, in the new file
    a_block = before.split('"b"')[0]
    assert a_block in after


def test_record_truncation_diff_only_touches_the_boundary_entries(tmp_path, monkeypatch):
    """A test at the KEEP cap drops its oldest entry and appends a new one — the diff must show
    exactly that boundary change, not every entry reformatted because the list shifted."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(history, "KEEP", 5)
    for i in range(5):
        history.record([{"id": "a", "verdict": "pass", "duration": 1.0, "cost": 0.01}],
                       f"run{i}", commit=f"c{i}")
    before = history.HISTORY_PATH.read_text(encoding="utf-8")
    history.record([{"id": "a", "verdict": "fail", "duration": 1.0, "cost": 0.01}], "run5", commit="c5")
    after = history.HISTORY_PATH.read_text(encoding="utf-8")
    import difflib
    diff = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm=""))
    removed = [l for l in diff if l.startswith("-") and not l.startswith("---")]
    added = [l for l in diff if l.startswith("+") and not l.startswith("+++")]
    assert any("run0" in l for l in removed)   # oldest entry dropped
    assert any("run5" in l for l in added)     # newest entry appended
    assert not any("run1" in l or "run2" in l or "run3" in l or "run4" in l
                  for l in removed + added)    # untouched entries never appear as a change


def test_record_writes_a_version_marker_excluded_from_last_failing(tmp_path, monkeypatch):
    """§IMPL-5 5.8 — history.json is a public artifact format once the engine is published; a
    version field lets a future incompatible change be migrated instead of guessed at."""
    monkeypatch.chdir(tmp_path)
    history.record([{"id": "a", "verdict": "fail", "duration": 1.0, "cost": 0.01}], "run1")
    data = history.load()
    assert data[history.VERSION_KEY] == history.VERSION
    assert history.last_failing() == {"a"}  # the version marker is never mistaken for a test id


def test_known_issues_ledger(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert history.known_issues() == {}
    history.KNOWN_PATH.parent.mkdir(parents=True)
    history.KNOWN_PATH.write_text(json.dumps([{"id": "checkout", "note": "filed #123"}, {"id": "bare"}]))
    assert history.known_issues() == {"checkout": "filed #123", "bare": ""}
