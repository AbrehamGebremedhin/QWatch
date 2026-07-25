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

LOG_TAIL = 20000  # keep the last N chars of streamed engine output in jobs.log

from . import channels, config, db, github, security, tiers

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


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _to_toml(cfg):
    """Serialize the tier's config dict (one level of tables) to TOML for the engine to read."""
    out = []
    for section, body in cfg.items():
        out.append(f"[{section}]")
        out += [f"{k} = {_toml_value(v)}" for k, v in body.items()]
        out.append("")
    return "\n".join(out)


def _write_config(workdir, job, tier, areas="", ref="", channel_names=None, notify_sections=None):
    cfg = tiers.engine_config(tier, job, areas=areas, ref=ref,
                              channels=channel_names, notify_sections=notify_sections)
    (workdir / "qwatch.toml").write_text(_to_toml(cfg), encoding="utf-8")


def _write_plan(workdir, plan_json, notes_md=""):
    """Drop a persisted plan straight into the workdir so the run reuses it (no plan LLM call)."""
    qdir = workdir / ".qwatch"
    qdir.mkdir(parents=True, exist_ok=True)
    (qdir / "testplan.json").write_text(plan_json, encoding="utf-8")
    if notes_md:
        (qdir / "appnotes.md").write_text(notes_md, encoding="utf-8")


def _persist_plan(workdir, repo_id, commit_sha=None):
    """Save a freshly generated plan back to the repo so later runs reuse it."""
    qdir = workdir / ".qwatch"
    plan_file = qdir / "testplan.json"
    if not plan_file.exists():
        return
    notes = qdir / "appnotes.md"
    db.save_plan(repo_id, plan_file.read_text(encoding="utf-8"),
                 notes.read_text(encoding="utf-8") if notes.exists() else "", commit_sha)


def _subprocess_env(tenant, extra=None):
    """Build the child env. Platform LLM key, the tenant's GitHub token, and channel secrets go
    in here and NOWHERE else — never logged, never returned in an API response. Token custody is
    a paid entitlement: tiers without it never get the token decrypted into a process."""
    env = os.environ.copy()
    env["DEEPSEEK_API_KEY"] = config.llm_key()  # engine's default api_key_env
    has_custody = tiers.get(tenant.get("tier")).get("secrets")
    if has_custody and tenant.get("github_installation_id"):
        try:  # App accounts: a short-lived installation token for private-repo reads / issues
            env["GITHUB_TOKEN"] = github.installation_token(tenant["github_installation_id"])
        except Exception:
            pass  # fall back to public access rather than failing the whole run
    elif has_custody and tenant.get("github_token_enc"):  # legacy operator-provisioned PAT
        env["GITHUB_TOKEN"] = security.decrypt(tenant["github_token_enc"])
    env.update(extra or {})  # channel secrets (bot token, webhook urls, smtp password)
    return env


def _run_streaming(jid, args, workdir, env, timeout):
    """Run an engine subcommand, streaming its output into jobs.log line by line so the
    dashboard can poll live progress mid-run. stderr is merged in (avoids a pipe deadlock and
    keeps the error tail); a watchdog kills a job that overruns the timeout. Returns (rc, out)."""
    proc = subprocess.Popen(["qwatch", *args], cwd=workdir, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1)
    killer = threading.Timer(timeout, proc.kill)
    killer.start()
    lines = []
    try:
        for line in proc.stdout:
            lines.append(line)
            db.update_job(jid, log="".join(lines)[-LOG_TAIL:])
        proc.wait()
    finally:
        killer.cancel()
    return proc.returncode, "".join(lines)


def execute_job(jid):
    job = db.get_job(jid)
    if not job:
        return
    tenant = db.get_tenant(job["tenant_id"])
    repo = db.get_repo(job["repo_id"]) if job.get("repo_id") else None
    tier = tenant.get("tier", tiers.DEFAULT_TIER)
    names, notify_sections, chan_env = channels.resolve(job["tenant_id"], tier)
    workdir = config.storage_root() / job["tenant_id"] / jid
    workdir.mkdir(parents=True, exist_ok=True)
    _write_config(workdir, job, tier,
                  areas=repo["enabled_areas"] if repo else "",
                  ref=job.get("commit_sha") or "",
                  channel_names=names, notify_sections=notify_sections)
    env = _subprocess_env(tenant, extra=chan_env)
    db.update_job(jid, status="running")

    run = lambda *a: subprocess.run(["qwatch", *a], cwd=workdir, env=env,
                                    capture_output=True, text=True, timeout=config.job_timeout())

    # Plan once per repo, then reuse: a stored plan is written into the workdir and the plan
    # LLM call is skipped. Ad-hoc runs (no repo) or a repo's first run plan now — and if the
    # run belongs to a repo, the fresh plan is persisted for next time.
    stored = db.get_plan(job["repo_id"]) if job.get("repo_id") else None
    if stored:
        _write_plan(workdir, stored["plan_json"], stored.get("notes_md", ""))
    else:
        plan = run("plan")
        if plan.returncode != 0:
            db.update_job(jid, status="failed", error=f"plan failed: {plan.stderr[-500:]}",
                          finished=time.time())
            return
        if job.get("repo_id"):
            _persist_plan(workdir, job["repo_id"], job.get("commit_sha"))

    # exit 0 = all pass, 1 = some tests failed — both are a completed job
    rc, out = _run_streaming(jid, ("run",), workdir, env, config.job_timeout())
    cost, run_dir = _collect(workdir)
    ok = rc in (0, 1)
    db.update_job(jid, status="done" if ok else "failed", cost=cost,
                  run_dir=str(run_dir) if run_dir else None,
                  error=None if ok else f"run errored: {out[-500:]}",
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
