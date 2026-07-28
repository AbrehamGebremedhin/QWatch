"""Job queue + worker. Each job runs the QWatch CLI in a per-tenant working directory, so
tenants never share config, plan, or run artifacts. Metering reads the engine's own cost
accounting out of results.json.

ponytail: in-process queue.Queue + one daemon thread is the whole MVP. The real upgrade path
(a broker + per-job sandboxed containers with egress filtering) is the SSRF isolation from the
README, not just throughput — swap this module out, keep the rest."""

import json
import logging
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

LOG_TAIL = 20000     # jobs.log keeps only the last N chars — a tail for LIST views
DB_TAIL_EVERY = 2.0  # seconds; the full log lives in a file, so don't write the DB per line

from . import channels, config, db, github, security, tiers

_q = queue.Queue()

# jid -> Popen, so a cancel request can actually stop the run it names. ponytail: in-process dict,
# same lifetime as the in-process queue above; a broker moves both at once.
_running = {}


def enqueue(job_id):
    _q.put(job_id)


def run_log_path(tenant_id, jid):
    """The full, untruncated log for a run (§8.2). A cursor over the DB tail is unsafe — a
    backgrounded dashboard resumes at a line that has since scrolled out of it."""
    return config.storage_root() / tenant_id / jid / "run.log"


def cancel(jid):
    """Best effort: kill a hosted run's engine process. A local run has no process here — it sits
    in 'cancelling' until its agent notices or the reaper times its lease out."""
    proc = _running.get(jid)
    if proc:
        proc.kill()
        return True
    return False


def start_worker():
    t = threading.Thread(target=_loop, daemon=True, name="qwatch-worker")
    t.start()
    return t


def reap_stale_local_jobs():
    """§8.9 — a local job whose agent died would otherwise sit at 'running' forever, and the UI
    cannot tell that apart from a slow run on its own. The agent's incremental progress posts ARE
    the heartbeat, so there is no second liveness mechanism to keep in sync. Returns what it
    reaped, for the test and the log."""
    reaped = []
    for job in db.expired_local_jobs(config.agent_lease_ttl()):
        if job["status"] == "cancelling":
            # the stop was requested and the agent never came back to acknowledge it
            db.update_job(job["id"], status="cancelled", finished=time.time())
        else:
            db.update_job(job["id"], status="failed", error="runner disconnected",
                          finished=time.time())
        reaped.append(job["id"])
    return reaped


def _reaper_loop():
    while True:
        time.sleep(config.agent_lease_ttl() / 4)
        try:
            reap_stale_local_jobs()
        except Exception:
            logging.exception("stale-local-job reaper failed")


def start_reaper():
    t = threading.Thread(target=_reaper_loop, daemon=True, name="qwatch-reaper")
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


def _run_streaming(jid, args, workdir, env, timeout, tenant_id):
    """Run an engine subcommand, appending its output to the run's full log FILE line by line so
    the dashboard can tail it with a byte cursor (§8.2). jobs.log keeps a truncated tail for list
    views, refreshed on a timer rather than per line. stderr is merged in (avoids a pipe deadlock
    and keeps the error tail); a watchdog kills a job that overruns the timeout.
    Returns (rc, out)."""
    logf = run_log_path(tenant_id, jid)
    logf.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(["qwatch", *args], cwd=workdir, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1)
    _running[jid] = proc
    killer = threading.Timer(timeout, proc.kill)
    killer.start()
    lines, last_db = [], 0.0
    try:
        # newline-terminated writes + a flush per line: the reader's EOF is always a line (and
        # therefore a character) boundary, so a chunked read can't split a UTF-8 sequence
        # newline="" so Windows doesn't rewrite \n to \r\n: the file has to be the engine's own
        # bytes, or the dashboard renders stray carriage returns
        with logf.open("a", encoding="utf-8", errors="replace", newline="") as f:
            for line in proc.stdout:
                lines.append(line)
                f.write(line)
                f.flush()
                if time.time() - last_db >= DB_TAIL_EVERY:
                    db.update_job(jid, log="".join(lines)[-LOG_TAIL:])
                    last_db = time.time()
        proc.wait()
    finally:
        killer.cancel()
        _running.pop(jid, None)
    db.update_job(jid, log="".join(lines)[-LOG_TAIL:])  # final tail, whatever the timer did
    return proc.returncode, "".join(lines)


def execute_job(jid):
    job = db.get_job(jid)
    if not job:
        return
    if job["status"] in ("cancelling", "cancelled"):
        # cancelled while it sat in the queue — never start it
        db.update_job(jid, status="cancelled", finished=time.time())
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
    rc, out = _run_streaming(jid, ("run",), workdir, env, config.job_timeout(),
                             job["tenant_id"])
    cost, run_dir = _collect(workdir)
    ok = rc in (0, 1)
    # a cancel killed the process: that is an intentional stop, not a failure to count (§8.8)
    if db.get_job(jid)["status"] == "cancelling":
        db.update_job(jid, status="cancelled", cost=cost,
                      run_dir=str(run_dir) if run_dir else None, finished=time.time())
        return
    db.update_job(jid, status="done" if ok else "failed", cost=cost,
                  run_dir=str(run_dir) if run_dir else None,
                  error=None if ok else f"run errored: {out[-500:]}",
                  finished=time.time())


# What a case row carries to the dashboard. Deliberately a projection, not the raw result: a
# result dict also holds every browser step and token count, and cases[] is polled every 2s.
CASE_FIELDS = ("id", "title", "area", "duration_ms", "severity", "reason", "actual",
               "repro", "evidence")
EVIDENCE_LIMIT = 20  # per case; the full list is in the report


def _cases_from_results(path):
    """A finished run's richer source: results.json has the reason, repro and evidence that the
    live progress file deliberately leaves out."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for r in data.get("results", []):
        case = {"id": r.get("id"), "title": r.get("title", ""), "area": r.get("area", ""),
                "status": "flaky" if r.get("status") == "flaky"
                          else ("pass" if r.get("verdict") == "pass" else "fail"),
                "duration_ms": round(r.get("duration", 0) * 1000),
                "severity": r.get("severity"), "reason": r.get("reason"),
                "actual": r.get("actual"), "repro": r.get("repro") or [],
                "evidence": (r.get("evidence") or [])[:EVIDENCE_LIMIT]}
        out.append({k: v for k, v in case.items() if k in CASE_FIELDS or k == "status"})
    return out


def read_cases(tenant_id, jid, run_dir=None):
    """The verdict stream's data source (§8.3). A finished run reads results.json; a run still
    going reads the engine's progress file, which carries queued and running rows — and therefore
    the denominator a completion log could never provide."""
    if run_dir:
        results = Path(run_dir) / "results.json"
        if results.exists():
            try:
                return _cases_from_results(results)
            except Exception:
                pass  # truncated artifact — fall through to the progress file
        prog = Path(run_dir) / "progress.json"
        if prog.exists():
            return json.loads(prog.read_text(encoding="utf-8")).get("cases", [])
    # mid-run (hosted worker or an agent's incremental upload): newest run dir under the workdir
    found = sorted((config.storage_root() / tenant_id / jid / ".qwatch" / "runs")
                   .glob("*/progress.json"))
    if not found:
        return []
    try:
        return json.loads(found[-1].read_text(encoding="utf-8")).get("cases", [])
    except Exception:
        return []  # caught mid-replace on a filesystem without atomic rename; the next poll wins


def _collect(workdir):
    """Newest run dir's total cost + path, from the engine's results.json."""
    runs = sorted((workdir / ".qwatch" / "runs").glob("*/results.json"))
    if not runs:
        return 0.0, None
    latest = runs[-1]
    data = json.loads(latest.read_text(encoding="utf-8"))
    cost = round(sum(r.get("cost", 0) for r in data.get("results", [])), 4)
    return cost, latest.parent
