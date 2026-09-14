"""execute_job's plan-reuse + live-log logic, with the engine subprocess faked (no real run).
The plan step goes through subprocess.run; the run step streams via subprocess.Popen."""

import json
import os
import threading
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from qwatch_cloud import db, security, worker


def _fake_plan(calls):
    """Stand in for `qwatch plan` (buffered subprocess.run): write the plan artifacts."""
    def run(cmd, cwd, env, **kw):
        calls.append(cmd[1])
        q = Path(cwd) / ".qwatch"
        q.mkdir(parents=True, exist_ok=True)
        (q / "testplan.json").write_text('[{"id":"gen","area":"auth"}]', encoding="utf-8")
        (q / "appnotes.md").write_text("notes", encoding="utf-8")
        return NS(returncode=0, stderr="")
    return run


class _FakePopen:
    """Stand in for `qwatch run` (streamed): emit two progress lines, write a results.json."""
    def __init__(self, calls):
        self._calls = calls

    def __call__(self, cmd, cwd, env, **kw):
        self._calls.append(cmd[1])
        rd = Path(cwd) / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[{"cost":0.02}]}', encoding="utf-8")
        self.stdout = iter(["[1/2] a: PASS\n", "[2/2] b: FAIL\n"])
        self.returncode = 1  # some tests failed — still a completed job
        return self

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass


def _fake_engine(monkeypatch):
    calls = []
    monkeypatch.setattr(worker.subprocess, "run", _fake_plan(calls))
    monkeypatch.setattr(worker.subprocess, "Popen", _FakePopen(calls))
    return calls


def test_stored_plan_is_reused_and_areas_and_ref_written(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com", enabled_areas="auth")
    db.save_plan(rid, '[{"id":"stored","area":"auth"}]', notes_md="stored notes")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid, commit_sha="c0ffee")

    calls = _fake_engine(monkeypatch)
    worker.execute_job(jid)

    assert calls == ["run"]  # stored plan reused — no `plan` call
    workdir = worker.config.storage_root() / tid / rid  # per-repo, not per-job (§IMPL-2 2A)
    assert (workdir / ".qwatch" / "testplan.json").read_text(encoding="utf-8") == '[{"id":"stored","area":"auth"}]'
    cfg = tomllib.loads((workdir / "qwatch.toml").read_text(encoding="utf-8"))
    assert cfg["plan"]["areas"] == ["auth"] and cfg["target"]["ref"] == "c0ffee"
    job = db.get_job(jid)
    assert job["status"] == "done" and job["cost"] == 0.02


def test_first_run_plans_then_persists_for_reuse(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    calls = _fake_engine(monkeypatch)
    worker.execute_job(jid)

    assert calls == ["plan", "run"]
    p = db.get_plan(rid)
    assert p and "gen" in p["plan_json"] and p["notes_md"] == "notes"


def test_run_output_streams_to_job_log(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    _fake_engine(monkeypatch)
    worker.execute_job(jid)

    log = db.get_job(jid)["log"]
    assert "[1/2] a: PASS" in log and "[2/2] b: FAIL" in log  # live progress captured


def test_configured_channels_flow_into_config_and_env(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "o/site", "https://x.example.com")
    db.create_channel(tid, "telegram", json.dumps({"chat_id": "555"}), security.encrypt("bot-secret"))
    jid = db.create_job(tid, "o/site", "https://x.example.com", repo_id=rid)

    monkeypatch.setattr(worker.subprocess, "run", _fake_plan([]))  # plan step
    captured = {}

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        captured["env"] = env
        rd = Path(workdir) / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[]}', encoding="utf-8")
        return 0, "ok"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    worker.execute_job(jid)

    cfg = tomllib.loads((worker.config.storage_root() / tid / rid / "qwatch.toml").read_text(encoding="utf-8"))
    assert "telegram" in cfg["report"]["channels"]           # channel enabled for the run
    assert cfg["notify"]["telegram"]["chat_id"] == "555"     # non-secret config in the toml
    assert captured["env"]["TELEGRAM_BOT_TOKEN"] == "bot-secret"  # secret only in the env


# -- §IMPL-2 2A: per-repo workdir, memory, locking, retention -----------------

def test_workdir_is_per_repo_so_history_persists_across_runs(monkeypatch):
    """The whole point of 2A: two runs of the same repo must land in the same directory, or
    .qwatch/history.json a real engine run wrote is wiped out by the next job."""
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid1 = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)
    jid2 = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        # stand in for what a real `qwatch run` does to history.json: read, append, write back
        hist_path = Path(workdir) / ".qwatch" / "history.json"
        hist = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else {}
        hist.setdefault("t1", []).append({"run": jid_, "verdict": "fail", "commit": ""})
        hist_path.write_text(json.dumps(hist), encoding="utf-8")
        rd = Path(workdir) / ".qwatch" / "runs" / jid_
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[{"cost":0.0}]}', encoding="utf-8")
        return 1, "fail"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    worker.execute_job(jid1)
    worker.execute_job(jid2)

    workdir = worker.config.storage_root() / tid / rid
    hist = json.loads((workdir / ".qwatch" / "history.json").read_text(encoding="utf-8"))
    assert len(hist["t1"]) == 2  # both runs landed in the SAME history file — no amnesia


def test_adhoc_run_without_repo_id_stays_per_job(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    jid = db.create_job(tid, "owner/site", "https://x.example.com")  # no repo_id
    calls = _fake_engine(monkeypatch)
    worker.execute_job(jid)
    assert calls == ["plan", "run"]
    assert (worker.config.storage_root() / tid / jid / "qwatch.toml").exists()


def test_same_repo_runs_are_serialized_by_the_workdir_lock(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid1 = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)
    jid2 = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    active, max_seen, guard = [], [], threading.Lock()

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        with guard:
            active.append(jid_)
            max_seen.append(len(active))
        time.sleep(0.05)
        rd = Path(workdir) / ".qwatch" / "runs" / jid_
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[]}', encoding="utf-8")
        with guard:
            active.remove(jid_)
        return 0, "ok"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    t1 = threading.Thread(target=worker.execute_job, args=(jid1,))
    t2 = threading.Thread(target=worker.execute_job, args=(jid2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert max(max_seen) == 1  # never overlapped despite running on two threads


def test_sweep_runs_keeps_last_n_and_preserves_referenced_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "RUN_RETENTION", 3)
    runs_dir = tmp_path / ".qwatch" / "runs"
    for i in range(5):
        (runs_dir / f"run-{i}").mkdir(parents=True)
    tid = db.create_tenant("acme", "h")
    jid = db.create_job(tid, "o/r", "https://x.example.com")
    db.update_job(jid, run_dir=str(runs_dir / "run-0"))  # an old report link — must survive

    worker._sweep_runs(tmp_path)

    remaining = {p.name for p in runs_dir.iterdir()}
    assert remaining == {"run-0", "run-2", "run-3", "run-4"}


def test_sweep_runs_noop_when_under_the_limit(tmp_path):
    runs_dir = tmp_path / ".qwatch" / "runs"
    (runs_dir / "run-0").mkdir(parents=True)
    worker._sweep_runs(tmp_path)
    assert (runs_dir / "run-0").exists()


# -- §IMPL-2 2B: per-repo auth state ------------------------------------------

def test_execute_job_writes_and_cleans_up_auth_state(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.update_repo(rid, auth_state_enc=security.encrypt('{"cookies":[]}'), init_script="x=1")
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    seen = {}

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        auth_path = Path(workdir) / ".qwatch" / "auth.json"
        seen["existed_during_run"] = auth_path.exists()
        seen["content"] = auth_path.read_text(encoding="utf-8") if auth_path.exists() else None
        seen["mode"] = auth_path.stat().st_mode & 0o777 if auth_path.exists() else None
        rd = Path(workdir) / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[]}', encoding="utf-8")
        return 0, "ok"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    worker.execute_job(jid)

    assert seen["existed_during_run"] and seen["content"] == '{"cookies":[]}'
    if os.name != "nt":
        assert seen["mode"] == 0o600  # POSIX only: chmod is a no-op on Windows
    workdir = worker.config.storage_root() / tid / rid
    assert not (workdir / ".qwatch" / "auth.json").exists()  # deleted after the run
    cfg = tomllib.loads((workdir / "qwatch.toml").read_text(encoding="utf-8"))
    assert cfg["browser"]["auth_state"] == ".qwatch/auth.json"
    assert cfg["browser"]["init_script"] == "x=1"


def test_no_auth_state_file_when_repo_has_none_configured(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        assert not (Path(workdir) / ".qwatch" / "auth.json").exists()
        rd = Path(workdir) / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text('{"results":[]}', encoding="utf-8")
        return 0, "ok"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    worker.execute_job(jid)
    cfg = tomllib.loads(
        (worker.config.storage_root() / tid / rid / "qwatch.toml").read_text(encoding="utf-8"))
    assert cfg["browser"]["auth_state"] == "" and cfg["browser"]["init_script"] == ""


def test_auth_state_cleaned_up_even_if_the_run_step_raises(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.update_repo(rid, auth_state_enc=security.encrypt('{"cookies":[]}'))
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    def boom(*a, **kw):
        raise RuntimeError("engine crashed")

    monkeypatch.setattr(worker, "_run_streaming", boom)
    with pytest.raises(RuntimeError):
        worker.execute_job(jid)

    workdir = worker.config.storage_root() / tid / rid
    assert not (workdir / ".qwatch" / "auth.json").exists()


def test_execute_job_marks_auth_expired_status(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.save_plan(rid, '[{"id":"t1","area":"auth"}]')
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    def fake_stream(jid_, args, workdir, env, timeout, tenant_id=None):
        rd = Path(workdir) / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "results.json").write_text(
            '{"results":[{"cost":0.01}],"auth_expired":true}', encoding="utf-8")
        return 3, "stopped"

    monkeypatch.setattr(worker, "_run_streaming", fake_stream)
    worker.execute_job(jid)
    job = db.get_job(jid)
    assert job["status"] == "auth_expired"
    assert "expired" in job["error"].lower()


# -- §IMPL-5 5.7: single source of classification -----------------------------

def test_cases_from_results_reads_classification_verbatim_never_recomputes(tmp_path):
    """The dashboard's per-case status is a projection of the engine's own `status` field into
    a 3-state badge (pass/fail/flaky) — it must never independently derive new-failure/
    still-failing/recovered logic. 'flaky' passes through exactly because the engine said so,
    not because worker.py re-ran history.classify()."""
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"results": [
        {"id": "a", "verdict": "fail", "status": "still failing (3 runs)"},
        {"id": "b", "verdict": "fail", "status": "flaky"},
        {"id": "c", "verdict": "pass", "status": "recovered"},
        {"id": "d", "verdict": "fail"},  # no status at all — still resolves from verdict alone
    ]}), encoding="utf-8")
    cases = worker._cases_from_results(path)
    by_id = {c["id"]: c["status"] for c in cases}
    assert by_id == {"a": "fail", "b": "flaky", "c": "pass", "d": "fail"}


def test_cloud_package_has_no_classification_logic_of_its_own():
    """Static guard: no module under cloud/qwatch_cloud/ should define its own flake/regression
    classifier — that logic belongs to the engine's committed history.json (docs/IMPL-2 2A/2C),
    and the lens renders it, never recomputes it."""
    src_dir = Path(worker.__file__).parent
    for py_file in src_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "def classify(" not in text, f"classification logic found in {py_file.name}"
