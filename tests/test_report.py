import json
import xml.etree.ElementTree as ET

import pytest

from qwatch import report

RESULTS = [
    {"id": "ok-case", "area": "auth", "title": "Login works", "expected": "logged in",
     "verdict": "pass", "reason": "saw dashboard", "duration": 3.2, "attempts": 1,
     "steps": [{"action": "goto", "args": "/", "result": "URL: /", "screenshot": "001.png"}]},
    {"id": "bad-case", "area": "shop", "title": "Checkout", "expected": "receipt",
     "verdict": "fail", "reason": "<script>alert(1)</script>", "duration": 1.0, "attempts": 3,
     "severity": "major", "actual": "error page instead of receipt",
     "status": "new failure", "suspect": "Checkout API path changed in api.py",
     "repro": ["Log in as any user", "Add any item to the cart", "Click Buy"],
     "tokens": {"prompt": 9000, "completion": 1000}, "cost": 0.005, "browser": "chromium 141",
     "steps": [{"action": "click", "args": "button 'Buy'", "result": "ERROR: timeout", "screenshot": "001.png"}]},
]


def test_summary_line():
    assert report.summary_line(RESULTS) == "1/2 passed"


def test_traceability_empty_without_requirements():
    assert report._traceability(RESULTS) == []


def test_coverage_lists_unique_exercised_paths():
    out = "\n".join(report._coverage([{"visited": ["/", "/login"]}, {"visited": ["/", "/cart"]}]))
    assert "3 path(s) exercised" in out
    assert "`/login`" in out and "`/cart`" in out


def test_coverage_empty_without_visits_or_routes():
    assert report._coverage([{"id": "a"}]) == []


# -- §IMPL-3 stage 4: real coverage gap against the crawl inventory -----------

def test_coverage_names_untested_routes_against_the_inventory():
    results = [{"visited": ["/", "/login"]}]
    routes = ["/", "/login", "/checkout", "/account"]
    out = "\n".join(report._coverage(results, routes=routes))
    assert "2 path(s) exercised of 4 known" in out
    assert "Untested routes (2):" in out
    assert "`/checkout`" in out and "`/account`" in out
    assert "`/login`" not in out.split("Untested routes")[1]  # exercised route isn't listed as untested


def test_coverage_reports_full_coverage_when_everything_known_was_exercised():
    out = "\n".join(report._coverage([{"visited": ["/", "/login"]}], routes=["/", "/login"]))
    assert "Every known route was exercised." in out


def test_coverage_degrades_to_exercised_only_without_a_route_inventory():
    out = "\n".join(report._coverage([{"visited": ["/"]}], routes=None))
    assert "1 path(s) exercised\n" in out or out.strip().endswith("1 path(s) exercised")
    assert "known" not in out and "Untested routes" not in out


def test_traceability_groups_and_marks_coverage():
    rs = [{"id": "a", "verdict": "pass", "requirement": "REQ-1"},
          {"id": "b", "verdict": "fail", "requirement": "REQ-1"},
          {"id": "c", "verdict": "pass", "requirement": "REQ-2"}]
    out = "\n".join(report._traceability(rs))
    assert "| REQ-1 | a, b | ❌ |" in out  # any failing case marks the requirement uncovered
    assert "| REQ-2 | c | ✅ |" in out


def test_markdown(tmp_path, cfg):
    md = report.write_markdown(RESULTS, tmp_path, cfg).read_text(encoding="utf-8")
    assert "**1/2 passed**" in md
    assert "(3 tries)" in md
    assert "shots/ok-case/001.png" in md
    assert "`goto` / → URL: /" in md
    assert "❌ fail (major, new failure)" in md
    assert "Severity: **major**" in md and "Actual: error page instead of receipt" in md
    assert "Suspected cause: Checkout API path changed in api.py" in md
    assert "10,000 tokens ($0.005)" in md
    # portable repro, and the failure frame inline so it travels with the report
    assert "Steps to reproduce (from a fresh account):" in md
    assert "2. Add any item to the cart" in md
    assert "![state at failure](shots/bad-case/001.png)" in md
    assert "![state at failure](shots/ok-case/" not in md  # passes get no inline image


def test_junit(tmp_path):
    report.write_junit(RESULTS, tmp_path)
    suite = ET.parse(tmp_path / "junit.xml").getroot()
    assert suite.get("tests") == "2" and suite.get("failures") == "1"
    assert float(suite.get("time")) == pytest.approx(4.2)
    fail = suite.find("testcase[@classname='shop']/failure")
    assert fail is not None and "script" in fail.get("message")


def test_html_escapes_and_embeds_only_failure_shots(tmp_path, cfg):
    for rid in ("ok-case", "bad-case"):
        d = tmp_path / "shots" / rid
        d.mkdir(parents=True)
        (d / "001.png").write_bytes(b"\x89PNG-not-really")
    doc = report.write_html(RESULTS, tmp_path, cfg).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;" in doc
    # only the failing case embeds — passes would have bloated a real run to 93MB
    assert doc.count("data:image/png;base64,") == 1
    assert "Steps to reproduce" in doc and "Add any item to the cart" in doc


def test_json_roundtrip_with_environment(tmp_path, cfg):
    report.write_json(RESULTS, tmp_path, cfg)
    data = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert data["results"] == RESULTS and "time" in data
    assert data["target"] == cfg["target"]["url"]
    assert data["model"] == cfg["llm"]["model"]
    assert data["browser"] == "chromium 141"  # picked up from the first result that has one
    assert "auth_expired" not in data  # absent, not false, when the run never tripped it


def test_json_flags_auth_expired_at_the_run_level(tmp_path, cfg):
    report.write_json(RESULTS, tmp_path, cfg, auth_expired=True)
    data = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert data["auth_expired"] is True
