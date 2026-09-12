"""Turn an account's configured notification channels into what a run needs: the engine's
channel list, its [notify.*] config tables, and the secret env vars. Channel secrets are
decrypted only here, into the run — the API never returns them (the one exception is a run's
own env handed to the account's own local runner agent).

The engine already sends telegram/slack/discord (qwatch/notify.py); this just supplies
the config it reads."""

import json

from . import db, security, tiers

# kind -> the env var the engine reads its secret from
SECRET_ENV = {"telegram": "TELEGRAM_BOT_TOKEN", "slack": "SLACK_WEBHOOK_URL",
              "discord": "DISCORD_WEBHOOK_URL"}

KINDS = tuple(SECRET_ENV)


def resolve(account_id, tier):
    """(names, notify_sections, env_secrets) for the tier-allowed channels this account has set.
    names   -> added to [report] channels
    notify_sections -> extra {'notify.telegram': {...}} config tables
    env_secrets     -> {'TELEGRAM_BOT_TOKEN': ...} injected into the run's environment"""
    allowed = set(tiers.get(tier).get("channels", []))
    names, notify, env = [], {}, {}
    for ch in db.list_channels(account_id):
        kind = ch["kind"]
        if kind not in KINDS:
            continue  # unknown/retired channel kind stored from before a cut — never crash a run
        if kind not in allowed:
            continue  # the plan tier doesn't include this channel
        cfg = json.loads(ch["config_json"] or "{}")
        secret = security.decrypt(ch["secret_enc"]) if ch["secret_enc"] else ""
        names.append(kind)
        if kind == "telegram":
            notify["notify.telegram"] = {"chat_id": cfg.get("chat_id", "")}
        if secret:
            env[SECRET_ENV[kind]] = secret
    return names, notify, env
