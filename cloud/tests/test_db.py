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


def test_tier_and_stripe_customer_updates():
    tid, _ = _tenant()
    db.set_tier(tid, "pro")
    assert db.get_tenant(tid)["tier"] == "pro"
    db.set_stripe_customer(tid, "cus_9")
    assert db.tenant_by_stripe_customer("cus_9")["id"] == tid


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


def test_repo_crud_and_defaults():
    tid, _ = _tenant()
    rid = db.create_repo(tid, "owner/site", "https://staging.example.com")
    r = db.get_repo(rid)
    assert r["full_name"] == "owner/site" and r["branches"] == "all"
    assert r["enabled_areas"] == "" and r["execution"] == "hosted" and r["qa_on_commit"] == 0
    db.update_repo(rid, branches="main,develop", enabled_areas="auth", qa_on_commit=1)
    r = db.get_repo(rid)
    assert r["branches"] == "main,develop" and r["enabled_areas"] == "auth" and r["qa_on_commit"] == 1


def test_repo_is_tenant_scoped():
    a, _ = _tenant("a")
    b, _ = _tenant("b")
    rid = db.create_repo(a, "owner/site", "https://x.example.com")
    assert db.get_repo(rid, tenant_id=a) is not None
    assert db.get_repo(rid, tenant_id=b) is None
    assert [x["id"] for x in db.list_repos(a)] == [rid] and db.list_repos(b) == []


def test_plan_upsert_keeps_one_per_repo():
    tid, _ = _tenant()
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    db.save_plan(rid, '[{"id":"a"}]', notes_md="rate limit 5/s", commit_sha="abc")
    db.save_plan(rid, '[{"id":"a"},{"id":"b"}]', commit_sha="def")  # re-plan overwrites
    p = db.get_plan(rid)
    assert p["plan_json"] == '[{"id":"a"},{"id":"b"}]' and p["commit_sha"] == "def"


def test_job_carries_repo_id_and_commit():
    tid, _ = _tenant()
    rid = db.create_repo(tid, "owner/site", "https://x.example.com")
    jid = db.create_job(tid, "owner/site", "https://x.example.com", repo_id=rid, commit_sha="deadbeef")
    job = db.get_job(jid)
    assert job["repo_id"] == rid and job["commit_sha"] == "deadbeef"


def test_token_lifecycle():
    tid, _ = _tenant()
    tok = db.create_token(tid, "ci", "hash1", scope="ingest")
    row = db.get_token_by_hash("hash1")
    assert row["tenant_id"] == tid and row["scope"] == "ingest" and row["last_used"] is None

    db.touch_token(tok)
    assert db.get_token_by_hash("hash1")["last_used"] is not None

    db.revoke_token(tok, tid)
    assert db.get_token_by_hash("hash1") is None  # revoked tokens never resolve
    assert db.get_token(tok, tid)["revoked"] == 1


def test_run_dir_referenced():
    tid, _ = _tenant()
    jid = db.create_job(tid, "o/r", "https://x.example.com")
    assert db.run_dir_referenced("/storage/acme/r/.qwatch/runs/x") is False
    db.update_job(jid, run_dir="/storage/acme/r/.qwatch/runs/x")
    assert db.run_dir_referenced("/storage/acme/r/.qwatch/runs/x") is True


def test_claim_local_jobs_takes_only_local_queued():
    tid, _ = _tenant()
    local = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    hosted = db.create_repo(tid, "o/hosted", "https://x.example.com", execution="hosted")
    want = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=local)
    db.create_job(tid, "o/hosted", "https://x.example.com", repo_id=hosted)  # hosted: not claimed
    claimed = db.claim_local_jobs(tid)
    assert [j["id"] for j in claimed] == [want]
    assert db.get_job(want)["status"] == "running"          # flipped on claim
    assert db.claim_local_jobs(tid) == []                    # nothing left to claim
