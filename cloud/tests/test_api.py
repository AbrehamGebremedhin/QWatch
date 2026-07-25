"""API auth, run creation with SSRF gating, tenant-scoped status. Worker is stubbed —
these test the HTTP layer, not real browser runs."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from qwatch_cloud import api, db, github, security, tiers, worker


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
