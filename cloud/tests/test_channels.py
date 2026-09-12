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
