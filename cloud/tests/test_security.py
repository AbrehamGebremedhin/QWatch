"""SSRF guard, secret round-trip, API-key hashing — the security-critical surface."""

import pytest

from qwatch_cloud import security


def _resolves_to(monkeypatch, ip):
    monkeypatch.setattr(security.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", (ip, 443))])


@pytest.mark.parametrize("ip", [
    "127.0.0.1",        # loopback
    "10.0.0.5",         # private
    "192.168.1.1",      # private
    "169.254.169.254",  # link-local — cloud metadata endpoint
    "0.0.0.0",          # unspecified
])
def test_ssrf_blocks_non_public_targets(monkeypatch, ip):
    _resolves_to(monkeypatch, ip)
    with pytest.raises(ValueError):
        security.validate_target_url("https://evil.example.com")


def test_ssrf_allows_public_target(monkeypatch):
    _resolves_to(monkeypatch, "93.184.216.34")
    assert security.validate_target_url("https://example.com") == "https://example.com"


def test_ssrf_rejects_non_http_scheme():
    with pytest.raises(ValueError):
        security.validate_target_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        security.validate_target_url("gopher://x")


def test_ssrf_allow_private_escape_hatch(monkeypatch):
    _resolves_to(monkeypatch, "127.0.0.1")
    assert security.validate_target_url("http://localhost", allow_private=True)


def test_secret_round_trip_and_ciphertext_differs():
    token = security.encrypt("ghp_supersecret")
    assert token != "ghp_supersecret"  # stored encrypted, not plaintext
    assert security.decrypt(token) == "ghp_supersecret"


def test_api_key_hash_and_verify():
    key = security.new_api_key()
    assert key.startswith("qw_")
    h = security.hash_key(key)
    assert h != key and security.verify_key(key, h)
    assert not security.verify_key("qw_wrong", h)


def test_report_token_round_trips_and_is_scoped_to_the_run():
    token = security.sign_report_token("run-1")
    assert security.read_report_token(token, "run-1", max_age=60)
    assert not security.read_report_token(token, "run-2", max_age=60)  # a different run's id


def test_report_token_expires(monkeypatch):
    import time
    token = security.sign_report_token("run-1")
    real_time = time.time()
    # Fernet's own ttl check reads time.time() internally; fast-forward past both the max_age
    # and its ~60s clock-skew tolerance rather than sleeping for real in a test
    monkeypatch.setattr(time, "time", lambda: real_time + 3600)
    assert not security.read_report_token(token, "run-1", max_age=60)


def test_report_token_rejects_garbage():
    assert not security.read_report_token("not-a-real-token", "run-1", max_age=60)
