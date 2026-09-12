"""Turn a finished run's results.json into the PR comment body and the Check Run conclusion.
Mirrors qwatch/notify.py's shape (same fields, same "known issues don't alert" rule) because
this is the same judgment applied to a different surface."""

from .github_api import MARKER


def _case_section(r):
    icon = "✅" if r.get("verdict") == "pass" else "❌"
    status = f" _{r['status']}_" if r.get("status") else ""
    lines = [f"### {icon} `{r['id']}` — {r.get('title', '')}{status}"]
    if r.get("severity"):
        lines.append(f"**Severity:** {r['severity']}")
    if r.get("expected"):
        lines.append(f"**Expected:** {r['expected']}")
    if r.get("actual") or r.get("reason"):
        lines.append(f"**Actual:** {r.get('actual') or r['reason']}")
    if r.get("suspect"):
        lines.append(f"**Suspected cause:** {r['suspect']}")
    if r.get("repro"):
        lines.append("**Repro (fresh account):**")
        lines += [f"{i}. {s}" for i, s in enumerate(r["repro"], 1)]
    if r.get("evidence"):
        lines.append("**Evidence:**")
        lines += [f"- {e}" for e in r["evidence"][:10]]
    return lines


def _failures(data):
    # known failures are reported elsewhere but never alert — same rule as qwatch/notify.py
    return [r for r in data.get("results", []) if r.get("verdict") != "pass" and not r.get("known")]


def format_comment(data, target_url):
    results = data.get("results", [])
    passed = sum(1 for r in results if r.get("verdict") == "pass")
    lines = [MARKER, f"## QWatch — {passed}/{len(results)} passed", f"Target: {target_url}", ""]
    if data.get("auth_expired"):
        lines.append(
            "🔒 **The saved session appears to have expired.** This run stopped early — the "
            "cases below are an environment condition, not product defects. Re-run "
            "`qwatch auth` and upload a fresh session.\n")
    failures = _failures(data)
    if not failures:
        lines.append("No new failures.")
    for r in failures:
        lines += _case_section(r) + [""]
    return "\n".join(lines)


def conclusion_for(data):
    """'success' | 'failure' | 'neutral' — the Check Run's verdict."""
    if not data.get("results"):
        return "neutral"
    if data.get("auth_expired"):
        return "neutral"  # a stopped run is not a failed one
    return "failure" if _failures(data) else "success"
