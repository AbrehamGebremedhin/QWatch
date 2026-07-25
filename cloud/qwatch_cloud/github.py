"""GitHub App integration: user login (OAuth), app-JWT → installation tokens for reading a
tenant's repos and filing issues, and webhook signature verification.

Network calls (token exchange, installation token, repo list) are thin urllib wrappers —
same posture as the engine's gh_tools; the pure crypto/URL logic is what's unit-tested. The
app JWT is RS256, minted with `cryptography` (already a dep) so no PyJWT is pulled in."""

import base64
import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from . import config

API = "https://api.github.com"


# -- user login (OAuth) -------------------------------------------------------

def install_url(state):
    """Where to send a user to install the app on their account/org (and, with 'Request user
    authorization during installation' on, come back with a code we can identify them by)."""
    return (f"https://github.com/apps/{config.github_app_slug()}/installations/new"
            f"?state={urllib.parse.quote(state, safe='')}")


def exchange_code(code):
    """Trade the OAuth callback code for a user access token."""
    body = urllib.parse.urlencode({
        "client_id": config.github_client_id(),
        "client_secret": config.github_client_secret(),
        "code": code,
    }).encode()
    req = urllib.request.Request("https://github.com/login/oauth/access_token", body,
                                 {"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read()).get("access_token", "")


def github_user(user_token):
    """The logged-in user's {login, id} for the OAuth user token."""
    req = urllib.request.Request(f"{API}/user", headers={
        "Authorization": f"Bearer {user_token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        u = json.loads(r.read())
    return {"login": u.get("login", ""), "id": u.get("id")}


# -- app JWT → installation token --------------------------------------------

def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def app_jwt():
    """A short-lived RS256 JWT identifying the app itself (GitHub requires iat back-dated 60s,
    exp within 10 min). Used only to obtain installation tokens."""
    key = serialization.load_pem_private_key(config.github_private_key().encode(), password=None)
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {"iat": now - 60, "exp": now + 540, "iss": config.github_app_id()}
    signing_input = _b64(json.dumps(header).encode()) + b"." + _b64(json.dumps(payload).encode())
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return (signing_input + b"." + _b64(sig)).decode()


def installation_token(installation_id):
    """A ~1h token scoped to one installation, for reading its repos / filing issues."""
    req = urllib.request.Request(
        f"{API}/app/installations/{installation_id}/access_tokens", b"",
        {"Authorization": f"Bearer {app_jwt()}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())["token"]


def list_repos(installation_id):
    """Full names of the repos this installation can access, e.g. ['owner/site', ...]."""
    token = installation_token(installation_id)
    req = urllib.request.Request(f"{API}/installation/repositories?per_page=100", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    return [x["full_name"] for x in data.get("repositories", [])]


# -- webhook signature --------------------------------------------------------

def push_branch(ref):
    """'refs/heads/main' -> 'main'; None for tags/other refs (we only QA branch pushes)."""
    prefix = "refs/heads/"
    return ref[len(prefix):] if ref and ref.startswith(prefix) else None


def verify_webhook(body, signature_header):
    """Constant-time check of the X-Hub-Signature-256 header against the shared secret. Returns
    False on any missing/short/mismatched signature — a bad signature must never enqueue a run."""
    secret = config.github_webhook_secret()
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)
