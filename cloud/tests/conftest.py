"""Point every test at a throwaway DB/storage and a fresh secret key."""

import pytest
from cryptography.fernet import Fernet

from qwatch_cloud import db


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("QWATCH_CLOUD_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("QWATCH_CLOUD_DB", str(tmp_path / "cloud.db"))
    monkeypatch.setenv("QWATCH_CLOUD_STORAGE", str(tmp_path / "storage"))
    # TestClient speaks plain http://testserver, and httpx drops Secure cookies on it. Real
    # browsers treat http://localhost as a secure context, so prod/dev keep Secure on.
    monkeypatch.setenv("QWATCH_CLOUD_COOKIE_INSECURE", "1")
    db.init_db()
    yield
