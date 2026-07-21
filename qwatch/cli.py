import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import config, llm, notify, planner, report, runner


def main():
    # ponytail: Windows consoles default to cp1252; test output contains non-Latin text
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="qwatch", description="LLM-powered QA testing bot")
    ap.add_argument("-c", "--config", default="qwatch.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("plan", help="Read the target repo and generate the test plan")

    run = sub.add_parser("run", help="Execute the test plan against the live site")
    run.add_argument("--area", help="Only run tests in this area")
    run.add_argument("--test", help="Only run the test with this id")
    run.add_argument("--tag", help="Only run tests carrying this tag, e.g. smoke")
    run.add_argument("--changes", help="Describe what changed; the plan is updated for the area first")

    args = ap.parse_args()
    cfg = config.load(args.config)

    def plan_cost(usage):
        return f" [{usage['prompt'] + usage['completion']:,} tokens (${llm.cost(usage, cfg['llm'])})]" if usage else ""

    if args.cmd == "plan":
        usage = {}
        cases = planner.generate(cfg, usage=usage)
        print(f"Wrote {planner.PLAN_PATH} with {len(cases)} test cases:{plan_cost(usage)}")
        for c in cases:
            print(f"  [{c['area']}] {c['id']}: {c['title']}")
        return

    # run
    if args.changes:
        usage = {}
        updated = planner.update(cfg, args.changes, args.area, usage=usage)
        print(f"Plan updated: {len(updated)} case(s) in scope after changes.{plan_cost(usage)}")
    cases = planner.load_plan()
    if args.area:
        cases = [c for c in cases if c["area"] == args.area]
    if args.test:
        cases = [c for c in cases if c["id"] == args.test]
    if args.tag:
        cases = [c for c in cases if args.tag in c.get("tags", [])]
    if not cases:
        sys.exit("No test cases match the given filters.")

    run_dir = Path(".qwatch/runs") / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True)
    # each worker thread gets its own Playwright instance inside run_case
    # workers=0 → auto: I/O-bound (LLM round-trips), so 2x cores; capped by case count
    workers = cfg["run"]["workers"] or (os.cpu_count() or 2) * 2
    results = [None] * len(cases)
    with ThreadPoolExecutor(max_workers=min(workers, len(cases))) as ex:
        futs = {ex.submit(runner.run_case_with_retry, c, cfg, run_dir): i for i, c in enumerate(cases)}
        for done, fut in enumerate(as_completed(futs), 1):
            r = results[futs[fut]] = fut.result()
            tries = f", try {r['attempts']}" if r.get("attempts", 1) > 1 else ""
            sev = f" [{r['severity']}]" if r.get("severity") else ""
            print(f"[{done}/{len(cases)}] {r['id']}: {r['verdict'].upper()}{sev} ({r['duration']}s{tries}) — {r['reason']}")

    report.write_json(results, run_dir, cfg)
    report.write_junit(results, run_dir)
    md = report.write_markdown(results, run_dir, cfg)
    channels = cfg["report"]["channels"]
    u = report.usage_line(results)
    print(f"\n{report.summary_line(results)}{' — ' + u if u else ''} — {md}")
    if "html" in channels:
        print(f"HTML: {report.write_html(results, run_dir, cfg)}")
    failed = [r for r in results if r["verdict"] != "pass"]
    text = (f"QWatch: {report.summary_line(results)} on {cfg['target']['url']}\n"
            + "".join(f"❌{' [' + r['severity'] + ']' if r.get('severity') else ''} {r['id']}: {r['reason']}\n" for r in failed)
            + f"Full report: {md.resolve()}")
    notify.send(channels, cfg, text)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
