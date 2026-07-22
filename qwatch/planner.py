"""Repo exploration + test plan generation/updating."""

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import llm

PLAN_PATH = Path(".qwatch/testplan.json")
PROPOSED_PATH = Path(".qwatch/testplan.proposed.json")
NOTES_PATH = Path(".qwatch/appnotes.md")  # operational context for the run agent; yours to edit
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next",
             "dist", "build", "target", ".qwatch", "coverage", ".idea", ".vscode"}

PLAN_SYSTEM = """You are a senior QA engineer building a test plan for a web application.
Explore the repository with the tools given: read documentation (README, docs/) first,
then routes/pages/forms and key business logic. Be selective — read what defines user-facing behavior.

When you understand the app, reply (no tool call) with ONLY a JSON object:
{"notes": "operational context the test runner needs (see below)",
 "cases": [{"id": "kebab-case-unique", "area": "short area name e.g. auth, checkout",
   "title": "what is verified", "steps": ["natural language step", ...],
   "expected": "observable expected outcome"}]}

"notes" is short markdown covering the non-obvious operational behaviour you found in the
code — rate limits and throttling (which endpoints, what limit, what status they return),
quotas, retry/backoff, endpoints that are slow or fire-and-forget, background jobs, and
anything whose failure is expected/tolerated rather than a bug. This is how the test runner
avoids reporting an environment condition as a product defect. Omit anything you did not
actually find in the code.

Steps must be executable by a browser-driving agent (navigate, click, fill, verify text).
Cover the main user flows and important edge cases (empty input, invalid input). 10-25 cases.
Add "tags": ["smoke"] to the handful of critical-path cases a 3-minute smoke run should
cover; omit tags on the rest. If a requirements document is provided, add a "requirement"
field to each case naming the requirement (id or short text) it verifies, and ensure every
requirement is covered by at least one case.

Runs may seed an auth token so tests start logged in. Any case that must start LOGGED OUT —
login/signup flows, logout, "unauthenticated user is redirected" checks — must set
"preauth": false so it gets a clean browser. Omit the field on all other cases."""

UPDATE_SYSTEM = """You are a senior QA engineer updating an existing test plan after code changes.
Explore the repository with the tools given to understand the changed behavior.

Reply (no tool call) with ONLY a JSON array: the complete, corrected set of test cases for the
affected area(s) — keep still-valid cases (same ids), fix outdated ones, add cases for new behavior,
omit cases for removed behavior. Same schema as the existing cases shown to you."""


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


def gh_tools(owner, name):
    """Read a public (or, with GITHUB_TOKEN set, private) GitHub repo with no local clone —
    one Trees API call lists every file, read_file fetches raw content per path."""
    token = os.environ.get("GITHUB_TOKEN", "")
    branch = _gh_api(f"https://api.github.com/repos/{owner}/{name}", token)["default_branch"]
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


def repo_tools(repo):
    """repo is either a local path or a github.com URL — dispatch to the matching reader."""
    m = _GH_RE.match(repo.strip())
    return gh_tools(*m.groups()) if m else fs_tools(repo)


def load_plan():
    if not PLAN_PATH.exists():
        raise SystemExit("No test plan found. Run `qwatch plan` first.")
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


def save_plan(cases, review=False):
    """Persist the plan; with review=True write to the proposed file, leaving the live plan
    untouched so a curated plan is never silently clobbered. Returns the path written."""
    dest = PROPOSED_PATH if review else PLAN_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(cases, indent=2), encoding="utf-8")
    return dest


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


def generate(cfg, usage=None, review=False):
    reqs = _requirements(cfg)
    user = f"Repository root is the tool root. The app runs at {cfg['target']['url']}. Build the test plan."
    if reqs:
        user += f"\n\nRequirements to cover (link each case to one via its \"requirement\" field):\n{reqs}"
    reply = llm.tool_loop(PLAN_SYSTEM, user, repo_tools(cfg["target"]["repo"]),
                          cfg["llm"], max_steps=60, usage=usage)
    cases, notes = split_reply(llm.parse_json_reply(reply))
    save_plan(cases, review=review)
    if notes and not review:
        NOTES_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOTES_PATH.write_text(notes, encoding="utf-8")
    return cases


def update(cfg, changes, area=None, usage=None):
    """Re-plan the affected area(s) after a change description; merge into the saved plan."""
    cases = load_plan()
    scope = [c for c in cases if not area or c["area"] == area]
    user = (f"The app at {cfg['target']['url']} changed. Change description:\n{changes}\n\n"
            + (f"Focus area: {area}\n\n" if area else "")
            + f"Existing test cases in scope:\n{json.dumps(scope, indent=2)}")
    reply = llm.tool_loop(UPDATE_SYSTEM, user, repo_tools(cfg["target"]["repo"]),
                          cfg["llm"], max_steps=60, usage=usage)
    new_scope, _ = split_reply(llm.parse_json_reply(reply))
    touched = {c["area"] for c in new_scope} | ({area} if area else set())
    new_ids = {c["id"] for c in new_scope}  # a case the model moved to a new area must not survive in its old one
    merged = [c for c in cases if c["area"] not in touched and c["id"] not in new_ids] + new_scope
    save_plan(merged)
    return new_scope
