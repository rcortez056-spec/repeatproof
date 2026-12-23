"""The proof file: every reply from every run, saved so it can be checked again with no agent."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .errors import ProofFileError, StaleProof
from .reply import FINISHES
from .taskfile import Suite

FORMAT = 1


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8", "surrogatepass")).hexdigest()


@dataclass(frozen=True)
class Trial:
    n: int  # 1-based run number
    text: str
    finish: str
    reason: str | None = None
    tools: tuple[tuple[str, Any], ...] = ()
    error: tuple[str, str] | None = None  # (error type, message) when the agent call failed
    ms: int = 0


@dataclass(frozen=True)
class CaseRecord:
    id: str
    prompt: str
    trials: tuple[Trial, ...]


@dataclass(frozen=True)
class Proof:
    label: str
    runs: int
    cases: tuple[CaseRecord, ...]
    agent: str = ""

    def record(self, case_id: str) -> CaseRecord:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise KeyError(case_id)


def _trial_dict(t: Trial) -> dict:
    return {
        "n": t.n, "text": t.text, "finish": t.finish, "reason": t.reason, "ms": t.ms,
        "tools": [{"name": n, "args": a} for n, a in t.tools],
        "error": None if t.error is None else {"type": t.error[0], "message": t.error[1]},
    }


def to_dict(proof: Proof) -> dict:
    return {
        "format": FORMAT, "tool": "repeatproof", "label": proof.label, "agent": proof.agent, "runs": proof.runs,
        "cases": [
            {"id": c.id, "prompt": c.prompt, "prompt_sha256": prompt_hash(c.prompt), "trials": [_trial_dict(t) for t in c.trials]}
            for c in proof.cases
        ],
    }


def save(proof: Proof, path: str | Path) -> None:
    """Write the proof as plain JSON with sorted keys. The old file is only replaced once the new one is complete."""
    path = Path(path)
    text = json.dumps(to_dict(proof), indent=1, sort_keys=True) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        raise ProofFileError("could not write the proof file %s: %s" % (path, exc)) from None


def _need(obj: Any, key: str, kind: type, where: str) -> Any:
    value = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ProofFileError("%s: %r is missing or has the wrong type" % (where, key))
    return value


def _trial_from(obj: Any, where: str, expected_n: int) -> Trial:
    if not isinstance(obj, dict):
        raise ProofFileError("%s must be an object" % where)
    n = _need(obj, "n", int, where)
    if n != expected_n:
        raise ProofFileError("%s: runs are numbered %d but should be %d" % (where, n, expected_n))
    finish = _need(obj, "finish", str, where)
    if finish not in FINISHES:
        raise ProofFileError("%s: unknown finish value %r" % (where, finish))
    reason = obj.get("reason")
    if reason is not None and not isinstance(reason, str):
        raise ProofFileError("%s: 'reason' must be a string or null" % where)
    ms = _need(obj, "ms", int, where)
    if ms < 0:
        raise ProofFileError("%s: 'ms' cannot be negative" % where)
    tools = []
    for i, tool in enumerate(_need(obj, "tools", list, where), 1):
        tools.append((_need(tool, "name", str, "%s tool %d" % (where, i)), tool.get("args")))
    err = obj.get("error")
    error = None
    if err is not None:
        error = (_need(err, "type", str, where + " error"), _need(err, "message", str, where + " error"))
    return Trial(n, _need(obj, "text", str, where), finish, reason, tuple(tools), error, ms)


def from_dict(obj: Any, source: str = "proof file") -> Proof:
    if not isinstance(obj, dict):
        raise ProofFileError("%s: the top level must be an object" % source)
    fmt = obj.get("format")
    if fmt != FORMAT:
        raise ProofFileError("%s: format %r is not supported (this version reads format %d)" % (source, fmt, FORMAT))
    runs = _need(obj, "runs", int, source)
    if runs < 1:
        raise ProofFileError("%s: 'runs' must be at least 1" % source)
    label = _need(obj, "label", str, source)
    agent = obj.get("agent", "")
    if not isinstance(agent, str):
        raise ProofFileError("%s: 'agent' must be a string" % source)
    raw_cases = _need(obj, "cases", list, source)
    if not raw_cases:
        raise ProofFileError("%s: the proof has no cases" % source)
    cases: list[CaseRecord] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_cases, 1):
        where = "%s: case %d" % (source, index)
        case_id = _need(raw, "id", str, where)
        where = "%s (%r)" % (where, case_id)
        if case_id in seen:
            raise ProofFileError("%s: the id appears twice" % where)
        seen.add(case_id)
        prompt = _need(raw, "prompt", str, where)
        if _need(raw, "prompt_sha256", str, where) != prompt_hash(prompt):
            raise ProofFileError("%s: the prompt does not match its recorded hash; the file was edited" % where)
        raw_trials = _need(raw, "trials", list, where)
        if len(raw_trials) != runs:
            raise ProofFileError("%s: has %d runs but the file says %d" % (where, len(raw_trials), runs))
        trials = tuple(_trial_from(t, "%s run %d" % (where, i), i) for i, t in enumerate(raw_trials, 1))
        cases.append(CaseRecord(case_id, prompt, trials))
    return Proof(label, runs, tuple(cases), agent)


def load(path: str | Path) -> Proof:
    """Read a proof file and check that it is whole and unedited."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ProofFileError("proof file not found: %s" % path) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ProofFileError("could not read the proof file %s: %s" % (path, exc)) from None
    try:
        obj = json.loads(text)
    except ValueError as exc:
        raise ProofFileError("%s is not valid JSON: %s" % (path, exc)) from None
    return from_dict(obj, str(path))


def check_against(proof: Proof, suite: Suite, redact: Callable[[str], str] | None = None) -> None:
    """Raise StaleProof unless the proof was recorded for exactly the prompts the suite has now."""
    fix = redact or (lambda s: s)
    recorded = {c.id: c for c in proof.cases}
    wanted = {c.id: c for c in suite.cases}
    missing = [i for i in wanted if i not in recorded]
    extra = [i for i in recorded if i not in wanted]
    changed = [i for i in wanted if i in recorded and prompt_hash(fix(wanted[i].prompt)) != prompt_hash(recorded[i].prompt)]
    problems = []
    if changed:
        problems.append("prompts changed since recording: %s" % ", ".join(changed))
    if missing:
        problems.append("cases with no recording: %s" % ", ".join(missing))
    if extra:
        problems.append("recorded cases the task file no longer has: %s" % ", ".join(extra))
    if problems:
        raise StaleProof("the proof is out of date (%s); record it again with 'repeatproof run'" % "; ".join(problems))
