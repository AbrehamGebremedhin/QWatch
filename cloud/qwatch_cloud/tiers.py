"""Plan tiers: each maps to the engine knobs and account limits it's allowed. This is the whole
enforcement model — one table, applied when the worker builds a run's config and when the API
checks a quota. Grounded in measured COGS: ~$0.08 to plan, ~$0.025 per test.

ponytail: a dict, not an entitlements framework. Add a tier by adding a row; change a limit by
editing a number. Prices and monthly_runs are placeholders — the operator's business call."""

# workers is deliberately conservative on every tier: it is OUR concurrency against the
# CUSTOMER's site, so more of it risks knocking over their infra, not showcasing ours.
TIERS = {
    "free": {
        "max_steps": 25,
        "retries": 1,
        "workers": 2,
        "plan": {"max_areas": 3, "max_cases": 15},   # smoke-depth: the critical path only
        "matrix": {"browsers": ["chromium"], "viewports": ["desktop"]},
        "channels": ["markdown", "html"],            # no chat/issue integrations
        "signoff": False,
        "cost_cap": 0.30,                            # hard per-run budget
        "secrets": False,                            # no token custody -> public repos only
        "monthly_runs": 5,
    },
    "pro": {                                         # = what we've run so far
        "max_steps": 45,
        "retries": 2,
        "workers": 4,
        "plan": {"max_areas": 0, "max_cases": 40},
        "matrix": {"browsers": ["chromium"], "viewports": ["desktop", "mobile"]},
        "channels": ["markdown", "html", "telegram", "slack", "discord"],
        "signoff": True,
        "cost_cap": 2.0,
        "secrets": True,
        "monthly_runs": 100,                         # operator's call
    },
    "max": {                                         # everything, no depth limits
        "max_steps": 80,
        "retries": 3,
        "workers": 4,                                # opt-in higher handled per-tenant, not here
        "plan": {"max_areas": 0, "max_cases": 0},
        "matrix": {"browsers": ["chromium"], "viewports": ["desktop", "mobile"]},
        "channels": ["markdown", "html", "telegram", "slack", "discord"],
        "signoff": True,
        "cost_cap": 0.0,                             # no cap; billed by metered usage
        "secrets": True,
        "monthly_runs": 0,                           # 0 = unlimited / fair-use
    },
}

DEFAULT_TIER = "free"


def get(tier):
    return TIERS.get(tier, TIERS[DEFAULT_TIER])


def engine_config(tier, job, areas="", ref="", channels=None, notify_sections=None,
                   has_auth=False, init_script=""):
    """The qwatch.toml a run inherits from its tenant's tier, as a plain dict for the worker
    to serialize. Feature/depth gating all flows through these values — no per-feature branches.
    areas/ref come from the job's repo config (area toggles, pinned commit); channels/
    notify_sections come from the account's configured notification channels. has_auth/init_script
    come from the repo's own auth configuration (§IMPL-2 2B.1) — has_auth only says whether the
    worker will place a decrypted session at `.qwatch/auth.json` before the run; the secret itself
    never goes through this function.

    report.channels is markdown+html (which need no secrets) plus whatever channels the account
    actually configured — the tier's `channels` is the ALLOWED set (gating), not an auto-enable."""
    t = get(tier)
    plan = dict(t["plan"])
    if areas:
        plan["areas"] = [a for a in areas.split(",") if a]  # engine allowlist; empty = all areas
    target = {"repo": job["repo"], "url": job["url"]}
    if ref:
        target["ref"] = ref
    cfg = {
        "target": target,
        "llm": {"max_steps": t["max_steps"]},
        "browser": {"headless": True, "a11y": True,
                   "auth_state": ".qwatch/auth.json" if has_auth else "",
                   "init_script": init_script or ""},
        "run": {"workers": t["workers"], "retries": t["retries"], "cost_cap": t["cost_cap"]},
        "plan": plan,
        "matrix": t["matrix"],
        "report": {"channels": ["markdown", "html"] + list(channels or []), "signoff": t["signoff"]},
    }
    if notify_sections:
        cfg.update(notify_sections)  # {'notify.telegram': {...}} -> [notify.telegram] on serialize
    return cfg
