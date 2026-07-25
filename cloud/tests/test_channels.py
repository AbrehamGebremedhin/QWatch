"""Channel resolution: configured channels -> engine channel list, [notify.*] config, secret env."""

import json

from qwatch_cloud import channels, db, security


def test_resolve_builds_names_notify_and_env():
    tid = db.create_tenant("acme", "h", tier="pro")
    db.create_channel(tid, "telegram", json.dumps({"chat_id": "123"}), security.encrypt("bot-tok"))
    db.create_channel(tid, "email",
                      json.dumps({"smtp_host": "smtp.x", "smtp_port": 587,
                                  "from_addr": "a@x", "to_addr": "b@x"}), security.encrypt("pw"))
    names, notify, env = channels.resolve(tid, "pro")
    assert set(names) == {"telegram", "email"}
    assert notify["notify.telegram"]["chat_id"] == "123"
    assert notify["notify.email"]["smtp_host"] == "smtp.x" and notify["notify.email"]["smtp_port"] == 587
    assert env["TELEGRAM_BOT_TOKEN"] == "bot-tok" and env["SMTP_PASSWORD"] == "pw"


def test_resolve_drops_channels_not_allowed_by_tier():
    tid = db.create_tenant("freebie", "h", tier="free")  # free = markdown/html only
    db.create_channel(tid, "telegram", json.dumps({"chat_id": "1"}), security.encrypt("t"))
    assert channels.resolve(tid, "free") == ([], {}, {})
