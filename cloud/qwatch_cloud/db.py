"""Tenants and jobs in SQLite (stdlib — no ORM, no server).
ponytail: single-file SQLite is fine for the MVP; move to Postgres when write concurrency demands it."""

import sqlite3
import time
import uuid

from . import config

SCHEMA = """
create table if not exists tenants(
  id text primary key, name text, api_key_hash text unique,
  github_token_enc text, tier text default 'free', created real);
create table if not exists jobs(
  id text primary key, tenant_id text, repo text, url text,
  status text, cost real default 0, error text, run_dir text,
  created real, finished real);
"""


def connect():
    c = sqlite3.connect(config.db_path())
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)


def create_tenant(name, api_key_hash, github_token_enc=None, tier="free"):
    tid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into tenants(id,name,api_key_hash,github_token_enc,tier,created) "
                  "values(?,?,?,?,?,?)",
                  (tid, name, api_key_hash, github_token_enc, tier, time.time()))
    return tid


def tenant_by_key_hash(key_hash):
    with connect() as c:
        r = c.execute("select * from tenants where api_key_hash=?", (key_hash,)).fetchone()
    return dict(r) if r else None


def get_tenant(tenant_id):
    with connect() as c:
        r = c.execute("select * from tenants where id=?", (tenant_id,)).fetchone()
    return dict(r) if r else None


def create_job(tenant_id, repo, url):
    jid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into jobs(id,tenant_id,repo,url,status,created) values(?,?,?,?,?,?)",
                  (jid, tenant_id, repo, url, "queued", time.time()))
    return jid


def update_job(jid, **fields):
    assignments = ",".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"update jobs set {assignments} where id=?", (*fields.values(), jid))


def get_job(jid, tenant_id=None):
    """Fetch a job; pass tenant_id to scope it so a tenant can never read another's job."""
    q, args = "select * from jobs where id=?", [jid]
    if tenant_id:
        q += " and tenant_id=?"
        args.append(tenant_id)
    with connect() as c:
        r = c.execute(q, args).fetchone()
    return dict(r) if r else None


def jobs_this_month(tenant_id):
    """Count a tenant's jobs in the last 30 days, for quota enforcement.
    ponytail: rolling 30-day window; switch to calendar-month reset if billing needs it."""
    since = time.time() - 30 * 86400
    with connect() as c:
        return c.execute("select count(*) from jobs where tenant_id=? and created>=?",
                         (tenant_id, since)).fetchone()[0]


def reset_stale_jobs():
    """On startup, fail jobs left mid-flight by a crash so they don't hang as 'running' forever."""
    with connect() as c:
        c.execute("update jobs set status='failed', error='interrupted by restart' "
                  "where status in ('queued','running')")
