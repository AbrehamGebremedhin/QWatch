import os
import sys
import tomllib
from pathlib import Path

DEFAULTS = {
    "target": {"repo": "", "url": ""},
    "llm": {"model": "deepseek-chat", "max_steps": 30},
    "browser": {"headless": True},
    "report": {"channels": ["markdown"]},
    "notify": {},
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
