"""Turn an account's configured notification channels into what a run needs: the engine's
channel list, its [notify.*] config tables, and the secret env vars. Channel secrets are
decrypted only here, into the run — the API never returns them (the one exception is a run's
own env handed to the account's own local runner agent).

The engine already sends telegram/slack/discord (qwatch/notify.py); this just supplies
the config it reads."""

import json
import urllib.error
import urllib.request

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


def send_slack(account_id, tier, text, post=None):
    """Post text to the account's configured Slack webhook, if any and if the tier allows it —
    used by the lens itself on ingestion (§IMPL-3 stage 3), independent of whatever the CI run's
    own qwatch.toml did or didn't configure. Never raises: a notification failure must not fail
    the ingest that triggered it."""
    if "slack" not in set(tiers.get(tier).get("channels", [])):
        return
    webhook = next((security.decrypt(ch["secret_enc"]) for ch in db.list_channels(account_id)
                    if ch["kind"] == "slack" and ch["secret_enc"]), None)
    if not webhook:
        return
    _post = post or _post_json
    try:
        _post(webhook, {"text": text})
    except Exception as ex:
        print(f"[slack] failed: {ex}")


def _post_json(url, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).read()
