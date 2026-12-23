"""Turn whatever an agent returns into one shape: text, how it stopped, and any tool calls."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

COMPLETE = "complete"
TOOL = "tool_call"
TRUNCATED = "truncated"
FILTERED = "filtered"
REFUSED = "refused"
PAUSED = "paused"
OTHER = "other"
UNKNOWN = "unknown"  # a plain string was returned, so there is no stop reason to read
MISSING = "missing"  # a model response was returned but it carried no stop reason

FINISHES = (COMPLETE, TOOL, TRUNCATED, FILTERED, REFUSED, PAUSED, OTHER, UNKNOWN, MISSING)

# Lowercase raw stop value -> outcome. One table for every provider.
REASONS: dict[str, str] = {
    "stop": COMPLETE, "length": TRUNCATED, "tool_calls": TOOL, "function_call": TOOL,
    "content_filter": FILTERED,
    "end_turn": COMPLETE, "stop_sequence": COMPLETE, "max_tokens": TRUNCATED, "tool_use": TOOL,
    "pause_turn": PAUSED, "refusal": REFUSED, "model_context_window_exceeded": TRUNCATED,
    "safety": FILTERED, "recitation": FILTERED, "blocklist": FILTERED, "prohibited_content": FILTERED,
    "spii": FILTERED, "image_safety": FILTERED, "malformed_function_call": OTHER, "other": OTHER,
    "completed": COMPLETE, "incomplete:max_output_tokens": TRUNCATED,
    "incomplete:content_filter": FILTERED, "max_output_tokens": TRUNCATED,
}


def classify(reason: Any) -> str:
    """Map a raw stop value to an outcome. None or empty means MISSING."""
    if reason is None:
        return MISSING
    text = str(reason).strip().lower()
    return REASONS.get(text, OTHER) if text else MISSING


@dataclass(frozen=True)
class Reply:
    """What one agent call produced. An agent may return a plain string, or one of these."""

    text: str = ""
    finish: str = UNKNOWN
    reason: str | None = None
    tools: tuple[tuple[str, Any], ...] = field(default_factory=tuple)  # (tool name, arguments)

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("Reply.text must be a string")
        if self.finish not in FINISHES:
            raise ValueError("Reply.finish must be one of: %s" % ", ".join(FINISHES))


def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _reply(text: Any, reason: Any, tools: list[tuple[str, Any]], promote_tool: bool = False) -> Reply:
    finish = classify(reason)
    if promote_tool and finish == COMPLETE and tools:
        finish = TOOL
    return Reply(text if isinstance(text, str) else "", finish, None if reason is None else str(reason), tuple(tools))


def _openai_chat(obj: dict) -> Reply:
    choice = _d(obj["choices"][0])
    message = _d(choice.get("message"))
    tools = [(str(_d(_d(t).get("function")).get("name", "?")), _d(_d(t).get("function")).get("arguments"))
             for t in message.get("tool_calls") or []]
    legacy = _d(message.get("function_call"))
    if legacy:
        tools.append((str(legacy.get("name", "?")), legacy.get("arguments")))
    return _reply(message.get("content"), choice.get("finish_reason"), tools)


def _responses(obj: dict) -> Reply:
    status = obj.get("status")
    why = _d(obj.get("incomplete_details")).get("reason")
    reason = ("incomplete:%s" % why if why else "incomplete") if status == "incomplete" else status
    texts: list[str] = []
    tools: list[tuple[str, Any]] = []
    for item in obj.get("output") or []:
        item = _d(item)
        if item.get("type") == "function_call":
            tools.append((str(item.get("name", "?")), item.get("arguments")))
        elif item.get("type") == "message":
            texts.extend(p["text"] for p in map(_d, item.get("content") or []) if isinstance(p.get("text"), str))
    return _reply("".join(texts), reason, tools, promote_tool=True)


def _anthropic(obj: dict) -> Reply:
    texts: list[str] = []
    tools: list[tuple[str, Any]] = []
    for block in map(_d, obj.get("content") or []):
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
        elif block.get("type") == "tool_use":
            tools.append((str(block.get("name", "?")), block.get("input")))
    return _reply("".join(texts), obj.get("stop_reason"), tools)


def _gemini(obj: dict) -> Reply:
    cand = _d(obj["candidates"][0])
    texts: list[str] = []
    tools: list[tuple[str, Any]] = []
    for part in map(_d, _d(cand.get("content")).get("parts") or []):
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif "functionCall" in part:
            call = _d(part["functionCall"])
            tools.append((str(call.get("name", "?")), call.get("args")))
    return _reply("".join(texts), cand.get("finishReason"), tools, promote_tool=True)


def _ollama(obj: dict) -> Reply:
    message = _d(obj.get("message"))
    tools = [(str(_d(_d(t).get("function")).get("name", "?")), _d(_d(t).get("function")).get("arguments"))
             for t in message.get("tool_calls") or []]
    return _reply(message.get("content"), obj.get("done_reason"), tools, promote_tool=True)


GENERIC_KEYS = ("finish_reason", "stop_reason", "finishReason", "done_reason")
TEXT_KEYS = ("text", "content", "completion", "output_text")
WRAPPER_KEYS = ("response", "body", "data", "result", "output", "completion", "raw")
MAX_DEPTH = 4


def _generic(obj: dict) -> Reply:
    reason = next((obj[k] for k in GENERIC_KEYS if k in obj), None)
    text = next((obj[k] for k in TEXT_KEYS if isinstance(obj.get(k), str)), "")
    return _reply(text, reason, [])


def find_reply(obj: Any, depth: int = 0) -> Reply | None:
    """Find the first model response inside a parsed JSON value, or None if there is none."""
    if depth > MAX_DEPTH:
        return None
    if isinstance(obj, list):
        for item in obj:
            found = find_reply(item, depth + 1)
            if found:
                return found
        return None
    if not isinstance(obj, dict):
        return None
    choices = obj.get("choices")
    if isinstance(choices, list) and choices and any(
        isinstance(c, dict) and ("message" in c or "finish_reason" in c) for c in choices
    ):
        return _openai_chat(obj)
    if isinstance(obj.get("candidates"), list) and obj["candidates"]:
        return _gemini(obj)
    if "stop_reason" in obj and isinstance(obj.get("content"), list):
        return _anthropic(obj)
    if isinstance(obj.get("output"), list) and "status" in obj:
        return _responses(obj)
    if "done_reason" in obj or ("done" in obj and isinstance(obj.get("message"), dict)):
        return _ollama(obj)
    if any(k in obj for k in GENERIC_KEYS):
        return _generic(obj)
    for key in WRAPPER_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if isinstance(value, (dict, list)):
            found = find_reply(value, depth + 1)
            if found:
                return found
    return None


def coerce(value: Any) -> Reply:
    """Turn an agent's return value into a Reply. Accepts a string, a Reply, or a raw API response."""
    if isinstance(value, Reply):
        return value
    if isinstance(value, str):
        return Reply(value)
    if isinstance(value, dict):
        found = find_reply(value)
        if found:
            return found
        if isinstance(value.get("text"), str):
            return Reply(value["text"])
    raise TypeError(
        "the agent returned %s; it must return a string, a Reply, or a raw model response (a dict)"
        % type(value).__name__
    )


def tool_args_problem(args: Any) -> str | None:
    """Why tool arguments are unusable, or None if they look fine. Missing arguments are allowed."""
    if args is None or isinstance(args, dict):
        return None
    if not isinstance(args, str):
        return "arguments are %s, not a JSON object" % type(args).__name__
    if not args.strip():
        return "arguments are empty"
    try:
        parsed = json.loads(args)
    except ValueError:
        return "arguments are not valid JSON"
    return None if isinstance(parsed, dict) else "arguments are not a JSON object"


def looks_cut_json(text: str) -> bool:
    """True if text starts like JSON and ends with a bracket or string still open."""
    body = text.strip()
    if body[:1] not in ("{", "["):
        return False
    try:
        json.loads(body)
        return False
    except ValueError:
        pass
    depth = 0
    in_string = False
    escaped = False
    for ch in body:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
    return in_string or depth > 0


def has_open_fence(text: str) -> bool:
    """True if a code fence is opened and never closed."""
    return sum(1 for line in text.splitlines() if line.lstrip().startswith("```")) % 2 == 1
