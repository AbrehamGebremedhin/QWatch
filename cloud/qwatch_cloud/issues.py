"""Auto-file GitHub issues for new failures ingested from CI (§IMPL-3 stage 3 — "the App has
issues:write, notify.file_issues exists, the dedupe marker exists. Highest value per hour in the
codebase."). The engine's own qwatch/notify.py already does this using the customer's own
GITHUB_TOKEN when their qwatch.toml sets [issues], but that requires their CI workflow to grant
issues:write — most default GITHUB_TOKEN scopes don't. This does the same thing with the App's
own installation token instead, as a lens-level feature that works regardless of the customer's
own workflow permissions."""

import json
import urllib.error
import urllib.parse
import urllib.request

from . import github

MARKER = "<!-- qwatch -->"  # same marker qwatch/notify.py uses — either one dedupes the other


def _issue_body(r):
    lines = [MARKER, f"**Severity:** {r.get('severity', 'major')}",
             f"**Expected:** {r.get('expected', '')}",
             f"**Actual:** {r.get('actual') or r.get('reason', '')}", ""]
    if r.get("suspect"):
        lines += [f"**Suspected cause:** {r['suspect']}", ""]
    if r.get("repro"):
        lines.append("**Steps:**")
        lines += [f"{i}. {s}" for i, s in enumerate(r["repro"], 1)]
    if r.get("evidence"):
        lines += ["", "**Issues detected:**"] + [f"- {e}" for e in r["evidence"]]
    lines += ["", "_Filed by QWatch — ingested from a CI run._"]
    return "\n".join(lines)


def _open_issue_titles(full_name, token):
    q = urllib.parse.quote(f"repo:{full_name} is:issue is:open label:qwatch")
    req = urllib.request.Request(f"{github.API}/search/issues?q={q}&per_page=100",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return {it["title"] for it in json.load(resp).get("items", [])}


def file_new_failures(installation_id, full_name, new_failures, token_fn=github.installation_token):
    """One issue per new failure, deduped against already-open qwatch-labelled issues — a still-
    failing case is never re-filed because it never reaches here (the caller only passes cases
    whose history-computed status is 'new failure'; see api.ingest_run). Never raises: a filing
    failure must not fail the ingest that triggered it."""
    if not new_failures or not installation_id:
        return
    try:
        token = token_fn(installation_id)
        existing = _open_issue_titles(full_name, token)
    except Exception as ex:
        print(f"[issues] could not read existing issues for {full_name}: {ex}")
        return
    for r in new_failures:
        title = f"[QWatch] {r['id']}: {r.get('title', r['id'])}"
        if title in existing:
            print(f"[issues] already filed: {r['id']}")
            continue
        try:
            req = urllib.request.Request(
                f"{github.API}/repos/{full_name}/issues",
                json.dumps({"title": title, "body": _issue_body(r), "labels": ["qwatch"]}).encode(),
                {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                print(f"[issues] filed #{json.load(resp)['number']} for {r['id']}")
        except Exception as ex:
            print(f"[issues] {r['id']} failed: {ex}")
