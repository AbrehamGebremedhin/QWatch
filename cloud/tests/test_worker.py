"""execute_job's plan-reuse logic, with the engine subprocess faked (no real browser run)."""

import tomllib
from pathlib import Path
from types import SimpleNamespace as NS

from qwatch_cloud import db, worker


def _fake_engine(calls):
    """Stand in for `qwatch plan`/`qwatch run`: record the subcommand, write the artifacts
    each step would produce so _collect and plan-persist have something to read."""
    def run(cmd, cwd, env, **kw):
        sub = cmd[1]
        calls.append(sub)
        q = Path(cwd) / ".qwatch"
        if sub == "plan":
            q.mkdir(parents=True, exist_ok=True)
            (q / "testplan.json").write_text('[{"id":"gen","area":"auth"}]', encoding="utf-8")
            (q / "appnotes.md").write_text("notes", encoding="utf-8")
        else:  # run
            rd = q / "runs" / "20260101-000000"
            rd.mkdir(parents=True, exist_ok=True)
            (rd / "results.json").write_text('{"results":[{"cost":0.02}]}', encoding="utf-8")
        return NS(returncode=0, stderr="")
    return run


def test_stored_plan_is_reused_and_areas_and_ref_written(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com", enabled_areas="auth")
    db.save_plan(rid, '[{"id":"stored","area":"auth"}]', notes_md="stored notes")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid, commit_sha="c0ffee")

    calls = []
    monkeypatch.setattr(worker.subprocess, "run", _fake_engine(calls))
    worker.execute_job(jid)

    assert calls == ["run"]  # stored plan reused — no `plan` LLM call
    workdir = worker.config.storage_root() / tid / jid
    assert (workdir / ".qwatch" / "testplan.json").read_text(encoding="utf-8") == '[{"id":"stored","area":"auth"}]'
    cfg = tomllib.loads((workdir / "qwatch.toml").read_text(encoding="utf-8"))
    assert cfg["plan"]["areas"] == ["auth"]      # per-repo area toggle flows to the engine
    assert cfg["target"]["ref"] == "c0ffee"      # commit-pinned run
    assert db.get_job(jid)["status"] == "done" and db.get_job(jid)["cost"] == 0.02


def test_first_run_plans_then_persists_for_reuse(monkeypatch):
    tid = db.create_tenant("acme", "h", tier="pro")
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid)

    calls = []
    monkeypatch.setattr(worker.subprocess, "run", _fake_engine(calls))
    worker.execute_job(jid)

    assert calls == ["plan", "run"]  # no stored plan yet → plan, then run
    p = db.get_plan(rid)
    assert p and "gen" in p["plan_json"] and p["notes_md"] == "notes"  # persisted for next time
