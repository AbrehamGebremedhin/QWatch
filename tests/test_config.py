import pytest

from qwatch import config

TARGET = '[target]\nrepo = "."\nurl = "http://localhost:3000"\n'


def write(tmp_path, text):
    p = tmp_path / "qwatch.toml"
    p.write_text(text)
    return str(p)


def test_defaults_fill_missing_sections(tmp_path):
    cfg = config.load(write(tmp_path, TARGET))
    assert cfg["llm"]["model"] == "deepseek-chat"
    assert cfg["run"] == {"workers": 0, "retries": 2, "cost_cap": 0.0}
    assert cfg["browser"]["headless"] is True
    assert cfg["report"]["channels"] == ["markdown"]


def test_partial_section_keeps_other_defaults(tmp_path):
    cfg = config.load(write(tmp_path, TARGET + '[llm]\nmodel = "gpt-4o"\n'))
    assert cfg["llm"]["model"] == "gpt-4o"
    assert cfg["llm"]["base_url"] == "https://api.deepseek.com"


def test_missing_file_exits(tmp_path):
    with pytest.raises(SystemExit):
        config.load(str(tmp_path / "nope.toml"))


def test_missing_target_exits(tmp_path):
    with pytest.raises(SystemExit):
        config.load(write(tmp_path, '[target]\nrepo = ""\nurl = ""\n'))


def test_secret(monkeypatch):
    monkeypatch.setenv("QW_TOKEN", "abc")
    assert config.secret("QW_TOKEN") == "abc"
    monkeypatch.delenv("QW_TOKEN")
    assert config.secret("QW_TOKEN", required=False) == ""
    with pytest.raises(SystemExit):
        config.secret("QW_TOKEN")
