"""Local runner agent: claim this account's local-project jobs from the cloud, run the engine
against localhost + a local repo, upload the artifacts. The engine is unchanged — the agent
shells out to `qwatch plan`/`qwatch run` (same as the cloud worker) and moves the results.

HTTP is stdlib urllib to stay dependency-free; the .qwatch dir is uploaded as a raw zip body
(engine stdout rides inside as .qwatch/agent.log) so there's no multipart to hand-roll."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


def _to_toml(cfg):
    """Serialize the one-level config dict the cloud sends into TOML the engine reads."""
    def val(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return repr(v)
        if isinstance(v, list):
            return "[" + ", ".join(val(x) for x in v) + "]"
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'
    out = []
    for section, body in cfg.items():
        out.append(f"[{section}]")
        out += [f"{k} = {val(v)}" for k, v in body.items()]
        out.append("")
    return "\n".join(out)


def _resolve_path(full_name, mapping, default):
    """Which local directory backs this connected repo: an explicit --map, else the default."""
    return mapping.get(full_name) or default


def _get_jobs(server, token):
    req = urllib.request.Request(f"{server}/agent/jobs",
                                 headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read())["jobs"]


def _upload(server, token, jid, zip_bytes, error=""):
    url = f"{server}/agent/jobs/{jid}/result"
    if error:
        url += "?error=" + urllib.parse.quote(error[:400])
    req = urllib.request.Request(url, data=zip_bytes or b"", method="POST",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/zip"})
    urllib.request.urlopen(req, timeout=120).read()


def _zip_dir(qdir):
    """Zip the .qwatch dir with arcnames relative to its parent (entries start with '.qwatch/')."""
    buf = io.BytesIO()
    base = qdir.parent
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in qdir.rglob("*"):
            if f.is_file():
                z.write(f, arcname=str(f.relative_to(base)))
    return buf.getvalue()


def _run(workdir, *args, env=None):
    return subprocess.run(["qwatch", *args], cwd=workdir, capture_output=True, text=True, env=env)


def process_job(job, server, token, mapping, default_path):
    """Run one claimed job locally and upload its result (or an error)."""
    workdir = Path(tempfile.mkdtemp(prefix="qwatch-agent-"))
    try:
        cfg = job["config"]
        cfg.setdefault("target", {})
        cfg["target"]["repo"] = _resolve_path(job["full_name"], mapping, default_path)
        cfg["target"]["url"] = job["url"]
        (workdir / "qwatch.toml").write_text(_to_toml(cfg), encoding="utf-8")
        qdir = workdir / ".qwatch"
        qdir.mkdir()
        env = {**os.environ, **job.get("env", {})}  # channel secrets from the cloud, if any

        if job.get("plan"):  # reuse the stored plan — no plan LLM call
            (qdir / "testplan.json").write_text(job["plan"], encoding="utf-8")
            if job.get("notes"):
                (qdir / "appnotes.md").write_text(job["notes"], encoding="utf-8")
        else:
            p = _run(workdir, "plan", env=env)
            if p.returncode != 0:
                _upload(server, token, job["id"], None, error=f"plan failed: {p.stderr[-300:]}")
                return
        r = _run(workdir, "run", env=env)  # exit 0 = all pass, 1 = some fail — both completed
        (qdir / "agent.log").write_text((r.stdout or "")[-8000:], encoding="utf-8")
        if r.returncode not in (0, 1):
            _upload(server, token, job["id"], None, error=f"run errored: {r.stderr[-300:]}")
            return
        _upload(server, token, job["id"], _zip_dir(qdir))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def run(server, token, path, mapping, once=False, poll=10):
    print(f"[agent] polling {server} every {poll}s (repo path: {path})")
    while True:
        try:
            jobs = _get_jobs(server, token)
        except Exception as e:
            print(f"[agent] poll failed: {e}")
            jobs = []
        for job in jobs:
            print(f"[agent] running {job['full_name']} ({job['id']}) → {job['url']}")
            try:
                process_job(job, server, token, mapping, path)
                print(f"[agent] done {job['id']}")
            except Exception as e:
                print(f"[agent] job {job['id']} failed: {e}")
                try:
                    _upload(server, token, job["id"], None, error=str(e))
                except Exception:
                    pass
        if once:
            return
        time.sleep(poll)
