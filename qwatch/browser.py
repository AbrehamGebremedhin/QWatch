"""Playwright browser exposed as LLM tools. Text-only model: pages are read as
aria snapshots; screenshots are captured per step for the human report."""

from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

SNAPSHOT_LIMIT = 12000


class Browser:
    def __init__(self, base_url, shots_dir, headless=True, init_script=""):
        self.base_url = base_url
        self.shots_dir = shots_dir
        self.steps = []  # [{action, args, result, screenshot}]
        self.evidence = []  # console/page errors + failed requests, surfaced in snapshots
        self._evi_seen = 0
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless)
        self.version = f"chromium {self._browser.version}"
        self.page = self._browser.new_page()
        if init_script:  # runs before app JS on every navigation, e.g. to seed an auth token
            self.page.add_init_script(init_script)
        self.page.on("console", lambda m: self._note(f"console error: {m.text}") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self._note(f"page error: {e}"))
        self.page.on("response", lambda r: self._note(f"HTTP {r.status}: {r.request.method} {r.url}") if r.status >= 400 else None)
        self.page.on("requestfailed", lambda r: self._note(f"request failed: {r.method} {r.url} ({r.failure})"))

    def close(self):
        self._browser.close()
        self._pw.stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- internals ---------------------------------------------------------

    def _note(self, line):
        # ponytail: cap + exact-dupe skip is enough to stop a failing poll loop flooding the transcript
        if line not in self.evidence and len(self.evidence) < 100:
            self.evidence.append(line)

    def _snapshot(self):
        self.page.wait_for_load_state()
        tree = self.page.locator("body").aria_snapshot()
        if len(tree) > SNAPSHOT_LIMIT:
            tree = tree[:SNAPSHOT_LIMIT] + "\n... (page truncated)"
        new, self._evi_seen = self.evidence[self._evi_seen:], len(self.evidence)
        issues = "\nISSUES DETECTED:\n" + "\n".join(new) if new else ""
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
