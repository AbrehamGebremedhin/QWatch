import os
import sys
import tomllib
from pathlib import Path

from . import llm

DEFAULTS = {
    "target": {"repo": "", "url": "", "requirements": "", "ref": ""},  # ref = branch/commit to read (GitHub repos)
    "llm": llm.DEFAULTS,
    "browser": {"headless": True, "init_script": "", "a11y": False, "auth_state": ""},
    "run": {"workers": 0, "retries": 2, "cost_cap": 0.0},  # cost_cap 0 = no budget limit
    "report": {"channels": ["markdown"], "signoff": False},
    "notify": {},
    "issues": {"repo": ""},
    "matrix": {"browsers": ["chromium"], "viewports": ["desktop"]},
    "hooks": {"setup": "", "teardown": ""},
    "plan": {"max_areas": 0, "max_cases": 0, "areas": []},  # 0 = unlimited; areas [] = run all, else allowlist
}


def load(path="qwatch.toml"):
    p = Path(path)
    if not p.exists():
        sys.exit(f"No {path} found. Copy qwatch.toml.example to qwatch.toml and edit it.")
    with p.open("rb") as f:
        cfg = tomllib.load(f)
    merged = {**DEFAULTS, **cfg}
    for k in DEFAULTS:
        if isinstance(DEFAULTS[k], dict):
            merged[k] = {**DEFAULTS[k], **cfg.get(k, {})}
    if not merged["target"]["repo"] or not merged["target"]["url"]:
        sys.exit("qwatch.toml needs [target] repo and url set.")
    return merged


def secret(env_var, required=True):
    val = os.environ.get(env_var, "")
    if required and not val:
        sys.exit(f"Set the {env_var} environment variable.")
    return val
