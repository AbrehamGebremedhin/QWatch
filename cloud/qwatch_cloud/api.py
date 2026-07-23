"""HTTP API: bearer-auth, enqueue a run, poll status, serve the run's report.html.
Tenant provisioning is an operator action (see __main__), not an endpoint — smaller attack surface."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config, db, security, tiers, worker


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    db.reset_stale_jobs()
    worker.start_worker()
    yield


app = FastAPI(title="QWatch Cloud", lifespan=lifespan)


def auth(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing bearer token")
    tenant = db.tenant_by_key_hash(security.hash_key(authorization[7:]))
    if not tenant:
        raise HTTPException(401, "invalid api key")
    return tenant


class RunRequest(BaseModel):
    repo: str
    url: str


@app.post("/runs")
def create_run(req: RunRequest, tenant=Depends(auth)):
    try:
        security.validate_target_url(req.url, allow_private=config.allow_private_targets())
    except ValueError as e:
        raise HTTPException(400, str(e))
    limit = tiers.get(tenant.get("tier")).get("monthly_runs", 0)
    if limit and db.jobs_this_month(tenant["id"]) >= limit:
        raise HTTPException(429, f"monthly run limit reached for the '{tenant['tier']}' plan "
                                 f"({limit}/mo) — upgrade to run more")
    jid = db.create_job(tenant["id"], req.repo, req.url)
    worker.enqueue(jid)
    return {"id": jid, "status": "queued"}


PUBLIC_JOB_FIELDS = ("id", "status", "cost", "error", "created", "finished")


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
