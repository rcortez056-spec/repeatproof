"""Run each case several times against an agent and keep every reply."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from typing import Any, Callable

from .proof import CaseRecord, Proof, Trial
from .reply import UNKNOWN, coerce
from .taskfile import Suite

_current: ContextVar[tuple[str, int] | None] = ContextVar("repeatproof_trial", default=None)


def current_trial() -> tuple[str, int] | None:
    """Inside an agent call: (case id, run number). Handy for seeding. None outside a run."""
    return _current.get()


def count_calls(suite: Suite, runs: int) -> int:
    return len(suite.cases) * runs


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


def run_trial(agent: Callable[[str], Any], case_id: str, prompt: str, n: int,
              redact: Callable[[str], str] | None = None) -> Trial:
    """Call the agent once. Any Exception from the agent is recorded as a failed run, never raised."""
    fix = redact or (lambda s: s)
    token = _current.set((case_id, n))
    start = time.monotonic()
    try:
        try:
            reply = coerce(agent(prompt))
        except Exception as exc:
            ms = int((time.monotonic() - start) * 1000)
            return Trial(n, "", UNKNOWN, None, (), (type(exc).__name__, fix(str(exc))), ms)
        ms = int((time.monotonic() - start) * 1000)
        tools = tuple((fix(name), fix(args) if isinstance(args, str) else _jsonable(args)) for name, args in reply.tools)
        return Trial(n, fix(reply.text), reply.finish, reply.reason, tools, None, ms)
    finally:
        _current.reset(token)


def run_suite(suite: Suite, agent: Callable[[str], Any], runs: int, workers: int = 1,
              redact: Callable[[str], str] | None = None, label: str = "", agent_name: str = "") -> Proof:
    """Run every case `runs` times. With workers above 1 the agent must be safe to call from several threads."""
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 2:
        raise ValueError("runs must be a whole number of at least 2")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a whole number of at least 1")
    fix = redact or (lambda s: s)
    jobs = [(c, n) for c in suite.cases for n in range(1, runs + 1)]

    def one(job: tuple[Any, int]) -> Trial:
        case, n = job
        return run_trial(agent, case.id, case.prompt, n, redact)

    if workers == 1:
        trials = [one(j) for j in jobs]
    else:
        with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
            trials = list(pool.map(one, jobs))
    records = []
    for i, case in enumerate(suite.cases):
        records.append(CaseRecord(case.id, fix(case.prompt), tuple(trials[i * runs:(i + 1) * runs])))
    return Proof(label or suite.name, runs, tuple(records), agent_name)
