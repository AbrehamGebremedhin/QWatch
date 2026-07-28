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


def _do_run(workdir):
    rd = workdir / ".qwatch" / "runs" / "20260101-000000"
    rd.mkdir(parents=True)
    (rd / "results.json").write_text('{"results":[{"cost":0.02}]}', encoding="utf-8")
    (rd / "progress.json").write_text('{"cases":[{"id":"a","status":"fail"}]}', encoding="utf-8")
    # rc 1 = some tests failed — still a completed run
    return NS(returncode=1, stdout="[1/1] a: FAIL", stderr="")


def _fake_run(calls, seen_env=None):
    """The plan step still shells out through _run; the run step goes through _run_streaming."""
    def run(workdir, *args, env=None):
        calls.append(args[0])
        if seen_env is not None:
            seen_env.update(env or {})
        (workdir / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
        return NS(returncode=0, stdout="planned", stderr="")
    return run


def _fake_stream(calls, seen_env=None):
    def stream(workdir, args, env, server, token, jid):
        calls.append(args[0])
        if seen_env is not None:
            seen_env.update(env or {})
        return _do_run(workdir)
    return stream


def _patch_engine(monkeypatch, calls, seen_env=None):
    monkeypatch.setattr(agent, "_run", _fake_run(calls, seen_env))
    monkeypatch.setattr(agent, "_run_streaming", _fake_stream(calls, seen_env))


def test_process_job_plans_runs_and_uploads(monkeypatch):
    calls, uploaded = [], {}
    _patch_engine(monkeypatch, calls)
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
    _patch_engine(monkeypatch, calls)
    monkeypatch.setattr(agent, "_upload",
                        lambda *a, error="", **k: uploaded.update(error=error))
    job = {"id": "j2", "full_name": "o/site", "url": "http://localhost:3000",
           "config": {"target": {}, "plan": {}}, "plan": '[{"id":"a","area":"auth"}]', "notes": "n"}

    agent.process_job(job, "http://cloud", "tok", {}, "/code/site")
    assert calls == ["run"]  # stored plan reused — no plan call


def test_process_job_passes_channel_secrets_into_env(monkeypatch):
    seen_env = {}
    _patch_engine(monkeypatch, [], seen_env)
    monkeypatch.setattr(agent, "_upload", lambda *a, **k: None)
    job = {"id": "j3", "full_name": "o/site", "url": "http://localhost:3000",
           "config": {"target": {}, "plan": {}}, "plan": "[]",
           "env": {"TELEGRAM_BOT_TOKEN": "bot-secret"}}
    agent.process_job(job, "http://cloud", "tok", {}, "/code/site")
    assert seen_env["TELEGRAM_BOT_TOKEN"] == "bot-secret"  # cloud-supplied secret reaches the run


# -- incremental upload: a local run streams like a hosted one (plan §12) -----

def test_latest_progress_picks_the_newest_run_and_tolerates_a_partial_write(tmp_path):
    q = tmp_path / ".qwatch"
    for name, body in [("20260101-000000", '{"cases":[{"id":"old"}]}'),
                       ("20260102-000000", '{"cases":[{"id":"new"}]}')]:
        d = q / "runs" / name
        d.mkdir(parents=True)
        (d / "progress.json").write_text(body, encoding="utf-8")
    name, doc = agent._latest_progress(q)
    assert name == "20260102-000000" and doc["cases"][0]["id"] == "new"

    (q / "runs" / "20260102-000000" / "progress.json").write_text("{trunca", encoding="utf-8")
    assert agent._latest_progress(q) == (None, None)  # the next tick gets it; never a crash

    assert agent._latest_progress(tmp_path / "nothing") == (None, None)


class _FakeProc:
    """Yields canned stdout lines, then exits."""
    def __init__(self, lines, rc=0):
        self.stdout, self.returncode, self.killed = iter(lines), rc, False

    def wait(self):
        return self.returncode

    def kill(self):
        self.killed = True


def _tick(monkeypatch):
    """A clock that advances a full interval on every read, so each line triggers a post."""
    t = {"now": 0.0}

    def monotonic():
        t["now"] += agent.PROGRESS_EVERY
        return t["now"]

    monkeypatch.setattr(agent.time, "monotonic", monotonic)


def _stream_with(monkeypatch, tmp_path, lines, cancel_after=None):
    proc = _FakeProc(lines)
    monkeypatch.setattr(agent.subprocess, "Popen", lambda *a, **k: proc)
    _tick(monkeypatch)
    posts = []

    def post(server, token, jid, run_dir, progress, log):
        posts.append({"run_dir": run_dir, "progress": progress, "log": log})
        return cancel_after is not None and len(posts) >= cancel_after

    monkeypatch.setattr(agent, "_post_progress", post)
    (tmp_path / ".qwatch").mkdir(exist_ok=True)
    result = agent._run_streaming(tmp_path, ("run",), {}, "http://cloud", "tok", "j1")
    return result, posts, proc


def test_streaming_posts_log_chunks_as_the_engine_produces_them(monkeypatch, tmp_path):
    result, posts, _ = _stream_with(monkeypatch, tmp_path, ["a\n", "b\n", "c\n"])
    assert result.stdout == "a\nb\nc\n"
    # every line is uploaded exactly once, in order, and nothing is re-sent
    assert "".join(p["log"] for p in posts) == "a\nb\nc\n"


def test_streaming_stops_the_engine_when_the_run_was_cancelled(monkeypatch, tmp_path):
    result, posts, proc = _stream_with(monkeypatch, tmp_path, ["a\n"] * 10, cancel_after=2)
    assert proc.killed
    assert len(result.stdout.split("\n")) < 10  # it stopped early instead of finishing the run


def test_a_failed_post_keeps_its_lines_for_the_next_attempt(monkeypatch, tmp_path):
    proc = _FakeProc(["a\n", "b\n"])
    monkeypatch.setattr(agent.subprocess, "Popen", lambda *a, **k: proc)
    _tick(monkeypatch)
    posts, attempts = [], []

    def post(server, token, jid, run_dir, progress, log):
        attempts.append(log)
        if len(attempts) == 1:
            raise OSError("connection reset")
        posts.append(log)
        return False

    monkeypatch.setattr(agent, "_post_progress", post)
    (tmp_path / ".qwatch").mkdir(exist_ok=True)
    agent._run_streaming(tmp_path, ("run",), {}, "http://cloud", "tok", "j1")
    # the dropped chunk is not lost — a failed post must not become a hole in the log
    assert "a\n" in "".join(posts)
