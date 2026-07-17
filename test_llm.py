"""Self-check for the generic tool loop — no API key or network needed. Run: uv run python test_llm.py"""

from types import SimpleNamespace as NS

from qwatch.llm import parse_json_reply, tool_loop


class FakeClient:
    """First reply calls the 'add' tool, second returns final text."""

    def __init__(self):
        self.calls = 0
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, model, messages, tools):
        self.calls += 1
        if self.calls == 1:
            tc = NS(id="1", function=NS(name="add", arguments='{"a": 2, "b": 3}'))
            msg = NS(content=None, tool_calls=[tc])
        else:
            # the tool result must have been fed back
            assert any(m.get("content") == "5" for m in messages if isinstance(m, dict) and m.get("role") == "tool")
            msg = NS(content='{"verdict": "pass", "reason": "2+3=5"}', tool_calls=None)
        return NS(choices=[NS(message=msg)])


def demo():
    tools = {"add": ({"name": "add", "parameters": {}}, lambda a, b: a + b)}
    reply = tool_loop("sys", "user", tools, cl=FakeClient())
    assert parse_json_reply(reply) == {"verdict": "pass", "reason": "2+3=5"}

    # error in a tool goes back as text, loop survives
    bad = {"boom": ({"name": "boom", "parameters": {}}, lambda: 1 / 0)}

    class ErrClient(FakeClient):
        def _create(self, model, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return NS(choices=[NS(message=NS(content=None, tool_calls=[
                    NS(id="1", function=NS(name="boom", arguments="{}"))]))])
            assert any("ERROR" in str(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "tool")
            return NS(choices=[NS(message=NS(content="done", tool_calls=None))])

    assert tool_loop("sys", "user", bad, cl=ErrClient()) == "done"

    # fenced + prose-wrapped JSON parses
    assert parse_json_reply('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_reply('Here you go: {"a": 1} hope that helps') == {"a": 1}
    print("all checks passed")


if __name__ == "__main__":
    demo()
