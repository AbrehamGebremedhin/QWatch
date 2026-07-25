"""Stripe subscriptions: start a Checkout session for a paid tier, and verify incoming webhook
events that move an account between tiers. Plain HTTP via urllib + stdlib HMAC — no Stripe SDK,
same posture as github.py. Tier ENFORCEMENT already lives in tiers.py; this only sets the tier."""

import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request

from . import config


def create_checkout_session(account_id, tier, customer_id=None):
    """Create a subscription Checkout session and return its hosted URL. The tier is stamped on
    both the session and the subscription metadata so every later webhook knows what to set."""
    price = config.stripe_price(tier)
    if not price:
        raise ValueError(f"no Stripe price configured for tier '{tier}' (set STRIPE_PRICE_{tier.upper()})")
    fields = {
        "mode": "subscription",
        "line_items[0][price]": price,
        "line_items[0][quantity]": "1",
        "success_url": config.billing_success_url(),
        "cancel_url": config.billing_cancel_url(),
        "client_reference_id": account_id,
        "metadata[account_id]": account_id,
        "metadata[tier]": tier,
        "subscription_data[metadata][account_id]": account_id,
        "subscription_data[metadata][tier]": tier,
    }
    if customer_id:
        fields["customer"] = customer_id
    req = urllib.request.Request(
        "https://api.stripe.com/v1/checkout/sessions",
        urllib.parse.urlencode(fields).encode(),
        {"Authorization": f"Bearer {config.stripe_secret_key()}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())["url"]


def verify_event(payload, sig_header, tolerance=300):
    """Validate a Stripe webhook (Stripe-Signature: t=..,v1=..) and return the parsed event, or
    None on any failure. A bad signature or stale timestamp must never change a tier."""
    secret = config.stripe_webhook_secret()
    if not secret or not sig_header:
        return None
    parts = dict(p.split("=", 1) for p in sig_header.split(",") if "=" in p)
    t, v1 = parts.get("t"), parts.get("v1")
    if not t or not v1:
        return None
    expected = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, v1):
        return None
    try:
        if abs(time.time() - int(t)) > tolerance:  # replay guard
            return None
    except ValueError:
        return None
    return json.loads(payload)
