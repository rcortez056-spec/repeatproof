"""The checks a reply must pass. A check is a small dict in the task file, or a function in Python."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from .errors import CheckCrashed

Tools = tuple[tuple[str, Any], ...]


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    reason: str = ""


def _parse_json(text: str, allow_fence: bool) -> Any:
    body = text.strip()
    if allow_fence and body.startswith("```"):
        lines = body.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    return json.loads(body)


def _dig(value: Any, path: str) -> Any:
    """Follow a dotted path such as `order.items.0.sku`. Raises KeyError if it is not there."""
    for part in path.split("."):
        if isinstance(value, list):
            try:
                value = value[int(part)]
            except (ValueError, IndexError):
                raise KeyError(part) from None
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise KeyError(part)
    return value


def _fold(text: str, ignore_case: bool) -> str:
    return text.casefold() if ignore_case else text


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return repr(text if len(text) <= limit else text[: limit - 3] + "...")


def _contains(spec, text, tools):
    ok = _fold(spec["value"], spec.get("ignore_case", False)) in _fold(text, spec.get("ignore_case", False))
    return ok, "" if ok else "the reply does not contain %s" % _short(spec["value"])


def _not_contains(spec, text, tools):
    ok, _ = _contains(spec, text, tools)
    return (not ok), "" if not ok else "the reply contains %s" % _short(spec["value"])


def _equals(spec, text, tools):
    ic = spec.get("ignore_case", False)
    ok = _fold(text.strip(), ic) == _fold(spec["value"].strip(), ic)
    return ok, "" if ok else "the reply is %s, not %s" % (_short(text), _short(spec["value"]))


def _one_of(spec, text, tools):
    ic = spec.get("ignore_case", False)
    ok = _fold(text.strip(), ic) in {_fold(v.strip(), ic) for v in spec["values"]}
    return ok, "" if ok else "the reply %s is not one of the allowed answers" % _short(text)


def _starts_with(spec, text, tools):
    ok = text.lstrip().startswith(spec["value"])
    return ok, "" if ok else "the reply does not start with %s" % _short(spec["value"])


def _ends_with(spec, text, tools):
    ok = text.rstrip().endswith(spec["value"])
    return ok, "" if ok else "the reply does not end with %s" % _short(spec["value"])


def _regex(spec, text, tools):
    flags = re.IGNORECASE if spec.get("ignore_case") else 0
    ok = re.search(spec["pattern"], text, flags) is not None
    return ok, "" if ok else "the reply does not match /%s/" % spec["pattern"]


def _not_regex(spec, text, tools):
    ok, _ = _regex(spec, text, tools)
    return (not ok), "" if not ok else "the reply matches /%s/" % spec["pattern"]


def _json_valid(spec, text, tools):
    try:
        _parse_json(text, spec.get("allow_fence", False))
    except ValueError as exc:
        return False, "the reply is not valid JSON (%s)" % str(exc).split(":")[0]
    return True, ""


def _json_keys(spec, text, tools):
    try:
        value = _parse_json(text, spec.get("allow_fence", False))
    except ValueError:
        return False, "the reply is not valid JSON"
    if not isinstance(value, dict):
        return False, "the JSON is not an object"
    missing = [k for k in spec["keys"] if k not in value]
    return (not missing), "" if not missing else "the JSON is missing %s" % ", ".join(map(repr, missing))


def _json_equals(spec, text, tools):
    try:
        value = _parse_json(text, spec.get("allow_fence", False))
    except ValueError:
        return False, "the reply is not valid JSON"
    try:
        found = _dig(value, spec["path"])
    except KeyError:
        return False, "the JSON has nothing at %r" % spec["path"]
    ok = found == spec["value"] and type(found) is type(spec["value"])
    return ok, "" if ok else "%s is %s, not %s" % (spec["path"], _short(json.dumps(found)), _short(json.dumps(spec["value"])))


def _min_chars(spec, text, tools):
    ok = len(text) >= spec["value"]
    return ok, "" if ok else "the reply has %d characters, fewer than %d" % (len(text), spec["value"])


def _max_chars(spec, text, tools):
    ok = len(text) <= spec["value"]
    return ok, "" if ok else "the reply has %d characters, more than %d" % (len(text), spec["value"])


def _calls_tool(spec, text, tools):
    ok = any(name == spec["name"] for name, _ in tools)
    return ok, "" if ok else "the agent did not call the tool %r" % spec["name"]


def _no_tool_calls(spec, text, tools):
    ok = not tools
    return ok, "" if ok else "the agent called %s" % ", ".join(repr(n) for n, _ in tools)


# name -> (function, required keys, optional keys)
CHECKS: dict[str, tuple[Callable, tuple[str, ...], tuple[str, ...]]] = {
    "contains": (_contains, ("value",), ("ignore_case",)),
    "not_contains": (_not_contains, ("value",), ("ignore_case",)),
    "equals": (_equals, ("value",), ("ignore_case",)),
    "one_of": (_one_of, ("values",), ("ignore_case",)),
    "starts_with": (_starts_with, ("value",), ()),
    "ends_with": (_ends_with, ("value",), ()),
    "regex": (_regex, ("pattern",), ("ignore_case",)),
    "not_regex": (_not_regex, ("pattern",), ("ignore_case",)),
    "json_valid": (_json_valid, (), ("allow_fence",)),
    "json_keys": (_json_keys, ("keys",), ("allow_fence",)),
    "json_equals": (_json_equals, ("path", "value"), ("allow_fence",)),
    "min_chars": (_min_chars, ("value",), ()),
    "max_chars": (_max_chars, ("value",), ()),
    "calls_tool": (_calls_tool, ("name",), ()),
    "no_tool_calls": (_no_tool_calls, (), ()),
}

_STRING_KEYS = {"value": ("contains", "not_contains", "equals", "starts_with", "ends_with"), "pattern": ("regex", "not_regex"), "name": ("calls_tool",), "path": ("json_equals",)}
_BOOL_KEYS = ("ignore_case", "allow_fence")


def validate_spec(spec: Any) -> None:
    """Raise ValueError with a plain message if `spec` is not a usable check."""
    if not isinstance(spec, dict):
        raise ValueError("a check must be an object like {\"type\": \"contains\", \"value\": \"...\"}")
    kind = spec.get("type")
    if not isinstance(kind, str) or kind not in CHECKS:
        raise ValueError("unknown check type %r (known types: %s)" % (kind, ", ".join(sorted(CHECKS))))
    _, required, optional = CHECKS[kind]
    for key in required:
        if key not in spec:
            raise ValueError("check %r needs %r" % (kind, key))
    for key in spec:
        if key != "type" and key not in required and key not in optional:
            raise ValueError("check %r does not take %r" % (kind, key))
    for key in _BOOL_KEYS:
        if key in spec and not isinstance(spec[key], bool):
            raise ValueError("check %r: %r must be true or false" % (kind, key))
    for key, kinds in _STRING_KEYS.items():
        if kind in kinds and not isinstance(spec[key], str):
            raise ValueError("check %r: %r must be a string" % (kind, key))
    if kind == "one_of" or kind == "json_keys":
        key = "values" if kind == "one_of" else "keys"
        items = spec[key]
        if not isinstance(items, list) or not items or not all(isinstance(i, str) for i in items):
            raise ValueError("check %r: %r must be a non-empty list of strings" % (kind, key))
    if kind in ("min_chars", "max_chars"):
        value = spec["value"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("check %r: 'value' must be a whole number, 0 or more" % kind)
    if kind in ("regex", "not_regex"):
        try:
            re.compile(spec["pattern"])
        except re.error as exc:
            raise ValueError("check %r: the pattern is not a valid regular expression (%s)" % (kind, exc)) from None


def check_name(check: Any) -> str:
    if isinstance(check, dict):
        return str(check.get("type", "check"))
    return getattr(check, "__name__", "check")


def evaluate(check: Any, text: str, tools: Tools = ()) -> CheckResult:
    """Run one check, a spec dict or a Python function, against one reply."""
    name = check_name(check)
    if callable(check):
        try:
            outcome = check(text)
        except AssertionError as exc:
            return CheckResult(name, False, str(exc) or "the check failed")
        except Exception as exc:
            raise CheckCrashed("the check %r raised %s: %s" % (name, type(exc).__name__, exc)) from exc
        if isinstance(outcome, tuple) and len(outcome) == 2:
            return CheckResult(name, bool(outcome[0]), "" if outcome[0] else str(outcome[1]) or "the check failed")
        return CheckResult(name, bool(outcome), "" if outcome else "the check failed")
    validate_spec(check)
    ok, reason = CHECKS[check["type"]][0](check, text, tools)
    return CheckResult(name, bool(ok), "" if ok else reason)
