import smtplib
from unittest.mock import MagicMock

from qwatch import notify

TEXT = "QWatch: 1/2 passed\nfail detail\nreport"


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
