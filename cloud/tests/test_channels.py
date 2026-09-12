"""Channel resolution: configured channels -> engine channel list, [notify.*] config, secret env."""

import json

from qwatch_cloud import channels, db, security


def test_resolve_builds_names_notify_and_env():
    tid = db.create_tenant("acme", "h", tier="pro")
    db.create_channel(tid, "telegram", json.dumps({"chat_id": "123"}), security.encrypt("bot-tok"))
    db.create_channel(tid, "slack", json.dumps({}), security.encrypt("https://hooks.slack/x"))
    names, notify, env = channels.resolve(tid, "pro")
    assert set(names) == {"telegram", "slack"}
    assert notify["notify.telegram"]["chat_id"] == "123"
    assert env["TELEGRAM_BOT_TOKEN"] == "bot-tok" and env["SLACK_WEBHOOK_URL"] == "https://hooks.slack/x"


def test_resolve_drops_channels_not_allowed_by_tier():
    tid = db.create_tenant("freebie", "h", tier="free")  # free = markdown/html only
    db.create_channel(tid, "telegram", json.dumps({"chat_id": "1"}), security.encrypt("t"))
    assert channels.resolve(tid, "free") == ([], {}, {})


def test_resolve_ignores_an_unknown_stored_kind():
    """A retired channel kind (e.g. email, cut in docs/IMPL-1-CUTS-AND-HOLDS.md) left over in
    the table from before the cut must never crash a run — it's silently skipped."""
    tid = db.create_tenant("acme2", "h", tier="max")
    db.create_channel(tid, "email", json.dumps({"smtp_host": "smtp.x"}), security.encrypt("pw"))
    assert channels.resolve(tid, "max") == ([], {}, {})


# -- §IMPL-3 stage 3: the lens posts to Slack itself on ingestion --------------

def test_send_slack_posts_to_the_configured_webhook():
    tid = db.create_tenant("acme3", "h", tier="pro")
    db.create_channel(tid, "slack", json.dumps({}), security.encrypt("https://hooks.slack/x"))
    calls = []
    channels.send_slack(tid, "pro", "hello", post=lambda url, payload: calls.append((url, payload)))
    assert calls == [("https://hooks.slack/x", {"text": "hello"})]


def test_send_slack_noop_without_a_configured_channel():
    tid = db.create_tenant("acme4", "h", tier="pro")
    calls = []
    channels.send_slack(tid, "pro", "hello", post=lambda *a: calls.append(a))
    assert calls == []


def test_send_slack_noop_when_tier_does_not_allow_it():
    tid = db.create_tenant("acme5", "h", tier="free")
    db.create_channel(tid, "slack", json.dumps({}), security.encrypt("https://hooks.slack/x"))
    calls = []
    channels.send_slack(tid, "free", "hello", post=lambda *a: calls.append(a))
    assert calls == []


def test_send_slack_never_raises_on_post_failure():
    tid = db.create_tenant("acme6", "h", tier="pro")
    db.create_channel(tid, "slack", json.dumps({}), security.encrypt("https://hooks.slack/x"))

    def boom(url, payload):
        raise OSError("net down")

    channels.send_slack(tid, "pro", "hello", post=boom)  # must not raise
