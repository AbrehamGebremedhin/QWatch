"""Local runner agent: config serialization, repo-path resolution, and one full job cycle
with the engine subprocess and the upload faked."""

import io
import tomllib
import zipfile
from types import SimpleNamespace as NS

from qwatch import agent


def test_to_toml_round_trips():
    cfg = {"target": {"repo": "C:\\proj", "url": "http://localhost:3000"},
           "plan": {"max_cases": 0, "areas": ["auth", "shop"]},
           "browser": {"headless": True}}
    parsed = tomllib.loads(agent._to_toml(cfg))
    assert parsed["target"]["repo"] == "C:\\proj"
    assert parsed["plan"]["areas"] == ["auth", "shop"] and parsed["browser"]["headless"] is True


def test_resolve_path_prefers_map_then_default():
    assert agent._resolve_path("o/site", {"o/site": "/code/site"}, "/default") == "/code/site"
    assert agent._resolve_path("o/other", {"o/site": "/code/site"}, "/default") == "/default"


def _fake_run(calls, seen_env=None):
    def run(workdir, *args, env=None):
        calls.append(args[0])
        if seen_env is not None:
            seen_env.update(env or {})
        q = workdir / ".qwatch"
        if args[0] == "plan":
            (q / "testplan.json").write_text("[]", encoding="utf-8")
            return NS(returncode=0, stdout="planned", stderr="")
        rd = q / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text('{"results":[{"cost":0.02}]}', encoding="utf-8")
        return NS(returncode=1, stdout="[1/1] a: FAIL", stderr="")  # rc 1 = some tests failed, still done
    return run


def test_process_job_plans_runs_and_uploads(monkeypatch):
    calls, uploaded = [], {}
    monkeypatch.setattr(agent, "_run", _fake_run(calls))
    monkeypatch.setattr(agent, "_upload",
                        lambda server, token, jid, zb, error="": uploaded.update(jid=jid, zb=zb, error=error))
    job = {"id": "j1", "full_name": "o/site", "url": "http://localhost:3000",
           "config": {"target": {}, "plan": {"max_cases": 0}}, "plan": None, "notes": ""}

    agent.process_job(job, "http://cloud", "tok", {}, "/code/site")

    assert calls == ["plan", "run"]  # no stored plan → plan then run
    assert uploaded["error"] == "" and uploaded["jid"] == "j1"
    names = zipfile.ZipFile(io.BytesIO(uploaded["zb"])).namelist()
    assert ".qwatch/agent.log" in names
    assert any(n.endswith("results.json") for n in names)


def test_process_job_reuses_stored_plan(monkeypatch):
    calls, uploaded = [], {}
    monkeypatch.setattr(agent, "_run", _fake_run(calls))
    monkeypatch.setattr(agent, "_upload",
                        lambda *a, error="", **k: uploaded.update(error=error))
    job = {"id": "j2", "full_name": "o/site", "url": "http://localhost:3000",
           "config": {"target": {}, "plan": {}}, "plan": '[{"id":"a","area":"auth"}]', "notes": "n"}

    agent.process_job(job, "http://cloud", "tok", {}, "/code/site")
    assert calls == ["run"]  # stored plan reused — no plan call


def test_process_job_passes_channel_secrets_into_env(monkeypatch):
    seen_env = {}
    monkeypatch.setattr(agent, "_run", _fake_run([], seen_env))
    monkeypatch.setattr(agent, "_upload", lambda *a, **k: None)
    job = {"id": "j3", "full_name": "o/site", "url": "http://localhost:3000",
           "config": {"target": {}, "plan": {}}, "plan": "[]",
           "env": {"TELEGRAM_BOT_TOKEN": "bot-secret"}}
    agent.process_job(job, "http://cloud", "tok", {}, "/code/site")
    assert seen_env["TELEGRAM_BOT_TOKEN"] == "bot-secret"  # cloud-supplied secret reaches the run
