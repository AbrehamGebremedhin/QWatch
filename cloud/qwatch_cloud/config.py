"""Settings, read from the environment on each call so tests can vary them freely."""

import os
from pathlib import Path


def db_path():
    return Path(os.environ.get("QWATCH_CLOUD_DB", "cloud.db"))


def storage_root():
    return Path(os.environ.get("QWATCH_CLOUD_STORAGE", "storage"))


def secret_key():
    """Fernet key for encrypting tenant secrets at rest. No default — a missing key is fatal,
    never silently downgraded to plaintext."""
    k = os.environ.get("QWATCH_CLOUD_SECRET_KEY")
    if not k:
        raise RuntimeError("QWATCH_CLOUD_SECRET_KEY not set (generate one: qwatch-cloud gen-key)")
    return k.encode()


def llm_key():
    """The platform's own LLM API key — the engine bills against this, so COGS stays ours."""
    return os.environ.get("QWATCH_CLOUD_LLM_KEY", "")


def allow_private_targets():
    """Escape hatch for local dev only — lets runs target loopback/private IPs. Never set in prod."""
    return os.environ.get("QWATCH_CLOUD_ALLOW_PRIVATE") == "1"


def job_timeout():
    return int(os.environ.get("QWATCH_CLOUD_JOB_TIMEOUT", "1800"))
