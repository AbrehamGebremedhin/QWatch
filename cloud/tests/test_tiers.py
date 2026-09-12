"""Tier -> engine config derivation and the depth/feature gating it encodes."""

import tomllib

from qwatch_cloud import security, tiers, worker

JOB = {"repo": "owner/name", "url": "https://app.example.com"}


def test_free_is_capped_and_featureless():
    c = tiers.engine_config("free", JOB)
    assert c["llm"]["max_steps"] == 25
    assert c["run"]["cost_cap"] == 0.30
    assert c["plan"]["max_cases"] == 15  # smoke-depth
    assert c["report"]["signoff"] is False
    assert c["matrix"]["browsers"] == ["chromium"]
    assert c["browser"]["a11y"] is True  # ungated: a free diagnostic on every tier


def test_max_removes_all_depth_limits():
    c = tiers.engine_config("max", JOB)
    assert c["plan"] == {"max_areas": 0, "max_cases": 0}
    assert c["run"]["cost_cap"] == 0.0
    assert c["matrix"]["browsers"] == ["chromium"]


def test_unknown_tier_falls_back_to_free():
    assert tiers.get("enterprise-unicorn") == tiers.get("free")


def test_derived_config_serializes_to_valid_toml_the_engine_can_read():
    toml_text = worker._to_toml(tiers.engine_config("pro", JOB))
    cfg = tomllib.loads(toml_text)  # round-trips through a real TOML parser
    assert cfg["target"]["repo"] == "owner/name"
    assert cfg["llm"]["max_steps"] == 45
    assert cfg["run"]["cost_cap"] == 2.0
    assert cfg["matrix"]["viewports"] == ["desktop", "mobile"]
    assert cfg["report"]["signoff"] is True


def test_toml_escapes_paths_with_backslashes():
    cfg = tomllib.loads(worker._to_toml({"target": {"repo": "C:\\proj\\a", "url": "http://x"}}))
    assert cfg["target"]["repo"] == "C:\\proj\\a"


def test_engine_config_carries_auth_state_and_init_script_when_configured():
    c = tiers.engine_config("pro", JOB, has_auth=True, init_script="localStorage.setItem('t','1')")
    assert c["browser"]["auth_state"] == ".qwatch/auth.json"
    assert c["browser"]["init_script"] == "localStorage.setItem('t','1')"


def test_engine_config_omits_auth_state_when_not_configured():
    c = tiers.engine_config("pro", JOB)
    assert c["browser"]["auth_state"] == "" and c["browser"]["init_script"] == ""


def test_secret_custody_is_gated_by_tier():
    enc = security.encrypt("ghp_secret")
    # free tier stores no token normally, but even if one exists it's never decrypted into a process
    assert "GITHUB_TOKEN" not in worker._subprocess_env({"tier": "free", "github_token_enc": enc})
    assert worker._subprocess_env({"tier": "pro", "github_token_enc": enc})["GITHUB_TOKEN"] == "ghp_secret"


def test_app_installation_token_injected_for_app_accounts(monkeypatch):
    monkeypatch.setattr(worker.github, "installation_token", lambda iid: f"ghs_{iid}")
    env = worker._subprocess_env({"tier": "pro", "github_installation_id": "42"})
    assert env["GITHUB_TOKEN"] == "ghs_42"  # App account gets a minted installation token
    # no custody on free tier — even an installation gets no token in the process
    assert "GITHUB_TOKEN" not in worker._subprocess_env({"tier": "free", "github_installation_id": "42"})
