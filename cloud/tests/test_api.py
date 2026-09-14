"""API auth, run creation with SSRF gating, tenant-scoped status. Worker is stubbed —
these test the HTTP layer, not real browser runs."""

import hashlib
import hmac
import io
import json
import time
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
    assert client.post("/channels", json={"kind": "email", "secret": "x"}, headers=hm).status_code == 400  # cut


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


# -- §IMPL-3 stage 3 / hold B.1: signed report links ---------------------------

def test_report_redirects_to_a_signed_token_url(client, tenant, tmp_path):
    tid, _, headers = tenant
    jid = db.create_job(tid, "r", "https://x.example.com")
    (tmp_path / "report.html").write_text("<html>ok</html>", encoding="utf-8")
    db.update_job(jid, status="done", run_dir=str(tmp_path))
    r = client.get(f"/runs/{jid}/report", headers=headers, follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"].startswith(f"/reports/{jid}?token=")


def test_report_token_works_with_no_session_or_bearer_at_all(client, tenant, tmp_path):
    tid, _, headers = tenant
    jid = db.create_job(tid, "r", "https://x.example.com")
    (tmp_path / "report.html").write_text("<html>ok</html>", encoding="utf-8")
    db.update_job(jid, status="done", run_dir=str(tmp_path))
    location = client.get(f"/runs/{jid}/report", headers=headers, follow_redirects=False).headers["location"]
    r = client.get(location)  # no Authorization header, no cookie
    assert r.status_code == 200 and "ok" in r.text
    assert "sandbox" in r.headers["content-security-policy"]


def test_report_token_rejects_wrong_run_id(client, tenant, tmp_path):
    tid, _, headers = tenant
    jid = db.create_job(tid, "r", "https://x.example.com")
    (tmp_path / "report.html").write_text("<html>ok</html>", encoding="utf-8")
    db.update_job(jid, status="done", run_dir=str(tmp_path))
    location = client.get(f"/runs/{jid}/report", headers=headers, follow_redirects=False).headers["location"]
    token = location.split("token=")[1]
    other_jid = db.create_job(tid, "r", "https://x.example.com")
    assert client.get(f"/reports/{other_jid}?token={token}").status_code == 403


def test_report_token_rejects_garbage_token(client, tenant):
    tid, _, _ = tenant
    jid = db.create_job(tid, "r", "https://x.example.com")
    assert client.get(f"/reports/{jid}?token=not-a-real-token").status_code == 403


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


# -- §IMPL-2 2B.1: per-repo authentication ------------------------------------

def test_repo_has_auth_defaults_false_and_no_secret_fields_leak(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    repo = client.get(f"/repos/{rid}", headers=headers).json()
    assert repo["has_auth"] is False and repo["auth_state_updated"] is None
    assert not set(repo) & {"auth_state_enc", "init_script", "hook_setup", "hook_teardown"}


def test_put_repo_auth_stores_encrypted_and_reports_has_auth(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    state = json.dumps({"cookies": [{"name": "sid", "value": "s3cr3t"}], "origins": []})
    r = client.put(f"/repos/{rid}/auth", content=state, headers=headers)
    assert r.status_code == 200 and r.json()["has_auth"] is True
    assert r.json()["auth_state_updated"] is not None
    assert not set(r.json()) & {"auth_state_enc"}
    row = db.get_repo(rid)
    assert row["auth_state_enc"] and "s3cr3t" not in row["auth_state_enc"]  # encrypted at rest
    assert security.decrypt(row["auth_state_enc"]) == state


def test_put_repo_auth_rejects_non_storage_state_json(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    assert client.put(f"/repos/{rid}/auth", content="not json", headers=headers).status_code == 400
    assert client.put(f"/repos/{rid}/auth", content=json.dumps({"foo": "bar"}),
                      headers=headers).status_code == 400


def test_delete_repo_auth_clears_it(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    client.put(f"/repos/{rid}/auth", content=json.dumps({"cookies": []}), headers=headers)
    r = client.delete(f"/repos/{rid}/auth", headers=headers)
    assert r.status_code == 200 and r.json()["has_auth"] is False
    assert db.get_repo(rid)["auth_state_enc"] is None


def test_repo_auth_is_tenant_scoped(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    other_key = security.new_api_key()
    db.create_tenant("intruder", security.hash_key(other_key))
    other_headers = {"Authorization": f"Bearer {other_key}"}
    assert client.put(f"/repos/{rid}/auth", content=json.dumps({"cookies": []}),
                      headers=other_headers).status_code == 404
    assert client.delete(f"/repos/{rid}/auth", headers=other_headers).status_code == 404


def test_init_script_is_settable_but_never_returned(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    r = client.patch(f"/repos/{rid}", json={"init_script": "localStorage.setItem('t','1')"},
                     headers=headers)
    assert r.status_code == 200 and "init_script" not in r.json()
    assert db.get_repo(rid)["init_script"] == "localStorage.setItem('t','1')"


def test_repo_plan_exposes_areas(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    db.save_plan(rid, '[{"id":"a","area":"auth"},{"id":"b","area":"shop"}]')
    body = client.get(f"/repos/{rid}/plan", headers=headers).json()
    assert body["areas"] == ["auth", "shop"] and len(body["cases"]) == 2


def test_repo_plan_accepts_the_versioned_testplan_shape(client, tenant, monkeypatch):
    """§IMPL-5 5.8 — testplan.json is now {"version", "cases"}; the pre-version bare array
    (tested above) must keep working too."""
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    db.save_plan(rid, json.dumps({"version": 1, "cases": [{"id": "a", "area": "auth"}]}))
    body = client.get(f"/repos/{rid}/plan", headers=headers).json()
    assert body["areas"] == ["auth"] and len(body["cases"]) == 1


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


# -- §IMPL-4 divergence 1: scoped API tokens -----------------------------------

def test_create_token_returns_plaintext_once_and_never_again(client, tenant):
    _, _, headers = tenant
    r = client.post("/tokens", json={"name": "ci"}, headers=headers)
    assert r.status_code == 200 and r.json()["token"].startswith("qw_")
    listed = client.get("/tokens", headers=headers).json()["tokens"]
    assert listed[0]["name"] == "ci" and "token" not in listed[0] and "token_hash" not in listed[0]


def test_minting_a_second_token_does_not_invalidate_the_first(client, tenant):
    _, _, headers = tenant
    t1 = client.post("/tokens", json={"name": "one"}, headers=headers).json()["token"]
    client.post("/tokens", json={"name": "two"}, headers=headers).json()["token"]
    h1 = {"Authorization": f"Bearer {t1}"}
    assert client.get("/repos", headers=h1).status_code == 200  # t1 still works


def test_revoked_token_401s_immediately(client, tenant):
    tid, _, headers = tenant
    created = client.post("/tokens", json={"name": "throwaway"}, headers=headers).json()
    key, token_id = created["token"], created["id"]
    h = {"Authorization": f"Bearer {key}"}
    assert client.get("/repos", headers=h).status_code == 200
    assert client.delete(f"/tokens/{token_id}", headers=headers).status_code == 200
    assert client.get("/repos", headers=h).status_code == 401


def test_ingest_scoped_token_cannot_touch_admin_endpoints(client, tenant, monkeypatch):
    tid, _, headers = tenant
    key = client.post("/tokens", json={"name": "action", "scope": "ingest"},
                      headers=headers).json()["token"]
    ih = {"Authorization": f"Bearer {key}"}
    assert client.get("/repos", headers=ih).status_code == 403
    assert client.patch("/repos/x", json={"branches": "main"}, headers=ih).status_code == 403
    assert client.delete("/channels/x", headers=ih).status_code == 403
    assert client.post("/billing/checkout", json={"tier": "pro"}, headers=ih).status_code == 403


def test_ingest_scoped_token_can_post_run_results(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    key = client.post("/tokens", json={"name": "action", "scope": "ingest"},
                      headers=headers).json()["token"]
    ih = {"Authorization": f"Bearer {key}", "Content-Type": "application/zip"}
    r = client.post(f"/agent/jobs/{jid}/result", content=_zip_with({}), headers=ih)
    assert r.status_code == 200


def test_unknown_token_scope_rejected(client, tenant):
    _, _, headers = tenant
    assert client.post("/tokens", json={"name": "x", "scope": "root"},
                       headers=headers).status_code == 400


def test_token_scoped_to_a_repo_must_belong_to_the_tenant(client, tenant, monkeypatch):
    _, _, headers = tenant
    other_key = security.new_api_key()
    other_tid = db.create_tenant("other", security.hash_key(other_key))
    other_rid = db.create_repo(other_tid, "o/theirs", "https://x.example.com")
    r = client.post("/tokens", json={"name": "scoped", "repo_id": other_rid}, headers=headers)
    assert r.status_code == 404


def test_legacy_account_key_still_authenticates_during_the_deprecation_window(client, tenant):
    _, key, headers = tenant  # the `tenant` fixture mints a legacy tenants.api_key_hash key
    assert client.get("/repos", headers=headers).status_code == 200


# -- 6.F: local runner agent --------------------------------------------------

def _zip_with(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


def test_legacy_agent_token_endpoint_is_gone(client, tenant):
    """§IMPL-4 divergence 1 — it minted by rotating the account key, so onboarding a runner
    silently invalidated whatever bearer token CI was already holding."""
    _, _, headers = tenant
    assert client.post("/agent/tokens", headers=headers).status_code == 404


def test_admin_scoped_token_drives_the_runner_endpoints(client, tenant):
    """What replaced it: an additive `POST /tokens` row. Minting one leaves every other
    credential for the account working, which was the whole point."""
    _, _, headers = tenant
    tok = client.post("/tokens", json={"name": "laptop", "scope": "admin"},
                      headers=headers).json()["token"]
    agent = {"Authorization": f"Bearer {tok}"}
    assert client.get("/agent/jobs", headers=agent).status_code == 200
    assert client.get("/repos", headers=agent).status_code == 200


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


def test_agent_result_marks_auth_expired_status(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    zbytes = _zip_with({
        ".qwatch/runs/20260101-000000/results.json":
            '{"results":[{"cost":0.01}],"auth_expired":true}',
    })
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 200
    job = db.get_job(jid)
    assert job["status"] == "auth_expired" and "expired" in job["error"].lower()


def test_agent_result_blocks_zip_slip(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    r = client.post(f"/agent/jobs/{jid}/result", content=_zip_with({"../evil.txt": "pwned"}),
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400


# -- §IMPL-5 5.6: ingest hardening ---------------------------------------------

def test_agent_result_rejects_a_zip_bomb(client, tenant, monkeypatch):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    monkeypatch.setattr(api, "MAX_TOTAL_UNCOMPRESSED_BYTES", 1000)  # cheap to trip in a test
    huge = "x" * 5000
    zbytes = _zip_with({".qwatch/runs/r/results.json": huge})
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400
    # nothing partial was left behind in the persistent workdir
    dest = api.config.storage_root() / tid / rid
    assert not (dest / ".qwatch" / "runs" / "r" / "results.json").exists()


def test_agent_result_rejects_too_many_entries(client, tenant, monkeypatch):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    monkeypatch.setattr(api, "MAX_ENTRY_COUNT", 3)
    zbytes = _zip_with({f"f{i}.txt": "x" for i in range(10)})
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400


def test_agent_result_rejects_malformed_results_json(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    zbytes = _zip_with({".qwatch/runs/r/results.json": "not json at all {"})
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400
    assert db.get_job(jid)["status"] == "running"  # rejected cleanly, job row not corrupted


def test_agent_result_rejects_implausible_cost(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    zbytes = _zip_with({".qwatch/runs/r/results.json":
                        json.dumps({"results": [{"id": "a", "cost": 999.0}]})})
    r = client.post(f"/agent/jobs/{jid}/result", content=zbytes,
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 400


def test_ingest_is_rate_limited_per_token(client, tenant, monkeypatch):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    monkeypatch.setattr(api, "INGEST_RATE_LIMIT", 2)
    for _ in range(2):
        jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
        db.update_job(jid, status="running")
        r = client.post(f"/agent/jobs/{jid}/result", content=b"",
                        headers={**headers, "Content-Type": "application/zip"})
        assert r.status_code == 200
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    r = client.post(f"/agent/jobs/{jid}/result", content=b"",
                    headers={**headers, "Content-Type": "application/zip"})
    assert r.status_code == 429


# -- §IMPL-3 stage 3: CI ingestion ("the lens") ---------------------------------

def _ingest_token(client, headers, scope="ingest", repo_id=None):
    body = {"name": "action", "scope": scope}
    if repo_id:
        body["repo_id"] = repo_id
    return client.post("/tokens", json=body, headers=headers).json()["token"]


def test_ingest_auto_connects_an_unknown_repo(client, tenant):
    _, _, headers = tenant
    key = _ingest_token(client, headers)
    ih = {"Authorization": f"Bearer {key}"}
    r = client.post("/ingest?full_name=o/newrepo&target_url=https://x.example.com&commit_sha=abc",
                    content=b"", headers=ih)
    assert r.status_code == 200 and r.json()["status"] == "done"
    repos = client.get("/repos", headers=headers).json()["repos"]
    assert repos[0]["full_name"] == "o/newrepo" and repos[0]["execution"] == "ci"


def test_ingest_unknown_repo_without_target_url_rejected(client, tenant):
    _, _, headers = tenant
    key = _ingest_token(client, headers)
    r = client.post("/ingest?full_name=o/newrepo", content=b"",
                    headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 400


def test_ingest_reuses_the_existing_repo_by_full_name(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    tid, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    key = _ingest_token(client, headers)
    r = client.post("/ingest?full_name=o/r&commit_sha=abc", content=b"",
                    headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200
    runs = client.get("/runs", headers=headers).json()["runs"]
    assert runs[0]["repo_id"] == rid and runs[0]["commit_sha"] == "abc"


def test_ingest_token_scoped_to_a_repo_cannot_post_for_another(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    client.post("/repos", json={"full_name": "o/other", "target_url": "https://y.example.com"},
               headers=headers)
    key = _ingest_token(client, headers, repo_id=rid)
    r = client.post("/ingest?full_name=o/other", content=b"",
                    headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403


def test_ingest_marks_error_query_param_failed(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
               headers=headers)
    key = _ingest_token(client, headers)
    r = client.post("/ingest?full_name=o/r&error=build%20failed", content=b"",
                    headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200 and r.json()["status"] == "failed"


def test_ingest_reads_status_verbatim_never_recomputes(client, tenant, monkeypatch):
    """§IMPL-5 5.7 — the lens renders `status` as received; it must never derive its own."""
    _resolves_public(monkeypatch)
    _, _, headers = tenant
    client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
               headers=headers)
    key = _ingest_token(client, headers)
    zbytes = _zip_with({
        ".qwatch/runs/20260101-000000/results.json": json.dumps(
            {"results": [{"id": "a", "verdict": "fail", "status": "flaky", "cost": 0.01}]}),
    })
    jid = client.post("/ingest?full_name=o/r", content=zbytes,
                      headers={"Authorization": f"Bearer {key}",
                               "Content-Type": "application/zip"}).json()["id"]
    cases = client.get(f"/runs/{jid}", headers=headers).json()["cases"]
    assert cases[0]["status"] == "flaky"  # exactly what the engine wrote, not recomputed


def test_ingest_files_issues_and_posts_slack_for_new_failures(client, tenant, monkeypatch):
    _resolves_public(monkeypatch)
    tid, _, headers = tenant
    with db.connect() as c:
        c.execute("update tenants set github_installation_id=? where id=?", ("999", tid))
    rid = client.post("/repos", json={"full_name": "o/r", "target_url": "https://x.example.com"},
                      headers=headers).json()["id"]
    client.patch(f"/repos/{rid}", json={"auto_file_issues": 1}, headers=headers)
    key = _ingest_token(client, headers)

    filed = []
    monkeypatch.setattr(api.issues, "file_new_failures",
                        lambda inst_id, full_name, fails: filed.append((inst_id, full_name, fails)))
    slacked = []
    monkeypatch.setattr(api.channels_mod, "send_slack",
                        lambda account_id, tier, text: slacked.append(text))

    zbytes = _zip_with({
        ".qwatch/runs/20260101-000000/results.json": json.dumps(
            {"results": [{"id": "a", "verdict": "fail", "status": "new failure",
                         "reason": "500 on submit", "cost": 0.01}]}),
    })
    r = client.post("/ingest?full_name=o/r", content=zbytes,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/zip"})
    assert r.status_code == 200
    assert filed and filed[0][2][0]["id"] == "a"
    assert slacked and "a" in slacked[0]


# -- dashboard-facing additions (frontend plan §8.1, §8.5, §8.6) --------------

def test_account_reports_tier_and_limits(client, tenant):
    tid, _, headers = tenant
    db.set_tier(tid, "pro")
    a = client.get("/account", headers=headers).json()
    assert a["tier"] == "pro" and a["limits"]["monthly_runs"] == tiers.get("pro")["monthly_runs"]
    assert "telegram" in a["limits"]["channels"] and "markdown" not in a["limits"]["channels"]


def test_runs_filter_by_status_and_repo(client, tenant):
    tid, _, headers = tenant
    a = db.create_repo(tid, "o/a", "https://a.test")
    b = db.create_repo(tid, "o/b", "https://b.test")
    running = db.create_job(tid, "o/a", "https://a.test", repo_id=a)
    db.update_job(running, status="running")
    db.update_job(db.create_job(tid, "o/b", "https://b.test", repo_id=b), status="done")

    # the dashboard's single aggregate liveness poll: one request, only what is live
    live = client.get("/runs?status=running", headers=headers).json()["runs"]
    assert [r["id"] for r in live] == [running]
    assert live[0]["repo_id"] == a          # so rows can be mapped without a name match
    assert "cases" not in live[0]          # cases[] must never ride the cheap poll

    assert len(client.get(f"/runs?repo_id={b}", headers=headers).json()["runs"]) == 1
    assert len(client.get("/runs", headers=headers).json()["runs"]) == 2


def test_repo_payload_hides_internal_ids(client, tenant):
    tid, _, headers = tenant
    db.create_repo(tid, "o/a", "https://a.test")
    repo = client.get("/repos", headers=headers).json()["repos"][0]
    assert "tenant_id" not in repo and "runner_id" not in repo and repo["full_name"] == "o/a"


def test_safe_next_rejects_open_redirects():
    assert api.safe_next("/app/runs/abc") == "/app/runs/abc"
    for bad in ["https://evil.test", "//evil.test/app", "/\\evil.test", "app", "", None,
                "/app\nSet-Cookie: x=1"]:
        assert api.safe_next(bad) == ""


def test_login_next_survives_the_oauth_round_trip(client, monkeypatch):
    monkeypatch.setattr(github, "install_url", lambda state: f"https://github.test/i?state={state}")
    monkeypatch.setattr(github, "exchange_code", lambda code: "tok")
    monkeypatch.setattr(github, "github_user", lambda tok: {"login": "octo"})
    monkeypatch.setenv("QWATCH_CLOUD_DASHBOARD_URL", "https://app.qwatch.test")

    start = client.get("/auth/github?next=/app/runs/abc", follow_redirects=False)
    state = client.cookies.get("qw_oauth_state")
    done = client.get(f"/auth/github/callback?installation_id=42&code=c&state={state}",
                      follow_redirects=False)
    assert done.headers["location"] == "https://app.qwatch.test/app/runs/abc"
    assert client.cookies.get("qw_session")
    assert start.status_code == 307


def test_login_next_off_origin_is_dropped(client, monkeypatch):
    monkeypatch.setattr(github, "install_url", lambda state: f"https://github.test/i?state={state}")
    monkeypatch.setenv("QWATCH_CLOUD_DASHBOARD_URL", "https://app.qwatch.test")
    client.get("/auth/github?next=https://evil.test/steal", follow_redirects=False)
    assert client.cookies.get("qw_oauth_next") is None
    state = client.cookies.get("qw_oauth_state")
    done = client.get(f"/auth/github/callback?installation_id=42&state={state}",
                      follow_redirects=False)
    assert done.headers["location"] == "https://app.qwatch.test"


def test_logout_expires_the_session_cookie(client):
    # asserted on the header, not the test client's jar: httpx's jar and Starlette's
    # delete_cookie disagree about host-only domains, and the header IS the contract
    setc = client.post("/auth/logout").headers["set-cookie"]
    assert setc.startswith("qw_session=") and "Max-Age=0" in setc and "HttpOnly" in setc


def test_cors_allows_the_dashboard_origin_with_credentials(client, monkeypatch):
    r = client.get("/account", headers={"Origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-credentials") == "true"
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_single_repo_is_readable_and_scoped(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/a", "https://a.test")
    r = client.get(f"/repos/{rid}", headers=headers)
    assert r.status_code == 200 and r.json()["full_name"] == "o/a"
    assert "tenant_id" not in r.json()

    other = security.new_api_key()
    db.create_tenant("other", security.hash_key(other))
    assert client.get(f"/repos/{rid}",
                      headers={"Authorization": f"Bearer {other}"}).status_code == 404


def test_github_repo_list_failure_does_not_leak_internals(client, tenant, monkeypatch):
    tid, _, headers = tenant
    db.upsert_account_from_install("99", "octo")
    monkeypatch.setattr(db, "get_tenant",
                        lambda _tid: {"id": tid, "tier": "pro", "github_installation_id": "99"})
    def boom(_iid):
        raise ValueError("Unable to load PEM file ... MalformedFraming")
    monkeypatch.setattr(github, "list_repos", boom)
    r = client.get("/github/repos", headers=headers)
    assert r.status_code == 502 and "PEM" not in r.json()["detail"]


# -- §8.2 incremental log over a byte cursor ----------------------------------

def _write_run_log(tid, jid, text):
    p = worker.run_log_path(tid, jid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))  # bytes, so Windows doesn't insert \r and shift offsets
    return p


def test_log_cursor_returns_only_new_lines(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running")
    _write_run_log(tid, jid, "[1/3] a: PASS\n[2/3] b: PASS\n")

    first = client.get(f"/runs/{jid}/log", headers=headers).json()
    assert first["log"].startswith("[1/3]") and first["cursor"] > 0 and not first.get("gap")

    # nothing new yet: an empty body at the same cursor, not the whole log again
    same = client.get(f"/runs/{jid}/log?since={first['cursor']}", headers=headers).json()
    assert same["log"] == "" and same["cursor"] == first["cursor"]

    _write_run_log(tid, jid, "[1/3] a: PASS\n[2/3] b: PASS\n[3/3] c: FAIL\n")
    nxt = client.get(f"/runs/{jid}/log?since={first['cursor']}", headers=headers).json()
    assert nxt["log"] == "[3/3] c: FAIL\n"


def test_log_reports_a_gap_when_the_cursor_cannot_be_honoured(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    _write_run_log(tid, jid, "short\n")
    # a cursor past the end means the file was replaced — say so instead of splicing silently
    body = client.get(f"/runs/{jid}/log?since=99999", headers=headers).json()
    assert body["gap"] is True and body["log"] == "short\n"


def test_log_caps_a_huge_first_read_and_flags_it(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    line = "x" * 99 + "\n"
    _write_run_log(tid, jid, line * ((api.MAX_LOG_CHUNK // 100) + 50))
    body = client.get(f"/runs/{jid}/log", headers=headers).json()
    assert body["gap"] is True
    assert len(body["log"]) <= api.MAX_LOG_CHUNK
    assert body["log"].startswith("x")     # aligned to a line start, not mid-line


def test_log_falls_back_to_the_db_tail_when_no_file_exists(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running", log="tail only")
    body = client.get(f"/runs/{jid}/log", headers=headers).json()
    assert body["log"] == "tail only" and body["cursor"] == 0


# -- §8.8 cancel is its own terminal status, not a failure --------------------

def test_cancel_a_queued_run_goes_straight_to_cancelled(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    assert client.post(f"/runs/{jid}/cancel", headers=headers).json()["status"] == "cancelled"
    job = db.get_job(jid)
    assert job["status"] == "cancelled" and job["finished"] and not job["error"]


def test_cancel_a_running_local_run_lingers_in_cancelling(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")
    assert client.post(f"/runs/{jid}/cancel", headers=headers).json()["status"] == "cancelling"
    assert db.get_job(jid)["status"] == "cancelling"

    # the agent's late upload is discarded, and THAT is where cancelling resolves
    r = client.post(f"/agent/jobs/{jid}/result", content=b"", headers=headers)
    assert r.json()["cancelled"] is True and db.get_job(jid)["status"] == "cancelled"


def test_cancel_kills_a_hosted_process(client, tenant, monkeypatch):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running")
    killed = []
    monkeypatch.setitem(worker._running, jid, type("P", (), {"kill": lambda s: killed.append(1)})())
    assert client.post(f"/runs/{jid}/cancel", headers=headers).json()["status"] == "cancelling"
    assert killed == [1]


def test_cancel_refuses_a_finished_run(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="done")
    assert client.post(f"/runs/{jid}/cancel", headers=headers).status_code == 409


def test_restart_resolves_cancelling_to_cancelled_not_failed(client, tenant):
    tid, _, _ = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="cancelling")
    db.reset_stale_jobs()
    assert db.get_job(jid)["status"] == "cancelled"


def test_run_detail_reports_report_availability_and_execution(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    body = client.get(f"/runs/{jid}", headers=headers).json()
    assert body["has_report"] is False and body["execution"] == "local"


# -- §8.3 cases[]: the verdict stream's data source ---------------------------

def _write_progress(tid, jid, run_dir, cases):
    d = (api.config.storage_root() / tid / jid / ".qwatch" / "runs" / run_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "progress.json").write_text(json.dumps({"cases": cases}), encoding="utf-8")
    return d


def test_cases_carry_queued_and_running_rows_not_just_completions(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running")
    _write_progress(tid, jid, "20260728-120000-000001", [
        {"id": "login-works", "area": "auth", "title": "sign in", "status": "pass",
         "duration_ms": 1200},
        {"id": "coupon-applies", "area": "checkout", "title": "coupon", "status": "running",
         "duration_ms": None},
        {"id": "settings-save", "area": "account", "title": "prefs", "status": "queued",
         "duration_ms": None},
    ])
    cases = client.get(f"/runs/{jid}", headers=headers).json()["cases"]
    # the denominator is the whole point: 1 of 3, not "1 result so far"
    assert len(cases) == 3
    assert [c["status"] for c in cases] == ["pass", "running", "queued"]


def test_a_finished_run_reads_the_richer_results_json(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    run_dir = api.config.storage_root() / tid / jid / ".qwatch" / "runs" / "20260728-120000-000002"
    run_dir.mkdir(parents=True)
    (run_dir / "results.json").write_text(json.dumps({"results": [
        {"id": "coupon-applies", "area": "checkout", "title": "coupon", "verdict": "fail",
         "status": "new failure", "duration": 3.4, "severity": "major",
         "reason": "total unchanged", "actual": "still $40", "repro": ["add item", "apply CODE"],
         "evidence": ["HTTP 500: POST /api/coupon"] * 50,
         "steps": [{"huge": "x" * 5000}], "tokens": {"prompt": 9}}]}), encoding="utf-8")
    db.update_job(jid, status="done", run_dir=str(run_dir))

    case = client.get(f"/runs/{jid}", headers=headers).json()["cases"][0]
    assert case["status"] == "fail" and case["severity"] == "major"
    assert case["repro"] == ["add item", "apply CODE"]
    assert len(case["evidence"]) == worker.EVIDENCE_LIMIT   # capped, not the whole transcript
    assert "steps" not in case and "tokens" not in case     # the bulk never rides a 2s poll


def test_flaky_is_read_off_the_classified_status(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    run_dir = api.config.storage_root() / tid / jid / ".qwatch" / "runs" / "r"
    run_dir.mkdir(parents=True)
    (run_dir / "results.json").write_text(json.dumps({"results": [
        {"id": "x", "verdict": "fail", "status": "flaky", "duration": 1.0}]}), encoding="utf-8")
    db.update_job(jid, status="done", run_dir=str(run_dir))
    assert client.get(f"/runs/{jid}", headers=headers).json()["cases"][0]["status"] == "flaky"


def test_run_detail_is_etagged_so_an_unchanged_tick_costs_no_body(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running")
    _write_progress(tid, jid, "r1", [{"id": "a", "status": "running", "duration_ms": None}])

    first = client.get(f"/runs/{jid}", headers=headers)
    etag = first.headers["etag"]
    again = client.get(f"/runs/{jid}", headers={**headers, "If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""

    # a case moving in place must change the tag — statuses mutate, they don't append
    _write_progress(tid, jid, "r1", [{"id": "a", "status": "pass", "duration_ms": 900}])
    moved = client.get(f"/runs/{jid}", headers={**headers, "If-None-Match": etag})
    assert moved.status_code == 200 and moved.headers["etag"] != etag


def test_cases_never_ride_the_list_or_the_aggregate_poll(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "https://a.test")
    db.update_job(jid, status="running")
    _write_progress(tid, jid, "r1", [{"id": "a", "status": "running"}] * 3)
    assert "cases" not in client.get("/runs", headers=headers).json()["runs"][0]
    assert "cases" not in client.get("/runs?status=running", headers=headers).json()["runs"][0]


# -- §12 incremental agent upload, doubling as the §8.9 lease heartbeat -------

def test_agent_progress_streams_cases_and_log_for_a_local_run(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="running")

    r = client.post(f"/agent/jobs/{jid}/progress", headers=headers, json={
        "run_dir": "20260728-120000-000003",
        "progress": {"cases": [{"id": "a", "status": "running", "duration_ms": None},
                               {"id": "b", "status": "queued", "duration_ms": None}]},
        "log": "[1/2] a: starting\n"})
    assert r.json() == {"ok": True, "cancelled": False}
    assert db.get_job(jid)["last_heartbeat"]                      # the post IS the heartbeat

    detail = client.get(f"/runs/{jid}", headers=headers).json()
    assert [c["status"] for c in detail["cases"]] == ["running", "queued"]
    log = client.get(f"/runs/{jid}/log", headers=headers).json()
    assert log["log"] == "[1/2] a: starting\n"

    # a second post appends to the log rather than replacing it
    client.post(f"/agent/jobs/{jid}/progress", headers=headers,
                json={"log": "[2/2] b: PASS\n"})
    assert client.get(f"/runs/{jid}/log", headers=headers).json()["log"].count("\n") == 2


def test_agent_progress_tells_the_runner_the_run_was_cancelled(client, tenant):
    tid, _, headers = tenant
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    jid = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(jid, status="cancelling")
    assert client.post(f"/agent/jobs/{jid}/progress", headers=headers,
                       json={"log": "x"}).json()["cancelled"] is True


def test_agent_progress_refuses_a_run_dir_that_escapes_storage(client, tenant):
    tid, _, headers = tenant
    jid = db.create_job(tid, "o/a", "http://localhost:3000")
    r = client.post(f"/agent/jobs/{jid}/progress", headers=headers, json={
        "run_dir": "../../../evil", "progress": {"cases": [{"id": "a", "status": "queued"}]}})
    assert r.status_code == 400


def test_reaper_fails_a_local_run_whose_agent_went_quiet(client, tenant, monkeypatch):
    tid, _, _ = tenant
    monkeypatch.setenv("QWATCH_CLOUD_AGENT_LEASE_TTL", "60")
    rid = db.create_repo(tid, "o/local", "http://localhost:3000", execution="local")
    alive = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    dead = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    stopping = db.create_job(tid, "o/local", "http://localhost:3000", repo_id=rid)
    db.update_job(alive, status="running", last_heartbeat=time.time())
    db.update_job(dead, status="running", last_heartbeat=time.time() - 3600)
    db.update_job(stopping, status="cancelling", last_heartbeat=time.time() - 3600)

    assert sorted(worker.reap_stale_local_jobs()) == sorted([dead, stopping])
    assert db.get_job(alive)["status"] == "running"
    assert db.get_job(dead)["status"] == "failed"
    assert db.get_job(dead)["error"] == "runner disconnected"
    # an intentional stop stays out of the failure counts even when the agent never acknowledged it
    assert db.get_job(stopping)["status"] == "cancelled"


def test_reaper_leaves_hosted_runs_alone(client, tenant, monkeypatch):
    tid, _, _ = tenant
    monkeypatch.setenv("QWATCH_CLOUD_AGENT_LEASE_TTL", "60")
    rid = db.create_repo(tid, "o/hosted", "https://a.test", execution="hosted")
    jid = db.create_job(tid, "o/hosted", "https://a.test", repo_id=rid)
    db.update_job(jid, status="running", last_heartbeat=time.time() - 3600)
    assert worker.reap_stale_local_jobs() == []   # hosted has a watchdog; the lease is not for it
    assert db.get_job(jid)["status"] == "running"


# -- phase 4: tiers, and the installation lifecycle (§5.9, §8.10) -------------

def test_tiers_are_served_from_the_table_that_enforces_them(client):
    served = {t["id"]: t for t in client.get("/tiers").json()["tiers"]}
    assert set(served) == set(tiers.TIERS)
    assert served["free"]["monthly_runs"] == tiers.get("free")["monthly_runs"]
    assert served["max"]["cost_cap"] == 0            # 0 = metered, the billing page says so
    assert "markdown" not in served["pro"]["channels"]   # report formats are not "channels" here
    assert served["free"]["channels"] == []


def _signed(monkeypatch, body):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": sig}


def test_uninstalling_the_app_marks_repos_disconnected_without_deleting_them(client, monkeypatch):
    tid = db.upsert_account_from_install("4242", "octo")
    rid = db.create_repo(tid, "o/site", "https://site.test")
    jid = db.create_job(tid, "o/site", "https://site.test", repo_id=rid)
    assert db.get_repo(rid)["connected"] == 1

    body = json.dumps({"action": "deleted", "installation": {"id": 4242}}).encode()
    r = client.post("/webhooks/github", content=body,
                    headers={**_signed(monkeypatch, body), "X-GitHub-Event": "installation"})
    assert r.status_code == 200
    assert db.get_repo(rid)["connected"] == 0
    assert db.get_job(jid) is not None      # runs stay readable; nothing is destroyed


def test_suspend_and_unsuspend_flip_the_same_flag(client, monkeypatch):
    tid = db.upsert_account_from_install("4243", "octo")
    rid = db.create_repo(tid, "o/site", "https://site.test")
    for action, expected in [("suspend", 0), ("unsuspend", 1)]:
        body = json.dumps({"action": action, "installation": {"id": 4243}}).encode()
        client.post("/webhooks/github", content=body,
                    headers={**_signed(monkeypatch, body), "X-GitHub-Event": "installation"})
        assert db.get_repo(rid)["connected"] == expected


def test_reinstalling_reconnects_the_account(client, monkeypatch):
    monkeypatch.setattr(github, "install_url", lambda state: f"https://github.test/i?state={state}")
    tid = db.upsert_account_from_install("4244", "octo")
    rid = db.create_repo(tid, "o/site", "https://site.test")
    db.set_repos_connected(tid, False)

    client.get("/auth/github", follow_redirects=False)
    state = client.cookies.get("qw_oauth_state")
    client.get(f"/auth/github/callback?installation_id=4244&state={state}", follow_redirects=False)
    assert db.get_repo(rid)["connected"] == 1


def test_an_unsigned_installation_webhook_changes_nothing(client, monkeypatch):
    tid = db.upsert_account_from_install("4245", "octo")
    rid = db.create_repo(tid, "o/site", "https://site.test")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    body = json.dumps({"action": "deleted", "installation": {"id": 4245}}).encode()
    r = client.post("/webhooks/github", content=body,
                    headers={"X-Hub-Signature-256": "sha256=deadbeef",
                             "X-GitHub-Event": "installation"})
    assert r.status_code == 401 and db.get_repo(rid)["connected"] == 1
