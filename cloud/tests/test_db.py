"""Tenant + job persistence and tenant scoping."""

from qwatch_cloud import db, security


def _tenant(name="acme", token=None):
    key = security.new_api_key()
    enc = security.encrypt(token) if token else None
    tid = db.create_tenant(name, security.hash_key(key), enc)
    return tid, key


def test_tenant_lookup_by_key_hash():
    tid, key = _tenant(token="ghp_x")
    found = db.tenant_by_key_hash(security.hash_key(key))
    assert found["id"] == tid
    assert security.decrypt(found["github_token_enc"]) == "ghp_x"  # stored encrypted
    assert db.tenant_by_key_hash(security.hash_key("qw_nope")) is None


def test_job_lifecycle():
    tid, _ = _tenant()
    jid = db.create_job(tid, "owner/repo", "https://app.example.com")
    assert db.get_job(jid)["status"] == "queued"
    db.update_job(jid, status="done", cost=0.42, run_dir="/x")
    job = db.get_job(jid)
    assert job["status"] == "done" and job["cost"] == 0.42 and job["run_dir"] == "/x"


def test_get_job_is_tenant_scoped():
    a, _ = _tenant("a")
    b, _ = _tenant("b")
    jid = db.create_job(a, "r", "https://x.example.com")
    assert db.get_job(jid, tenant_id=a) is not None
    assert db.get_job(jid, tenant_id=b) is None  # tenant b cannot read tenant a's job


def test_tenant_carries_tier():
    tid = db.create_tenant("acme", security.hash_key(security.new_api_key()), tier="pro")
    assert db.get_tenant(tid)["tier"] == "pro"


def test_default_tier_is_free():
    tid, _ = _tenant()
    assert db.get_tenant(tid)["tier"] == "free"


def test_jobs_this_month_counts_only_this_tenant():
    a, _ = _tenant("a")
    b, _ = _tenant("b")
    for _ in range(3):
        db.create_job(a, "r", "https://x.example.com")
    db.create_job(b, "r", "https://x.example.com")
    assert db.jobs_this_month(a) == 3 and db.jobs_this_month(b) == 1


def test_reset_stale_jobs():
    tid, _ = _tenant()
    jid = db.create_job(tid, "r", "https://x.example.com")
    db.update_job(jid, status="running")
    db.reset_stale_jobs()
    assert db.get_job(jid)["status"] == "failed"
