"""GitHub App pure logic: app-JWT minting, webhook signature, install URL. Network calls
(token exchange, repo list) are not exercised here — they're thin urllib wrappers."""

import base64
import hashlib
import hmac
import json

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from qwatch_cloud import github


def _unb64(seg):
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))


def _pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return key, pem


def test_app_jwt_is_valid_rs256(monkeypatch):
    key, pem = _pem()
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", pem)

    h, p, s = github.app_jwt().split(".")
    payload = json.loads(_unb64(p))
    assert payload["iss"] == "12345" and payload["exp"] > payload["iat"]
    # signature verifies against the public key — raises if forged/corrupt
    key.public_key().verify(_unb64(s), f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_private_key_env_accepts_a_file_path(monkeypatch, tmp_path):
    _, pem = _pem()
    f = tmp_path / "app.pem"
    f.write_text(pem)
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", str(f))
    from qwatch_cloud import config
    assert "BEGIN" in config.github_private_key()  # read from the file, not the literal path


def test_verify_webhook(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "shh")
    body = b'{"ref":"refs/heads/main"}'
    good = "sha256=" + hmac.new(b"shh", body, hashlib.sha256).hexdigest()
    assert github.verify_webhook(body, good) is True
    assert github.verify_webhook(body, "sha256=deadbeef") is False
    assert github.verify_webhook(body, None) is False
    assert github.verify_webhook(body, good.replace("sha256=", "")) is False  # wrong format


def test_install_url_carries_slug_and_state(monkeypatch):
    monkeypatch.setenv("GITHUB_APP_SLUG", "qwatch-qa")
    url = github.install_url("st/ate 1")
    assert "apps/qwatch-qa/installations/new" in url and "state=st%2Fate%201" in url
