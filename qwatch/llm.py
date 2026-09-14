"""LLM client (any OpenAI-compatible API) + the one generic tool-loop used by planner and runner."""

import json
import os
import sys

from openai import OpenAI

DEFAULTS = {"model": "deepseek-chat", "base_url": "https://api.deepseek.com",
            "api_key_env": "DEEPSEEK_API_KEY", "max_steps": 30,
            "price_in": 0.0, "price_out": 0.0,  # $ per 1M tokens; 0 = cost reporting off
            "params": {}}  # provider-specific body knobs, e.g. {thinking = {type = "disabled"}}


def client(cfg=DEFAULTS):
    key = os.environ.get(cfg["api_key_env"], "")
    if not key:
        sys.exit(f"Set the {cfg['api_key_env']} environment variable.")
    return OpenAI(api_key=key, base_url=cfg["base_url"])


def tool_loop(system, user, tools, cfg=DEFAULTS, max_steps=None, cl=None, usage=None):
    """Run an agentic loop. tools = {name: (schema, fn)}. cfg is the [llm] config section.

    Returns the model's final text reply, or None if max_steps was hit.
    Pass a dict as `usage` to accumulate prompt/completion token counts into it.
    """
    cl = cl or client(cfg)
    model, max_steps = cfg["model"], max_steps or cfg["max_steps"]
    schemas = [{"type": "function", "function": s} for s, _ in tools.values()]
    tool_kw = {"tools": schemas} if schemas else {}  # providers reject an empty tools list
    if cfg.get("params"):  # e.g. DeepSeek v4 needs thinking explicitly disabled — it defaults on
        tool_kw["extra_body"] = cfg["params"]
    msgs = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    for _ in range(max_steps):
        _elide_stale(msgs)
        resp = cl.chat.completions.create(model=model, messages=msgs, **tool_kw)
        u = getattr(resp, "usage", None)  # some providers omit usage
        if usage is not None and u:
            usage["prompt"] = usage.get("prompt", 0) + u.prompt_tokens
            usage["completion"] = usage.get("completion", 0) + u.completion_tokens
        msg = resp.choices[0].message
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


KEEP_FULL = 3  # tool results kept verbatim; older ones are superseded by the newer page state


def _elide_stale(msgs):
    """Replace the body of all but the last few tool results in place.

    The loop resends the whole transcript every step, and each browser tool result is a full
    page snapshot — so a 45-step test pays for ~45 snapshots on its final call alone, and cost
    grows quadratically with depth. The model reasons off the CURRENT page; the raw tree is dead
    weight once superseded. Do not raise KEEP_FULL to fix a case that needs an earlier page
    (§IMPL-5 5.1): that trades a rare correctness problem for a guaranteed cost increase on every
    run. `_elide_tool_result` keeps the parts a later comparison actually references instead.
    """
    tools = [i for i, m in enumerate(msgs) if isinstance(m, dict) and m.get("role") == "tool"]
    for i in tools[:-KEEP_FULL]:
        body = msgs[i].get("content", "")
        if len(body) > 300:
            msgs[i] = {**msgs[i], "content": _elide_tool_result(body)}


def _elide_tool_result(body):
    """A structured residue, not a blind character-count truncation (§IMPL-5 5.1). `URL:`/
    `TITLE:` and any `ISSUES DETECTED` block are the parts a later step's judgment actually
    references — "am I on the right page", "is there still an error" — and survive verbatim. The
    accessibility tree between them is summarized as an interactive-element count: real content
    a naive `body[:200]` prefix might or might not have happened to preserve, replaced by
    something that is at least honest about how much was cut."""
    lines = body.split("\n")
    header = lines[:2] if len(lines) >= 2 and lines[0].startswith("URL:") else []
    rest = lines[len(header):]
    if "ISSUES DETECTED:" in rest:
        idx = rest.index("ISSUES DETECTED:")
        tree_lines, issues_block = rest[:idx], rest[idx:]
    else:
        tree_lines, issues_block = rest, []
    elements = sum(1 for line in tree_lines if line.strip().startswith("-"))
    summary = f"[page tree elided — {elements} interactive element(s); superseded by a later snapshot]"
    return "\n".join(header + [summary] + issues_block)


JSON_RETRY_SYSTEM = ("Your previous reply was supposed to be a single JSON value and could not "
                     "be parsed. Return that same answer as valid JSON and nothing else — no "
                     "prose, no code fences.")


def retry_json(bad_reply, cfg=DEFAULTS, cl=None, usage=None):
    """One corrective round-trip when a final reply isn't parseable JSON. Retrying the whole
    test cannot fix a malformed answer; asking the model to restate it can."""
    return tool_loop(JSON_RETRY_SYSTEM, f"Your reply was:\n{str(bad_reply)[:4000]}",
                     {}, cfg, max_steps=1, cl=cl, usage=usage)


def cost(usage, cfg):
    """Dollar cost of a usage dict under the [llm] price_in/price_out rates ($ per 1M tokens)."""
    return round((usage.get("prompt", 0) * cfg.get("price_in", 0)
                  + usage.get("completion", 0) * cfg.get("price_out", 0)) / 1e6, 4)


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
