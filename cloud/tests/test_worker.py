"""execute_job's plan-reuse + live-log logic, with the engine subprocess faked (no real run).
The plan step goes through subprocess.run; the run step streams via subprocess.Popen."""

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace as NS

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
    workdir = worker.config.storage_root() / tid / jid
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

    cfg = tomllib.loads((worker.config.storage_root() / tid / jid / "qwatch.toml").read_text(encoding="utf-8"))
    assert "telegram" in cfg["report"]["channels"]           # channel enabled for the run
    assert cfg["notify"]["telegram"]["chat_id"] == "555"     # non-secret config in the toml
    assert captured["env"]["TELEGRAM_BOT_TOKEN"] == "bot-secret"  # secret only in the env
