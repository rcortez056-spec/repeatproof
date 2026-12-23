"""The task file: the prompts to send and the checks each reply must pass."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .checks import validate_spec
from .errors import TaskFileError


@dataclass(frozen=True)
class Case:
    id: str
    prompt: str
    checks: tuple[Any, ...]  # check dicts, or functions when the suite is built in Python
    tags: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Suite:
    name: str
    cases: tuple[Case, ...]

    def case(self, case_id: str) -> Case:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise KeyError(case_id)

    def to_dict(self) -> dict:
        """The task-file form of this suite. Only dict checks can be written out."""
        cases = []
        for c in self.cases:
            if not all(isinstance(k, dict) for k in c.checks):
                raise TaskFileError("case %r has a check written in Python, which cannot be saved to a task file" % c.id)
            item: dict[str, Any] = {"id": c.id, "prompt": c.prompt, "checks": list(c.checks)}
            if c.tags:
                item["tags"] = list(c.tags)
            cases.append(item)
        return {"name": self.name, "cases": cases}


def make_suite(name: str, cases: list[Case] | tuple[Case, ...]) -> Suite:
    """Build a Suite in Python and check it the same way a task file is checked."""
    if not isinstance(name, str) or not name.strip():
        raise TaskFileError("the suite needs a name")
    if not cases:
        raise TaskFileError("the suite has no cases")
    seen: set[str] = set()
    for c in cases:
        if not isinstance(c.id, str) or not c.id.strip():
            raise TaskFileError("every case needs a non-empty id")
        if c.id in seen:
            raise TaskFileError("two cases share the id %r" % c.id)
        seen.add(c.id)
        if not isinstance(c.prompt, str) or not c.prompt.strip():
            raise TaskFileError("case %r needs a non-empty prompt" % c.id)
        if not c.checks:
            raise TaskFileError("case %r has no checks (add checks to the case or to defaults)" % c.id)
        for check in c.checks:
            if callable(check):
                continue
            try:
                validate_spec(check)
            except ValueError as exc:
                raise TaskFileError("case %r: %s" % (c.id, exc)) from None
    return Suite(name.strip(), tuple(cases))


def _expect(obj: Any, key: str, kind: type, where: str) -> Any:
    value = obj.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise TaskFileError("%s: %r must be %s" % (where, key, {str: "a string", list: "a list", dict: "an object"}[kind]))
    return value


def parse_suite(obj: Any, source: str = "task file") -> Suite:
    """Build a Suite from parsed JSON, with a plain error for anything wrong."""
    if not isinstance(obj, dict):
        raise TaskFileError("%s: the top level must be an object with a 'cases' list" % source)
    for key in obj:
        if key not in ("name", "defaults", "cases"):
            raise TaskFileError("%s: unknown top-level key %r" % (source, key))
    name = obj.get("name", "tasks")
    if not isinstance(name, str):
        raise TaskFileError("%s: 'name' must be a string" % source)
    defaults = obj.get("defaults", {})
    if not isinstance(defaults, dict) or any(k != "checks" for k in defaults):
        raise TaskFileError("%s: 'defaults' may only hold 'checks'" % source)
    default_checks = defaults.get("checks", [])
    if not isinstance(default_checks, list):
        raise TaskFileError("%s: defaults.checks must be a list" % source)
    raw_cases = _expect(obj, "cases", list, source)
    cases = []
    for index, raw in enumerate(raw_cases, 1):
        where = "%s: case %d" % (source, index)
        if not isinstance(raw, dict):
            raise TaskFileError("%s must be an object" % where)
        for key in raw:
            if key not in ("id", "prompt", "checks", "tags"):
                raise TaskFileError("%s: unknown key %r" % (where, key))
        case_id = _expect(raw, "id", str, where)
        where = "%s (%r)" % (where, case_id)
        prompt = _expect(raw, "prompt", str, where)
        own = raw.get("checks", [])
        if not isinstance(own, list):
            raise TaskFileError("%s: 'checks' must be a list" % where)
        tags = raw.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise TaskFileError("%s: 'tags' must be a list of strings" % where)
        cases.append(Case(case_id, prompt, tuple(default_checks) + tuple(own), tuple(tags)))
    return make_suite(name, cases)


def load_suite(path: str | Path) -> Suite:
    """Read and check a task file."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TaskFileError("task file not found: %s" % path) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise TaskFileError("could not read the task file %s: %s" % (path, exc)) from None
    try:
        obj = json.loads(text)
    except ValueError as exc:
        raise TaskFileError("%s is not valid JSON: %s" % (path, exc)) from None
    return parse_suite(obj, str(path))
