"""API auth, run creation with SSRF gating, tenant-scoped status. Worker is stubbed —
these test the HTTP layer, not real browser runs."""

import pytest
from fastapi.testclient import TestClient

from qwatch_cloud import api, db, security, tiers, worker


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
