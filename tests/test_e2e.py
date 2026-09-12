"""Full pipeline through cli.main(): real config, plan file, browser, reports — only the LLM faked."""

import json
import sys

import pytest
from conftest import FakeClient

from qwatch import cli, llm, planner

CASES = [
    {"id": "home-loads", "area": "smoke", "title": "Home page shows heading",
     "steps": ["open /", "verify heading"], "expected": "Demo Shop heading visible"},
    {"id": "submit-flow", "area": "form", "title": "Submit button gives feedback",
     "steps": ["open /", "click Submit"], "expected": "confirmation appears"},
]

PASS_HOME = [[("goto", '{"path": "/"}')],
             '{"verdict": "pass", "reason": "heading visible"}']
PASS_SUBMIT = [[("goto", '{"path": "/"}')],
               [("click", '{"role": "button", "name": "Submit"}')],
               '{"verdict": "pass", "reason": "Submitted message shown"}']
FAIL_SUBMIT = PASS_SUBMIT[:2] + ['{"verdict": "fail", "reason": "no receipt shown", '
                                 '"severity": "major", "actual": "message area stayed empty"}']


class RoutedClient(FakeClient):
    """Picks the script whose case id appears in the user prompt (one client per case)."""

    def __init__(self, scripts):
        super().__init__([])
        self.scripts = scripts

    def _create(self, model, messages, tools=None):
        if not self.turns:
            user = messages[1]["content"]
            self.turns = next(list(t) for cid, t in self.scripts.items() if cid in user)
        return super()._create(model, messages, tools)


def setup_project(tmp_path, monkeypatch, site, scripts):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text(
        f'[target]\nrepo = "."\nurl = "{site}"\n\n[run]\nworkers = 1\nretries = 0\n')
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text(json.dumps(CASES))
    monkeypatch.setattr(llm, "client", lambda cfg=None: RoutedClient(scripts))


def run_cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["qwatch", *argv])
    with pytest.raises(SystemExit) as e:
        cli.main()
    return e.value.code


@pytest.mark.e2e
def test_run_with_failure(tmp_path, monkeypatch, site, chromium):
    setup_project(tmp_path, monkeypatch, site,
                  {"home-loads": PASS_HOME, "submit-flow": FAIL_SUBMIT})
    assert run_cli(monkeypatch, "run") == 1

    run_dir = next((tmp_path / ".qwatch" / "runs").iterdir())
    md = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "1/2 passed" in md and "no receipt shown" in md
    assert "fail (major, new failure)" in md and "Actual: message area stayed empty" in md
    assert "tokens" in md  # FakeClient reports usage, so the run total shows up
    data = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    assert data["target"] and data["model"] and data["browser"].startswith("chromium")
    results = data["results"]
    assert {r["id"]: r["verdict"] for r in results} == {"home-loads": "pass", "submit-flow": "fail"}
    assert all(r["steps"] for r in results)
    assert (run_dir / "junit.xml").exists()
    assert (run_dir / "shots" / "home-loads" / "001.png").exists()


@pytest.mark.e2e
def test_run_all_pass_exits_zero(tmp_path, monkeypatch, site, chromium):
    setup_project(tmp_path, monkeypatch, site,
                  {"home-loads": PASS_HOME, "submit-flow": PASS_SUBMIT})
    assert run_cli(monkeypatch, "run") == 0


@pytest.mark.e2e
def test_history_retest_and_known_issues(tmp_path, monkeypatch, site, chromium):
    setup_project(tmp_path, monkeypatch, site,
                  {"home-loads": PASS_HOME, "submit-flow": FAIL_SUBMIT})
    assert run_cli(monkeypatch, "run") == 1

    # retest runs only the failing case; history labels it still-failing
    assert run_cli(monkeypatch, "retest") == 1
    run_dir = sorted((tmp_path / ".qwatch" / "runs").iterdir())[-1]
    md = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "1 test cases" not in md  # sanity: markdown, not cli output
    assert "still failing (2 runs)" in md and "home-loads" not in md

    # ledger silences the failure: still reported, but exit code goes green
    (tmp_path / ".qwatch" / "known-issues.json").write_text(
        json.dumps([{"id": "submit-flow", "note": "filed #7"}]))
    assert run_cli(monkeypatch, "retest") == 0
    run_dir = sorted((tmp_path / ".qwatch" / "runs").iterdir())[-1]
    md = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "known issue" in md and "filed #7" in md


# -- cheap, browserless pipeline checks --------------------------------------

def test_plan_command_writes_plan(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n')
    def fake(system, user, *a, **kw):  # survey, then one call per area
        if system is planner.SURVEY_SYSTEM:
            return json.dumps({"notes": "", "areas": [{"name": c["area"], "summary": ""} for c in CASES]})
        area = user.split("\n", 1)[0].removeprefix("Area: ")
        return json.dumps([c for c in CASES if c["area"] == area])

    monkeypatch.setattr(llm, "tool_loop", fake)
    monkeypatch.setattr(sys, "argv", ["qwatch", "plan"])
    cli.main()
    plan = json.loads((tmp_path / ".qwatch" / "testplan.json").read_text(encoding="utf-8"))
    assert plan["version"] == planner.PLAN_VERSION and plan["cases"] == CASES
    out = capsys.readouterr().out
    assert "2 test cases" in out and "[smoke] home-loads" in out


def test_explore_command_reports_and_exits(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n')
    finding = {"id": "explore-1", "area": "explore", "title": "Broken link",
               "expected": "no anomalies", "verdict": "fail", "severity": "minor",
               "reason": "About page 404s", "steps": [], "evidence": []}
    monkeypatch.setattr(cli.runner, "explore", lambda cfg, run_dir, area: [finding])
    assert run_cli(monkeypatch, "explore") == 1  # a finding fails the build
    assert "Broken link" in capsys.readouterr().out
    run_dir = next((tmp_path / ".qwatch" / "runs").iterdir())
    assert "About page 404s" in (run_dir / "report.md").read_text(encoding="utf-8")


def test_plan_review_writes_proposed_not_live(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n')
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text(json.dumps(CASES))
    monkeypatch.setattr(llm, "tool_loop", lambda *a, **kw: json.dumps([CASES[0]]))
    monkeypatch.setattr(sys, "argv", ["qwatch", "plan", "--review"])
    cli.main()
    assert json.loads((tmp_path / ".qwatch" / "testplan.json").read_text()) == CASES  # untouched
    assert (tmp_path / ".qwatch" / "testplan.proposed.json").exists()
    assert "Proposed" in capsys.readouterr().out


def test_hook_runs_command_and_reports_nonzero(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli.subprocess, "run",
                        lambda cmd, shell: calls.append(cmd) or type("R", (), {"returncode": 3})())
    cli._hook({"hooks": {"setup": "seed.sh"}}, "setup")
    assert calls == ["seed.sh"] and "exited 3" in capsys.readouterr().out


def test_hook_noop_when_unset(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: pytest.fail("should not run"))
    cli._hook({"hooks": {"setup": ""}}, "setup")  # empty -> no subprocess
    cli._hook({}, "teardown")  # missing section -> no subprocess


def test_teardown_runs_even_when_run_blows_up(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text(
        '[target]\nrepo = "."\nurl = "http://x/"\n[hooks]\nteardown = "reset"\n')
    def boom(*a):
        raise RuntimeError("run exploded")
    monkeypatch.setattr(cli.runner, "explore", boom)
    ran = []
    monkeypatch.setattr(cli.subprocess, "run",
                        lambda cmd, shell: ran.append(cmd) or type("R", (), {"returncode": 0})())
    monkeypatch.setattr(sys, "argv", ["qwatch", "explore"])
    with pytest.raises(RuntimeError):
        cli.main()
    assert "reset" in ran  # finally-block teardown fired despite the crash


def test_cost_cap_skips_remaining_cases(tmp_path, monkeypatch, cfg):
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    cases = [{"id": f"t{i}", "area": "x", "title": "t", "steps": [], "expected": "e"} for i in range(5)]
    monkeypatch.setattr(cli.planner, "load_plan", lambda: cases)
    monkeypatch.setattr(cli.runner, "repo_commit", lambda repo: "")
    monkeypatch.setattr(cli.runner, "run_case_with_retry", lambda c, cfg, rd:
                        dict(c, verdict="pass", reason="ok", duration=1.0, cost=0.20,
                             tokens={}, attempts=1, steps=[], evidence=[]))
    cfg["run"] = dict(cfg["run"], workers=1, cost_cap=0.5)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    args = SimpleNamespace(cmd="run", changes=None, area=None, test=None, tag=None)
    ran, skipped, auth_expired = cli._run_cases(args, cfg, run_dir, known={})
    assert len(ran) == 3 and skipped == ["t3", "t4"]  # stopped once $0.60 crossed the $0.50 cap
    assert auth_expired is False


def test_auth_expired_threshold_stops_the_run(tmp_path, monkeypatch, cfg):
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    cases = [{"id": f"t{i}", "area": "x", "title": "t", "steps": [], "expected": "e", "preauth": True}
             for i in range(5)]
    monkeypatch.setattr(cli.planner, "load_plan", lambda: cases)
    monkeypatch.setattr(cli.runner, "repo_commit", lambda repo: "")

    def fake_run(c, cfg, rd):
        expired = c["id"] in ("t0", "t1", "t2")
        return dict(c, verdict="fail", reason="login page shown", duration=1.0, cost=0.01,
                    tokens={}, attempts=1, steps=[], evidence=[], error=expired, auth_expired=expired)

    monkeypatch.setattr(cli.runner, "run_case_with_retry", fake_run)
    cfg["run"] = dict(cfg["run"], workers=1, cost_cap=0)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    args = SimpleNamespace(cmd="run", changes=None, area=None, test=None, tag=None)
    ran, skipped, auth_expired = cli._run_cases(args, cfg, run_dir, known={})
    assert auth_expired is True
    assert len(ran) == 3 and skipped == ["t3", "t4"]  # stopped as soon as the threshold tripped


def test_auth_expired_run_exits_3_and_flags_results_json(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n')
    finding = {"id": "t1", "area": "auth", "title": "t", "expected": "e", "verdict": "fail",
              "reason": "login page shown", "steps": [], "evidence": [], "error": True,
              "auth_expired": True}
    monkeypatch.setattr(cli, "_run_cases", lambda args, cfg, run_dir, known: ([finding], ["t2"], True))
    assert run_cli(monkeypatch, "run") == 3  # a stopped run, not a failed one
    run_dir = next((tmp_path / ".qwatch" / "runs").iterdir())
    data = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    assert data["auth_expired"] is True


def test_history_only_read_leaves_history_json_byte_identical(tmp_path, monkeypatch, cfg):
    """§IMPL-2 2C — a PR run reads history (for classification) and must never write it back:
    committing to a PR branch is noise/a CI-loop risk, and a PR's history should be judged
    against main, not itself. Pre-seed history.json (as a checkout of main would carry it) and
    confirm the run leaves it untouched, not just "never created"."""
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".qwatch").mkdir()
    seed = '{"t1": [{"run": "main-1", "verdict": "fail", "commit": "c0"}]}'
    (tmp_path / ".qwatch" / "history.json").write_text(seed, encoding="utf-8")
    cases = [{"id": "t1", "area": "x", "title": "t", "steps": [], "expected": "e"}]
    monkeypatch.setattr(cli.planner, "load_plan", lambda: cases)
    monkeypatch.setattr(cli.runner, "repo_commit", lambda repo: "")
    monkeypatch.setattr(cli.runner, "run_case_with_retry", lambda c, cfg, rd:
                        dict(c, verdict="pass", reason="ok", duration=1.0, cost=0.0,
                             tokens={}, attempts=1, steps=[], evidence=[]))
    cfg["run"] = dict(cfg["run"], workers=1, cost_cap=0)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    args = SimpleNamespace(cmd="run", changes=None, area=None, test=None, tag=None,
                           history_only_read=True)
    ran, _, _ = cli._run_cases(args, cfg, run_dir, known={})
    assert ran[0]["status"] == "recovered"  # still classified against the seeded history
    assert (tmp_path / ".qwatch" / "history.json").read_text(encoding="utf-8") == seed  # untouched


def test_init_scaffolds_toml_and_qwatch_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["qwatch", "init"])
    cli.main()
    assert (tmp_path / "qwatch.toml").exists()
    assert (tmp_path / ".qwatch").is_dir()
    assert ".qwatch/runs/" in (tmp_path / ".gitignore").read_text(encoding="utf-8")


def test_init_does_not_overwrite_an_existing_toml(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text("custom", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["qwatch", "init"])
    cli.main()
    assert (tmp_path / "qwatch.toml").read_text(encoding="utf-8") == "custom"
    assert "already exists" in capsys.readouterr().out


def test_run_filter_no_match_exits(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "qwatch.toml").write_text('[target]\nrepo = "."\nurl = "http://x/"\n')
    (tmp_path / ".qwatch").mkdir()
    (tmp_path / ".qwatch" / "testplan.json").write_text(json.dumps(CASES))
    monkeypatch.setattr(sys, "argv", ["qwatch", "run", "--test", "nope"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert "No test cases match" in str(e.value)
