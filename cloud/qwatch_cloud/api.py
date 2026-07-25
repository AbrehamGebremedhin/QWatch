"""HTTP API: dashboard login via GitHub App (session cookie) OR bearer API key (CI), connect
and configure repos, view their plan, enqueue runs, poll status, serve reports.
Tenant provisioning is either the GitHub App install (self-serve) or the operator CLI."""

import json
import secrets as _secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from . import config, db, github, security, tiers, worker

SESSION_TTL = 30 * 86400  # dashboard session lifetime (seconds)


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    db.reset_stale_jobs()
    worker.start_worker()
    yield


app = FastAPI(title="QWatch Cloud", lifespan=lifespan)


def auth(authorization: str = Header(None), qw_session: str = Cookie(None)):
    """Accept a dashboard session cookie or a bearer API key; resolve to the account."""
    tid = None
    if authorization and authorization.startswith("Bearer "):
        t = db.tenant_by_key_hash(security.hash_key(authorization[7:]))
        tid = t["id"] if t else None
    elif qw_session:
        tid = security.read_session(qw_session, max_age=SESSION_TTL)
    tenant = db.get_tenant(tid) if tid else None
    if not tenant:
        raise HTTPException(401, "not authenticated")
    return tenant


# -- GitHub App login ---------------------------------------------------------

@app.get("/auth/github")
def github_login():
    """Send the user to install/authorize the GitHub App; stash a CSRF state in a cookie."""
    state = _secrets.token_urlsafe(16)
    resp = RedirectResponse(github.install_url(state))
    resp.set_cookie("qw_oauth_state", state, httponly=True, samesite="lax", max_age=600)
    return resp


@app.get("/auth/github/callback")
def github_callback(request: Request, code: str = "", installation_id: str = "",
                    state: str = "", qw_oauth_state: str = Cookie(None)):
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
    resp = RedirectResponse(config.dashboard_url())
    resp.set_cookie("qw_session", security.sign_session(tid), httponly=True,
                    samesite="lax", max_age=SESSION_TTL)
    resp.delete_cookie("qw_oauth_state")
    return resp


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
    except Exception as e:
        raise HTTPException(502, f"could not list repos from GitHub: {e}")


@app.get("/repos")
def list_repos(tenant=Depends(auth)):
    return {"repos": db.list_repos(tenant["id"])}


@app.post("/repos")
def connect_repo(req: RepoConnect, tenant=Depends(auth)):
    if req.execution not in ("hosted", "local"):
        raise HTTPException(400, "execution must be 'hosted' or 'local'")
    if req.execution == "hosted":
        _check_hosted_url(req.target_url)  # local URLs run on the user's machine — not our concern
    rid = db.create_repo(tenant["id"], req.full_name, req.target_url,
                         branches=req.branches, execution=req.execution)
    return db.get_repo(rid)


def _owned_repo(repo_id, tenant):
    repo = db.get_repo(repo_id, tenant_id=tenant["id"])  # scoped: no cross-account access
    if not repo:
        raise HTTPException(404, "repo not found")
    return repo


@app.patch("/repos/{repo_id}")
def configure_repo(repo_id: str, req: RepoUpdate, tenant=Depends(auth)):
    _owned_repo(repo_id, tenant)
    fields = {k: v for k, v in req.model_dump().items() if v is not None}
    if fields.get("execution") == "hosted" and fields.get("target_url"):
        _check_hosted_url(fields["target_url"])
    if fields:
        db.update_repo(repo_id, **fields)
    return db.get_repo(repo_id)


@app.get("/repos/{repo_id}/plan")
def get_repo_plan(repo_id: str, tenant=Depends(auth)):
    """The persisted plan and its areas, for the plan view + area toggles. Empty until the
    repo's first run generates one."""
    _owned_repo(repo_id, tenant)
    plan = db.get_plan(repo_id)
    if not plan:
        return {"cases": [], "areas": [], "generated": None}
    cases = json.loads(plan["plan_json"])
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


PUBLIC_JOB_FIELDS = ("id", "status", "cost", "error", "created", "finished", "repo", "commit_sha")


@app.get("/runs")
def list_runs(tenant=Depends(auth)):
    return {"runs": [{k: j[k] for k in PUBLIC_JOB_FIELDS} for j in db.list_jobs(tenant["id"])]}


@app.get("/runs/{jid}")
def get_run(jid: str, tenant=Depends(auth)):
    job = db.get_job(jid, tenant["id"])  # tenant-scoped: no cross-tenant reads
    if not job:
        raise HTTPException(404, "run not found")
    return {k: job[k] for k in PUBLIC_JOB_FIELDS}


@app.get("/runs/{jid}/report")
def get_report(jid: str, tenant=Depends(auth)):
    job = db.get_job(jid, tenant["id"])
    if not job or not job["run_dir"]:
        raise HTTPException(404, "no report yet")
    path = Path(job["run_dir"]) / "report.html"
    if not path.exists():
        raise HTTPException(404, "no report yet")
    return FileResponse(path, media_type="text/html")
