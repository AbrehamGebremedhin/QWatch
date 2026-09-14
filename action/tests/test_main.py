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


def test_bootstrap_run_opens_a_plan_review_pr_and_links_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")

    def fake_run(*args, config_path):
        (tmp_path / ".qwatch" / "testplan.json").write_text("{}", encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod, "open_plan_review_pr",
                        lambda repo, token, branch, first_plan=True: "https://github.com/o/r/pull/5")
    posted = []
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run",
                        lambda *a, **kw: posted.append(kw))
    assert main_mod.main() == 0
    assert "https://github.com/o/r/pull/5" in posted[0]["summary"]


def test_open_plan_review_pr_commits_and_opens_a_pr(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".qwatch" / "appnotes.md").write_text("notes", encoding="utf-8")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["git", "diff"]:
            return NS(returncode=1)  # there IS a staged diff
        return NS(returncode=0)

    monkeypatch.setattr(main_mod.github_api, "upsert_pr",
                        lambda *a, **kw: "https://github.com/o/r/pull/5")
    url = main_mod.open_plan_review_pr("o/r", "tok", "main", run=fake_run)
    assert url == "https://github.com/o/r/pull/5"
    assert ["git", "checkout", "-B", "qwatch/plan"] in calls
    assert any(c[:2] == ["git", "add"] for c in calls)
    assert any(c[:2] == ["git", "push"] for c in calls)
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == (
        ".qwatch/runs/\n.qwatch/crawl-shots/\n")


def test_open_plan_review_pr_returns_none_when_nothing_changed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".qwatch/runs/\n.qwatch/crawl-shots/\n",
                                         encoding="utf-8")  # already ignored

    url = main_mod.open_plan_review_pr("o/r", "tok", "main",
                                       run=lambda cmd, **kw: NS(returncode=0))
    assert url is None  # "git diff --cached --quiet" returncode 0 means nothing staged differs


def test_open_plan_review_pr_returns_none_when_push_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("{}", encoding="utf-8")

    def fake_run(cmd, **kw):
        if cmd[:2] == ["git", "diff"]:
            return NS(returncode=1)
        if cmd[:2] == ["git", "push"]:
            return NS(returncode=1)
        return NS(returncode=0)

    url = main_mod.open_plan_review_pr("o/r", "tok", "main", run=fake_run)
    assert url is None
    assert "could not push" in capsys.readouterr().out


def test_open_plan_review_pr_no_op_without_a_plan_or_gitignore_change(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text(".qwatch/runs/\n.qwatch/crawl-shots/\n",
                                         encoding="utf-8")  # already ignored
    calls = []
    url = main_mod.open_plan_review_pr("o/r", "tok", "main",
                                       run=lambda cmd, **kw: calls.append(cmd) or NS(returncode=0))
    assert url is None
    assert not any(c[:2] == ["git", "add"] for c in calls)  # nothing existed to stage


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


def test_feature_branch_run_never_writes_or_pushes_history(tmp_path, monkeypatch):
    """A push to a non-default branch is not a default-branch run: `default_branch` rides on every
    push payload, so trusting it alone meant running in history-write mode and then pushing HEAD
    to the default branch — fast-forwarding it to the feature branch's commits (§IMPL-2 2C)."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"repository": {"default_branch": "main"}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("GITHUB_REF_NAME", "feature/x")
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")

    seen_args = []

    def fake_run(*args, config_path):
        seen_args.extend(args)
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": [{"id": "a", "verdict": "pass"}]}),
                                         encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod.github_api, "upsert_pr_comment", lambda *a, **kw: None)
    history_commits = []
    monkeypatch.setattr(main_mod, "commit_history", lambda branch: history_commits.append(branch))

    assert main_mod.main() == 0
    assert "--history-only-read" in seen_args  # read, classify, never record
    assert history_commits == []               # and never pushed anywhere


def _plan_repo(tmp_path, monkeypatch, *, ref="main", replan="true"):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text("[]", encoding="utf-8")
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n',
                                          encoding="utf-8")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"repository": {"default_branch": "main"}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    monkeypatch.setenv("GITHUB_REF_NAME", ref)
    monkeypatch.setenv("INPUT_TARGET_URL", "https://staging.example.com")
    monkeypatch.setenv("INPUT_GITHUB_TOKEN", "tok")
    monkeypatch.setenv("INPUT_REPLAN", replan)


def test_replan_proposes_a_pr_and_never_runs_the_suite(tmp_path, monkeypatch):
    """§IMPL-3 stage 4 gate 4 — a re-plan arrives as a reviewable PR diff, never a silent
    overwrite of the committed suite."""
    _plan_repo(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(main_mod, "_run_qwatch",
                        lambda *a, config_path: seen.append(a) or NS(returncode=0))
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    proposed = {}
    monkeypatch.setattr(main_mod, "open_plan_review_pr",
                        lambda repo, token, base, first_plan=True: proposed.update(
                            base=base, first_plan=first_plan) or "https://pr")

    assert main_mod.main() == 0
    assert seen == [("plan",)]                              # proposed, never executed
    assert proposed == {"base": "main", "first_plan": False}  # and framed as an update


def test_replan_is_ignored_off_the_default_branch(tmp_path, monkeypatch):
    """The plan is a default-branch artifact: a feature branch re-planning would propose a suite
    against a base it was never generated from."""
    _plan_repo(tmp_path, monkeypatch, ref="feature/x")
    seen = []

    def fake_run(*args, config_path):
        seen.append(args)
        rd = tmp_path / ".qwatch" / "runs" / "20260101-000000"
        rd.mkdir(parents=True)
        (rd / "results.json").write_text(json.dumps({"results": []}), encoding="utf-8")
        return NS(returncode=0)

    monkeypatch.setattr(main_mod, "_run_qwatch", fake_run)
    monkeypatch.setattr(main_mod.github_api, "upsert_check_run", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod, "commit_history", lambda *a, **kw: None)
    monkeypatch.setattr(main_mod, "open_plan_review_pr",
                        lambda *a, **kw: pytest.fail("must not propose a plan off the default branch"))

    assert main_mod.main() == 0
    assert seen == [("run", "--history-only-read")]
