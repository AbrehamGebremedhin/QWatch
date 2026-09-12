"""HTTP API: dashboard login via GitHub App (session cookie) OR bearer API key (CI), connect
and configure repos, view their plan, enqueue runs, poll status, serve reports.
Tenant provisioning is either the GitHub App install (self-serve) or the operator CLI."""

import hashlib
import io
import json
import logging
import re
import secrets as _secrets
import shutil
import tempfile
import threading
import time
import urllib.parse
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from . import channels as channels_mod
from . import billing, config, db, github, issues, security, tiers, worker

SESSION_TTL = 30 * 86400  # dashboard session lifetime (seconds)


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    db.reset_stale_jobs()
    worker.start_worker()
    worker.start_reaper()
    yield


app = FastAPI(title="QWatch Cloud", lifespan=lifespan)

# The dashboard is served from a sibling origin (app.<apex> → api.<apex>): cross-origin but
# same-site, so the Lax session cookie still rides along. Credentialed CORS forbids '*', hence
# the explicit allowlist.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "If-None-Match"],
    expose_headers=["ETag"],
)


def _cookie_kwargs(**extra):
    """Session/state cookies: httpOnly + Lax, Secure off only for local http dev, and scoped to
    the apex when the dashboard lives on a sibling subdomain."""
    kw = {"httponly": True, "samesite": "lax", "secure": config.cookie_secure(), **extra}
    if config.cookie_domain():
        kw["domain"] = config.cookie_domain()
    return kw


def safe_next(path):
    """§8.5 — an unvalidated return URL on an OAuth callback is an open redirect. Relative
    same-origin paths only: no scheme, no protocol-relative '//host', no control characters."""
    if not path or not isinstance(path, str):
        return ""
    p = path.strip()
    if not p.startswith("/") or p.startswith("//") or p.startswith("/\\"):
        return ""
    if any(ord(c) < 0x20 for c in p):
        return ""
    return p


def _resolve_auth(authorization, qw_session):
    """Dashboard session cookie or bearer token -> (tenant, scope, token_row). A scoped `tokens`
    row is checked first; an unmatched bearer falls back to the legacy account-wide
    `tenants.api_key_hash` during the deprecation window (§IMPL-4 divergence 1) — that path always
    carries 'admin', since it predates scoping and has always meant full access. A session cookie
    is always 'admin': the dashboard is the account owner acting directly, not a delegated token."""
    tid, scope, token_row = None, "admin", None
    if authorization and authorization.startswith("Bearer "):
        key_hash = security.hash_key(authorization[7:])
        token_row = db.get_token_by_hash(key_hash)
        if token_row:
            tid, scope = token_row["tenant_id"], token_row["scope"]
        else:
            t = db.tenant_by_key_hash(key_hash)  # legacy account-wide key, deprecation window
            tid = t["id"] if t else None
    elif qw_session:
        tid = security.read_session(qw_session, max_age=SESSION_TTL)
    tenant = db.get_tenant(tid) if tid else None
    if tenant and token_row:
        db.touch_token(token_row["id"])
    return tenant, scope, token_row


def auth(authorization: str = Header(None), qw_session: str = Cookie(None)):
    """Resolve to the account, requiring 'admin' scope — the default for everything except the
    handful of ingest endpoints a CI token needs. Those use `ingest_auth` instead."""
    tenant, scope, _token = _resolve_auth(authorization, qw_session)
    if not tenant:
        raise HTTPException(401, "not authenticated")
    if scope != "admin":
        raise HTTPException(403, "this token's scope does not allow this operation")
    return tenant


def ingest_auth(authorization: str = Header(None), qw_session: str = Cookie(None)):
    """Same resolution as `auth`, but also accepts 'ingest' scope: a CI token should be able to
    post run results and nothing else — it will sit in dozens of repository secret stores, so it
    is the credential that matters most to keep narrow (§IMPL-4 divergence 1). Carries the token's
    own repo_id (if it was minted scoped to one) as `_token_repo_id`, so an ingest endpoint that
    resolves its own target repo can refuse to post into a different one."""
    tenant, _scope, token_row = _resolve_auth(authorization, qw_session)
    if not tenant:
        raise HTTPException(401, "not authenticated")
    tenant = dict(tenant)
    tenant["_token_repo_id"] = token_row.get("repo_id") if token_row else None
    return tenant


# -- GitHub App login ---------------------------------------------------------

@app.get("/auth/github")
def github_login(next: str = ""):
    """Send the user to install/authorize the GitHub App; stash a CSRF state in a cookie. `next`
    is the dashboard path to land on afterwards (§8.5) — it rides a short-lived cookie because
    GitHub's install flow doesn't round-trip arbitrary params."""
    state = _secrets.token_urlsafe(16)
    resp = RedirectResponse(github.install_url(state))
    resp.set_cookie("qw_oauth_state", state, max_age=600, **_cookie_kwargs())
    dest = safe_next(next)
    if dest:
        resp.set_cookie("qw_oauth_next", dest, max_age=600, **_cookie_kwargs())
    return resp


@app.get("/auth/github/callback")
def github_callback(request: Request, code: str = "", installation_id: str = "",
                    state: str = "", qw_oauth_state: str = Cookie(None),
                    qw_oauth_next: str = Cookie(None)):
    if not state or state != qw_oauth_state:
        raise HTTPException(400, "invalid oauth state")
    if not installation_id:
        raise HTTPException(400, "install the app to connect an account")
    login = ""
    if code:
        try:
            login = github.github_user(github.exchange_code(code)).get("login", "")
        except Exception:
            login = ""  # identity is a nicety; the installation id is the real key
    tid = db.upsert_account_from_install(installation_id, login)
    db.set_repos_connected(tid, True)  # a reinstall picks straight back up where it left off
    # re-validate the cookie value: it's client-supplied data, whatever put it there
    resp = RedirectResponse(config.dashboard_url().rstrip("/") + safe_next(qw_oauth_next))
    resp.set_cookie("qw_session", security.sign_session(tid), max_age=SESSION_TTL,
                    **_cookie_kwargs())
    resp.delete_cookie("qw_oauth_state", **_cookie_kwargs(httponly=True))
    resp.delete_cookie("qw_oauth_next", **_cookie_kwargs(httponly=True))
    return resp


@app.post("/auth/logout")
def logout():
    """Drop the session cookie. Nothing server-side to revoke — the cookie IS the session."""
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("qw_session", **_cookie_kwargs())
    return resp


# -- account (header, billing, tier gating) -----------------------------------

@app.get("/account")
def get_account(tenant=Depends(auth)):
    """Who the dashboard is logged in as, and what its plan allows (§8.6)."""
    t = tiers.get(tenant.get("tier"))
    return {
        "id": tenant["id"],
        "tier": tenant.get("tier") or tiers.DEFAULT_TIER,
        "github_login": tenant.get("github_login"),
        "subscribed": bool(tenant.get("stripe_customer_id")),
        "runs_this_month": db.jobs_this_month(tenant["id"]),
        "limits": {
            "monthly_runs": t["monthly_runs"],
            "max_cases": t["plan"]["max_cases"],
            "cost_cap": t["cost_cap"],
            "channels": [c for c in t["channels"] if c not in ("markdown", "html")],
            "browsers": t["matrix"]["browsers"],
            "viewports": t["matrix"]["viewports"],
        },
    }


# -- repos: connect, configure, plan, run -------------------------------------

class RepoConnect(BaseModel):
    full_name: str
    target_url: str
    execution: str = "hosted"   # 'hosted' (cloud runs it) or 'local' (a runner agent does)
    branches: str = "all"       # 'all' or comma-separated branch names


class RepoUpdate(BaseModel):
    target_url: str | None = None
    branches: str | None = None
    enabled_areas: str | None = None   # comma-separated; '' = all areas
    qa_on_commit: int | None = None
    execution: str | None = None
    init_script: str | None = None     # write-only — never returned, see PUBLIC_REPO_FIELDS
    auto_file_issues: int | None = None  # §IMPL-3 stage 3 — file a GitHub issue per new failure ingested from CI


def _check_hosted_url(url):
    try:
        security.validate_target_url(url, allow_private=config.allow_private_targets())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/github/repos")
def installable_repos(tenant=Depends(auth)):
    """Repos the account's installation can access — the pick-list for connecting one."""
    if not tenant.get("github_installation_id"):
        raise HTTPException(400, "no GitHub App installation for this account")
    try:
        return {"repos": github.list_repos(tenant["github_installation_id"])}
    except Exception:
        # the upstream text is PEM/urllib internals — it belongs in the log, not in the UI
        logging.exception("listing installation repos failed for account %s", tenant["id"])
        raise HTTPException(502, "could not reach GitHub for this installation")


PUBLIC_REPO_FIELDS = ("id", "provider", "full_name", "target_url", "branches",
                      "qa_on_commit", "enabled_areas", "execution", "created", "connected",
                      "auto_file_issues")


def _public_repo(repo):
    """Only the repo's own configuration — tenant_id and runner_id are internal.
    auth_state_enc, init_script, hook_setup and hook_teardown never round-trip (§IMPL-2 2B.1):
    they are either a live session secret or shell commands, write-only once stored. has_auth /
    auth_state_updated are the safe, derived facts a settings UI needs instead."""
    out = {k: repo[k] for k in PUBLIC_REPO_FIELDS}
    out["has_auth"] = bool(repo.get("auth_state_enc"))
    out["auth_state_updated"] = repo.get("auth_state_updated")
    return out


@app.get("/repos")
def list_repos(tenant=Depends(auth)):
    return {"repos": [_public_repo(r) for r in db.list_repos(tenant["id"])]}


@app.post("/repos")
def connect_repo(req: RepoConnect, tenant=Depends(auth)):
    if req.execution not in ("hosted", "local"):
        raise HTTPException(400, "execution must be 'hosted' or 'local'")
    if req.execution == "hosted":
        _check_hosted_url(req.target_url)  # local URLs run on the user's machine — not our concern
    rid = db.create_repo(tenant["id"], req.full_name, req.target_url,
                         branches=req.branches, execution=req.execution)
    return _public_repo(db.get_repo(rid))


def _owned_repo(repo_id, tenant):
    repo = db.get_repo(repo_id, tenant_id=tenant["id"])  # scoped: no cross-account access
    if not repo:
        raise HTTPException(404, "repo not found")
    return repo


@app.get("/repos/{repo_id}")
def get_one_repo(repo_id: str, tenant=Depends(auth)):
    return _public_repo(_owned_repo(repo_id, tenant))


@app.patch("/repos/{repo_id}")
def configure_repo(repo_id: str, req: RepoUpdate, tenant=Depends(auth)):
    _owned_repo(repo_id, tenant)
    fields = {k: v for k, v in req.model_dump().items() if v is not None}
    if fields.get("execution") == "hosted" and fields.get("target_url"):
        _check_hosted_url(fields["target_url"])
    if fields:
        db.update_repo(repo_id, **fields)
    return _public_repo(db.get_repo(repo_id))


# -- per-repo authentication (§IMPL-2 2B.1) ------------------------------------
# A saved Playwright storage-state is a live, already-authenticated session — the platform's
# most sensitive custodied secret (docs/IMPL-2-BLOCKING-DEFECTS.md, "Sequencing and risk"). It
# gets its own endpoint, separate from PATCH /repos/{id}, specifically so it can never round-trip:
# GET /repos/{id} reports has_auth/auth_state_updated only, never the state itself.

@app.put("/repos/{repo_id}/auth")
async def set_repo_auth(repo_id: str, request: Request, tenant=Depends(auth)):
    _owned_repo(repo_id, tenant)
    body = await request.body()
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "not valid JSON")
    if not isinstance(parsed, dict) or not ("cookies" in parsed or "origins" in parsed):
        raise HTTPException(400, "not a Playwright storage-state file — expected 'cookies' or "
                                 "'origins' (produced by `qwatch auth`)")
    db.update_repo(repo_id, auth_state_enc=security.encrypt(body.decode("utf-8")),
                   auth_state_updated=time.time())
    return _public_repo(db.get_repo(repo_id))


@app.delete("/repos/{repo_id}/auth")
def delete_repo_auth(repo_id: str, tenant=Depends(auth)):
    _owned_repo(repo_id, tenant)
    db.update_repo(repo_id, auth_state_enc=None, auth_state_updated=None)
    return _public_repo(db.get_repo(repo_id))


@app.get("/repos/{repo_id}/plan")
def get_repo_plan(repo_id: str, tenant=Depends(auth)):
    """The persisted plan and its areas, for the plan view + area toggles. Empty until the
    repo's first run generates one."""
    _owned_repo(repo_id, tenant)
    plan = db.get_plan(repo_id)
    if not plan:
        return {"cases": [], "areas": [], "generated": None}
    data = json.loads(plan["plan_json"])
    # testplan.json is versioned (docs/IMPL-5-SECONDARY-ISSUES.md 5.8): {"version", "cases"} or,
    # pre-version, a bare array — accept both rather than assuming the newer shape
    cases = data.get("cases", []) if isinstance(data, dict) else data
    areas = sorted({c.get("area", "") for c in cases} - {""})
    return {"cases": cases, "areas": areas, "generated": plan["generated"]}


def _over_quota(tenant):
    limit = tiers.get(tenant.get("tier")).get("monthly_runs", 0)
    return bool(limit) and db.jobs_this_month(tenant["id"]) >= limit


def dispatch_run(tenant, repo, commit_sha=None):
    """Create a run for a connected repo and route it: hosted → cloud worker; local → left
    'queued' for a runner agent to claim via GET /agent/jobs (6.F)."""
    jid = db.create_job(tenant["id"], repo["full_name"], repo["target_url"],
                        repo_id=repo["id"], commit_sha=commit_sha)
    if repo["execution"] == "hosted":
        worker.enqueue(jid)
    return jid


@app.post("/repos/{repo_id}/runs")
def run_repo(repo_id: str, tenant=Depends(auth)):
    repo = _owned_repo(repo_id, tenant)
    if _over_quota(tenant):
        raise HTTPException(429, f"monthly run limit reached for the '{tenant['tier']}' plan")
    return {"id": dispatch_run(tenant, repo), "status": "queued"}


# -- commit trigger (GitHub push webhook) -------------------------------------

def _branch_selected(branches, branch):
    """repo.branches is 'all' or a comma-separated allowlist."""
    return branches == "all" or branch in [b.strip() for b in branches.split(",") if b.strip()]


@app.post("/webhooks/github")
async def github_webhook(request: Request, x_github_event: str = Header(None),
                         x_hub_signature_256: str = Header(None)):
    body = await request.body()
    if not github.verify_webhook(body, x_hub_signature_256):
        raise HTTPException(401, "bad signature")  # unsigned/forged payloads never enqueue a run
    if x_github_event == "installation":
        # §8.10 — without this an uninstalled app leaves repos looking healthy until the next run
        # fails for reasons the dashboard can't explain
        payload = json.loads(body)
        action = payload.get("action")
        if action not in ("deleted", "suspend", "unsuspend"):
            return {"ok": True, "ignored": f"installation.{action}"}
        acct = db.tenant_by_installation(payload.get("installation", {}).get("id", ""))
        if acct:
            db.set_repos_connected(acct["id"], action == "unsuspend")
        return {"ok": True, "installation": action}
    if x_github_event != "push":
        return {"ok": True, "ignored": x_github_event}
    payload = json.loads(body)
    branch = github.push_branch(payload.get("ref", ""))
    full_name = payload.get("repository", {}).get("full_name", "")
    installation_id = str(payload.get("installation", {}).get("id", "") or "")
    commit_sha = payload.get("after") or None
    if not branch or not full_name:
        return {"ok": True, "ignored": "non-branch push"}

    queued = []
    for repo in db.repos_by_full_name(full_name):
        if not repo["qa_on_commit"] or not _branch_selected(repo["branches"], branch):
            continue
        tenant = db.get_tenant(repo["tenant_id"])
        if installation_id and tenant.get("github_installation_id") != installation_id:
            continue  # only the installation that actually owns this repo
        if _over_quota(tenant):
            continue  # a webhook can't surface a 429 — skip silently, quota still holds
        queued.append(dispatch_run(tenant, repo, commit_sha))
    return {"ok": True, "queued": queued}


# -- scoped API tokens (§IMPL-4 divergence 1) ----------------------------------
# Named tokens, not runners: the consumer this was reshaped for is a CI secret (the Action, once
# stage 3 wires up ingestion), not a laptop agent. Minting one never invalidates another, unlike
# the legacy account-wide key below — this is the credential that matters most to keep narrow,
# since it will sit in dozens of repository secret stores.

class TokenCreate(BaseModel):
    name: str
    scope: str = "admin"          # "admin" (everything) | "ingest" (post run results/progress only)
    repo_id: str | None = None    # optional: scope the token to one repo (not yet enforced beyond storage)


PUBLIC_TOKEN_FIELDS = ("id", "name", "scope", "repo_id", "created", "last_used", "revoked")


@app.post("/tokens")
def create_token(req: TokenCreate, tenant=Depends(auth)):
    if req.scope not in ("admin", "ingest"):
        raise HTTPException(400, "scope must be 'admin' or 'ingest'")
    if req.repo_id and not db.get_repo(req.repo_id, tenant_id=tenant["id"]):
        raise HTTPException(404, "repo not found")
    key = security.new_api_key()
    tid = db.create_token(tenant["id"], req.name, security.hash_key(key), req.scope, req.repo_id)
    return {"id": tid, "token": key, "scope": req.scope}  # the plaintext is shown exactly once


@app.get("/tokens")
def list_tokens(tenant=Depends(auth)):
    return {"tokens": [{k: t[k] for k in PUBLIC_TOKEN_FIELDS} for t in db.list_tokens(tenant["id"])]}


@app.delete("/tokens/{tid}")
def delete_token(tid: str, tenant=Depends(auth)):
    if not db.get_token(tid, tenant["id"]):
        raise HTTPException(404, "token not found")
    db.revoke_token(tid, tenant["id"])
    return {"ok": True}


# -- local runner agent (execution: local) ------------------------------------
# ponytail: still the legacy account-wide key, not the scoped tokens above — retire this once the
# Action (not the local runner) is the primary consumer and the deprecation window has run out.

@app.post("/agent/tokens")
def mint_agent_token(tenant=Depends(auth)):
    """Mint (rotate) the account's API key so a local runner can authenticate. Session-authed
    from the dashboard; shown once."""
    key = security.new_api_key()
    db.set_api_key_hash(tenant["id"], security.hash_key(key))
    return {"token": key}


@app.get("/agent/jobs")
def agent_jobs(tenant=Depends(auth)):
    """A runner claims its account's queued local jobs. Each carries the engine config (tier
    caps + area allowlist + pinned ref) and the stored plan, if any — the agent fills in the
    local repo path and runs the engine against localhost."""
    tier = tenant.get("tier", tiers.DEFAULT_TIER)
    names, notify_sections, chan_env = channels_mod.resolve(tenant["id"], tier)
    out = []
    for job in db.claim_local_jobs(tenant["id"]):
        repo = db.get_repo(job["repo_id"])
        cfg = tiers.engine_config(tier, {"repo": "", "url": repo["target_url"]},
                                  areas=repo["enabled_areas"], ref=job.get("commit_sha") or "",
                                  channels=names, notify_sections=notify_sections)
        plan = db.get_plan(repo["id"])
        # env carries the account's OWN channel secrets to the account's OWN runner (over its
        # authenticated connection) so local runs notify too — never any other account's data.
        out.append({"id": job["id"], "full_name": repo["full_name"], "url": repo["target_url"],
                    "commit_sha": job["commit_sha"], "config": cfg, "env": chan_env,
                    "plan": plan["plan_json"] if plan else None,
                    "notes": plan["notes_md"] if plan else ""})
    return {"jobs": out}


# Ingest accepts uploads from anything holding a token — a zip-slip guard alone isn't enough
# (§IMPL-5 5.6). These caps are generous for a real run's screenshots and reports, not for an
# adversarial one.
MAX_ENTRY_COUNT = 2000
MAX_SINGLE_FILE_BYTES = 20_000_000     # 20MB — one report.html or one screenshot
MAX_TOTAL_UNCOMPRESSED_BYTES = 200_000_000  # 200MB — a whole run's worth of screenshots
MAX_COST_PER_CASE = 5.0  # $ — a client-declared cost above this per case is implausible


def _safe_extract(fileobj, dest):
    """Extract an ingest-uploaded zip into dest. Refuses any entry that escapes dest (zip-slip),
    too many entries, or actual decompressed bytes exceeding a per-file/total cap — checked
    against bytes actually streamed out, not the zip's own declared size metadata, which a
    crafted bomb can understate. Extracts to a staging directory first so a rejected upload
    never leaves partial files in the persistent per-repo workdir."""
    dest = dest.resolve()
    with zipfile.ZipFile(fileobj) as z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRY_COUNT:
            raise HTTPException(400, "archive has too many entries")
        for info in infos:
            if not (dest / info.filename).resolve().is_relative_to(dest):
                raise HTTPException(400, "unsafe archive path")
        with tempfile.TemporaryDirectory() as stage_dir:
            stage = Path(stage_dir)
            total = 0
            for info in infos:
                if info.is_dir():
                    continue
                target = stage / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with z.open(info) as src, target.open("wb") as out:
                    while True:
                        chunk = src.read(1 << 16)
                        if not chunk:
                            break
                        written += len(chunk)
                        total += len(chunk)
                        if written > MAX_SINGLE_FILE_BYTES or total > MAX_TOTAL_UNCOMPRESSED_BYTES:
                            raise HTTPException(400, "archive too large uncompressed")
                        out.write(chunk)
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copytree(stage, dest, dirs_exist_ok=True)


def _validate_ingested_results(dest):
    """A malformed or implausible results.json must fail the ingest cleanly rather than corrupt
    the run row or silently accept a fabricated cost (§IMPL-5 5.6) — jobs.cost becomes a billing
    input at stage 5, and a client-supplied billing input needs a sanity bound."""
    runs_dir = dest / ".qwatch" / "runs"
    if not runs_dir.is_dir():
        return
    runs = sorted(runs_dir.glob("*/results.json"))
    if not runs:
        return
    try:
        data = json.loads(runs[-1].read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(400, "results.json is not valid JSON")
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise HTTPException(400, "results.json has an unexpected shape")
    cases = [r for r in data["results"] if isinstance(r, dict)]
    total_cost = sum(r.get("cost", 0) or 0 for r in cases)
    if total_cost > MAX_COST_PER_CASE * max(len(cases), 1):
        raise HTTPException(400, "declared cost is implausible for the case count")


# In-memory sliding window: fine at single-process scale, same posture as the in-process job
# queue — a broker/Redis is the upgrade both would need before this is first to break.
_ingest_hits = {}
_ingest_hits_guard = threading.Lock()
INGEST_RATE_LIMIT = 30    # requests
INGEST_RATE_WINDOW = 60   # seconds


def _check_ingest_rate_limit(key):
    now = time.time()
    with _ingest_hits_guard:
        hits = [t for t in _ingest_hits.get(key, []) if now - t < INGEST_RATE_WINDOW]
        if len(hits) >= INGEST_RATE_LIMIT:
            raise HTTPException(429, "too many ingest requests — slow down")
        hits.append(now)
        _ingest_hits[key] = hits


class AgentProgress(BaseModel):
    run_dir: str = ""      # the engine's run-dir name, e.g. '20260728-140102-123456'
    progress: dict = {}    # the engine's progress.json, verbatim
    log: str = ""          # engine stdout since the agent's last post


RUN_DIR_RE = re.compile(r"^[0-9A-Za-z._-]{1,64}$")


@app.post("/agent/jobs/{jid}/progress")
def agent_progress(jid: str, req: AgentProgress, tenant=Depends(ingest_auth)):
    """A runner reporting mid-run (§12: incremental upload). The engine already writes both of
    these on the agent's machine, so a local run streams into the same `cases[]` and log a hosted
    one does — and §5.6 needs no separate blank state.

    These posts double as the agent's lease heartbeat (§8.9): there is no second liveness
    mechanism to keep in step with this one. The response says whether the run was cancelled, so
    the agent stops instead of finishing work nobody wants."""
    job = db.get_job(jid, tenant["id"])
    if not job:
        raise HTTPException(404, "job not found")
    cancelled = job["status"] in ("cancelling", "cancelled")

    if req.progress.get("cases") and req.run_dir:
        if not RUN_DIR_RE.match(req.run_dir):
            raise HTTPException(400, "invalid run dir")  # agent-supplied: never a path fragment
        # per-repo, matching where the final /result upload extracts to (§IMPL-2 2A) — otherwise
        # a live poll during a local run would look in a directory this never wrote to
        dest = (config.storage_root() / tenant["id"] / (job.get("repo_id") or jid)
               / ".qwatch" / "runs" / req.run_dir)
        dest.mkdir(parents=True, exist_ok=True)
        tmp = dest / "progress.json.tmp"
        tmp.write_text(json.dumps(req.progress), encoding="utf-8")
        tmp.replace(dest / "progress.json")  # atomic: a poll never reads a half-written document

    if req.log:
        path = worker.run_log_path(tenant["id"], jid)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", errors="replace", newline="") as f:
            f.write(req.log)

    db.touch_heartbeat(jid)
    return {"ok": True, "cancelled": cancelled}


@app.post("/agent/jobs/{jid}/result")
async def agent_result(jid: str, request: Request, error: str = "", tenant=Depends(ingest_auth)):
    """A runner reports a finished local job: raw zip of its .qwatch dir as the body (engine
    stdout rides inside as .qwatch/agent.log), or ?error=... on failure."""
    job = db.get_job(jid, tenant["id"])  # tenant-scoped
    if not job:
        raise HTTPException(404, "job not found")
    if job["status"] in ("cancelling", "cancelled"):
        # cancelled while the agent was still working: its late upload is ignored, and this is
        # where a local run's transient 'cancelling' finally resolves (§8.8)
        db.update_job(jid, status="cancelled", finished=time.time())
        return {"ok": True, "cancelled": True}
    if error:
        db.update_job(jid, status="failed", error=error[:500], finished=time.time())
        return {"ok": True}
    _check_ingest_rate_limit(tenant["id"])
    repo_id = job.get("repo_id")
    body = await request.body()
    # per-repo (§IMPL-2 2A), and locked against a concurrent hosted run or another local upload
    # for the same repo — both write into this same shared .qwatch/ tree
    with worker._lock_for(repo_id or jid):
        dest = config.storage_root() / tenant["id"] / (repo_id or jid)
        dest.mkdir(parents=True, exist_ok=True)
        if body:
            _safe_extract(io.BytesIO(body), dest)
            _validate_ingested_results(dest)
        logf = dest / ".qwatch" / "agent.log"
        cost, run_dir, auth_expired = worker._collect(dest)
        if repo_id and not db.get_plan(repo_id):
            worker._persist_plan(dest, repo_id, job.get("commit_sha"))  # plan-once for local too
        worker._sweep_runs(dest)
    db.update_job(jid, status="auth_expired" if auth_expired else "done", cost=cost,
                  run_dir=str(run_dir) if run_dir else None,
                  error=worker.AUTH_EXPIRED_ERROR if auth_expired else None,
                  log=logf.read_text(encoding="utf-8", errors="replace") if logf.exists() else None,
                  finished=time.time())
    return {"ok": True, "cost": cost}


# -- CI ingestion — "the lens" (§IMPL-3 stage 3) -------------------------------
# Reuses the same shared extraction/collection helpers as the local-agent path above
# (_safe_extract, worker._collect/_persist_plan/_sweep_runs, the per-repo lock) — "with the
# dispatch half removed": there is no platform-dispatched job to attach an upload to, because the
# platform never drove this execution. The Action ran the engine in the customer's own CI and is
# reporting the result after the fact.

def _new_failures_from_run(run_dir):
    """Cases whose `status` — computed by the engine from committed history, never recomputed
    here (§IMPL-5 5.7) — is exactly 'new failure'."""
    if not run_dir:
        return []
    results_path = Path(run_dir) / "results.json"
    if not results_path.exists():
        return []
    try:
        data = json.loads(results_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return [r for r in data.get("results", []) if r.get("status") == "new failure"]


def _notify_on_ingest(tenant, repo, run_dir):
    """Auto-file GitHub issues and post to Slack for a newly-ingested run — value the lens adds
    on top of a single CI run's own Check Run/PR comment. Both helpers already swallow their own
    failures (a notification must never fail the ingest that triggered it)."""
    new_failures = _new_failures_from_run(run_dir)
    if repo.get("auto_file_issues") and tenant.get("github_installation_id"):
        issues.file_new_failures(tenant["github_installation_id"], repo["full_name"], new_failures)
    if new_failures:
        lines = [f"- {r['id']}: {r.get('reason', '')}" for r in new_failures[:10]]
        text = (f"QWatch: {len(new_failures)} new failure(s) in {repo['full_name']}\n"
               + "\n".join(lines))
        channels_mod.send_slack(tenant["id"], tenant.get("tier", tiers.DEFAULT_TIER), text)


@app.post("/ingest")
async def ingest_run(request: Request, full_name: str, commit_sha: str = "",
                     target_url: str = "", error: str = "", tenant=Depends(ingest_auth)):
    """The Action posts its own finished CI run here. full_name ('owner/repo') is what it already
    knows from GITHUB_REPOSITORY — no platform-internal id needed on its side. A repo not seen
    before is auto-connected on first ingestion (execution='ci'), so onboarding is 'add the
    Action', not 'also click connect in the dashboard first'."""
    repo = db.get_repo_by_full_name(tenant["id"], full_name)
    if not repo:
        if not target_url:
            raise HTTPException(400, "unknown repository — pass target_url to auto-connect it "
                                     "on first ingestion")
        rid = db.create_repo(tenant["id"], full_name, target_url, execution="ci")
        repo = db.get_repo(rid)
    repo_id = repo["id"]
    if tenant["_token_repo_id"] and tenant["_token_repo_id"] != repo_id:
        raise HTTPException(403, "this token is scoped to a different repository")

    _check_ingest_rate_limit(tenant["id"])
    jid = db.create_job(tenant["id"], full_name, repo["target_url"], repo_id=repo_id,
                        commit_sha=commit_sha or None, source="ci", status="running")
    if error:
        db.update_job(jid, status="failed", error=error[:500], finished=time.time())
        return {"id": jid, "status": "failed"}

    body = await request.body()
    with worker._lock_for(repo_id):
        dest = config.storage_root() / tenant["id"] / repo_id
        dest.mkdir(parents=True, exist_ok=True)
        if body:
            _safe_extract(io.BytesIO(body), dest)
            _validate_ingested_results(dest)
        cost, run_dir, auth_expired = worker._collect(dest)
        if not db.get_plan(repo_id):
            worker._persist_plan(dest, repo_id, commit_sha or None)
        worker._sweep_runs(dest)

    status = "auth_expired" if auth_expired else "done"
    db.update_job(jid, status=status, cost=cost, run_dir=str(run_dir) if run_dir else None,
                  error=worker.AUTH_EXPIRED_ERROR if auth_expired else None, finished=time.time())
    if run_dir and not auth_expired:
        _notify_on_ingest(tenant, repo, run_dir)
    return {"id": jid, "status": status, "cost": cost}


# -- notification channels (6.E) ----------------------------------------------

class ChannelCreate(BaseModel):
    kind: str          # telegram | slack | discord
    config: dict = {}  # non-secret config (chat_id)
    secret: str = ""   # bot token / webhook url — stored encrypted


@app.get("/channels")
def list_channels(tenant=Depends(auth)):
    """Configured channels — secrets are never returned, only kind + non-secret config."""
    return {"channels": [{"id": c["id"], "kind": c["kind"],
                          "config": json.loads(c["config_json"] or "{}")}
                         for c in db.list_channels(tenant["id"])]}


@app.post("/channels")
def add_channel(req: ChannelCreate, tenant=Depends(auth)):
    if req.kind not in channels_mod.KINDS:
        raise HTTPException(400, f"unknown channel kind '{req.kind}'")
    if req.kind not in tiers.get(tenant.get("tier")).get("channels", []):
        raise HTTPException(403, f"the '{tenant['tier']}' plan does not include {req.kind} — upgrade")
    enc = security.encrypt(req.secret) if req.secret else None
    cid = db.create_channel(tenant["id"], req.kind, json.dumps(req.config), enc)
    return {"id": cid, "kind": req.kind}


@app.delete("/channels/{cid}")
def remove_channel(cid: str, tenant=Depends(auth)):
    if not db.get_channel(cid, tenant["id"]):
        raise HTTPException(404, "channel not found")
    db.delete_channel(cid, tenant["id"])
    return {"ok": True}


# -- subscriptions (Stripe) (6.G) ---------------------------------------------

@app.get("/tiers")
def list_tiers():
    """The plan comparison, straight off the one table that enforces it (tiers.py) — so the
    billing page can never drift from what a run actually gets. Public: it is the pricing page's
    data too, and there is nothing secret in a limit."""
    return {"tiers": [
        {"id": name,
         "monthly_runs": t["monthly_runs"],
         "max_cases": t["plan"]["max_cases"],
         "max_areas": t["plan"]["max_areas"],
         "cost_cap": t["cost_cap"],
         "browsers": t["matrix"]["browsers"],
         "viewports": t["matrix"]["viewports"],
         "channels": [c for c in t["channels"] if c not in ("markdown", "html")],
         "signoff": t["signoff"],
         "secrets": t["secrets"]}
        for name, t in tiers.TIERS.items()]}


class CheckoutRequest(BaseModel):
    tier: str  # pro | max


@app.post("/billing/checkout")
def billing_checkout(req: CheckoutRequest, tenant=Depends(auth)):
    """Start a Stripe Checkout for a paid tier; returns the hosted checkout URL to redirect to."""
    if req.tier not in ("pro", "max"):
        raise HTTPException(400, "tier must be 'pro' or 'max'")
    try:
        url = billing.create_checkout_session(tenant["id"], req.tier, tenant.get("stripe_customer_id"))
    except Exception as e:
        raise HTTPException(502, f"could not start checkout: {e}")
    return {"url": url}


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request, stripe_signature: str = Header(None)):
    event = billing.verify_event(await request.body(), stripe_signature)
    if event is None:
        raise HTTPException(400, "bad signature")  # never move a tier on an unverified event
    obj = event.get("data", {}).get("object", {})
    meta = obj.get("metadata", {}) or {}
    if event.get("type") == "checkout.session.completed":
        account_id = obj.get("client_reference_id") or meta.get("account_id")
        if account_id and meta.get("tier"):
            db.set_tier(account_id, meta["tier"])
            if obj.get("customer"):
                db.set_stripe_customer(account_id, obj["customer"])
    elif event.get("type") == "customer.subscription.updated":
        acct = db.tenant_by_stripe_customer(obj.get("customer"))
        if acct and meta.get("tier"):
            db.set_tier(acct["id"], meta["tier"])
    elif event.get("type") == "customer.subscription.deleted":
        acct = db.tenant_by_stripe_customer(obj.get("customer"))
        if acct:
            db.set_tier(acct["id"], "free")  # subscription ended -> back to free
    return {"ok": True}


# -- ad-hoc runs (unchanged) + status + dashboard list ------------------------

class RunRequest(BaseModel):
    repo: str
    url: str


@app.post("/runs")
def create_run(req: RunRequest, tenant=Depends(auth)):
    _check_hosted_url(req.url)
    limit = tiers.get(tenant.get("tier")).get("monthly_runs", 0)
    if limit and db.jobs_this_month(tenant["id"]) >= limit:
        raise HTTPException(429, f"monthly run limit reached for the '{tenant['tier']}' plan "
                                 f"({limit}/mo) — upgrade to run more")
    jid = db.create_job(tenant["id"], req.repo, req.url)
    worker.enqueue(jid)
    return {"id": jid, "status": "queued"}


PUBLIC_JOB_FIELDS = ("id", "status", "cost", "error", "created", "finished", "repo",
                     "commit_sha", "repo_id")


@app.get("/runs")
def list_runs(repo_id: str = "", status: str = "", limit: int = 50, offset: int = 0,
              tenant=Depends(auth)):
    """The runs list, filterable. `?status=running` is the dashboard's ONE aggregate liveness poll
    (§8.1). Per-case detail (`cases[]`) deliberately never rides this response — it would make the
    cheapest poll in the app the heaviest request."""
    jobs = db.list_jobs(tenant["id"], limit=min(max(limit, 1), 200), offset=max(offset, 0),
                        repo_id=repo_id or None, status=status or None)
    return {"runs": [{k: j[k] for k in PUBLIC_JOB_FIELDS} for j in jobs]}


def _has_report(job):
    return bool(job["run_dir"]) and (Path(job["run_dir"]) / "report.html").exists()


@app.get("/runs/{jid}")
def get_run(jid: str, if_none_match: str = Header(None), tenant=Depends(auth)):
    """The run panel's whole payload: status, cost, and `cases[]` — the planned set with live
    per-case statuses (§8.3).

    Guarded by an ETag because the dashboard polls this every 2s and a matrix run is 50-150 case
    objects. Statuses change IN PLACE, so `?since_case=` (which only handles appends) would be the
    wrong tool: a changed tick re-sends the whole list, and the many ticks where nothing moved
    cost a 304 with no body at all."""
    job = db.get_job(jid, tenant["id"])  # tenant-scoped: no cross-tenant reads
    if not job:
        raise HTTPException(404, "run not found")
    repo = db.get_repo(job["repo_id"]) if job["repo_id"] else None
    # has_report costs a stat() and execution costs a repo read: detail-only, because the list and
    # the aggregate poll must not pay either per row. has_report stops the evidence panel from
    # framing a 404, and execution is what tells a blank local run apart from a stalled hosted one.
    body = {**{k: job[k] for k in PUBLIC_JOB_FIELDS},
            "has_report": _has_report(job),
            "execution": repo["execution"] if repo else "hosted",
            "cases": worker.read_cases(tenant["id"], jid, job["run_dir"], repo_id=job["repo_id"])}
    payload = json.dumps(body, default=str)
    etag = '"' + hashlib.sha256(payload.encode()).hexdigest()[:32] + '"'
    if if_none_match and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=304, headers={"ETag": etag})
    return Response(payload, media_type="application/json", headers={"ETag": etag})


MAX_LOG_CHUNK = 512_000  # bytes per response; a first poll on a huge log must not ship all of it


@app.get("/runs/{jid}/log")
def get_run_log(jid: str, since: int = 0, tenant=Depends(auth)):
    """Incremental engine output (§8.2). `since` is a byte offset into the run's full log file;
    the response carries only what is new plus the next cursor, so a live tail never re-downloads
    the log. `gap: true` means the client's cursor could not be honoured and the returned text
    starts later than it asked — the log tail renders a visible break rather than pretending."""
    job = db.get_job(jid, tenant["id"])
    if not job:
        raise HTTPException(404, "run not found")
    path = worker.run_log_path(tenant["id"], jid)
    if not path.exists():
        # runs from before the log file existed, and local runs before their agent uploads:
        # the DB tail is all there is, and it has no meaningful cursor
        return {"status": job["status"], "log": job["log"] or "", "cursor": 0}

    size = path.stat().st_size
    start = max(0, min(since, size))
    gap = since > size  # the file shrank/was replaced — the cursor is meaningless now
    if gap:
        start = 0
    if size - start > MAX_LOG_CHUNK:
        start, gap = size - MAX_LOG_CHUNK, True
    with path.open("rb") as f:
        f.seek(start)
        chunk = f.read()
    if gap and start:  # don't hand back half a first line
        nl = chunk.find(b"\n")
        if nl != -1:
            start, chunk = start + nl + 1, chunk[nl + 1:]
    return {"status": job["status"], "log": chunk.decode("utf-8", "replace"),
            "cursor": size, "gap": gap}


@app.post("/runs/{jid}/cancel")
def cancel_run(jid: str, tenant=Depends(auth)):
    """Stop a run on purpose (§8.8). `cancelled` is its own terminal status, NOT `failed`, so
    intentional stops never pollute failure counts. The transient `cancelling` exists because the
    stop is not instant: a hosted run's process is killed here, a local run's agent only finds
    out on its next poll (and the reaper times the lease out if it never does)."""
    job = db.get_job(jid, tenant["id"])
    if not job:
        raise HTTPException(404, "run not found")
    if job["status"] not in ("queued", "running"):
        raise HTTPException(409, f"run is already {job['status']}")
    db.update_job(jid, status="cancelling")
    if worker.cancel(jid):
        return {"status": "cancelling"}   # the worker thread flips it to cancelled as it unwinds
    if job["status"] == "queued":
        db.update_job(jid, status="cancelled", finished=time.time())
        return {"status": "cancelled"}    # never started; nothing to unwind
    return {"status": "cancelling"}


REPORT_TOKEN_TTL = 3600  # 1 hour — long enough to open from Slack/a PR comment, short enough to bound exposure


@app.get("/runs/{jid}/report")
def get_report(jid: str, tenant=Depends(auth)):
    """Authenticated: mints a signed, time-limited redirect rather than serving the file under
    the dashboard's own session. A report is customer-authored HTML the lens serves
    (docs/IMPL-1-CUTS-AND-HOLDS.md hold B.1) — opening it directly (not in the dashboard's
    sandboxed iframe) must never carry the account's session cookie into it. This is also what
    lets a report link work when pasted into Slack or an auto-filed issue, for someone with no
    dashboard session at all (§IMPL-3 stage 3)."""
    job = db.get_job(jid, tenant["id"])
    if not job or not job["run_dir"] or not (Path(job["run_dir"]) / "report.html").exists():
        raise HTTPException(404, "no report yet")
    token = security.sign_report_token(jid)
    return RedirectResponse(f"/reports/{jid}?token={urllib.parse.quote(token)}")


@app.get("/reports/{jid}")
def serve_report(jid: str, token: str = ""):
    """No cookie/bearer auth — the signed token IS the authorization. Time-limited and scoped to
    exactly this run id. The CSP sandbox header applies even when this is opened as a top-level
    navigation, unlike the dashboard iframe's `sandbox` attribute, which only helps when embedded."""
    if not security.read_report_token(token, jid, max_age=REPORT_TOKEN_TTL):
        raise HTTPException(403, "invalid or expired report link")
    job = db.get_job(jid)  # no tenant scoping possible here — the token itself is the scope
    if not job or not job["run_dir"]:
        raise HTTPException(404, "no report yet")
    path = Path(job["run_dir"]) / "report.html"
    if not path.exists():
        raise HTTPException(404, "no report yet")
    return FileResponse(path, media_type="text/html", headers={
        "Content-Security-Policy": "sandbox allow-popups allow-popups-to-escape-sandbox",
        "X-Content-Type-Options": "nosniff",
    })
