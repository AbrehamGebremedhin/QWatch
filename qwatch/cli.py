import argparse
import os
import subprocess
import sys
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path

from . import browser, config, history, llm, notify, planner, progress, report, runner


def main():
    # ponytail: Windows consoles default to cp1252; test output contains non-Latin text
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="qwatch", description="LLM-powered QA testing bot")
    ap.add_argument("-c", "--config", default="qwatch.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("plan", help="Read the target repo and generate the test plan")
    pl.add_argument("--review", action="store_true",
                    help="Write the plan to a .proposed file for review instead of overwriting the live plan")

    run = sub.add_parser("run", help="Execute the test plan against the live site")
    run.add_argument("--area", help="Only run tests in this area")
    run.add_argument("--test", help="Only run the test with this id")
    run.add_argument("--tag", help="Only run tests carrying this tag, e.g. smoke")
    run.add_argument("--changes", help="Describe what changed; the plan is updated for the area first")
    run.add_argument("--history-only-read", action="store_true",
                     help="Load history.json for classification but never write it back — "
                          "for PR runs, whose history should be judged against main, not committed")

    rt = sub.add_parser("retest", help="Re-run only the tests that are currently failing")
    rt.add_argument("--history-only-read", action="store_true",
                    help="Load history.json for classification but never write it back")

    sub.add_parser("auth", help="Open a browser to log in once (Google/SSO); saves the session "
                                "for tests to reuse")

    sub.add_parser("init", help="Scaffold a starter qwatch.toml and .qwatch/ in the current repo")

    exp = sub.add_parser("explore", help="Scriptless exploratory testing — hunt for anomalies, no plan needed")
    exp.add_argument("--area", help="Concentrate exploration on this area")

    ag = sub.add_parser("agent", help="Run as a local runner: execute this account's local-project "
                                      "jobs from the cloud against localhost")
    ag.add_argument("--server", required=True, help="Cloud base URL, e.g. https://app.example.com")
    ag.add_argument("--token", default=os.environ.get("QWATCH_AGENT_TOKEN", ""),
                    help="Account API token (or set QWATCH_AGENT_TOKEN)")
    ag.add_argument("--path", default=".", help="Local repo dir used for jobs whose repo isn't mapped")
    ag.add_argument("--map", action="append", default=[], metavar="full_name=path",
                    help="Map a connected repo to a local directory; repeatable")
    ag.add_argument("--once", action="store_true", help="Process the current queue once, then exit")
    ag.add_argument("--poll", type=int, default=10, help="Seconds between polls")

    args = ap.parse_args()

    if args.cmd == "agent":
        if not args.token:
            sys.exit("agent needs --token (or the QWATCH_AGENT_TOKEN env var)")
        from . import agent
        mapping = dict(m.split("=", 1) for m in args.map)
        agent.run(args.server.rstrip("/"), args.token, args.path, mapping,
                  once=args.once, poll=args.poll)
        return

    if args.cmd == "init":
        _init_repo()
        return

    cfg = config.load(args.config)

    def plan_cost(usage):
        return f" [{usage['prompt'] + usage['completion']:,} tokens (${llm.cost(usage, cfg['llm'])})]" if usage else ""

    if args.cmd == "auth":
        dest = cfg["browser"].get("auth_state") or ".qwatch/auth.json"
        out = browser.capture_auth_state(cfg["target"]["url"], dest)
        print(f"Saved session to {out}. Set [browser] auth_state = \"{out}\" in qwatch.toml "
              "if it isn't already, and runs will start logged in.")
        return

    if args.cmd == "plan":
        usage = {}
        cases = planner.generate(cfg, usage=usage, review=args.review)
        dest = planner.PROPOSED_PATH if args.review else planner.PLAN_PATH
        verb = "Proposed" if args.review else "Wrote"
        print(f"{verb} {dest} with {len(cases)} test cases:{plan_cost(usage)}")
        for c in cases:
            print(f"  [{c['area']}] {c['id']}: {c['title']}")
        if args.review:
            print(f"\nReview it, then replace {planner.PLAN_PATH} to adopt it.")
        return

    run_dir = Path(".qwatch/runs") / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir.mkdir(parents=True)
    known = history.known_issues()

    skipped = []
    auth_expired = False
    _hook(cfg, "setup")
    try:
        if args.cmd == "explore":
            results = runner.explore(cfg, run_dir, args.area)
            for r in results:
                print(f"  {r['verdict'].upper()}{report.tags(r)}: {r['title']} — {r['reason']}")
        else:
            results, skipped, auth_expired = _run_cases(args, cfg, run_dir, known)
    finally:
        _hook(cfg, "teardown")  # always tears down test data, even if the run blew up

    report.write_json(results, run_dir, cfg, auth_expired=auth_expired)
    report.write_junit(results, run_dir)
    md = report.write_markdown(results, run_dir, cfg, skipped=skipped)
    channels = cfg["report"]["channels"]
    u = report.usage_line(results)
    print(f"\n{report.summary_line(results)}{' — ' + u if u else ''} — {md}")
    if cfg["report"].get("signoff"):
        memo = runner.signoff(results, cfg)
        (run_dir / "signoff.md").write_text(memo, encoding="utf-8")
        print(f"\n{memo}\n")
    if "html" in channels:
        print(f"HTML: {report.write_html(results, run_dir, cfg)}")
    # known failures are reported but never alert or break the build — that's what the ledger is for
    alerts = [r for r in results if r["verdict"] != "pass" and not r.get("known")]
    text = (f"QWatch: {report.summary_line(results)} on {cfg['target']['url']}\n"
            + "".join(f"❌{report.tags(r)} {r['id']}: {r['reason']}\n"
                      + (f"   ↳ suspected: {r['suspect']}\n" if r.get("suspect") else "") for r in alerts)
            + f"Full report: {md.resolve()}")
    notify.send(channels, cfg, text)
    new_fails = [r for r in alerts if r.get("status") == "new failure"]
    if new_fails and cfg.get("issues", {}).get("repo"):
        notify.file_issues(cfg, new_fails)
    for tid in sorted(set(known) & {r["id"] for r in results if r["verdict"] == "pass"}):
        print(f"NOTE: known issue '{tid}' passed — consider removing it from {history.KNOWN_PATH}")
    # a distinct exit code so a cloud worker can report "auth expired" rather than a wall of
    # blocker-severity defects (§IMPL-2 2B.2) — this is a stopped run, not a failed one
    sys.exit(3 if auth_expired else (1 if alerts else 0))


INIT_TOML = """[target]
repo = "."                     # this repository
url = "http://localhost:3000"  # edit: the running site QWatch tests

[llm]
model = "deepseek-chat"
base_url = "https://api.deepseek.com"
api_key_env = "DEEPSEEK_API_KEY"

[report]
channels = ["markdown", "html"]
"""


def _init_repo():
    """Scaffold a starter qwatch.toml and .qwatch/, and gitignore the per-run artifacts —
    testplan.json, appnotes.md, known-issues.json and history.json are meant to be committed;
    runs/ (screenshots, per-run results) is not (§IMPL-2 2C)."""
    toml_path = Path("qwatch.toml")
    if toml_path.exists():
        print(f"{toml_path} already exists — left untouched.")
    else:
        toml_path.write_text(INIT_TOML, encoding="utf-8")
        print(f"Wrote {toml_path} — edit [target] url before running.")

    Path(".qwatch").mkdir(exist_ok=True)

    gitignore = Path(".gitignore")
    line = ".qwatch/runs/"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    if line not in existing.splitlines():
        with gitignore.open("a", encoding="utf-8") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.write(f"{line}\n")
        print(f"Added {line} to .gitignore")

    print("Created .qwatch/ — commit testplan.json, appnotes.md, known-issues.json and "
          "history.json as they appear; runs/ stays local.")


def _hook(cfg, name):
    """Run an optional [hooks] setup/teardown shell command (seed/reset test data)."""
    cmd = cfg.get("hooks", {}).get(name, "")
    if not cmd:
        return
    print(f"[hooks] {name}: {cmd}")
    rc = subprocess.run(cmd, shell=True).returncode
    if rc != 0:
        print(f"[hooks] {name} exited {rc}")


def _run_cases(args, cfg, run_dir, known):
    """Plan-driven run/retest: filter the plan, execute in parallel, classify against history."""
    area = getattr(args, "area", None)
    if getattr(args, "changes", None):
        usage = {}
        updated = planner.update(cfg, args.changes, area, usage=usage)
        tok = f" [{usage['prompt'] + usage['completion']:,} tokens (${llm.cost(usage, cfg['llm'])})]" if usage else ""
        print(f"Plan updated: {len(updated)} case(s) in scope after changes.{tok}")
    cases = planner.load_plan()
    allow = cfg.get("plan", {}).get("areas") or []  # UI/tier area allowlist; empty = run every area
    if allow:
        cases = [c for c in cases if c["area"] in allow]
    if args.cmd == "retest":
        failing = history.last_failing()
        cases = [c for c in cases if c["id"] in failing]
        if not cases:
            sys.exit("Nothing to retest — no tests are currently failing.")
    if area:
        cases = [c for c in cases if c["area"] == area]
    if getattr(args, "test", None):
        cases = [c for c in cases if c["id"] == args.test]
    if getattr(args, "tag", None):
        cases = [c for c in cases if args.tag in c.get("tags", [])]
    if not cases:
        sys.exit("No test cases match the given filters.")
    cases = runner.expand_matrix(cases, cfg)  # fan out across browser engines × viewports

    # each worker thread gets its own Playwright instance inside run_case
    # workers=0 → auto: I/O-bound (LLM round-trips), so 2x cores; capped by case count
    workers = min(cfg["run"]["workers"] or (os.cpu_count() or 2) * 2, len(cases))
    cost_cap = cfg["run"].get("cost_cap", 0)
    past_runs = history.load()
    results, spent, done = {}, 0.0, 0
    queue = deque(enumerate(cases))
    # the full planned set, watchable from outside the process while the run is still going
    prog = progress.Progress(run_dir, cases)
    # a saved session that has expired makes every preauth case land on a login page — stop
    # burning budget on a wall of results that are all the same environment condition, and
    # surface it as a distinct run-level outcome instead (§IMPL-2 2B.2)
    AUTH_EXPIRED_THRESHOLD, AUTH_EXPIRED_MIN_SAMPLE = 0.5, 3
    preauth_attempted = preauth_auth_expired = 0
    auth_expired_tripped = False
    # feed the pool case by case: once the run's metered cost crosses the cap we stop
    # submitting, let the in-flight ones finish, and skip the rest (tier budget guard)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        pending, stop = {}, False

        def fill():
            while queue and len(pending) < workers and not stop:
                i, c = queue.popleft()
                prog.start(c["id"])
                pending[ex.submit(runner.run_case_with_retry, c, cfg, run_dir)] = i

        fill()
        while pending:
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                idx = pending.pop(fut)
                r = results[idx] = fut.result()
                done += 1
                spent += r.get("cost", 0)
                past = past_runs.get(r["id"], [])
                r["status"] = history.classify(r["verdict"], r.get("error"), past)
                if r["verdict"] != "pass" and r["id"] in known:
                    r["known"] = known[r["id"]]
                if r["status"] == "new failure" and history.last_green(past):
                    r["last_green"] = history.last_green(past)
                prog.resolve(r)
                tries = f", try {r['attempts']}" if r.get("attempts", 1) > 1 else ""
                print(f"[{done}/{len(cases)}] {r['id']}: {r['verdict'].upper()}{report.tags(r)} ({r['duration']}s{tries}) — {r['reason']}")
                if cases[idx].get("preauth", True):
                    preauth_attempted += 1
                    if r.get("auth_expired"):
                        preauth_auth_expired += 1
                if (preauth_attempted >= AUTH_EXPIRED_MIN_SAMPLE
                        and preauth_auth_expired / preauth_attempted > AUTH_EXPIRED_THRESHOLD):
                    auth_expired_tripped = stop = True
                if cost_cap and spent >= cost_cap:
                    stop = True
            fill()

    ran = [results[i] for i in sorted(results)]
    skipped = [c["id"] for _, c in queue]
    prog.skip(skipped)
    if auth_expired_tripped:
        print(f"\n🔒 {preauth_auth_expired}/{preauth_attempted} pre-authenticated cases hit a "
              f"login page — the saved session looks expired. Stopped early; "
              f"{len(skipped)} case(s) skipped. Re-run `qwatch auth` and try again.")
    elif skipped:
        print(f"\n⚠️  Cost cap ${cost_cap} reached (${spent:.4f} spent) — {len(skipped)} case(s) skipped.")
    if not getattr(args, "history_only_read", False):
        history.record(ran, run_dir.name, runner.repo_commit(cfg["target"]["repo"]))
    for r in ran:
        if r.get("last_green"):
            runner.add_root_cause(r, cfg)
    return ran, skipped, auth_expired_tripped


if __name__ == "__main__":
    main()
