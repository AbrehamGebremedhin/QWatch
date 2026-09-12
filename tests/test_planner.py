"""fs_tools against a real tmp tree; plan persistence; generate/update with the loop faked."""

import json

import pytest

from qwatch import planner

AUTH1 = {"id": "login-ok", "area": "auth", "title": "old", "steps": [], "expected": "e"}
AUTH2 = {"id": "login-bad", "area": "auth", "title": "old", "steps": [], "expected": "e"}
SHOP = {"id": "buy", "area": "shop", "title": "t", "steps": [], "expected": "e"}


class FakeCrawlBrowser:
    """Stand-in for the crawl's live browser session — generate()'s own unit tests care about
    the plan it produces, not the crawl, so this keeps them fast and chromium-free."""

    def __init__(self, *a, **kw):
        self.visited = []
        self.evidence = []
        self.steps = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def tools(self):
        return {}


@pytest.fixture(autouse=True)
def browserless(monkeypatch):
    monkeypatch.setattr(planner, "Browser", FakeCrawlBrowser)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "app.py").write_text("routes")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "readme.md").write_text("# doc " + "x" * 20000)
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.js").write_text("junk")
    return tmp_path


def test_list_files_recurses_and_skips_junk_dirs(repo):
    out = planner.fs_tools(repo)["list_files"][1]()
    assert "app.py" in out and "readme.md" in out
    assert "node_modules" not in out


def test_list_files_truncates_at_500(tmp_path):
    for i in range(510):
        (tmp_path / f"f{i:04d}.txt").write_text("x")
    out = planner.fs_tools(tmp_path)["list_files"][1]()
    assert "truncated at 500" in out
    assert len(out.splitlines()) == 501


def test_path_escape_blocked(repo):
    tools = planner.fs_tools(repo)
    assert tools["list_files"][1]("..") == "ERROR: path outside repo"
    assert tools["read_file"][1]("../secret.txt") == "ERROR: path outside repo"


def test_read_file(repo):
    read = planner.fs_tools(repo)["read_file"][1]
    assert read("app.py") == "routes"
    assert read("nope.py").startswith("ERROR: no such file")
    assert len(read("docs/readme.md")) == 15000


def test_requirements_file_or_literal_or_none(cfg, tmp_path):
    cfg["target"]["requirements"] = ""
    assert planner._requirements(cfg) == ""
    cfg["target"]["requirements"] = "REQ-1 login must work"
    assert planner._requirements(cfg) == "REQ-1 login must work"
    f = tmp_path / "reqs.md"
    f.write_text("REQ-1 login\nREQ-2 checkout")
    cfg["target"]["requirements"] = str(f)
    assert "REQ-2 checkout" in planner._requirements(cfg)


def test_generate_passes_requirements_to_area_planners(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg["target"]["requirements"] = "REQ-9 the widget must widget"
    seen = []

    def fake(system, user, *a, **kw):
        if system is planner.SURVEY_SYSTEM:
            return json.dumps({"notes": "", "areas": [{"name": "auth", "summary": "s"}]})
        if system is planner.CRAWL_SYSTEM:
            return json.dumps({"anomalies": []})
        seen.append(user)
        return json.dumps([AUTH1])

    monkeypatch.setattr(planner.llm, "tool_loop", fake)
    planner.generate(cfg)
    assert "REQ-9 the widget must widget" in seen[0]


def test_save_plan_review_does_not_clobber(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.save_plan([AUTH1])
    dest = planner.save_plan([SHOP], review=True)
    assert dest == planner.PROPOSED_PATH
    assert planner.load_plan() == [AUTH1]  # live plan left alone
    proposed = json.loads(planner.PROPOSED_PATH.read_text(encoding="utf-8"))
    assert proposed["version"] == planner.PLAN_VERSION and proposed["cases"] == [SHOP]


def test_plan_roundtrip_and_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        planner.load_plan()
    planner.save_plan([AUTH1])
    assert planner.load_plan() == [AUTH1]


def test_save_plan_writes_a_version_field(tmp_path, monkeypatch):
    """§IMPL-5 5.8 — testplan.json is a public artifact format once the engine is published."""
    monkeypatch.chdir(tmp_path)
    planner.save_plan([AUTH1])
    on_disk = json.loads(planner.PLAN_PATH.read_text(encoding="utf-8"))
    assert on_disk == {"version": planner.PLAN_VERSION, "cases": [AUTH1]}


def test_load_plan_still_reads_the_pre_version_bare_array(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.PLAN_PATH.parent.mkdir(parents=True)
    planner.PLAN_PATH.write_text(json.dumps([AUTH1]), encoding="utf-8")
    assert planner.load_plan() == [AUTH1]


def test_split_reply_accepts_object_and_legacy_array():
    assert planner.split_reply({"notes": "rate limit 5/s", "cases": [AUTH1]}) == ([AUTH1], "rate limit 5/s")
    assert planner.split_reply([AUTH1]) == ([AUTH1], "")  # legacy bare array still works


def _two_phase(survey, per_area):
    """Fake tool_loop: first call is the survey, each later call plans one area, and the final
    call is the post-planning crawl (§IMPL-3 stage 4) — answered with no anomalies so callers
    that don't care about the crawl don't have to script it themselves."""
    def fake(system, user, *a, **kw):
        if system is planner.SURVEY_SYSTEM:
            return json.dumps(survey)
        if system is planner.CRAWL_SYSTEM:
            return json.dumps({"anomalies": []})
        name = user.split("\n", 1)[0].removeprefix("Area: ")
        return json.dumps(per_area[name])
    return fake


SURVEY = {"notes": "/api/mistakes is rate limited to 5/s (429)",
          "areas": [{"name": "auth", "summary": "login"}, {"name": "shop", "summary": "buy"}]}


def test_generate_plans_each_area_and_writes_appnotes(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop",
                        _two_phase(SURVEY, {"auth": [AUTH1, AUTH2], "shop": [SHOP]}))
    cases = planner.generate(cfg)
    assert [c["id"] for c in cases] == ["login-ok", "login-bad", "buy"]  # every area planned
    assert "rate limited" in planner.load_notes()


def test_plan_caps_limit_areas_and_cases(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    survey = {"notes": "", "areas": [{"name": n, "summary": ""} for n in ("a", "b", "c")]}
    per = {"a": [dict(AUTH1, id="a1", tags=["smoke"]), dict(AUTH1, id="a2")],
           "b": [dict(AUTH1, id="b1")], "c": [dict(AUTH1, id="c1")]}
    monkeypatch.setattr(planner.llm, "tool_loop", _two_phase(survey, per))
    cfg["plan"] = {"max_areas": 2, "max_cases": 2}
    ids = [c["id"] for c in planner.generate(cfg)]
    assert len(ids) == 2  # capped from 3 planned areas' cases
    assert "a1" in ids  # smoke-tagged case survives truncation


def test_generate_dedupes_ids_across_areas(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    clash = dict(SHOP, id="login-ok", area="shop")  # same id emitted by two areas
    monkeypatch.setattr(planner.llm, "tool_loop", _two_phase(SURVEY, {"auth": [AUTH1], "shop": [clash]}))
    ids = [c["id"] for c in planner.generate(cfg)]
    assert len(set(ids)) == len(ids) == 2


def test_one_failing_area_does_not_sink_the_plan(cfg, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def fake(system, user, *a, **kw):
        if system is planner.SURVEY_SYSTEM:
            return json.dumps(SURVEY)
        if system is planner.CRAWL_SYSTEM:
            return json.dumps({"anomalies": []})
        if user.startswith("Area: auth"):
            return "not json at all"
        return json.dumps([SHOP])

    monkeypatch.setattr(planner.llm, "tool_loop", fake)
    assert [c["id"] for c in planner.generate(cfg)] == ["buy"]  # shop survived
    assert "area 'auth' failed" in capsys.readouterr().out


def test_review_does_not_write_appnotes(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop", _two_phase(SURVEY, {"auth": [AUTH1], "shop": [SHOP]}))
    planner.generate(cfg, review=True)
    assert planner.load_notes() == ""  # proposed plans leave live state untouched


def test_generate_persists_the_plan(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop",
                        _two_phase(SURVEY, {"auth": [AUTH1], "shop": [SHOP]}))
    assert planner.generate(cfg) == planner.load_plan() == [AUTH1, SHOP]


def test_update_replaces_touched_area_only(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.save_plan([AUTH1, AUTH2, SHOP])
    new_auth = [dict(AUTH1, title="new"),
                {"id": "login-2fa", "area": "auth", "title": "n", "steps": [], "expected": "e"}]
    seen = {}

    def fake_loop(system, user, *a, **kw):
        seen["user"] = user
        return json.dumps(new_auth)

    monkeypatch.setattr(planner.llm, "tool_loop", fake_loop)
    assert planner.update(cfg, "login changed", area="auth") == new_auth
    merged = planner.load_plan()
    assert SHOP in merged and len(merged) == 3
    assert AUTH2 not in merged  # dropped by the model, stays dropped
    assert dict(AUTH1, title="new") in merged
    assert "login changed" in seen["user"] and SHOP["id"] not in seen["user"]  # scoped to area


def test_update_moved_case_does_not_duplicate(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.save_plan([AUTH1, AUTH2, SHOP])
    moved = dict(AUTH1, area="shop")  # model reassigned login-ok into the shop area
    monkeypatch.setattr(planner.llm, "tool_loop", lambda *a, **kw: json.dumps([SHOP, moved]))
    planner.update(cfg, "login moved to shop page")
    merged = planner.load_plan()
    assert [c["id"] for c in merged].count(AUTH1["id"]) == 1
    assert moved in merged and AUTH2 in merged  # untouched auth case survives


def test_update_without_area_keeps_untouched_areas(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.save_plan([AUTH1, SHOP])
    monkeypatch.setattr(planner.llm, "tool_loop", lambda *a, **kw: json.dumps([AUTH1]))
    planner.update(cfg, "auth rewritten")
    merged = planner.load_plan()
    assert SHOP in merged and AUTH1 in merged


class _FakeResp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.data


def test_repo_tools_local_path_uses_fs_tools(repo):
    out = planner.repo_tools(str(repo))["list_files"][1]()
    assert "app.py" in out


def test_repo_tools_detects_github_url(monkeypatch):
    seen = {}
    monkeypatch.setattr(planner, "gh_tools",
                        lambda owner, name, ref=None: seen.update(owner=owner, name=name, ref=ref) or {})
    planner.repo_tools("https://github.com/AbrehamGebremedhin/SmartStudy", ref="dev")
    assert seen == {"owner": "AbrehamGebremedhin", "name": "SmartStudy", "ref": "dev"}


def test_gh_tools_ref_pins_branch_and_skips_default_lookup(monkeypatch):
    calls = []

    def fake_api(url, token):
        calls.append(url)
        return {"tree": []}  # default_branch would be needed only if ref were absent

    monkeypatch.setattr(planner, "_gh_api", fake_api)
    planner.gh_tools("o", "r", ref="feature-x")
    assert not any(u.endswith("/repos/o/r") for u in calls)  # no default-branch lookup
    assert any("git/trees/feature-x" in u for u in calls)    # tree read at the pinned ref


def test_gh_tools_lists_files_and_reads_content(monkeypatch):
    def fake_api(url, token):
        if url.endswith("/repos/o/r"):
            return {"default_branch": "main"}
        return {"tree": [
            {"path": "app.py", "type": "blob"},
            {"path": "node_modules/junk.js", "type": "blob"},  # SKIP_DIRS
            {"path": "src", "type": "tree"},                   # not a blob
        ]}

    monkeypatch.setattr(planner, "_gh_api", fake_api)
    monkeypatch.setattr(planner.urllib.request, "urlopen", lambda req, timeout: _FakeResp(b"routes"))

    tools = planner.gh_tools("o", "r")
    out = tools["list_files"][1]()
    assert "app.py" in out
    assert "node_modules" not in out and "src" not in out
    assert tools["read_file"][1]("app.py") == "routes"
    assert tools["read_file"][1]("missing.py").startswith("ERROR: no such file")


# -- §IMPL-3 stage 4: crawl-persisted route inventory -------------------------
# Absorbs the old standalone `explore` mode — wandering the app to find anomalies is now part
# of building the plan, not a separate command.

def test_crawl_returns_visited_routes_and_anomalies(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    class Visits(FakeCrawlBrowser):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.visited = ["/", "/about", "/checkout"]

    monkeypatch.setattr(planner, "Browser", Visits)
    monkeypatch.setattr(planner.llm, "tool_loop", lambda *a, **kw: json.dumps(
        {"anomalies": [{"title": "Broken link", "severity": "minor",
                        "detail": "About page 404s", "url": "/about"}]}))
    routes, findings = planner.crawl(cfg)
    assert routes == ["/", "/about", "/checkout"]
    assert findings == [{"title": "Broken link", "severity": "minor",
                         "detail": "About page 404s", "url": "/about"}]


def test_crawl_clean_sweep_has_no_findings(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop", lambda *a, **kw: json.dumps({"anomalies": []}))
    routes, findings = planner.crawl(cfg)
    assert findings == []


def test_crawl_survives_a_browser_crash(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def boom(*a, **kw):
        raise RuntimeError("no chromium")

    monkeypatch.setattr(planner, "Browser", boom)
    routes, findings = planner.crawl(cfg)
    assert routes == [] and findings == []


def test_crawl_tolerates_a_legacy_bare_array_reply(cfg, tmp_path, monkeypatch):
    """The reply schema is an object with an 'anomalies' key; a stray bare-array reply (or any
    other non-dict) must not crash the plan — same defensive posture as split_reply elsewhere."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop", lambda *a, **kw: "[]")
    routes, findings = planner.crawl(cfg)
    assert findings == []


def test_save_and_load_routes_roundtrip_sorted_and_deduped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert planner.load_routes() == []
    planner._save_routes(["/b", "/a", "/a", "/c"])
    assert planner.load_routes() == ["/a", "/b", "/c"]
    data = json.loads(planner.ROUTES_PATH.read_text(encoding="utf-8"))
    assert data == {"version": planner.ROUTES_VERSION, "routes": ["/a", "/b", "/c"]}


def test_append_crawl_findings_writes_to_appnotes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner._append_crawl_findings([{"title": "Broken link", "severity": "minor",
                                     "detail": "About page 404s", "url": "/about"}])
    notes = planner.load_notes()
    assert "Anomalies found while crawling" in notes
    assert "Broken link" in notes and "/about" in notes and "About page 404s" in notes


def test_append_crawl_findings_noop_when_empty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner._append_crawl_findings([])
    assert not planner.NOTES_PATH.exists()


def test_append_crawl_findings_preserves_existing_notes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    planner.NOTES_PATH.parent.mkdir(parents=True)
    planner.NOTES_PATH.write_text("Rate limit: 5/s on /api\n", encoding="utf-8")
    planner._append_crawl_findings([{"title": "Dead end", "detail": "no nav back"}])
    notes = planner.load_notes()
    assert "Rate limit: 5/s on /api" in notes and "Dead end" in notes


def test_generate_persists_routes_and_prints_findings(cfg, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    class Visits(FakeCrawlBrowser):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.visited = ["/", "/shop"]

    monkeypatch.setattr(planner, "Browser", Visits)

    def fake(system, user, *a, **kw):
        if system is planner.SURVEY_SYSTEM:
            return json.dumps(SURVEY)
        if system is planner.CRAWL_SYSTEM:
            return json.dumps({"anomalies": [{"title": "Slow page", "severity": "minor",
                                              "detail": "took 9s", "url": "/shop"}]})
        name = user.split("\n", 1)[0].removeprefix("Area: ")
        return json.dumps({"auth": [AUTH1], "shop": [SHOP]}[name])

    monkeypatch.setattr(planner.llm, "tool_loop", fake)
    planner.generate(cfg)
    assert planner.load_routes() == ["/", "/shop"]
    assert "Slow page" in planner.load_notes()
    assert "[crawl] MINOR: Slow page" in capsys.readouterr().out


def test_generate_review_mode_skips_the_crawl(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(planner.llm, "tool_loop",
                        _two_phase(SURVEY, {"auth": [AUTH1], "shop": [SHOP]}))
    calls = []
    monkeypatch.setattr(planner, "crawl", lambda cfg, usage=None: calls.append(1) or ([], []))
    planner.generate(cfg, review=True)
    assert calls == []  # a review is a cheap preview; the crawl never runs
