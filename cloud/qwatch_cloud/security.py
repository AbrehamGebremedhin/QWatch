"""The parts where lazy stops applying: SSRF-guarding customer target URLs, encrypting
tenant secrets at rest, and hashing API keys. Do not simplify these away."""

import hashlib
import hmac
import ipaddress
import secrets as _secrets
import socket
from urllib.parse import urlparse

from cryptography.fernet import Fernet

from . import config


def validate_target_url(url, allow_private=False):
    """Reject anything a run must not point a browser at. Runs execute against customer-supplied
    URLs, so an unguarded target is an SSRF machine — resolve the host and refuse non-public IPs
    (loopback, private, link-local incl. cloud metadata 169.254.169.254, reserved, multicast).

    This is a necessary but not sufficient defense: DNS can rebind between this check and the
    actual fetch (TOCTOU). Production must ALSO egress-filter the browser's network at the
    container level — see README. Returns the url on success, raises ValueError on rejection."""
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise ValueError("target url must be http or https")
    if not p.hostname:
        raise ValueError("target url has no host")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise ValueError(f"cannot resolve target host: {e}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not allow_private and (ip.is_private or ip.is_loopback or ip.is_link_local
                                  or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError(f"target resolves to a non-public address ({ip}) — blocked")
    return url


# -- secrets at rest ----------------------------------------------------------

def encrypt(plaintext):
    return Fernet(config.secret_key()).encrypt(plaintext.encode()).decode()


def decrypt(token):
    return Fernet(config.secret_key()).decrypt(token.encode()).decode()


# -- browser sessions (dashboard login) ---------------------------------------
# Reuse the Fernet key: an encrypted+authenticated token carrying the account id, with a TTL
# checked on read. No session table needed.

def sign_session(tenant_id):
    return Fernet(config.secret_key()).encrypt(tenant_id.encode()).decode()


def read_session(cookie, max_age=None):
    try:
        return Fernet(config.secret_key()).decrypt(cookie.encode(), ttl=max_age).decode()
    except Exception:
        return None


# -- signed report links (the lens serves customer-authored HTML) -------------
# §IMPL-3 stage 3 / docs/IMPL-1-CUTS-AND-HOLDS.md hold B.1. A report link needs to work when
# pasted into Slack or a PR comment — for someone with no dashboard session at all — and opening
# one directly (not sandboxed in the dashboard's iframe) must never carry the account's session
# cookie into untrusted, customer-authored HTML. The signed token is the only credential; it
# proves "authorized to view this one run's report until it expires," nothing more.

def sign_report_token(jid):
    return Fernet(config.secret_key()).encrypt(jid.encode()).decode()


def read_report_token(token, jid, max_age):
    try:
        decrypted = Fernet(config.secret_key()).decrypt(token.encode(), ttl=max_age).decode()
    except Exception:
        return False
    return decrypted == jid


# -- api keys (store only the hash) -------------------------------------------

def new_api_key():
    return "qw_" + _secrets.token_urlsafe(32)


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def verify_key(key, stored_hash):
    return hmac.compare_digest(hash_key(key), stored_hash)
