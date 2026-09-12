"""Real chromium against the local static site. One shared Browser per module;
tests run in definition order and build on each other's page state."""

import pytest

from qwatch.browser import SNAPSHOT_LIMIT, Browser

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def b(site, chromium, tmp_path_factory):
    with Browser(site, tmp_path_factory.mktemp("shots")) as br:
        br.page.set_default_timeout(3000)
        yield br


@pytest.fixture(scope="module")
def tools(b):
    return {name: fn for name, (schema, fn) in b.tools().items()}


def test_goto_returns_snapshot(tools):
    out = tools["goto"]("/")
    assert out.startswith("URL: http://127.0.0.1:")
    assert "TITLE: QWatch Demo" in out and "Demo Shop" in out


def test_fill(b, tools):
    assert tools["fill"]("textbox", "Name", "Alice") == "filled"
    assert b.page.get_by_role("textbox", name="Name").input_value() == "Alice"


def test_select_option(b, tools):
    tools["select_option"]("combobox", "Color", "blue")
    assert b.page.get_by_role("combobox", name="Color").input_value() == "blue"


def test_click_updates_page(tools):
    assert "Submitted" in tools["click"]("button", "Submit")


def test_press_and_wait(tools):
    assert "URL:" in tools["press"]("Escape")
    assert "URL:" in tools["wait"](0.1)


def test_steps_recorded_with_screenshots(b):
    assert [s["action"] for s in b.steps] == ["goto", "fill", "select", "click", "press", "wait"]
    assert all(s["screenshot"] == f"{i:03d}.png" for i, s in enumerate(b.steps, 1))
    assert (b.shots_dir / "001.png").exists()


def test_snapshot_truncated_on_huge_page(tools):
    out = tools["goto"]("/big.html")
    assert "(page truncated)" in out
    assert len(out) < SNAPSHOT_LIMIT + 200


def test_missing_element_raises(tools):
    with pytest.raises(Exception):
        tools["click"]("button", "Nonexistent")


def test_evidence_captured_and_surfaced(b, tools):
    out = tools["goto"]("/err.html") + tools["wait"](0.5)
    assert any("console error: boom" in e for e in b.evidence)
    assert any("HTTP 404" in e and "missing-endpoint" in e for e in b.evidence)
    assert "ISSUES DETECTED:" in out
    # §IMPL-5 5.2 — already-reported evidence isn't re-listed verbatim in a later snapshot, but a
    # one-line recap keeps it in view rather than vanishing once "new" is no longer true
    later = tools["snapshot"]()
    assert "ISSUES DETECTED (recap):" in later
    assert "console error: boom" not in later  # the old lines themselves aren't repeated
