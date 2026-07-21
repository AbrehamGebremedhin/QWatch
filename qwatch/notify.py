"""Send run summaries to configured channels. Secrets come from env vars."""

import json
import smtplib
import urllib.request
from email.message import EmailMessage

from .config import secret


def _post(url, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).read()


def send(channels, cfg, text):
    """Dispatch summary text to each non-file channel; report per-channel errors, never crash the run."""
    for ch in channels:
        if ch in ("markdown", "html"):
            continue
        try:
            if ch == "telegram":
                _post(f"https://api.telegram.org/bot{secret('TELEGRAM_BOT_TOKEN')}/sendMessage",
                      {"chat_id": cfg["notify"]["telegram"]["chat_id"], "text": text})
            elif ch == "slack":
                _post(secret("SLACK_WEBHOOK_URL"), {"text": text})
            elif ch == "discord":
                _post(secret("DISCORD_WEBHOOK_URL"), {"content": text})
            elif ch == "email":
                e = cfg["notify"]["email"]
                msg = EmailMessage()
                msg["Subject"] = text.split("\n", 1)[0]
                msg["From"], msg["To"] = e["from_addr"], e["to_addr"]
                msg.set_content(text)
                with smtplib.SMTP(e["smtp_host"], e.get("smtp_port", 587)) as s:
                    s.starttls()
                    s.login(e.get("smtp_user") or e["from_addr"], secret("SMTP_PASSWORD"))
                    s.send_message(msg)
            else:
                print(f"[notify] unknown channel: {ch}")
                continue
            print(f"[notify] sent to {ch}")
        except Exception as ex:
            print(f"[notify] {ch} failed: {ex}")
