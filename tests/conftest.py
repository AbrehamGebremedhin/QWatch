"""Shared fixtures: config dict, scripted LLM client, local test site, chromium check."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from qwatch import llm


@pytest.fixture
def cfg(tmp_path):
    return {
        "target": {"repo": str(tmp_path), "url": "http://127.0.0.1:1/"},
        "llm": dict(llm.DEFAULTS),
        "browser": {"headless": True},
        "run": {"workers": 1, "retries": 2},
        "report": {"channels": ["markdown"]},
        "notify": {},
    }


class FakeClient:
    """OpenAI-compatible client scripted with turns: each a list of (tool, args-json) calls
    or a final text reply. Keeps a reference to the transcript for assertions."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.messages = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, model, messages, tools=None, **kw):
        self.messages = messages
        self.extra = kw
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            msg = NS(content=turn, tool_calls=None)
        else:
            msg = NS(content=None, tool_calls=[
                NS(id=str(i), function=NS(name=name, arguments=args))
                for i, (name, args) in enumerate(turn)])
        return NS(choices=[NS(message=msg)], usage=NS(prompt_tokens=7, completion_tokens=5))


INDEX_HTML = """<!doctype html><title>QWatch Demo</title>
<h1>Demo Shop</h1>
<a href="/about.html">About</a>
<form onsubmit="return false">
  <label>Name <input></label>
  <label>Color <select><option>red</option><option>blue</option></select></label>
  <button onclick="document.getElementById('msg').textContent='Submitted'">Submit</button>
</form>
<p id="msg"></p>"""


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="session")
def site(tmp_path_factory):
    """Static site on a stdlib http.server thread; yields the base URL."""
    root = tmp_path_factory.mktemp("site")
    (root / "index.html").write_text(INDEX_HTML)
    (root / "big.html").write_text(
        "<!doctype html><title>Big</title>"
        + "".join(f"<p>paragraph {i} {'x' * 80}</p>" for i in range(400)))
    (root / "err.html").write_text(
        "<!doctype html><title>Err</title><p>err page</p>"
        "<script>console.error('boom'); fetch('/missing-endpoint');</script>")
    (root / "a11y.html").write_text(
        "<!doctype html><title>A11y</title>"
        "<img src='logo.png'><input type='text'><button></button>")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.fixture(scope="session")
def chromium():
    """Skip browser-marked tests when the chromium binary isn't installed."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("chromium not installed — run `playwright install chromium`")
