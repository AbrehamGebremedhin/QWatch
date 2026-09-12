import json
from types import SimpleNamespace as NS

import pytest

from qwatch_action import main as main_mod


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith(("GITHUB_", "INPUT_")):
            monkeypatch.delenv(k, raising=False)


def _event_file(tmp_path, event):
    p = tmp_path / "event.json"
    p.write_text(json.dumps(event), encoding="utf-8")
    return p


def test_write_ci_config_layers_url_over_committed_toml(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    toml = tmp_path / "qwatch.toml"
    toml.write_text('[target]\nrepo = "."\nurl = "http://old/"\n\n[llm]\nmodel = "x"\n',
                    encoding="utf-8")
    out = main_mod.write_ci_config("https://new.example.com", toml_path=toml,
                                   out_path=tmp_path / ".qwatch" / "ci.toml")
    import tomllib
    cfg = tomllib.loads(out.read_text(encoding="utf-8"))
    assert cfg["target"]["url"] == "https://new.example.com"
    assert cfg["target"]["repo"] == "."
    assert cfg["llm"]["model"] == "x"


def test_write_ci_config_works_with_no_committed_toml(tmp_path):
    out = main_mod.write_ci_config("https://new.example.com", toml_path=tmp_path / "missing.toml",
                                   out_path=tmp_path / ".qwatch" / "ci.toml")
    import tomllib
    assert tomllib.loads(out.read_text(encoding="utf-8"))["target"]["url"] == "https://new.example.com"


def test_fork_pr_is_a_silent_noop(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    event = {"pull_request": {"number": 5,
                              "head": {"repo": {"full_name": "someone/fork"}},
                              "base": {"repo": {"full_name": "acme/site"}}}}
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(_event_file(tmp_path, event)))
    called = []
    monkeypatch.setattr(main_mod, "_run_qwatch", lambda *a, **kw: called.append(a) or NS(returncode=0))
    assert main_mod.main() == 0
    assert called == []  # never even attempted to run the engine


def test_bootstrap_run_plans_and_posts_a_neutral_check(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")

    def fake_run(*args, config_path):
        assert args == ("plan",)
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    posted = []
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run",
                        lambda *a, **kw: posted.append((a, kw)))
    assert main_mod.main() == 0
    (args, kw) = posted[0]
    assert kw["conclusion"] == "neutral"


def test_pr_run_reads_history_only_and_reports_via_check_and_comment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    event = {"pull_request": {"number": 9,
                              "head": {"repo": {"full_name": "o/r"}},
                              "base": {"repo": {"full_name": "o/r"}}}}
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(_event_file(tmp_path, event)))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://pr.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")

    def fake_run(*args, config_path):
        assert "--history-only-read" in args
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "pass"}]}),
                                         encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    checks, comments, history_commits = [], [], []
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run",
                        lambda *a, **kw: checks.append(kw))
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment",
                        lambda *a, **kw: comments.append(a))
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: history_commits.append(a))

    assert main_mod.main() == 0
    assert checks[0]["conclusion"] == "success"
    assert comments  # a PR comment was posted
    assert history_commits == []  # a PR run must never commit history back


def test_default_branch_run_commits_history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")

    def fake_run(*args, config_path):
        assert "--history-only-read" not in args
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "fail"}]}),
                                         encoding="utf-8")
        return NS(returncode=1)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment", lambda *a, **kw: None)
    history_commits = []
    monkeypatch.setattr(main_mod, "commit_history", lambda branch: history_commits.append(branch))

    assert main_mod.main() == 1  # a real failure fails the build
    assert history_commits == ["main"]


def test_lens_upload_fires_when_configured(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_LENS_URL", "https://api.example.com")
    monkeypatch.setenv("INPUT_LENS_TOKEN", "ingest-tok")

    def fake_run(*args, config_path):
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "pass"}]}),
                                         encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: None)
    uploads = []
    monkeypatch.setattr(main_mod.lens, "zip_qwatch_dir", lambda qdir: b"zip")
    monkeypatch.setattr(main_mod.lens, "upload",
                        lambda url, token, full_name, sha, data: uploads.append((url, token, full_name, sha)))

    assert main_mod.main() == 0
    assert uploads == [("https://api.example.com", "ingest-tok", "o/r", "abc123")]


def test_lens_upload_skipped_without_both_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_LENS_URL", "https://api.example.com")  # token missing

    def fake_run(*args, config_path):
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "pass"}]}),
                                         encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.lens, "upload", lambda *a, **kw: pytest.fail("should not upload"))

    assert main_mod.main() == 0


def test_lens_upload_failure_does_not_fail_the_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_LENS_URL", "https://api.example.com")
    monkeypatch.setenv("INPUT_LENS_TOKEN", "ingest-tok")

    def fake_run(*args, config_path):
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "pass"}]}),
                                         encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: None)

    def boom(*a, **kw):
        raise OSError("lens unreachable")

    monkeypatch.setattr(main_mod.lens, "zip_qwatch_dir", lambda qdir: b"zip")
    monkeypatch.setattr(main_mod.lens, "upload", boom)

    assert main_mod.main() == 0  # the CI check already ran; a lens outage is a degradation, not a failure


def test_auth_expired_run_does_not_fail_the_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")

    def fake_run(*args, config_path):
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(
            json.dumps({"results": [{"id": "a", "verdict": "fail"}], "auth_expired": True}),
            encoding="utf-8")
        return NS(returncode=3)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: None)
    assert main_mod.main() == 0


def test_no_target_url_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    assert main_mod.main() == 1
