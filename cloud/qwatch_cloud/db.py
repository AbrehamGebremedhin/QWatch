"""Tenants and jobs in SQLite (stdlib — no ORM, no server).
ponytail: single-file SQLite is fine for the MVP; move to Postgres when write concurrency demands it."""

import sqlite3
import time
import uuid

from . import config

SCHEMA = """
create table if not exists tenants(
  id text primary key, name text, api_key_hash text unique,
  github_token_enc text, github_installation_id text, github_login text,
  stripe_customer_id text, tier text default 'free', created real);
create table if not exists jobs(
  id text primary key, tenant_id text, repo text, url text,
  repo_id text, commit_sha text, log text,
  status text, cost real default 0, error text, run_dir text,
  created real, finished real);
create table if not exists repos(
  id text primary key, tenant_id text, provider text default 'github',
  full_name text, target_url text, branches text default 'all',
  qa_on_commit integer default 0, enabled_areas text default '',
  execution text default 'hosted', runner_id text, created real,
  connected integer default 1);
create table if not exists plans(
  repo_id text primary key, plan_json text, notes_md text default '',
  commit_sha text, generated real);
create table if not exists channels(
  id text primary key, account_id text, kind text,
  config_json text default '{}', secret_enc text, created real);
create table if not exists tokens(
  id text primary key, tenant_id text, name text, token_hash text unique,
  scope text default 'admin', repo_id text, created real, last_used real,
  revoked integer default 0);
"""
# tokens.scope: 'admin' (everything) or 'ingest' (post run results/progress only) — §IMPL-4
# divergence 1. Named tokens, not runners: the consumer is a CI secret, not a laptop agent.
# branches: 'all' or comma-separated names. enabled_areas: '' (all) or comma-separated.
# ponytail: comma-split, not JSON — area/branch names have no commas; upgrade if that changes.


def connect():
    c = sqlite3.connect(config.db_path())
    c.row_factory = sqlite3.Row
    return c


# Columns added after the first schema shipped. `create table if not exists` never migrates an
# existing file, so each one is applied on its own and an already-present column is not an error.
# ponytail: an ADD COLUMN list, not a migration framework — revisit at the first table rewrite.
MIGRATIONS = [
    "alter table jobs add column last_heartbeat real",
    "alter table repos add column connected integer default 1",
    # §IMPL-2 2B.1 — a saved Playwright storage-state (Fernet-encrypted) and when it was last
    # uploaded, so hosted runs can authenticate. §2B.3 — hook_setup/hook_teardown are stored but
    # inert on the interim hosted path (executing customer shell in the shared worker container
    # is exactly the isolation problem docs/IMPL-1-CUTS-AND-HOLDS.md B.1 marked not-applicable);
    # their real home is the repo's own qwatch.toml under CI execution (2C).
    "alter table repos add column auth_state_enc text",
    "alter table repos add column auth_state_updated real",
    "alter table repos add column init_script text default ''",
    "alter table repos add column hook_setup text default ''",
    "alter table repos add column hook_teardown text default ''",
    # §IMPL-3 stage 3 (the lens) — a job now records how it was produced: 'hosted'/'local'
    # (platform-dispatched) or 'ci' (ingested from a CI run the platform never drove). NULL on
    # pre-existing rows falls back to the repo's own execution setting in the API layer.
    "alter table jobs add column source text",
    # opt-in per repo: file a GitHub issue per new failure ingested from CI, using the App's
    # installation token — the engine's own [issues] config does this too, but only if the
    # customer's own CI token has issues:write, which most default workflows don't grant.
    "alter table repos add column auto_file_issues integer default 0",
]


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)
        for stmt in MIGRATIONS:
            try:
                c.execute(stmt)
            except sqlite3.OperationalError:
                pass  # already applied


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


def tenant_by_installation(installation_id):
    with connect() as c:
        r = c.execute("select * from tenants where github_installation_id=?",
                      (str(installation_id),)).fetchone()
    return dict(r) if r else None


def upsert_account_from_install(installation_id, login, tier="free"):
    """Map a GitHub App installation to an account, creating it on first sight. The installation
    id is the stable identity — reinstalling/logging in again returns the same account."""
    existing = tenant_by_installation(installation_id)
    if existing:
        if login and existing.get("github_login") != login:
            with connect() as c:
                c.execute("update tenants set github_login=? where id=?", (login, existing["id"]))
        return existing["id"]
    tid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into tenants(id,name,github_installation_id,github_login,tier,created) "
                  "values(?,?,?,?,?,?)",
                  (tid, login or str(installation_id), str(installation_id), login, tier, time.time()))
    return tid


def set_tier(tenant_id, tier):
    with connect() as c:
        c.execute("update tenants set tier=? where id=?", (tier, tenant_id))


def set_stripe_customer(tenant_id, customer_id):
    with connect() as c:
        c.execute("update tenants set stripe_customer_id=? where id=?", (customer_id, tenant_id))


def tenant_by_stripe_customer(customer_id):
    with connect() as c:
        r = c.execute("select * from tenants where stripe_customer_id=?", (customer_id,)).fetchone()
    return dict(r) if r else None


def list_jobs(tenant_id, limit=50, offset=0, repo_id=None, status=None):
    """A tenant's runs, newest first. `status='running'` is the dashboard's single aggregate poll
    (§8.1) — without it a live dashboard fans out to one request per running repo."""
    q = "select * from jobs where tenant_id=?"
    args = [tenant_id]
    if repo_id:
        q += " and repo_id=?"
        args.append(repo_id)
    if status:
        q += " and status=?"
        args.append(status)
    q += " order by created desc limit ? offset ?"
    args += [limit, offset]
    with connect() as c:
        return [dict(r) for r in c.execute(q, args)]


def set_api_key_hash(tenant_id, key_hash):
    """Set/rotate the account's API key hash — how a GitHub-App account gets a token for its
    local runner agent. ponytail: one key per account; a tokens table is the upgrade."""
    with connect() as c:
        c.execute("update tenants set api_key_hash=? where id=?", (key_hash, tenant_id))


def claim_local_jobs(tenant_id, limit=5):
    """Atomically hand a runner agent its account's queued local-execution jobs (flip them to
    'running' so two agents don't double-run one). The claim starts the lease clock — from here
    the agent's own progress posts are what proves it is still alive (§8.9)."""
    now = time.time()
    with connect() as c:
        rows = c.execute(
            "select j.* from jobs j join repos r on j.repo_id=r.id "
            "where j.tenant_id=? and j.status='queued' and r.execution='local' "
            "order by j.created limit ?", (tenant_id, limit)).fetchall()
        for r in rows:
            c.execute("update jobs set status='running', last_heartbeat=? where id=?",
                      (now, r["id"]))
    return [dict(r) for r in rows]


def touch_heartbeat(jid):
    with connect() as c:
        c.execute("update jobs set last_heartbeat=? where id=?", (time.time(), jid))


def expired_local_jobs(ttl):
    """Local jobs whose runner has gone quiet past the lease TTL. Falls back to `created` for a
    job claimed before heartbeats existed, so an old row can still be reaped."""
    cutoff = time.time() - ttl
    with connect() as c:
        return [dict(r) for r in c.execute(
            "select j.* from jobs j join repos r on j.repo_id=r.id "
            "where r.execution='local' and j.status in ('running','cancelling') "
            "and coalesce(j.last_heartbeat, j.created) < ?", (cutoff,))]


def create_job(tenant_id, repo, url, repo_id=None, commit_sha=None, source=None, status="queued"):
    jid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into jobs(id,tenant_id,repo,url,repo_id,commit_sha,source,status,created) "
                  "values(?,?,?,?,?,?,?,?,?)",
                  (jid, tenant_id, repo, url, repo_id, commit_sha, source, status, time.time()))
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


def run_dir_referenced(run_dir):
    """Whether any job still points at this run directory via `run_dir` — the retention sweep
    (§IMPL-2 2A) must never delete one a report link still serves."""
    with connect() as c:
        return c.execute("select 1 from jobs where run_dir=? limit 1", (run_dir,)).fetchone() is not None


def jobs_this_month(tenant_id):
    """Count a tenant's jobs in the last 30 days, for quota enforcement.
    ponytail: rolling 30-day window; switch to calendar-month reset if billing needs it."""
    since = time.time() - 30 * 86400
    with connect() as c:
        return c.execute("select count(*) from jobs where tenant_id=? and created>=?",
                         (tenant_id, since)).fetchone()[0]


def reset_stale_jobs():
    """On startup, fail jobs left mid-flight by a crash so they don't hang as 'running' forever.
    A job that was mid-cancel resolves to 'cancelled' — the user's intent still stands, and it
    must not land in the failure counts."""
    with connect() as c:
        c.execute("update jobs set status='cancelled', finished=? where status='cancelling'",
                  (time.time(),))
        c.execute("update jobs set status='failed', error='interrupted by restart' "
                  "where status in ('queued','running')")


# -- repos (a connected repo + its per-repo QA config) ------------------------

def create_repo(tenant_id, full_name, target_url, provider="github", branches="all",
                enabled_areas="", execution="hosted", runner_id=None, qa_on_commit=0):
    rid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into repos(id,tenant_id,provider,full_name,target_url,branches,"
                  "qa_on_commit,enabled_areas,execution,runner_id,created) "
                  "values(?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, tenant_id, provider, full_name, target_url, branches,
                   qa_on_commit, enabled_areas, execution, runner_id, time.time()))
    return rid


def get_repo(repo_id, tenant_id=None):
    """Fetch a repo; pass tenant_id to scope it so a tenant can't read another's repo."""
    q, args = "select * from repos where id=?", [repo_id]
    if tenant_id:
        q += " and tenant_id=?"
        args.append(tenant_id)
    with connect() as c:
        r = c.execute(q, args).fetchone()
    return dict(r) if r else None


def list_repos(tenant_id):
    with connect() as c:
        return [dict(r) for r in
                c.execute("select * from repos where tenant_id=? order by created", (tenant_id,))]


def get_repo_by_full_name(tenant_id, full_name):
    """A tenant's own repo by GitHub full_name — how CI ingestion (§IMPL-3 stage 3) finds or
    auto-creates the repo a result belongs to, since the Action knows its own GITHUB_REPOSITORY
    but nothing about the platform's internal repo id."""
    with connect() as c:
        r = c.execute("select * from repos where tenant_id=? and full_name=?",
                      (tenant_id, full_name)).fetchone()
    return dict(r) if r else None


def repos_by_full_name(full_name):
    """Every connected repo with this GitHub full name — a push webhook fans out to all of them
    (across accounts), then filters by installation + branch + qa_on_commit."""
    with connect() as c:
        return [dict(r) for r in c.execute("select * from repos where full_name=?", (full_name,))]


def set_repos_connected(tenant_id, connected):
    """Flip a whole account's repos when its GitHub App installation comes or goes (§8.10). The
    repos are kept, not deleted: their runs stay readable and a reinstall picks straight back up."""
    with connect() as c:
        c.execute("update repos set connected=? where tenant_id=?", (1 if connected else 0,
                                                                     tenant_id))


def update_repo(repo_id, **fields):
    assignments = ",".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"update repos set {assignments} where id=?", (*fields.values(), repo_id))


# -- plans (one persisted plan per repo; reused across runs, re-generated on demand) ----

def save_plan(repo_id, plan_json, notes_md="", commit_sha=None):
    with connect() as c:
        c.execute("insert into plans(repo_id,plan_json,notes_md,commit_sha,generated) "
                  "values(?,?,?,?,?) on conflict(repo_id) do update set "
                  "plan_json=excluded.plan_json, notes_md=excluded.notes_md, "
                  "commit_sha=excluded.commit_sha, generated=excluded.generated",
                  (repo_id, plan_json, notes_md, commit_sha, time.time()))


def get_plan(repo_id):
    with connect() as c:
        r = c.execute("select * from plans where repo_id=?", (repo_id,)).fetchone()
    return dict(r) if r else None


# -- notification channels (per account) --------------------------------------

def create_channel(account_id, kind, config_json="{}", secret_enc=None):
    cid = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into channels(id,account_id,kind,config_json,secret_enc,created) "
                  "values(?,?,?,?,?,?)",
                  (cid, account_id, kind, config_json, secret_enc, time.time()))
    return cid


def list_channels(account_id):
    with connect() as c:
        return [dict(r) for r in
                c.execute("select * from channels where account_id=? order by created", (account_id,))]


def get_channel(cid, account_id=None):
    q, args = "select * from channels where id=?", [cid]
    if account_id:
        q += " and account_id=?"
        args.append(account_id)
    with connect() as c:
        r = c.execute(q, args).fetchone()
    return dict(r) if r else None


def delete_channel(cid, account_id):
    with connect() as c:
        c.execute("delete from channels where id=? and account_id=?", (cid, account_id))


# -- scoped API tokens (§IMPL-4 divergence 1) ----------------------------------

def create_token(tenant_id, name, token_hash, scope="admin", repo_id=None):
    tok_id = uuid.uuid4().hex
    with connect() as c:
        c.execute("insert into tokens(id,tenant_id,name,token_hash,scope,repo_id,created,revoked) "
                  "values(?,?,?,?,?,?,?,0)",
                  (tok_id, tenant_id, name, token_hash, scope, repo_id, time.time()))
    return tok_id


def get_token_by_hash(token_hash):
    """A revoked token must never resolve — the 401 has to be immediate, not eventual."""
    with connect() as c:
        r = c.execute("select * from tokens where token_hash=? and revoked=0",
                      (token_hash,)).fetchone()
    return dict(r) if r else None


def get_token(tid, tenant_id=None):
    q, args = "select * from tokens where id=?", [tid]
    if tenant_id:
        q += " and tenant_id=?"
        args.append(tenant_id)
    with connect() as c:
        r = c.execute(q, args).fetchone()
    return dict(r) if r else None


def list_tokens(tenant_id):
    with connect() as c:
        return [dict(r) for r in
                c.execute("select * from tokens where tenant_id=? order by created", (tenant_id,))]


def revoke_token(tid, tenant_id):
    with connect() as c:
        c.execute("update tokens set revoked=1 where id=? and tenant_id=?", (tid, tenant_id))


def touch_token(tid):
    with connect() as c:
        c.execute("update tokens set last_used=? where id=?", (time.time(), tid))
