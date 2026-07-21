"""Job queue + worker. Each job runs the QWatch CLI in a per-tenant working directory, so
tenants never share config, plan, or run artifacts. Metering reads the engine's own cost
accounting out of results.json.

ponytail: in-process queue.Queue + one daemon thread is the whole MVP. The real upgrade path
(a broker + per-job sandboxed containers with egress filtering) is the SSRF isolation from the
README, not just throughput — swap this module out, keep the rest."""

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from . import config, db, security

_q = queue.Queue()


def enqueue(job_id):
    _q.put(job_id)


def start_worker():
    t = threading.Thread(target=_loop, daemon=True, name="qwatch-worker")
    t.start()
    return t


def _loop():
    while True:
        jid = _q.get()
        try:
            execute_job(jid)
        except Exception as e:
            db.update_job(jid, status="failed", error=str(e), finished=time.time())
        finally:
            _q.task_done()


def _write_config(workdir, job):
    (workdir / "qwatch.toml").write_text(
        f'[target]\nrepo = "{job["repo"]}"\nurl = "{job["url"]}"\n\n'
        '[report]\nchannels = ["markdown", "html"]\n', encoding="utf-8")


def _subprocess_env(tenant):
    """Build the child env. Platform LLM key and the tenant's decrypted GitHub token go in here
    and NOWHERE else — never logged, never returned in an API response."""
    env = os.environ.copy()
    env["DEEPSEEK_API_KEY"] = config.llm_key()  # engine's default api_key_env
    if tenant.get("github_token_enc"):
        env["GITHUB_TOKEN"] = security.decrypt(tenant["github_token_enc"])
    return env


def execute_job(jid):
    job = db.get_job(jid)
    if not job:
        return
    tenant = db.get_tenant(job["tenant_id"])
    workdir = config.storage_root() / job["tenant_id"] / jid
    workdir.mkdir(parents=True, exist_ok=True)
    _write_config(workdir, job)
    env = _subprocess_env(tenant)
    db.update_job(jid, status="running")

    run = lambda *a: subprocess.run(["qwatch", *a], cwd=workdir, env=env,
                                    capture_output=True, text=True, timeout=config.job_timeout())
    plan = run("plan")
    if plan.returncode != 0:
        db.update_job(jid, status="failed", error=f"plan failed: {plan.stderr[-500:]}",
                      finished=time.time())
        return
    result = run("run")  # exit 0 = all pass, 1 = some tests failed — both are a completed job
    cost, run_dir = _collect(workdir)
    ok = result.returncode in (0, 1)
    db.update_job(jid, status="done" if ok else "failed", cost=cost,
                  run_dir=str(run_dir) if run_dir else None,
                  error=None if ok else f"run errored: {result.stderr[-500:]}",
                  finished=time.time())


def _collect(workdir):
    """Newest run dir's total cost + path, from the engine's results.json."""
    runs = sorted((workdir / ".qwatch" / "runs").glob("*/results.json"))
    if not runs:
        return 0.0, None
    latest = runs[-1]
    data = json.loads(latest.read_text(encoding="utf-8"))
    cost = round(sum(r.get("cost", 0) for r in data.get("results", [])), 4)
    return cost, latest.parent
