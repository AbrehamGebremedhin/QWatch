"""Phase 4 browser features (a11y scan, viewport presets, visited tracking) against the
local site. Kept in its own module: each test opens a fresh Browser, so it must not overlap
with test_browser's module-scoped shared instance (one sync_playwright per thread)."""

import json

import pytest

from qwatch.browser import Browser

pytestmark = pytest.mark.browser


def test_a11y_scan_flags_violations(site, chromium, tmp_path_factory):
    with Browser(site, tmp_path_factory.mktemp("shots"), a11y=True) as br:
        br.page.set_default_timeout(3000)
        out = br.tools()["goto"][1]("/a11y.html")
    assert any("missing alt" in e for e in br.evidence)
    assert any("without a label" in e for e in br.evidence)
    assert any("without an accessible name" in e for e in br.evidence)
    assert "ISSUES DETECTED" in out


def test_a11y_off_by_default(site, chromium, tmp_path_factory):
    with Browser(site, tmp_path_factory.mktemp("shots")) as br:
        br.page.set_default_timeout(3000)
        br.tools()["goto"][1]("/a11y.html")
    assert not any("a11y:" in e for e in br.evidence)


def test_storage_state_restores_a_session(site, chromium, tmp_path_factory):
    from urllib.parse import urlparse
    origin = f"{urlparse(site).scheme}://{urlparse(site).netloc}"
    state = tmp_path_factory.mktemp("auth") / "auth.json"
    # a real Playwright storageState seeding a token the way `qwatch auth` would capture it
    state.write_text(json.dumps({"cookies": [], "origins": [
        {"origin": origin, "localStorage": [{"name": "ss_token", "value": "seeded"}]}]}))
    with Browser(site, tmp_path_factory.mktemp("shots"), storage_state=str(state)) as br:
        br.page.set_default_timeout(3000)
        br.tools()["goto"][1]("/")
        assert br.page.evaluate("() => localStorage.getItem('ss_token')") == "seeded"


def test_missing_storage_state_is_ignored(site, chromium, tmp_path_factory):
    with Browser(site, tmp_path_factory.mktemp("shots"), storage_state="does/not/exist.json") as br:
        br.page.set_default_timeout(3000)
        assert "URL:" in br.tools()["goto"][1]("/")  # no crash; just an unauthenticated session


def test_viewport_preset_and_visited(site, chromium, tmp_path_factory):
    with Browser(site, tmp_path_factory.mktemp("shots"), viewport="mobile") as br:
        br.page.set_default_timeout(3000)
        br.tools()["goto"][1]("/")
        br.tools()["goto"][1]("/about.html")
        assert br.page.viewport_size["width"] == 390
        assert br.visited == ["/", "/about.html"]  # ordered, unique
