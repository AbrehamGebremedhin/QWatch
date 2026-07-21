import json
import smtplib
from unittest.mock import MagicMock

from qwatch import notify

TEXT = "QWatch: 1/2 passed\nfail detail\nreport"


class _Resp:
    def __init__(self, data=b""):
        self._d = data

    def __enter__(self):
        return self

    def __exit__(self, *e):
        return False

    def read(self):
        return self._d


def test_dispatch_posts_right_payloads(monkeypatch, cfg):
    calls = []
    monkeypatch.setattr(notify, "_post", lambda url, payload: calls.append((url, payload)))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TT")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack/x")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord/x")
    cfg["notify"] = {"telegram": {"chat_id": "42"}}
    notify.send(["markdown", "html", "telegram", "slack", "discord"], cfg, TEXT)
    assert len(calls) == 3  # markdown/html are file channels, skipped
    tg, slack, discord = calls
    assert "botTT/sendMessage" in tg[0] and tg[1] == {"chat_id": "42", "text": TEXT}
    assert slack == ("https://hooks.slack/x", {"text": TEXT})
    assert discord == ("https://discord/x", {"content": TEXT})


def test_channel_error_never_crashes_the_run(monkeypatch, cfg, capsys):
    def boom(url, payload):
        raise OSError("net down")

    monkeypatch.setattr(notify, "_post", boom)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "u")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "u")
    notify.send(["slack", "discord"], cfg, TEXT)  # must not raise
    assert capsys.readouterr().out.count("failed: net down") == 2


def test_unknown_channel_reported(cfg, capsys):
    notify.send(["pager"], cfg, TEXT)
    assert "unknown channel: pager" in capsys.readouterr().out


def test_file_issues_dedupes_and_posts(monkeypatch, cfg, capsys):
    cfg["issues"] = {"repo": "o/r"}
    monkeypatch.setenv("GITHUB_TOKEN", "gh")
    monkeypatch.setattr(notify, "_open_issue_titles", lambda repo, token: {"[QWatch] a: Existing"})
    posted = []

    def fake_urlopen(req, timeout=None):
        posted.append(json.loads(req.data))
        return _Resp(b'{"number": 5}')

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    failures = [
        {"id": "a", "title": "Existing", "reason": "x", "expected": "e"},  # already filed -> skip
        {"id": "b", "title": "New bug", "reason": "boom", "expected": "e", "severity": "blocker",
         "actual": "error page", "suspect": "coupon.py",
         "steps": [{"action": "goto", "args": "/", "result": "URL: /"}], "evidence": ["HTTP 500"]},
    ]
    notify.file_issues(cfg, failures)
    assert len(posted) == 1  # 'a' deduped
    assert posted[0]["title"] == "[QWatch] b: New bug" and posted[0]["labels"] == ["qwatch"]
    body = posted[0]["body"]
    assert "blocker" in body and "coupon.py" in body and "HTTP 500" in body and notify.MARKER in body
    out = capsys.readouterr().out
    assert "already filed: a" in out and "filed #5 for b" in out


def test_file_issues_survives_search_failure(monkeypatch, cfg, capsys):
    cfg["issues"] = {"repo": "o/r"}
    monkeypatch.setenv("GITHUB_TOKEN", "gh")

    def boom(repo, token):
        raise OSError("403")

    monkeypatch.setattr(notify, "_open_issue_titles", boom)
    notify.file_issues(cfg, [{"id": "b", "title": "x", "reason": "y", "expected": "e"}])  # must not raise
    assert "could not read existing issues" in capsys.readouterr().out


def test_email(monkeypatch, cfg):
    smtp = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP", smtp)
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    cfg["notify"] = {"email": {"smtp_host": "smtp.test", "from_addr": "a@b", "to_addr": "c@d"}}
    notify.send(["email"], cfg, TEXT)
    smtp.assert_called_once_with("smtp.test", 587)
    s = smtp.return_value.__enter__.return_value
    s.starttls.assert_called_once()
    s.login.assert_called_once_with("a@b", "pw")
    msg = s.send_message.call_args[0][0]
    assert msg["Subject"] == "QWatch: 1/2 passed" and msg["To"] == "c@d"
