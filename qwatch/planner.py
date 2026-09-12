"""Repo exploration + test plan generation/updating."""

import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import llm
from .browser import Browser

PLAN_PATH = Path(".qwatch/testplan.json")
PROPOSED_PATH = Path(".qwatch/testplan.proposed.json")
NOTES_PATH = Path(".qwatch/appnotes.md")  # operational context for the run agent; yours to edit
ROUTES_PATH = Path(".qwatch/routes.json")  # crawl-discovered route inventory (§IMPL-3 stage 4)

# testplan.json is a public artifact format once the engine is published
# (docs/IMPL-5-SECONDARY-ISSUES.md 5.8) — versioned so a future incompatible shape change can be
# migrated instead of guessed at. A bare JSON array (no "version" key) is the pre-version format
# and is read as-is; nothing currently on disk needs migrating.
PLAN_VERSION = 1
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next",
             "dist", "build", "target", ".qwatch", "coverage", ".idea", ".vscode"}

SURVEY_SYSTEM = """You are a senior QA engineer surveying a web application before its test plan
is written. Explore the repository with the tools given: documentation (README, docs/) first,
then routes/pages to map every user-facing surface.

Reply (no tool call) with ONLY a JSON object:
{"notes": "operational context the test runner needs (see below)",
 "areas": [{"name": "short-kebab-area", "summary": "what this area does and its key flows",
            "files": ["repo paths worth reading to test it"]}]}

List EVERY distinct user-facing area — one per feature surface (auth, each major page, each
flow). Err on the side of more areas: each one gets its own detailed plan next, so a missed
area is untested forever.

"notes" is short markdown covering the non-obvious operational behaviour you found in the
code — rate limits and throttling (which endpoints, what limit, what status they return),
quotas, retry/backoff, endpoints that are slow or fire-and-forget, background jobs, and
anything whose failure is expected/tolerated rather than a bug. This is how the test runner
avoids reporting an environment condition as a product defect. Omit anything you did not
actually find in the code."""

CASE_RULES = """Steps must be executable by a browser-driving agent (navigate, click, fill,
verify text). Add "tags": ["smoke"] to the critical-path cases a short smoke run should cover;
omit tags on the rest.

Runs may seed an auth token so tests start logged in. Any case that must start LOGGED OUT —
login/signup flows, logout, "unauthenticated user is redirected" checks — must set
"preauth": false so it gets a clean browser. Omit the field on all other cases.

NEVER write a case that cannot actually be judged by such an agent:
- it reads an accessibility tree, not pixels — no colour, styling, layout, animation or
  screenshot-comparison assertions ("button turns green" is unverifiable; "an error message
  appears" is fine)
- it runs in one browser session of a few minutes — nothing that waits out a long timer,
  a scheduled job, an email, or a date change
- it drives the UI only — no case that needs devtools, direct API calls, or editing storage
Rewrite such an intent into something observable, or leave it out."""

AREA_SYSTEM = """You are a senior QA engineer writing the COMPLETE test plan for ONE area of a
web application. Read the files you need with the tools given, then reply (no tool call) with
ONLY a JSON array of test cases for THIS AREA:
[{"id": "kebab-case-unique", "area": "<exactly the area name you were given>",
  "title": "what is verified", "steps": ["natural language step", ...],
  "expected": "observable expected outcome"}]

Be thorough — this is the entire plan for the area, not a sample. Cover the happy path, each
variant or option the code supports, empty and invalid input, error and empty states, and any
behaviour the code treats specially. Typically 6-15 cases; more if the area warrants it.

""" + CASE_RULES

UPDATE_SYSTEM = """You are a senior QA engineer updating an existing test plan after code changes.
Explore the repository with the tools given to understand the changed behavior.

Reply (no tool call) with ONLY a JSON array: the complete, corrected set of test cases for the
affected area(s) — keep still-valid cases (same ids), fix outdated ones, add cases for new behavior,
omit cases for removed behavior. Same schema as the existing cases shown to you.

""" + CASE_RULES

CRAWL_SYSTEM = """You are a QA engineer building a route inventory for a live web application
before its test plan is written. Wander the app like a curious user — follow links, open menus,
visit every distinct page or view you can reach — to discover as many distinct URL paths as
possible. You cannot see pixels; pages are given as accessibility trees. Console errors, page
crashes, and failed network requests appear under ISSUES DETECTED.

Prioritize breadth over depth: visiting 20 distinct pages once each is more useful here than
testing one page thoroughly — that is what the test plan itself is for, not this crawl.

HTTP 429/503 or "too many requests" is test load, not a product bug — ignore those.

When done, reply (no tool call) with ONLY JSON:
{"anomalies": [{"title": "short label", "severity": "blocker"|"major"|"minor"|"cosmetic",
  "detail": "what you saw and why it looks wrong", "url": "where it happened"}]}
Return {"anomalies": []} if nothing looked wrong. Only report real problems, not speculation —
the route inventory itself comes from every page you navigated to, not from this list."""


def fs_tools(root):
    root = Path(root).resolve()

    def list_files(subdir="."):
        base = (root / subdir).resolve()
        if not base.is_relative_to(root):
            return "ERROR: path outside repo"
        out = []
        for p in sorted(base.rglob("*")):
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            if p.is_file():
                out.append(str(p.relative_to(root)))
            if len(out) >= 500:
                out.append("... (truncated at 500 files)")
                break
        return "\n".join(out) or "(empty)"

    def read_file(path):
        p = (root / path).resolve()
        if not p.is_relative_to(root):
            return "ERROR: path outside repo"
        if not p.is_file():
            return f"ERROR: no such file: {path}"
        return p.read_text(errors="replace")[:15000]

    return _schema(list_files, read_file)


_GH_RE = re.compile(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$")


def _schema(list_files, read_file):
    return {
        "list_files": (
            {"name": "list_files", "description": "List files in the repo (recursive), one relative path per line.",
             "parameters": {"type": "object", "properties": {
                 "subdir": {"type": "string", "description": "Subdirectory to list, default repo root."}}}},
            list_files),
        "read_file": (
            {"name": "read_file", "description": "Read a file from the repo (truncated to 15k chars).",
             "parameters": {"type": "object", "properties": {
                 "path": {"type": "string", "description": "Relative path of the file."}},
              "required": ["path"]}},
            read_file),
    }


def _gh_api(url, token):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def gh_tools(owner, name, ref=None):
    """Read a public (or, with GITHUB_TOKEN set, private) GitHub repo with no local clone —
    one Trees API call lists every file, read_file fetches raw content per path. ref pins a
    branch/commit (commit-triggered runs); without it, the repo's default branch is used."""
    token = os.environ.get("GITHUB_TOKEN", "")
    branch = ref or _gh_api(f"https://api.github.com/repos/{owner}/{name}", token)["default_branch"]
    tree = _gh_api(f"https://api.github.com/repos/{owner}/{name}/git/trees/{branch}?recursive=1", token)
    paths = [e["path"] for e in tree.get("tree", []) if e["type"] == "blob"
             and not any(part in SKIP_DIRS for part in Path(e["path"]).parts)]

    def list_files(subdir="."):
        prefix = "" if subdir in (".", "") else subdir.rstrip("/") + "/"
        out = [p for p in paths if p.startswith(prefix)][:500]
        return "\n".join(out) or "(empty)"

    def read_file(path):
        if path not in paths:
            return f"ERROR: no such file: {path}"
        req = urllib.request.Request(
            f"https://raw.githubusercontent.com/{owner}/{name}/{branch}/{path}",
            headers={"Authorization": f"token {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode(errors="replace")[:15000]
        except urllib.error.HTTPError as e:
            return f"ERROR: {e}"

    return _schema(list_files, read_file)


def repo_tools(repo, ref=None):
    """repo is either a local path or a github.com URL — dispatch to the matching reader.
    ref pins a GitHub branch/commit; local repos always read the checked-out working tree."""
    m = _GH_RE.match(repo.strip())
    return gh_tools(*m.groups(), ref=ref) if m else fs_tools(repo)


def _plan_cases(data):
    """Accept both file shapes: {"version": N, "cases": [...]} or a bare pre-version array."""
    return data.get("cases", []) if isinstance(data, dict) else data


def load_plan():
    if not PLAN_PATH.exists():
        raise SystemExit("No test plan found. Run `qwatch plan` first.")
    return _plan_cases(json.loads(PLAN_PATH.read_text(encoding="utf-8")))


def save_plan(cases, review=False):
    """Persist the plan; with review=True write to the proposed file, leaving the live plan
    untouched so a curated plan is never silently clobbered. Returns the path written."""
    dest = PROPOSED_PATH if review else PLAN_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"version": PLAN_VERSION, "cases": cases}, indent=2),
                    encoding="utf-8")
    return dest


ROUTES_VERSION = 1  # versioned like testplan.json/history.json — docs/IMPL-5-SECONDARY-ISSUES.md 5.8


def load_routes():
    """The crawl-discovered route inventory, or [] before the first crawl — report.py diffs a
    run's exercised paths against this for the real coverage gap (§IMPL-3 stage 4, completing
    roadmap 4.2's untested-routes half)."""
    if not ROUTES_PATH.exists():
        return []
    data = json.loads(ROUTES_PATH.read_text(encoding="utf-8"))
    return data.get("routes", []) if isinstance(data, dict) else data


def _save_routes(routes):
    ROUTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    ROUTES_PATH.write_text(
        json.dumps({"version": ROUTES_VERSION, "routes": sorted(set(routes))}, indent=2),
        encoding="utf-8")


def _append_crawl_findings(findings):
    """Anomalies noticed while crawling land in appnotes.md — the same "operational context the
    run reads" channel notes already use, so a crawl anomaly is visible without a separate
    command or report (§IMPL-3 stage 4, absorbing the old standalone `explore` mode)."""
    if not findings:
        return
    lines = ["", "## Anomalies found while crawling", ""]
    for f in findings:
        where = f" at {f['url']}" if f.get("url") else ""
        lines.append(f"- **{f.get('severity', 'minor')}** {f.get('title', 'finding')}{where}: "
                     f"{f.get('detail', '')}")
    existing = NOTES_PATH.read_text(encoding="utf-8") if NOTES_PATH.exists() else ""
    NOTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    NOTES_PATH.write_text(existing + "\n".join(lines) + "\n", encoding="utf-8")


def crawl(cfg, usage=None):
    """Live-browser route discovery + anomaly hunting during planning (§IMPL-3 stage 4). Absorbs
    the old standalone `explore` mode — wandering the app to find anomalies is now part of
    building the plan, not a separate command a user has to remember to run. A crawl failure
    (target unreachable, browser crash) must not sink the plan itself. Returns (routes, findings).
    """
    usage = {} if usage is None else usage
    routes, findings = [], []
    try:
        with Browser(cfg["target"]["url"], Path(".qwatch") / "crawl-shots",
                     headless=cfg["browser"]["headless"],
                     init_script=cfg["browser"].get("init_script", ""),
                     a11y=cfg["browser"].get("a11y", False),
                     storage_state=cfg["browser"].get("auth_state", "")) as b:
            try:
                reply = llm.tool_loop(
                    CRAWL_SYSTEM,
                    f"Site base URL: {cfg['target']['url']}\n\nStart crawling now with goto '/'.",
                    b.tools(), cfg["llm"], max_steps=cfg["llm"]["max_steps"] * 2, usage=usage)
                try:
                    parsed = llm.parse_json_reply(reply) if reply else {}
                except Exception:
                    parsed = llm.parse_json_reply(llm.retry_json(reply, cfg["llm"], usage=usage))
                findings = parsed.get("anomalies", []) if isinstance(parsed, dict) else []
            finally:
                routes = list(b.visited)
    except Exception as e:
        print(f"[plan] crawl failed: {e}")
    return routes, findings


def _requirements(cfg):
    """Requirements text for the planner: a local file's contents if the config value names one,
    else the value taken as literal text, else ''."""
    val = cfg["target"].get("requirements", "")
    if not val:
        return ""
    p = Path(val)
    return p.read_text(encoding="utf-8", errors="replace")[:15000] if p.is_file() else val


def split_reply(parsed):
    """Accept both plan shapes: {"notes":..., "cases":[...]} or a bare legacy array."""
    if isinstance(parsed, dict):
        return parsed.get("cases", []), parsed.get("notes", "")
    return parsed, ""


def load_notes():
    return NOTES_PATH.read_text(encoding="utf-8") if NOTES_PATH.exists() else ""


def _merge_usage(dst, src):
    for k, v in (src or {}).items():
        dst[k] = dst.get(k, 0) + v


def _plan_area(area, cfg, tools, reqs):
    """One focused planning call for a single area. Returns (cases, usage)."""
    u = {}
    user = (f"Area: {area['name']}\nWhat it does: {area.get('summary', '')}\n"
            f"Files worth reading: {', '.join(area.get('files', [])) or '(discover them yourself)'}\n"
            f"The app runs at {cfg['target']['url']}.\n\nWrite the full test plan for this area.")
    if reqs:
        user += (f"\n\nRequirements — link any case that verifies one via its \"requirement\" "
                 f"field:\n{reqs}")
    try:
        reply = llm.tool_loop(AREA_SYSTEM, user, tools, cfg["llm"], max_steps=30, usage=u)
        cases, _ = split_reply(llm.parse_json_reply(reply))
    except Exception as e:
        print(f"[plan] area '{area['name']}' failed: {e}")  # one bad area must not sink the plan
        return [], u
    for c in cases:
        c.setdefault("area", area["name"])
    return cases, u


def generate(cfg, usage=None, review=False):
    """Two-phase: survey the repo for areas, then plan each area in its own call. A single
    reply cannot hold a thorough plan for a real app — output limits truncate it long before
    coverage is complete."""
    usage = {} if usage is None else usage
    reqs = _requirements(cfg)
    tools = repo_tools(cfg["target"]["repo"], cfg["target"].get("ref") or None)
    reply = llm.tool_loop(SURVEY_SYSTEM, f"Repository root is the tool root. The app runs at "
                          f"{cfg['target']['url']}. Survey it.", tools, cfg["llm"],
                          max_steps=40, usage=usage)
    survey = llm.parse_json_reply(reply)
    areas = survey.get("areas", []) if isinstance(survey, dict) else []
    notes = survey.get("notes", "") if isinstance(survey, dict) else ""
    max_areas = cfg.get("plan", {}).get("max_areas", 0)
    if max_areas:
        areas = areas[:max_areas]  # tier depth cap — fewer areas planned (and billed)
    print(f"[plan] {len(areas)} areas: {', '.join(a['name'] for a in areas)}")

    cases = []
    # areas are independent and each is an LLM round-trip, so fan them out
    with ThreadPoolExecutor(max_workers=min(len(areas) or 1, 6)) as ex:
        futs = [ex.submit(_plan_area, a, cfg, tools, reqs) for a in areas]
        for f in futs:
            got, u = f.result()
            _merge_usage(usage, u)
            cases += got

    seen = set()  # ids must be unique across areas — later duplicates get suffixed
    for c in cases:
        if c["id"] in seen:
            c["id"] = f"{c['id']}-{c.get('area', 'x')}"
        seen.add(c["id"])
    max_cases = cfg.get("plan", {}).get("max_cases", 0)
    if max_cases and len(cases) > max_cases:
        # keep the critical path under the cap: smoke-tagged cases survive truncation first
        cases.sort(key=lambda c: 0 if "smoke" in c.get("tags", []) else 1)
        cases = cases[:max_cases]
    save_plan(cases, review=review)
    if notes and not review:
        NOTES_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOTES_PATH.write_text(notes, encoding="utf-8")

    if not review:
        # a review is a cheap preview of the plan text only — the crawl is a second live browser
        # session and an extra LLM call, so it's skipped there rather than doubling review cost
        routes, findings = crawl(cfg, usage=usage)
        _save_routes(routes)
        _append_crawl_findings(findings)
        for f in findings:
            print(f"  [crawl] {f.get('severity', 'minor').upper()}: {f.get('title', 'finding')}"
                  f" — {f.get('detail', '')}")
    return cases


def update(cfg, changes, area=None, usage=None):
    """Re-plan the affected area(s) after a change description; merge into the saved plan."""
    cases = load_plan()
    scope = [c for c in cases if not area or c["area"] == area]
    user = (f"The app at {cfg['target']['url']} changed. Change description:\n{changes}\n\n"
            + (f"Focus area: {area}\n\n" if area else "")
            + f"Existing test cases in scope:\n{json.dumps(scope, indent=2)}")
    reply = llm.tool_loop(UPDATE_SYSTEM, user,
                          repo_tools(cfg["target"]["repo"], cfg["target"].get("ref") or None),
                          cfg["llm"], max_steps=60, usage=usage)
    new_scope, _ = split_reply(llm.parse_json_reply(reply))
    touched = {c["area"] for c in new_scope} | ({area} if area else set())
    new_ids = {c["id"] for c in new_scope}  # a case the model moved to a new area must not survive in its old one
    merged = [c for c in cases if c["area"] not in touched and c["id"] not in new_ids] + new_scope
    save_plan(merged)
    return new_scope
