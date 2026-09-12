"""Render run results: report.md always, report.html on request."""

import base64
import html
import json
import xml.etree.ElementTree as ET
from datetime import datetime


def summary_line(results):
    passed = sum(1 for r in results if r["verdict"] == "pass")
    return f"{passed}/{len(results)} passed"


def usage_line(results):
    """Run-total token/cost summary, or '' when the provider reported no usage."""
    tok = sum(sum(r.get("tokens", {}).values()) for r in results)
    dollars = round(sum(r.get("cost", 0) for r in results), 4)
    return (f"{tok:,} tokens" + (f" (${dollars})" if dollars else "")) if tok else ""


def tags(r):
    """' (severity, status, known issue)' — whichever of those the result carries."""
    bits = [b for b in (r.get("severity"), r.get("status"),
                        "known issue" if r.get("known") else "") if b]
    return f" ({', '.join(bits)})" if bits else ""


def _coverage(results, routes=None):
    """Unique URL paths the run actually exercised, diffed against the crawl-discovered route
    inventory (§IMPL-3 stage 4) for the real coverage gap — untested routes, not just exercised
    ones — completing roadmap 4.2. Without a route inventory (crawl never ran, or this repo
    predates it) this degrades to the exercised-set-only report it always was."""
    exercised = sorted({p for r in results for p in r.get("visited", [])})
    routes = sorted(set(routes or []))
    if not exercised and not routes:
        return []
    lines = [f"\n### Coverage — {len(exercised)} path(s) exercised"
             + (f" of {len(routes)} known" if routes else "")]
    if exercised:
        lines.append(", ".join(f"`{p}`" for p in exercised))
    if routes:
        untested = sorted(set(routes) - set(exercised))
        if untested:
            lines.append(f"\n**Untested routes ({len(untested)}):** "
                         + ", ".join(f"`{p}`" for p in untested))
        else:
            lines.append("\nEvery known route was exercised.")
    return lines


def _traceability(results):
    """Requirement → covering tests matrix; empty unless cases carry a 'requirement' field."""
    reqs = {}
    for r in results:
        if r.get("requirement"):
            reqs.setdefault(r["requirement"], []).append(r)
    if not reqs:
        return []
    out = ["\n### Traceability", "| Requirement | Tests | Covered |", "|---|---|---|"]
    for req, rs in reqs.items():
        covered = "✅" if all(r["verdict"] == "pass" for r in rs) else "❌"
        out.append(f"| {req} | {', '.join(r['id'] for r in rs)} | {covered} |")
    return out


def write_markdown(results, run_dir, cfg, skipped=None, routes=None):
    u = usage_line(results)
    lines = [f"# QWatch report — {run_dir.name}",
             f"\nTarget: {cfg['target']['url']}  \nResult: **{summary_line(results)}**"
             + (f"  \nLLM: {u}" if u else "")
             + (f"  \n⚠️ **{len(skipped)} case(s) skipped — run cost cap reached:** "
                f"{', '.join(skipped)}" if skipped else "") + "\n",
             "| Test | Area | Verdict | Time | Reason |", "|---|---|---|---|---|"]
    for r in results:
        icon = "✅" if r["verdict"] == "pass" else "❌"
        tries = f" ({r['attempts']} tries)" if r.get("attempts", 1) > 1 else ""
        lines.append(f"| {r['id']} | {r['area']} | {icon} {r['verdict']}{tags(r)} | {r.get('duration', 0)}s{tries} | {r['reason']} |")
    lines += _traceability(results)
    lines += _coverage(results, routes=routes)
    for r in results:
        lines.append(f"\n## {r['id']}: {r['title']}\n\nExpected: {r['expected']}\n")
        if r.get("severity"):
            lines.append(f"Severity: **{r['severity']}**  \nActual: {r.get('actual') or r['reason']}\n")
        if r.get("repro"):
            lines.append("Steps to reproduce (from a fresh account):\n")
            lines += [f"{i}. {s}" for i, s in enumerate(r["repro"], 1)]
            lines.append("")
        if r.get("suspect"):
            lines.append(f"Suspected cause: {r['suspect']}\n")
        if r.get("known"):
            lines.append(f"Known issue: {r['known']}\n")
        last_shot = next((s["screenshot"] for s in reversed(r["steps"]) if s["screenshot"]), None)
        if r["verdict"] != "pass" and last_shot:  # the failure state, inline so it travels with the report
            lines.append(f"![state at failure](shots/{r['id']}/{last_shot})\n")
        lines.append("<details><summary>Action log</summary>\n")
        for i, s in enumerate(r["steps"], 1):
            shot = f" ([shot](shots/{r['id']}/{s['screenshot']}))" if s["screenshot"] else ""
            lines.append(f"{i}. `{s['action']}` {s['args']} → {s['result']}{shot}")
        lines.append("\n</details>")
        if r.get("evidence"):
            lines.append("\nIssues detected:")
            lines += [f"- {e}" for e in r["evidence"]]
    path = run_dir / "report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ponytail: failures embed only their last few frames, under a hard total budget — embedding
# all 470 shots of a 33-test run produced a 97MB unopenable file. Full set stays in shots/.
EMBED_LAST = 3
EMBED_BUDGET = 8_000_000  # source bytes; keeps report.html emailable however big the suite gets


def write_html(results, run_dir, cfg):
    budget = EMBED_BUDGET

    def img(rid, name):
        nonlocal budget
        p = run_dir / "shots" / rid / name
        if not p.exists():
            return ""
        data = p.read_bytes()
        if len(data) > budget:
            return ""  # budget spent; the screenshot is still on disk under shots/
        budget -= len(data)
        return f'<img src="data:image/png;base64,{base64.b64encode(data).decode()}" loading="lazy">'

    rows = "".join(
        f"<tr class={r['verdict']}><td>{html.escape(r['id'])}</td><td>{html.escape(r['area'])}</td>"
        f"<td>{r['verdict']}{html.escape(tags(r))}</td><td>{html.escape(r['reason'])}</td></tr>" for r in results)
    details = ""
    for r in results:
        # a passing test needs no pictures; a failing one needs the frames around the failure
        embed = {s["screenshot"] for s in r["steps"][-EMBED_LAST:]} if r["verdict"] != "pass" else set()
        steps = "".join(
            f"<li><code>{html.escape(s['action'])}</code> {html.escape(str(s['args']))} → "
            f"{html.escape(s['result'])}"
            f"{img(r['id'], s['screenshot']) if s['screenshot'] in embed else ''}</li>"
            for s in r["steps"])
        repro = "".join(f"<li>{html.escape(str(s))}</li>" for s in r.get("repro", []))
        issues = "".join(f"<li>{html.escape(e)}</li>" for e in r.get("evidence", []))
        details += (f"<details><summary>{r['verdict'].upper()}{html.escape(tags(r))} — {html.escape(r['id'])}: "
                    f"{html.escape(r['title'])}</summary>"
                    + (f"<p><b>Steps to reproduce (fresh account):</b></p><ol>{repro}</ol>" if repro else "")
                    + f"<p><b>Action log:</b></p><ol>{steps}</ol>"
                    + (f"<p><b>Issues detected:</b></p><ul>{issues}</ul>" if issues else "")
                    + "</details>")
    doc = f"""<!doctype html><meta charset="utf-8"><title>QWatch {run_dir.name}</title>
<style>body{{font-family:system-ui;max-width:60rem;margin:2rem auto;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:.4rem}}
tr.pass td{{background:#e8f5e9}}tr.fail td{{background:#ffebee}}
img{{max-width:100%;display:block;margin:.5rem 0;border:1px solid #ccc}}
details{{margin:1rem 0}}summary{{cursor:pointer;font-weight:600}}</style>
<h1>QWatch — {run_dir.name}</h1><p>Target: {html.escape(cfg['target']['url'])} — <b>{summary_line(results)}</b></p>
<table><tr><th>Test</th><th>Area</th><th>Verdict</th><th>Reason</th></tr>{rows}</table>{details}"""
    path = run_dir / "report.html"
    path.write_text(doc, encoding="utf-8")
    return path


def write_junit(results, run_dir):
    """JUnit XML — the lingua franca CI systems (GitHub/GitLab/Jenkins) ingest natively."""
    suite = ET.Element("testsuite", name="qwatch", tests=str(len(results)),
                       failures=str(sum(1 for r in results if r["verdict"] != "pass")),
                       time=str(round(sum(r.get("duration", 0) for r in results), 1)))
    for r in results:
        tc = ET.SubElement(suite, "testcase", classname=r["area"], name=f"{r['id']}: {r['title']}",
                           time=str(r.get("duration", 0)))
        if r["verdict"] != "pass":
            ET.SubElement(tc, "failure", message=r["reason"])
    ET.ElementTree(suite).write(run_dir / "junit.xml", encoding="utf-8", xml_declaration=True)


def write_json(results, run_dir, cfg=None, auth_expired=False):
    env = {"time": datetime.now().isoformat()}
    if cfg:
        env.update(target=cfg["target"]["url"], model=cfg["llm"]["model"],
                   browser=next((r["browser"] for r in results if r.get("browser")), ""))
    if auth_expired:
        # a run-level signal, not a per-case one: the cloud worker reads this to set the job's
        # status to "auth expired" instead of "failed" (§IMPL-2 2B.2)
        env["auth_expired"] = True
    (run_dir / "results.json").write_text(
        json.dumps({**env, "results": results}, indent=2, default=str),
        encoding="utf-8")
