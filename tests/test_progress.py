"""The progress file is what the dashboard's verdict stream reads mid-run — so what matters is
that it always holds the FULL planned set with a denominator, never just what has finished."""

import json

from qwatch import progress


CASES = [{"id": "login-works", "area": "auth", "title": "A user can sign in"},
         {"id": "coupon-applies", "area": "checkout", "title": "A coupon reduces the total"},
         {"id": "settings-save", "area": "account", "title": "Preferences survive a refresh"}]


def read(run_dir):
    return json.loads((run_dir / progress.FILENAME).read_text(encoding="utf-8"))["cases"]


def test_the_full_planned_set_is_queued_before_anything_runs(tmp_path):
    progress.Progress(tmp_path, CASES)
    cases = read(tmp_path)
    assert [c["id"] for c in cases] == [c["id"] for c in CASES]
    assert {c["status"] for c in cases} == {"queued"}
    assert cases[0]["title"] and cases[0]["area"]  # the stream renders these, not just ids


def test_statuses_mutate_in_place_so_the_denominator_survives(tmp_path):
    p = progress.Progress(tmp_path, CASES)
    p.start("login-works")
    running = read(tmp_path)
    assert len(running) == 3                       # still three rows, not one
    assert running[0]["status"] == "running"
    assert running[1]["status"] == "queued"        # queued rows are the point of this file

    p.resolve({"id": "login-works", "verdict": "pass", "duration": 1.25, "status": ""})
    done = read(tmp_path)
    assert len(done) == 3
    assert done[0]["status"] == "pass" and done[0]["duration_ms"] == 1250


def test_a_flaky_history_verdict_is_not_reported_as_a_plain_fail(tmp_path):
    p = progress.Progress(tmp_path, CASES)
    p.resolve({"id": "coupon-applies", "verdict": "fail", "duration": 3.4, "status": "flaky"})
    p.resolve({"id": "settings-save", "verdict": "fail", "duration": 0.9,
               "status": "new failure", "severity": "major", "reason": "no toast appeared"})
    cases = {c["id"]: c for c in read(tmp_path)}
    assert cases["coupon-applies"]["status"] == "flaky"
    assert cases["settings-save"]["status"] == "fail"
    assert cases["settings-save"]["severity"] == "major"
    assert cases["settings-save"]["reason"] == "no toast appeared"


def test_cost_cap_skips_are_recorded_as_skipped_not_left_queued(tmp_path):
    p = progress.Progress(tmp_path, CASES)
    p.resolve({"id": "login-works", "verdict": "pass", "duration": 1.0, "status": ""})
    p.skip(["coupon-applies", "settings-save"])
    cases = {c["id"]: c["status"] for c in read(tmp_path)}
    assert cases == {"login-works": "pass", "coupon-applies": "skip", "settings-save": "skip"}


def test_an_unknown_case_id_is_ignored_rather_than_added(tmp_path):
    p = progress.Progress(tmp_path, CASES)
    p.start("never-planned")
    assert len(read(tmp_path)) == 3


def test_every_write_leaves_a_complete_document_behind(tmp_path):
    """The reader polls this file constantly; a partial write would be a parse error mid-run."""
    p = progress.Progress(tmp_path, CASES)
    for i in range(20):
        p.start(CASES[i % 3]["id"])
        json.loads((tmp_path / progress.FILENAME).read_text(encoding="utf-8"))
    assert not list(tmp_path.glob("*.tmp"))  # no temp files left lying in the run dir
