"""Tool loop and JSON-reply parsing — no network, scripted client."""

import pytest
from conftest import FakeClient

from qwatch import llm

ADD = {"add": ({"name": "add", "parameters": {}}, lambda a, b: a + b)}


def test_tool_result_fed_back_and_final_reply_returned():
    fc = FakeClient([[("add", '{"a": 2, "b": 3}')], '{"verdict": "pass", "reason": "2+3=5"}'])
    reply = llm.tool_loop("sys", "user", ADD, cl=fc)
    assert llm.parse_json_reply(reply) == {"verdict": "pass", "reason": "2+3=5"}
    tool_msgs = [m for m in fc.messages if isinstance(m, dict) and m.get("role") == "tool"]
    assert tool_msgs == [{"role": "tool", "tool_call_id": "0", "content": "5"}]


def test_tool_error_goes_back_as_text_and_loop_survives():
    fc = FakeClient([[("boom", "{}")], "done"])
    boom = {"boom": ({"name": "boom", "parameters": {}}, lambda: 1 / 0)}
    assert llm.tool_loop("sys", "user", boom, cl=fc) == "done"
    tool_msg = next(m for m in fc.messages if isinstance(m, dict) and m.get("role") == "tool")
    assert tool_msg["content"].startswith("ERROR:")


def test_max_steps_hit_returns_none():
    fc = FakeClient([[("add", '{"a": 1, "b": 1}')]] * 3)
    assert llm.tool_loop("sys", "user", ADD, max_steps=3, cl=fc) is None


def test_stale_tool_results_elided_but_recent_kept():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    msgs += [{"role": "tool", "tool_call_id": str(i), "content": f"snapshot {i} " + "x" * 5000}
             for i in range(6)]
    llm._elide_stale(msgs)
    tools = [m for m in msgs if m["role"] == "tool"]
    assert all("elided" in m["content"] for m in tools[:-llm.KEEP_FULL])
    assert all(len(m["content"]) > 5000 for m in tools[-llm.KEEP_FULL:])  # current pages intact
    assert [m["tool_call_id"] for m in tools] == [str(i) for i in range(6)]  # ids preserved


def test_short_tool_results_left_alone():
    msgs = [{"role": "tool", "tool_call_id": str(i), "content": "filled"} for i in range(6)]
    llm._elide_stale(msgs)
    assert all(m["content"] == "filled" for m in msgs)


# -- §IMPL-5 5.1: structured residue instead of blind truncation --------------

SNAPSHOT = ("URL: https://x/checkout\nTITLE: Checkout\n"
           "- heading \"Checkout\" [level=1]\n"
           "- textbox \"Card number\"\n"
           "- button \"Pay\"\n"
           + "- text \"padding to push this past the 300-char elision threshold \n" + "x" * 300
           + "\nISSUES DETECTED:\nHTTP 500: POST /api/checkout")


def test_elide_keeps_url_title_and_issues_verbatim():
    out = llm._elide_tool_result(SNAPSHOT)
    assert out.startswith("URL: https://x/checkout\nTITLE: Checkout\n")
    assert "ISSUES DETECTED:\nHTTP 500: POST /api/checkout" in out


def test_elide_summarizes_the_tree_as_an_element_count_not_a_character_prefix():
    out = llm._elide_tool_result(SNAPSHOT)
    assert "4 interactive element(s)" in out
    assert "Card number" not in out  # the raw tree text is gone, not truncated mid-word
    assert "x" * 50 not in out       # the padding is gone too


def test_elide_falls_back_gracefully_without_a_url_header():
    body = "some non-snapshot tool result\n" + "x" * 400
    out = llm._elide_tool_result(body)
    assert "elided" in out and "x" * 50 not in out


def test_elide_stale_uses_the_structured_residue_end_to_end():
    msgs = [{"role": "tool", "tool_call_id": str(i), "content": SNAPSHOT} for i in range(6)]
    llm._elide_stale(msgs)
    tools = [m for m in msgs if m["role"] == "tool"]
    for m in tools[:-llm.KEEP_FULL]:
        assert m["content"].startswith("URL: https://x/checkout")
        assert "4 interactive element(s)" in m["content"]
    for m in tools[-llm.KEEP_FULL:]:
        assert m["content"] == SNAPSHOT  # untouched


def test_retry_json_restates_a_malformed_reply():
    fc = FakeClient(['{"verdict": "pass", "reason": "ok"}'])
    out = llm.retry_json("Sure! Here you go -> verdict: pass", cl=fc)
    assert llm.parse_json_reply(out) == {"verdict": "pass", "reason": "ok"}
    assert "Sure! Here you go" in fc.messages[1]["content"]  # the bad reply is shown back


def test_provider_params_passed_as_extra_body():
    fc = FakeClient(["done"])
    cfg = dict(llm.DEFAULTS, params={"thinking": {"type": "disabled"}})
    llm.tool_loop("sys", "user", ADD, cfg=cfg, cl=fc)
    assert fc.extra["extra_body"] == {"thinking": {"type": "disabled"}}


def test_no_extra_body_when_params_unset():
    fc = FakeClient(["done"])
    llm.tool_loop("sys", "user", ADD, cl=fc)
    assert "extra_body" not in fc.extra


def test_usage_accumulates_across_turns():
    fc = FakeClient([[("add", '{"a": 2, "b": 3}')], "done"])
    usage = {}
    llm.tool_loop("sys", "user", ADD, cl=fc, usage=usage)
    assert usage == {"prompt": 14, "completion": 10}  # 2 turns x (7, 5)


def test_cost_from_prices():
    prices = {"price_in": 0.27, "price_out": 1.10}
    assert llm.cost({"prompt": 1_000_000, "completion": 1_000_000}, prices) == 1.37
    assert llm.cost({}, prices) == 0.0
    assert llm.cost({"prompt": 500}, {}) == 0.0  # prices unset -> cost off


def test_client_requires_api_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        llm.client()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    assert llm.client() is not None


@pytest.mark.parametrize("text", [
    '{"a": 1}',
    '```json\n{"a": 1}\n```',
    '```\n{"a": 1}\n```',
    'Here you go: {"a": 1} hope that helps',
])
def test_parse_json_reply_tolerates_fences_and_prose(text):
    assert llm.parse_json_reply(text) == {"a": 1}


def test_parse_json_reply_array_and_none():
    assert llm.parse_json_reply("[1, 2]") == [1, 2]
    with pytest.raises(ValueError):
        llm.parse_json_reply(None)
