"""API auth, run creation with SSRF gating, tenant-scoped status. Worker is stubbed —
these test the HTTP layer, not real browser runs."""

import hashlib
import hmac
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from qwatch_cloud import api, billing, db, github, security, tiers, worker


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(worker, "start_worker", lambda: None)  # no background thread in tests
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def tenant():
    key = security.new_api_key()
    tid = db.create_tenant("acme", security.hash_key(key))
    return tid, key, {"Authorization": f"Bearer {key}"}


def _resolves_public(monkeypatch):
    monkeypatch.setattr(security.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])


def test_requires_auth(client):
    assert client.post("/runs", json={"repo": "r", "url": "https://x.com"}).status_code == 401


def test_rejects_bad_key(client):
    r = client.post("/runs", json={"repo": "r", "url": "https://x.com"},
                    headers={"Authorization": "Bearer qw_wrong"})
    assert r.status_code == 401


def test_create_run_enqueues(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    enq = []
    monkeypatch.setattr(worker, "enqueue", enq.append)
    _, _, headers = tenant
    r = client.post("/runs", json={"repo": "owner/repo", "url": "https://example.com"}, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert enq == [r.json()["id"]]


def test_create_run_blocks_ssrf(client, tenant, monkeypatch):
    monkeypatch.setattr(security.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 80))])
    _, _, headers = tenant
    r = client.post("/runs", json={"repo": "r", "url": "http://localhost"}, headers=headers)
    assert r.status_code == 400 and "blocked" in r.json()["detail"]


def test_status_is_tenant_scoped(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    monkeypatch.setattr(worker, "enqueue", lambda jid: None)
    _, _, headers = tenant
    jid = client.post("/runs", json={"repo": "r", "url": "https://example.com"}, headers=headers).json()["id"]
    assert client.get(f"/runs/{jid}", headers=headers).status_code == 200

    other_key = security.new_api_key()
    db.create_tenant("other", security.hash_key(other_key))
    r = client.get(f"/runs/{jid}", headers={"Authorization": f"Bearer {other_key}"})
    assert r.status_code == 404  # cannot see another tenant's run


def test_monthly_quota_blocks_over_limit(client, monkeypatch):
    _resolves_public(monkeypatch)
    monkeypatch.setattr(worker, "enqueue", lambda jid: None)
    key = security.new_api_key()
    db.create_tenant("freebie", security.hash_key(key), tier="free")  # free = 5 runs/mo
    headers = {"Authorization": f"Bearer {key}"}
    body = {"repo": "r", "url": "https://example.com"}
    for _ in range(tiers.get("free")["monthly_runs"]):
        assert client.post("/runs", json=body, headers=headers).status_code == 200
    blocked = client.post("/runs", json=body, headers=headers)
    assert blocked.status_code == 429 and "monthly run limit" in blocked.json()["detail"]


# -- 6.G: Stripe subscriptions ------------------------------------------------

def test_billing_checkout_returns_url(client, tenant, monkeypatch):
    _, _, headers = tenant
    monkeypatch.setattr(billing, "create_checkout_session",
                        lambda acct, tier, customer_id=None: "https://checkout.stripe.test/x")
    r = client.post("/billing/checkout", json={"tier": "pro"}, headers=headers)
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout")
    assert client.post("/billing/checkout", json={"tier": "gold"}, headers=headers).status_code == 400


def test_stripe_webhook_upgrades_then_downgrades(client, tenant, monkeypatch):
    tid, _, _ = tenant
    upgrade = {"type": "checkout.session.completed",
               "data": {"object": {"client_reference_id": tid,
                                    "metadata": {"tier": "pro"}, "customer": "cus_1"}}}
    monkeypatch.setattr(billing, "verify_event", lambda payload, sig: upgrade)
    assert client.post("/webhooks/stripe", content=b"{}",
                       headers={"Stripe-Signature": "x"}).status_code == 200
    assert db.get_tenant(tid)["tier"] == "pro" and db.get_tenant(tid)["stripe_customer_id"] == "cus_1"

    cancel = {"type": "customer.subscription.deleted", "data": {"object": {"customer": "cus_1"}}}
    monkeypatch.setattr(billing, "verify_event", lambda payload, sig: cancel)
    client.post("/webhooks/stripe", content=b"{}", headers={"Stripe-Signature": "x"})
    assert db.get_tenant(tid)["tier"] == "free"  # subscription ended -> downgraded


def test_stripe_webhook_rejects_bad_signature(client, monkeypatch):
    monkeypatch.setattr(billing, "verify_event", lambda payload, sig: None)
    assert client.post("/webhooks/stripe", content=b"{}",
                       headers={"Stripe-Signature": "bad"}).status_code == 400


# -- 6.E: notification channels -----------------------------------------------

def test_channel_add_list_delete_and_secret_hidden(client):
    key = security.new_api_key()
    db.create_tenant("pro-co", security.hash_key(key), tier="pro")
    h = {"Authorization": f"Bearer {key}"}
    r = client.post("/channels", json={"kind": "slack", "config": {}, "secret": "https://hooks/x"}, headers=h)
    assert r.status_code == 200
    cid = r.json()["id"]
    listed = client.get("/channels", headers=h).json()["channels"]
    assert listed[0]["kind"] == "slack" and "secret" not in listed[0]  # secret never returned
    assert client.delete(f"/channels/{cid}", headers=h).status_code == 200
    assert client.get("/channels", headers=h).json()["channels"] == []


def test_channel_tier_gate_and_unknown_kind(client, tenant):
    _, _, headers = tenant  # tenant fixture is free tier
    assert client.post("/channels", json={"kind": "telegram", "secret": "t"}, headers=headers).status_code == 403
    key = security.new_api_key()
    db.create_tenant("maxco", security.hash_key(key), tier="max")
    hm = {"Authorization": f"Bearer {key}"}
    assert client.post("/channels", json={"kind": "carrier-pigeon", "secret": "x"}, headers=hm).status_code == 400


def test_run_log_is_served_and_scoped(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "r", "https://x.example.com")
    db.update_job(jid, status="running", log="[1/3] a: PASS")
    body = client.get(f"/runs/{jid}/log", headers=headers).json()
    assert body["status"] == "running" and "[1/3] a: PASS" in body["log"]
    other = security.new_api_key()
    db.create_tenant("other", security.hash_key(other))
    assert client.get(f"/runs/{jid}/log",
                      headers={"Authorization": f"Bearer {other}"}).status_code == 404


def test_report_404_before_run_finishes(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    monkeypatch.setattr(worker, "enqueue", lambda jid: None)
    _, _, headers = tenant
    jid = client.post("/runs", json={"repo": "r", "url": "https://example.com"}, headers=headers).json()["id"]
    assert client.get(f"/runs/{jid}/report", headers=headers).status_code == 404


# -- 6.A: repos (connect / configure / plan / run) ----------------------------

def test_connect_hosted_repo_and_list(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    r = client.post("/repos", json={"full_name": "owner/site", "target_url": "https://staging.example.com"},
                    headers=headers)
    assert r.status_code == 200 and r.json()["full_name"] == "owner/site"
    listed = client.get("/repos", headers=headers).json()["repos"]
    assert [x["full_name"] for x in listed] == ["owner/site"]


def test_connect_hosted_blocks_ssrf(client, tenant, monkeypatch):
    monkeypatch.setattr(security.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 80))])
    _, _, headers = tenant
    r = client.post("/repos", json={"full_name": "o/r", "target_url": "http://localhost:3000"}, headers=headers)
    assert r.status_code == 400 and "blocked" in r.json()["detail"]


def test_connect_local_repo_allows_localhost(client, tenant):
    _, _, headers = tenant
    r = client.post("/repos", json={"full_name": "o/r", "target_url": "http://localhost:3000",
                                    "execution": "local"}, headers=headers)
    assert r.status_code == 200 and r.json()["execution"] == "local"  # local URLs skip the SSRF guard


def test_configure_area_toggles_and_branches(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    r = client.patch(f"/repos/{rid}", json={"enabled_areas": "auth,checkout", "branches": "main", "qa_on_commit": 1},
                     headers=headers)
    assert r.status_code == 200
    assert r.json()["enabled_areas"] == "auth,checkout" and r.json()["qa_on_commit"] == 1


def test_repo_plan_exposes_areas(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    db.save_plan(rid, '[{"id":"a","area":"auth"},{"id":"b","area":"shop"}]')
    body = client.get(f"/repos/{rid}/plan", headers=headers).json()
    assert body["areas"] == ["auth", "shop"] and len(body["cases"]) == 2


def test_run_repo_enqueues(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    enq = []
    monkeypatch.setattr(worker, "enqueue", enq.append)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    r = client.post(f"/repos/{rid}/runs", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "queued" and enq == [r.json()["id"]]


def test_run_local_repo_queues_for_agent(client, tenant, monkeypatch):
    enq = []
    monkeypatch.setattr(worker, "enqueue", enq.append)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "http://localhost:3000",
                                      "execution": "local"}, headers=headers).json()["id"]
    r = client.post(f"/repos/{rid}/runs", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert enq == []  # not sent to the cloud worker — a runner agent claims it


# -- 6.C: commit trigger (push webhook) ---------------------------------------

def _push(client, monkeypatch, full_name, ref, installation_id, sha="deadbeef", event="push"):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "shh")
    body = json.dumps({"ref": ref, "after": sha,
                       "repository": {"full_name": full_name},
                       "installation": {"id": installation_id}}).encode()
    sig = "sha256=" + hmac.new(b"shh", body, hashlib.sha256).hexdigest()
    return client.post("/webhooks/github", content=body,
                       headers={"X-Github-Event": event, "X-Hub-Signature-256": sig,
                                "Content-Type": "application/json"})


def test_webhook_bad_signature_rejected(client, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "shh")
    r = client.post("/webhooks/github", content=b"{}",
                    headers={"X-Github-Event": "push", "X-Hub-Signature-256": "sha256=nope"})
    assert r.status_code == 401


def test_webhook_enqueues_selected_branch(client, monkeypatch):
    enq = []
    monkeypatch.setattr(worker, "enqueue", enq.append)
    tid = db.upsert_account_from_install("77", "octo")
    db.create_repo(tid, "octo/site", "https://x.example.com", branches="main",
                   qa_on_commit=1, execution="hosted")
    r = _push(client, monkeypatch, "octo/site", "refs/heads/main", 77, sha="c0mm1t")
    assert r.status_code == 200 and len(r.json()["queued"]) == 1 and len(enq) == 1
    assert db.get_job(enq[0])["commit_sha"] == "c0mm1t"  # run pinned to the pushed commit


def test_webhook_skips_unselected_branch_and_qa_off(client, monkeypatch):
    monkeypatch.setattr(worker, "enqueue", lambda jid: None)
    tid = db.upsert_account_from_install("88", "octo")
    db.create_repo(tid, "octo/a", "https://x.example.com", branches="main", qa_on_commit=1)
    db.create_repo(tid, "octo/b", "https://x.example.com", branches="all", qa_on_commit=0)
    assert _push(client, monkeypatch, "octo/a", "refs/heads/dev", 88).json()["queued"] == []   # branch off list
    assert _push(client, monkeypatch, "octo/b", "refs/heads/main", 88).json()["queued"] == []  # qa disabled


def test_webhook_ignores_non_push_and_tags(client, monkeypatch):
    tid = db.upsert_account_from_install("99", "octo")
    db.create_repo(tid, "octo/c", "https://x.example.com", branches="all", qa_on_commit=1)
    assert _push(client, monkeypatch, "octo/c", "refs/heads/main", 99, event="pull_request").json()["ignored"] == "pull_request"
    assert "ignored" in _push(client, monkeypatch, "octo/c", "refs/tags/v1", 99).json()  # tag push, not a branch


def test_repos_are_tenant_scoped(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    other = security.new_api_key()
    db.create_tenant("other", security.hash_key(other))
    h2 = {"Authorization": f"Bearer {other}"}
    assert client.patch(f"/repos/{rid}", json={"branches": "main"}, headers=h2).status_code == 404
    assert client.get(f"/repos/{rid}/plan", headers=h2).status_code == 404


# -- 6.A: GitHub App login (session cookie) -----------------------------------

def test_session_cookie_authenticates(client):
    tid = db.upsert_account_from_install("999", "octocat")
    client.cookies.set("qw_session", security.sign_session(tid))
    assert client.get("/repos", headers={}).status_code == 200
    client.cookies.set("qw_session", "garbage")
    assert client.get("/repos", headers={}).status_code == 401


def test_github_login_flow_creates_account_and_session(client, monkeypatch):
    monkeypatch.setenv("GITHUB_APP_SLUG", "qwatch-qa")
    monkeypatch.setattr(github, "exchange_code", lambda code: "user-token")
    monkeypatch.setattr(github, "github_user", lambda tok: {"login": "octocat"})

    start = client.get("/auth/github", follow_redirects=False)
    state = start.headers["location"].split("state=")[1]
    cb = client.get(f"/auth/github/callback?code=abc&installation_id=42&state={state}",
                    follow_redirects=False)
    assert cb.status_code in (307, 302)
    assert "qw_session" in cb.headers.get("set-cookie", "")
    acct = db.tenant_by_installation("42")
    assert acct and acct["github_login"] == "octocat"


def test_github_callback_rejects_bad_state(client):
    r = client.get("/auth/github/callback?code=abc&installation_id=42&state=forged",
                   follow_redirects=False)
    assert r.status_code == 400


# -- 6.F: local runner agent --------------------------------------------------

def _zip_with(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


def test_mint_agent_token_authenticates(client, tenant):
    _, _, headers = tenant
    tok = client.post("/agent/tokens", headers=headers).json()["token"]
    assert tok.startswith("qw_")
    assert client.get("/repos", headers={"Authorization": f"Bearer {tok}"}).status_code == 200


def test_agent_claims_only_local_queued_jobs(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local", enabled_areas="auth")
    db.save_plan(rid, '[{"id":"a","area":"auth"}]')
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid, commit_sha="abc")
    rid2 = db.create_repo(tid, "o/hosted", "https://x.example.com", execution="hosted")
    db.create_job(tid, "o/hosted", "https://x.example.com", repo_id=rid2)  # must not be claimed

    jobs = client.get("/agent/jobs", headers=headers).json()["jobs"]
    assert [j["id"] for j in jobs] == [jid]
    j = jobs[0]
    assert j["url"] == "http://localhost:3000" and j["commit_sha"] == "abc"
    assert j["config"]["plan"]["areas"] == ["auth"] and j["config"]["target"]["ref"] == "abc"
    assert j["plan"] == '[{"id":"a","area":"auth"}]'
    assert db.get_job(jid)["status"] == "running"  # claimed atomically


def test_agent_result_extracts_completes_and_persists_plan(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    zbytes = _zip_with({
        ".qwatch/testplan.json": '[{"id":"a","area":"auth"}]',
        ".qwatch/runs/20260101-000000/results.json": '{"results":[{"cost":0.05}]}',
        ".qwatch/runs/20260101-000000/report.html": "<html>ok</html>",
        ".qwatch/agent.log": "[1/1] a: PASS",
    })
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 200 and r.json()["cost"] == 0.05
    job = db.get_job(jid)
    assert job["status"] == "done" and job["cost"] == 0.05 and job["log"] == "[1/1] a: PASS"
    assert client.get(f"/runs/{jid}/report", headers=headers).status_code == 200  # report servable
    assert db.get_plan(rid) is not None  # plan-once: the generated plan was persisted


def test_agent_result_error_marks_failed(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    r = client.post(f"/agent/jobs/{jid}/result?error=plan%20failed", content=b"", headers=headers)
    assert r.status_code == 200 and db.get_job(jid)["status"] == "failed"
    assert "plan failed" in db.get_job(jid)["error"]


def test_agent_result_blocks_zip_slip(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    r = client.post(f"/agent/jobs/{jid}/result", content=_zip_with({"../evil.txt": "pwned"}),
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400
