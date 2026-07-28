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


def agent_lease_ttl():
    """How long a local job may go without a progress post before it is treated as abandoned.
    Generous on purpose: the agent posts between cases, and one case can legitimately run for
    minutes — reaping a healthy long run is worse than reporting a dead one slowly."""
    return int(os.environ.get("QWATCH_CLOUD_AGENT_LEASE_TTL", "600"))


# -- GitHub App (self-serve connect, repo list, webhooks) ---------------------

def github_app_id():
    return os.environ.get("GITHUB_APP_ID", "")


def github_app_slug():
    """The app's URL slug, for the install link https://github.com/apps/<slug>/installations/new."""
    return os.environ.get("GITHUB_APP_SLUG", "")


def github_client_id():
    return os.environ.get("GITHUB_CLIENT_ID", "")


def github_client_secret():
    return os.environ.get("GITHUB_CLIENT_SECRET", "")


def github_webhook_secret():
    return os.environ.get("GITHUB_WEBHOOK_SECRET", "")


def github_private_key():
    """The app's RSA private key (PEM), used to mint the app JWT. The env var may hold the PEM
    text directly, or a path to the .pem file GitHub gives you."""
    v = os.environ.get("GITHUB_APP_PRIVATE_KEY", "")
    if v and "BEGIN" not in v:
        return Path(v).read_text(encoding="utf-8")
    return v


def dashboard_url():
    """Where /auth/github/callback sends the browser after login."""
    return os.environ.get("QWATCH_CLOUD_DASHBOARD_URL", "/")


# -- dashboard origin split (app.<apex> talking to api.<apex>) -----------------

def cors_origins():
    """Explicit origin allowlist for the dashboard. '*' is rejected by browsers alongside
    credentialed requests, so this is a list — never a wildcard."""
    raw = os.environ.get("QWATCH_CLOUD_CORS_ORIGINS", "http://localhost:3000")
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def cookie_domain():
    """Set to the apex ('.qwatch.dev') so a SameSite=Lax session cookie set by api.qwatch.dev is
    sent from app.qwatch.dev — same site, different origin. Empty = host-only (local dev)."""
    return os.environ.get("QWATCH_CLOUD_COOKIE_DOMAIN", "")


def cookie_secure():
    """Secure cookies everywhere except plain-http local dev."""
    return os.environ.get("QWATCH_CLOUD_COOKIE_INSECURE") != "1"


# -- Stripe billing -----------------------------------------------------------

def stripe_secret_key():
    return os.environ.get("STRIPE_SECRET_KEY", "")


def stripe_webhook_secret():
    return os.environ.get("STRIPE_WEBHOOK_SECRET", "")


def stripe_price(tier):
    """Price id for a paid tier, e.g. STRIPE_PRICE_PRO / STRIPE_PRICE_MAX."""
    return os.environ.get(f"STRIPE_PRICE_{tier.upper()}", "")


def billing_success_url():
    return os.environ.get("QWATCH_CLOUD_BILLING_SUCCESS_URL", dashboard_url())


def billing_cancel_url():
    return os.environ.get("QWATCH_CLOUD_BILLING_CANCEL_URL", dashboard_url())
