"""Playwright browser exposed as LLM tools. Text-only model: pages are read as
aria snapshots; screenshots are captured per step for the human report."""

from pathlib import Path
from urllib.parse import urljoin, urlparse

from playwright.sync_api import sync_playwright

SNAPSHOT_LIMIT = 12000
VIEWPORTS = {"desktop": {"width": 1280, "height": 800},
             "mobile": {"width": 390, "height": 844}}

# Native, dependency-free a11y heuristic — the highest-signal WCAG failures, no axe-core vendored.
# ponytail: covers missing alt / unlabelled controls / nameless buttons; swap in axe if depth is needed.
_A11Y_JS = r"""() => {
  const out = [];
  for (const img of document.querySelectorAll('img'))
    if (!img.hasAttribute('alt')) out.push('a11y: <img> missing alt (' + (img.getAttribute('src')||'').slice(0,50) + ')');
  for (const el of document.querySelectorAll('input:not([type=hidden]),select,textarea')) {
    const id = el.getAttribute('id');
    const labelled = (id && document.querySelector('label[for="'+(window.CSS&&CSS.escape?CSS.escape(id):id)+'"]'))
      || el.closest('label') || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.getAttribute('title');
    if (!labelled) out.push('a11y: form control without a label (' + (el.getAttribute('name')||id||el.tagName.toLowerCase()) + ')');
  }
  for (const el of document.querySelectorAll('button, a[href]')) {
    const name = (el.textContent||'').trim() || el.getAttribute('aria-label') || el.getAttribute('title');
    if (!name) out.push('a11y: ' + el.tagName.toLowerCase() + ' without an accessible name');
  }
  return out;
}"""


class Browser:
    def __init__(self, base_url, shots_dir, headless=True, init_script="",
                 engine="chromium", viewport=None, a11y=False, storage_state=""):
        self.base_url = base_url
        self.shots_dir = shots_dir
        self.steps = []  # [{action, args, result, screenshot}]
        self.evidence = []  # console/page errors + failed requests, surfaced in snapshots
        self.visited = []  # ordered unique URL paths exercised, for the coverage map
        self._evi_seen = 0
        self._a11y = a11y
        self._pw = sync_playwright().start()
        self._browser = getattr(self._pw, engine).launch(headless=headless)
        self.version = f"{engine} {self._browser.version}"
        ctx = {}
        if viewport:
            ctx["viewport"] = VIEWPORTS[viewport]
        # a saved storage state carries a real logged-in session (cookies + localStorage) —
        # captured once via `qwatch auth`, reused so tests skip an un-scriptable OAuth login
        if storage_state and Path(storage_state).exists():
            ctx["storage_state"] = storage_state
        self._ctx = self._browser.new_context(**ctx)
        if init_script:  # runs before app JS on every navigation, e.g. to seed an auth token
            self._ctx.add_init_script(init_script)
        self.page = self._ctx.new_page()
        self.page.on("console", lambda m: self._note(f"console error: {m.text}") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self._note(f"page error: {e}"))
        self.page.on("response", self._on_response)
        self.page.on("requestfailed", lambda r: self._note(f"request failed: {r.method} {r.url} ({r.failure})"))

    def close(self):
        self._browser.close()  # closes the context too
        self._pw.stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- internals ---------------------------------------------------------

    def _on_response(self, r):
        if r.status < 400:
            return
        # a throttled response usually states its own cool-off — that beats any guess we'd make
        after = (r.headers or {}).get("retry-after", "") if r.status in (429, 503) else ""
        self._note(f"HTTP {r.status}: {r.request.method} {r.url}"
                   + (f" (Retry-After: {after})" if after else ""))

    def _note(self, line):
        # ponytail: cap + exact-dupe skip is enough to stop a failing poll loop flooding the transcript
        if line not in self.evidence and len(self.evidence) < 100:
            self.evidence.append(line)

    def _snapshot(self):
        self.page.wait_for_load_state()
        path = urlparse(self.page.url).path or "/"
        if path not in self.visited:
            self.visited.append(path)
        if self._a11y:
            try:
                for v in self.page.evaluate(_A11Y_JS):
                    self._note(v)
            except Exception:
                pass  # a11y is best-effort; never break a test over it
        tree = self.page.locator("body").aria_snapshot()
        if len(tree) > SNAPSHOT_LIMIT:
            tree = tree[:SNAPSHOT_LIMIT] + "\n... (page truncated)"
        new, self._evi_seen = self.evidence[self._evi_seen:], len(self.evidence)
        if new:
            issues = "\nISSUES DETECTED:\n" + "\n".join(new)
        elif self.evidence:
            # §IMPL-5 5.2 — evidence is deduped per-session and shown once, so a 500 that fired
            # two steps ago and never recurs would otherwise vanish from view by the time a
            # broken state a few steps later needs explaining. Nothing NEW happened this snapshot,
            # but the earlier evidence might still be exactly why. One line, cheap, and it puts the
            # fact back in front of the model at the moment of judgment rather than relying on the
            # model having restated it itself several turns back.
            issues = (f"\nISSUES DETECTED (recap): {len(self.evidence)} earlier issue(s) this "
                     f"session, most recent: {self.evidence[-1]}")
        else:
            issues = ""
        return f"URL: {self.page.url}\nTITLE: {self.page.title()}\n{tree}{issues}"

    def _locate(self, role, name):
        return self.page.get_by_role(role, name=name).first

    def _record(self, action, args, result):
        n = len(self.steps) + 1
        shot = self.shots_dir / f"{n:03d}.png"
        try:
            self.page.screenshot(path=str(shot))
        except Exception:
            shot = None
        self.steps.append({"action": action, "args": args, "result": result.split("\n", 1)[0],
                           "screenshot": shot.name if shot else None})
        return result

    # -- tools -------------------------------------------------------------

    def tools(self):
        def goto(path):
            self.page.goto(urljoin(self.base_url, path))
            return self._record("goto", path, self._snapshot())

        def snapshot():
            return self._snapshot()

        def click(role, name):
            self._locate(role, name).click()
            return self._record("click", f"{role} '{name}'", self._snapshot())

        def fill(role, name, value):
            self._locate(role, name).fill(value)
            return self._record("fill", f"{role} '{name}' = '{value}'", "filled")

        def select_option(role, name, value):
            self._locate(role, name).select_option(label=value)
            return self._record("select", f"{role} '{name}' = '{value}'", self._snapshot())

        def press(key):
            self.page.keyboard.press(key)
            return self._record("press", key, self._snapshot())

        def wait(seconds):
            self.page.wait_for_timeout(min(float(seconds), 30) * 1000)
            return self._record("wait", f"{seconds}s", self._snapshot())

        el = {"role": {"type": "string", "description": "ARIA role, e.g. button, link, textbox, checkbox"},
              "name": {"type": "string", "description": "Accessible name (substring, case-insensitive)"}}
        return {
            "goto": ({"name": "goto", "description": "Navigate to a path (relative to the site base URL) or full URL. Returns the page snapshot.",
                      "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}, goto),
            "snapshot": ({"name": "snapshot", "description": "Get the current page as an accessibility tree (roles + names).",
                          "parameters": {"type": "object", "properties": {}}}, snapshot),
            "click": ({"name": "click", "description": "Click an element by role and accessible name. Returns the new page snapshot.",
                       "parameters": {"type": "object", "properties": el, "required": ["role", "name"]}}, click),
            "fill": ({"name": "fill", "description": "Fill a textbox/input identified by role and accessible name.",
                      "parameters": {"type": "object", "properties": {**el, "value": {"type": "string"}}, "required": ["role", "name", "value"]}}, fill),
            "select_option": ({"name": "select_option", "description": "Select an option (by visible label) in a dropdown identified by role and name.",
                               "parameters": {"type": "object", "properties": {**el, "value": {"type": "string"}}, "required": ["role", "name", "value"]}}, select_option),
            "press": ({"name": "press", "description": "Press a keyboard key, e.g. Enter, Tab, Escape.",
                       "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}}, press),
            "wait": ({"name": "wait", "description": "Wait up to 30 seconds for the page to settle, then snapshot.",
                      "parameters": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]}}, wait),
        }


def capture_auth_state(url, out_path, wait_for_enter=input):
    """Open a REAL (headed) browser at `url`, let a human log in however the app needs —
    Google, SSO, magic link, whatever — then save the resulting session (cookies + local
    storage) to out_path for tests to reuse. This is the answer to un-scriptable third-party
    logins: a person does it once, the automation inherits the session.

    wait_for_enter is injected so tests can drive it without a real console.
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # headed: the human needs to see and click
        ctx = browser.new_context()
        ctx.new_page().goto(url)
        wait_for_enter(f"\nA browser opened at {url}. Log in, then press Enter here to save "
                       f"the session to {out}... ")
        ctx.storage_state(path=str(out))
        browser.close()
    return out
