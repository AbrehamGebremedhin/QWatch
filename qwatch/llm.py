"""DeepSeek client + the one generic tool-loop used by planner and runner."""

import json
import os
import sys

from openai import OpenAI

BASE_URL = "https://api.deepseek.com"


def client():
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key:
        sys.exit("Set the DEEPSEEK_API_KEY environment variable.")
    return OpenAI(api_key=key, base_url=BASE_URL)


def tool_loop(system, user, tools, model="deepseek-chat", max_steps=30, cl=None):
    """Run an agentic loop. tools = {name: (schema, fn)}.

    Returns the model's final text reply, or None if max_steps was hit.
    """
    cl = cl or client()
    schemas = [{"type": "function", "function": s} for s, _ in tools.values()]
    msgs = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    for _ in range(max_steps):
        msg = cl.chat.completions.create(model=model, messages=msgs, tools=schemas).choices[0].message
        msgs.append(msg)
        if not msg.tool_calls:
            return msg.content
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
                result = tools[tc.function.name][1](**args)
            except Exception as e:  # errors go back to the model as text
                result = f"ERROR: {e}"
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)[:20000]})
    return None


def parse_json_reply(text):
    """Extract a JSON value from a model reply, tolerating ``` fences."""
    if text is None:
        raise ValueError("no reply")
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    start = min([i for i in (t.find("["), t.find("{")) if i >= 0], default=0)
    return json.JSONDecoder().raw_decode(t[start:])[0]  # tolerates trailing prose
