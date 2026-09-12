"""Thin GitHub REST wrapper for the Action: Check Runs, PR comments (create-or-update, never
append), deployment-status polling for preview URLs, and fork-PR detection. Same posture as
cloud/qwatch_cloud/github.py — stdlib urllib, no extra dependency.

Uses the Action-provided GITHUB_TOKEN, not an App installation token: a fork PR running under the
default `pull_request` trigger gets a READ-ONLY token and no repository secrets, by GitHub's own
design. This module has to degrade safely under that (docs/IMPL-3-PHASED-PLAN.md Stage 2 gate),
not treat a 403 as an infrastructure failure.

Every public function takes `request=` so tests can inject a fake transport instead of hitting
the network — same shape as the engine's own `notify._post` seam."""

import json
import time as _time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"

MARKER = "<!-- qwatch-pr-check -->"  # hidden tag so our own comment is found and updated, never duplicated


class GithubApiError(Exception):
    def __init__(self, status, url, body):
        self.status = status
        super().__init__(f"GitHub API {status} on {url}: {body[:300]}")


def _http(method, url, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise GithubApiError(e.code, url, e.read().decode("utf-8", "replace")) from e


def is_fork_pr(event):
    """True if this pull_request event's head repo differs from its base repo — the case where
    the default GITHUB_TOKEN is read-only and secrets are withheld by GitHub itself."""
    pr = (event or {}).get("pull_request") or {}
    head = (pr.get("head") or {}).get("repo") or {}
    base = (pr.get("base") or {}).get("repo") or {}
    if not head or not base:
        return False
    return head.get("full_name") != base.get("full_name")


# -- Check Runs ----------------------------------------------------------------

def upsert_check_run(repo, sha, token, name, status, conclusion=None, title="", summary="",
                     request=_http):
    """Create the named check run for this sha, or update it if one already exists — a
    re-triggered workflow on the same commit must replace its own check run, not pile up a
    second one alongside it."""
    existing = request("GET",
                       f"{API}/repos/{repo}/commits/{sha}/check-runs?check_name="
                       f"{urllib.parse.quote(name)}", token)
    body = {"name": name, "status": status, "output": {"title": title or name, "summary": summary}}
    if conclusion:
        body["conclusion"] = conclusion
    runs = existing.get("check_runs") or []
    if runs:
        return request("PATCH", f"{API}/repos/{repo}/check-runs/{runs[0]['id']}", token, body)
    body["head_sha"] = sha
    return request("POST", f"{API}/repos/{repo}/check-runs", token, body)


# -- PR comment (one, updated in place) ----------------------------------------

def upsert_pr_comment(repo, pr_number, token, body_md, request=_http):
    """Find our own marked comment on the PR and PATCH it; otherwise POST a new one. One comment
    across N pushes to the same PR, never N comments."""
    comments = request("GET", f"{API}/repos/{repo}/issues/{pr_number}/comments?per_page=100",
                       token)
    existing = next((c for c in comments if MARKER in (c.get("body") or "")), None)
    payload = {"body": body_md}
    if existing:
        return request("PATCH", f"{API}/repos/{repo}/issues/comments/{existing['id']}", token,
                       payload)
    return request("POST", f"{API}/repos/{repo}/issues/{pr_number}/comments", token, payload)


# -- plan-review PR (§IMPL-3-PHASED-PLAN.md stage 4) ---------------------------

def upsert_pr(repo, head, base, token, title, body, request=_http):
    """Open a PR for head->base, or update the existing open one for this head branch — a
    re-triggered bootstrap run must update the same PR, not open a duplicate every time."""
    owner = repo.split("/")[0]
    existing = request("GET", f"{API}/repos/{repo}/pulls?head={owner}:{head}&base={base}&"
                              f"state=open", token)
    if existing:
        pr = existing[0]
        request("PATCH", f"{API}/repos/{repo}/pulls/{pr['number']}", token,
                {"title": title, "body": body})
        return pr["html_url"]
    created = request("POST", f"{API}/repos/{repo}/pulls", token,
                      {"title": title, "body": body, "head": head, "base": base})
    return created["html_url"]


# -- preview-URL resolution via deployment_status ------------------------------

def latest_deployment_url(repo, token, ref, timeout=300, interval=10, request=_http,
                          sleep=_time.sleep, now=_time.monotonic):
    """Poll for the most recent deployment on `ref` to report a successful status, and return its
    environment/target URL. Times out rather than hanging a run forever on a deploy that never
    finishes; returns '' on timeout or an explicit failure so the caller can fall back or fail
    with a clear message instead of a mysterious empty target."""
    deadline = now() + timeout
    while True:
        deployments = request("GET",
                              f"{API}/repos/{repo}/deployments?ref={urllib.parse.quote(ref)}"
                              f"&per_page=1", token)
        if deployments:
            dep = deployments[0]
            statuses = request("GET",
                               f"{API}/repos/{repo}/deployments/{dep['id']}/statuses?per_page=10",
                               token)
            success = next((s for s in statuses if s.get("state") == "success"), None)
            if success:
                return success.get("environment_url") or success.get("target_url") or ""
            failed = next((s for s in statuses if s.get("state") in ("failure", "error")), None)
            if failed:
                return ""
        if now() >= deadline:
            return ""
        sleep(interval)
