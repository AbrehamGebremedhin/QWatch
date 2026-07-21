"""Send run summaries to configured channels, and file GitHub issues for new failures.
Secrets come from env vars."""

import json
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage

from .config import secret


def _post(url, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).read()


MARKER = "<!-- qwatch -->"  # hidden tag in issue bodies so we recognize and don't duplicate our own


def _issue_body(r):
    lines = [MARKER, f"**Severity:** {r.get('severity', 'major')}",
             f"**Expected:** {r.get('expected', '')}", f"**Actual:** {r.get('actual') or r['reason']}", ""]
    if r.get("suspect"):
        lines += [f"**Suspected cause:** {r['suspect']}", ""]
    lines.append("**Steps:**")
    lines += [f"{i}. `{s['action']}` {s['args']} → {s['result']}" for i, s in enumerate(r.get("steps", []), 1)]
    if r.get("evidence"):
        lines += ["", "**Issues detected:**"] + [f"- {e}" for e in r["evidence"]]
    lines += ["", "_Filed by QWatch._"]
    return "\n".join(lines)


def file_issues(cfg, new_failures):
    """Open a GitHub issue per new failure, skipping any our marker already exists for.
    Opt-in: needs [issues] repo = 'owner/name' and a GITHUB_TOKEN with issues:write."""
    repo = cfg["issues"]["repo"]
    token = secret("GITHUB_TOKEN")
    try:
        existing = _open_issue_titles(repo, token)
    except Exception as ex:
        print(f"[issues] could not read existing issues: {ex}")
        return
    for r in new_failures:
        title = f"[QWatch] {r['id']}: {r['title']}"
        if title in existing:
            print(f"[issues] already filed: {r['id']}")
            continue
        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/issues",
                json.dumps({"title": title, "body": _issue_body(r), "labels": ["qwatch"]}).encode(),
                {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                print(f"[issues] filed #{json.load(resp)['number']} for {r['id']}")
        except Exception as ex:
            print(f"[issues] {r['id']} failed: {ex}")


def _open_issue_titles(repo, token):
    q = urllib.parse.quote(f"repo:{repo} is:issue is:open label:qwatch")
    req = urllib.request.Request(f"https://api.github.com/search/issues?q={q}&per_page=100",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return {it["title"] for it in json.load(resp).get("items", [])}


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
