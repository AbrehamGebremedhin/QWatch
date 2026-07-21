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
