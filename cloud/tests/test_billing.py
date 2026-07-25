"""Stripe webhook signature verification — a bad or stale signature must never change a tier."""

import hashlib
import hmac
import json
import time

from qwatch_cloud import billing


def _sign(payload, secret, t=None):
    t = t or int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={t},v1={sig}"


def test_verify_event_accepts_valid_signature(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec")
    payload = json.dumps({"type": "checkout.session.completed"}).encode()
    ev = billing.verify_event(payload, _sign(payload, "whsec"))
    assert ev["type"] == "checkout.session.completed"


def test_verify_event_rejects_bad_stale_and_missing(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec")
    payload = b'{"type":"x"}'
    assert billing.verify_event(payload, "t=9999999999,v1=deadbeef") is None      # wrong signature
    assert billing.verify_event(payload, _sign(payload, "whsec", t=1)) is None     # stale timestamp
    assert billing.verify_event(payload, None) is None                            # no header
