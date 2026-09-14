"""Entrypoint the composite action calls. Orchestrates: resolve the preview URL, ensure a plan
exists (bootstrap on a fresh repo), run the engine, report to the PR (Check Run + comment), and
commit history.json back on default-branch runs. Fork PRs degrade to a silent, neutral no-op — no
write access is attempted and no secret is read, matching the read-only token GitHub itself hands
out for them under the default `pull_request` trigger (docs/IMPL-3-PHASED-PLAN.md Stage 2 gate).

The engine (`qwatch/`) knows nothing about GitHub — this package is the CI-specific layer on top
of it, the same relationship `cloud/` has to the engine: shells out to the CLI, never imports its
internals, so the two can move independently."""

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

from . import github_api, lens, preview, report

QWATCH_TOML = Path("qwatch.toml")
CI_TOML = Path(".qwatch/ci.toml")
QWATCH_DIR = Path(".qwatch")
PLAN_PATH = Path(".qwatch/testplan.json")
HISTORY_PATH = Path(".qwatch/history.json")
CHECK_NAME = "QWatch"


def _env(name, default=""):
    return os.environ.get(name, default)


def _load_event():
    path = _env("GITHUB_EVENT_PATH")
    if not path or not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_ci_config(target_url, toml_path=QWATCH_TOML, out_path=CI_TOML):
    """Layer just the target URL over the committed qwatch.toml into a gitignored scratch file —
    the committed config (LLM, matrix, hooks, auth) stays the single source of truth; only the
    per-PR preview URL is ever different from what's checked in."""
    cfg_text = toml_path.read_text(encoding="utf-8") if toml_path.exists() else ""
    cfg = tomllib.loads(cfg_text) if cfg_text else {}
    cfg.setdefault("target", dict(cfg.get("target", {})))
    cfg["target"]["url"] = target_url
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for section, body in cfg.items():
        lines.append(f"[{section}]")
        lines += [f"{k} = {_toml_value(v)}" for k, v in body.items()]
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def _run_qwatch(*args, config_path):
    return subprocess.run(["qwatch", "-c", str(config_path), *args])


def commit_history(branch, history_path=HISTORY_PATH, run=subprocess.run):
    """Default-branch runs only: commit the updated history.json with a [skip ci] marker, using
    the workflow's own token (already configured as the git remote credential by actions/checkout
    with persist-credentials). A failed commit — protected branch, no write permission — must
    never fail the build; history is valuable, not critical."""
    if not history_path.exists():
        return
    run(["git", "config", "user.name", "qwatch[bot]"])
    run(["git", "config", "user.email", "qwatch-bot@users.noreply.github.com"])
    run(["git", "add", str(history_path)])
    if run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        return  # nothing changed
    if run(["git", "commit", "-m", "qwatch: update run history [skip ci]"]).returncode != 0:
        print("[qwatch-action] history commit failed — continuing without it")
        return
    if run(["git", "push", "origin", f"HEAD:{branch}"]).returncode != 0:
        print("[qwatch-action] history push failed (protected branch?) — continuing without it")


PLAN_BRANCH = "qwatch/plan"   # one long-lived branch, force-pushed and re-PRd


def _ensure_qwatch_runs_gitignored(gitignore_path=Path(".gitignore")):
    """Mirrors qwatch init's own gitignore hygiene for the one commit this flow makes itself —
    runs/ is per-run scratch (screenshots, results) and crawl-shots/ is what the planner's crawl
    captured on its way to routes.json. Neither was ever meant to be committed."""
    lines = [".qwatch/runs/", ".qwatch/crawl-shots/"]
    existing = gitignore_path.read_text(encoding="utf-8") if gitignore_path.exists() else ""
    missing = [l for l in lines if l not in existing.splitlines()]
    if not missing:
        return False
    with gitignore_path.open("a", encoding="utf-8") as f:
        if existing and not existing.endswith("\n"):
            f.write("\n")
        f.write("".join(f"{l}\n" for l in missing))
    return True


def open_plan_review_pr(repo, token, base_branch, first_plan=True, run=subprocess.run):
    """Commit the freshly generated plan to a dedicated branch and open a PR against the default
    branch (docs/IMPL-3-PHASED-PLAN.md stage 4), instead of leaving it in the ephemeral CI
    checkout where it's discarded when the job ends — 'reviewed in a pull request' is what
    human-in-the-loop planning was always meant to mean (docs/ASSESSMENT.md §7). Returns the PR
    URL, or None if there was nothing to propose or any step along the way failed — a plan that
    can't be turned into a PR still leaves its Check Run summary as the fallback.

    Every plan change the Action produces goes through here, not only the first: stage 4's gate is
    "a re-plan arrives as a reviewable PR diff, never a silent overwrite", and a re-plan rewriting
    the committed suite unreviewed is the failure that gate names. One branch, force-pushed, and
    `upsert_pr` reuses the open PR, so re-planning three times leaves one PR showing the current
    proposal rather than three."""
    changed_gitignore = _ensure_qwatch_runs_gitignored()
    run(["git", "config", "user.name", "qwatch[bot]"])
    run(["git", "config", "user.email", "qwatch-bot@users.noreply.github.com"])
    run(["git", "checkout", "-B", PLAN_BRANCH])
    paths = [str(p) for p in (PLAN_PATH, Path(".qwatch/appnotes.md"), Path(".qwatch/routes.json"))
            if p.exists()]
    if changed_gitignore:
        paths.append(".gitignore")
    if not paths:
        return None
    run(["git", "add", *paths])
    if run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        return None  # nothing to propose
    if run(["git", "commit", "-m", "qwatch: propose initial test plan"]).returncode != 0:
        print("[qwatch-action] could not commit the proposed plan — continuing without a PR")
        return None
    if run(["git", "push", "--force", "origin", f"HEAD:{PLAN_BRANCH}"]).returncode != 0:
        print("[qwatch-action] could not push the proposed plan branch — continuing without a PR")
        return None
    title = "QWatch: initial test plan" if first_plan else "QWatch: updated test plan"
    body = ("Generated by QWatch's first run in this repository. Review the plan, adjust it as "
            "needed, and merge to adopt it — the next run will execute it."
            if first_plan else
            "Generated by a re-plan. The diff is what would change about the committed suite; "
            "merge to adopt it, close to keep the plan you have. Runs keep executing the "
            "committed plan until this merges.")
    try:
        return github_api.upsert_pr(repo, PLAN_BRANCH, base_branch, token, title, body)
    except Exception as e:
        print(f"[qwatch-action] could not open the plan review PR: {e}")
        return None


def main(argv=None):
    event_name = _env("GITHUB_EVENT_NAME")
    event = _load_event()
    repo = _env("GITHUB_REPOSITORY")
    sha = _env("GITHUB_SHA")
    token = _env("INPUT_GITHUB_TOKEN") or _env("GITHUB_TOKEN")
    is_pr = event_name in ("pull_request", "pull_request_target")

    if is_pr and github_api.is_fork_pr(event):
        print("[qwatch-action] fork PR — skipping: no write access and no secrets by GitHub's "
              "own design for this trigger. Use pull_request_target with care if you need this.")
        return 0

    pr = event.get("pull_request") or {}
    pr_number = str(pr.get("number") or "")
    ref_name = _env("GITHUB_REF_NAME")
    # `branch` is the default branch — the base for the plan-review PR and the only ref history is
    # ever pushed to. Deriving it from the event payload alone is not enough to decide whether THIS
    # run may write history back: `default_branch` is present on every push payload, so a run on a
    # feature branch (or a workflow_dispatch, or a schedule) would have pushed its own HEAD to the
    # default branch and fast-forwarded it. Only a run standing on that branch writes (§IMPL-2 2C);
    # an unknown ref falls to the read-only side, which costs a history entry rather than a branch.
    branch = (event.get("repository") or {}).get("default_branch") or ref_name
    on_default_branch = bool(ref_name) and ref_name == branch and not is_pr

    deployment_url_fn = None
    if _env("INPUT_WAIT_FOR_DEPLOYMENT") == "true" and token and repo:
        ref = pr.get("head", {}).get("sha") or sha
        deployment_url_fn = lambda: github_api.latest_deployment_url(repo, token, ref)

    try:
        target_url = preview.resolve(
            target_url=_env("INPUT_TARGET_URL"), template=_env("INPUT_TARGET_URL_TEMPLATE"),
            repo=repo, pr_number=pr_number, sha=sha, deployment_url_fn=deployment_url_fn)
    except preview.NoPreviewUrlError as e:
        print(f"[qwatch-action] {e}")
        return 1

    cfg_path = write_ci_config(target_url)

    first_plan = not PLAN_PATH.exists()
    # A plan run proposes; it never executes and never overwrites the committed suite in place.
    # Bootstrap (no plan yet) is the automatic case; `replan: true` is the deliberate one, and it
    # is restricted to the default branch because the plan is a default-branch artifact.
    if first_plan or (_env("INPUT_REPLAN") == "true" and on_default_branch):
        rc = _run_qwatch("plan", config_path=cfg_path).returncode
        pr_url = None
        if rc == 0 and token and repo and branch:
            pr_url = open_plan_review_pr(repo, token, branch, first_plan=first_plan)
        if token and repo and sha:
            if rc != 0:
                summary = "Generating the test plan failed — see the workflow log."
            elif pr_url:
                summary = f"Review the proposed plan as a pull request: {pr_url}"
            elif first_plan:
                summary = ("No test plan was committed yet, so this run generated one at "
                          "`.qwatch/testplan.json`. Review it, commit it, and QWatch will "
                          "execute it starting with the next run.")
            else:
                summary = "Re-planned, and the result matches the committed plan — nothing to review."
            github_api.upsert_check_run(
                repo, sha, token, CHECK_NAME, "completed",
                conclusion="neutral" if rc == 0 else "failure",
                title="QWatch — plan proposed" if rc == 0 else "QWatch — plan failed",
                summary=summary)
        return rc

    run_args = ["run"] if on_default_branch else ["run", "--history-only-read"]
    rc = _run_qwatch(*run_args, config_path=cfg_path).returncode

    runs = sorted(Path(".qwatch/runs").glob("*/results.json"))
    data = json.loads(runs[-1].read_text(encoding="utf-8")) if runs else {"results": []}
    conclusion = report.conclusion_for(data)
    summary = report.format_comment(data, target_url)

    if token and repo and sha:
        github_api.upsert_check_run(repo, sha, token, CHECK_NAME, "completed",
                                    conclusion=conclusion, title=f"QWatch — {conclusion}",
                                    summary=summary)
    if token and repo and pr_number:
        github_api.upsert_pr_comment(repo, pr_number, token, summary)
    if on_default_branch:
        commit_history(branch)

    upload_to_lens(repo, sha if not is_pr else pr.get("head", {}).get("sha") or sha)

    if rc == 3:
        return 0  # a stopped run (expired session) is not a build failure
    return 0 if conclusion != "failure" else 1


def upload_to_lens(full_name, commit_sha):
    """Opt-in (§IMPL-3 stage 3): only fires if both lens inputs are set. A lens outage must not
    fail a build that already got its Check Run and PR comment — this is a degradation
    (no cross-run history/trends/issue-filing for this run), never a build failure."""
    lens_url, token = _env("INPUT_LENS_URL"), _env("INPUT_LENS_TOKEN")
    if not (lens_url and token):
        return
    try:
        lens.upload(lens_url, token, full_name, commit_sha, lens.zip_qwatch_dir(QWATCH_DIR))
    except Exception as e:
        print(f"[qwatch-action] lens upload failed (continuing — the CI check already ran): {e}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
