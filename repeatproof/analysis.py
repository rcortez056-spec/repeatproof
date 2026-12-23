"""Check every recorded reply, then turn the runs into a verdict for each case and for the suite."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .checks import evaluate
from .proof import Proof, Trial
from .reply import TRUNCATED, has_open_fence, looks_cut_json, tool_args_problem
from .stats import Agreement, agreement, more_runs_to_decide, wilson
from .taskfile import Case, Suite

SOLID = "SOLID"
FLAKY = "FLAKY"
BROKEN = "BROKEN"
UNSTEADY = "UNSTEADY"
NO_DATA = "NO DATA"
VERDICTS = (SOLID, FLAKY, UNSTEADY, BROKEN, NO_DATA)

PASS = "PASS"
FAIL = "FAIL"
PROVEN = "PROVEN"
NOT_SETTLED = "NOT SETTLED"
FAILED = "FAILED"

REASON_LIMIT = 120


@dataclass(frozen=True)
class Settings:
    confidence: float = 0.95
    target: float | None = None  # None: every case must be SOLID. A number: use the interval against it.
    min_similarity: float = 0.8  # 0 turns the steadiness check off
    strict: bool = False  # warnings about suspicious replies also fail the run

    def __post_init__(self) -> None:
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)) or not 0 < self.confidence < 1:
            raise ValueError("confidence must be a number between 0 and 1, such as 0.95")
        if self.target is not None and (isinstance(self.target, bool) or not isinstance(self.target, (int, float)) or not 0 < self.target < 1):
            raise ValueError("target must be a number above 0 and below 1, such as 0.95")
        if isinstance(self.min_similarity, bool) or not isinstance(self.min_similarity, (int, float)) or not 0 <= self.min_similarity <= 1:
            raise ValueError("min_similarity must be a number from 0 to 1")


@dataclass(frozen=True)
class TrialResult:
    n: int
    passed: bool
    reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    errored: bool = False
    cut_off: bool = False


@dataclass(frozen=True)
class CaseResult:
    id: str
    runs: int
    passes: int
    low: float
    high: float
    verdict: str
    failures: tuple[tuple[str, int], ...] = ()  # (reason, how many runs), most common first
    warnings: tuple[tuple[str, int], ...] = ()
    errors: int = 0
    cut_off: int = 0
    agreement: Agreement | None = None
    gate: str | None = None  # with a target: "proven", "below" or "unsettled"
    more_runs: int | None = None  # with a target and "unsettled": roughly how many more runs would decide it
    trials: tuple[TrialResult, ...] = field(default_factory=tuple)

    @property
    def rate(self) -> float:
        return self.passes / self.runs if self.runs else 0.0


@dataclass(frozen=True)
class SuiteResult:
    name: str
    label: str
    runs: int
    settings: Settings
    cases: tuple[CaseResult, ...]
    verdict: str
    reasons: tuple[str, ...]

    def counts(self) -> dict[str, int]:
        found = Counter(c.verdict for c in self.cases)
        return {v: found.get(v, 0) for v in VERDICTS}

    def case(self, case_id: str) -> CaseResult:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise KeyError(case_id)


def normalize_reason(text: str) -> str:
    """Make messages that differ only in numbers or addresses count as the same failure."""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"0x[0-9a-fA-F]+", "#", text)
    text = re.sub(r"\d+(?:\.\d+)?", "#", text)
    return text if len(text) <= REASON_LIMIT else text[: REASON_LIMIT - 3] + "..."


def evaluate_trial(case: Case, trial: Trial, strict: bool = False) -> TrialResult:
    """Run the case's checks and the cut-off detectors on one recorded reply."""
    if trial.error is not None:
        kind, message = trial.error
        return TrialResult(trial.n, False, (normalize_reason("error: %s: %s" % (kind, message) if message else "error: " + kind),), (), True)
    reasons: list[str] = []
    warnings: list[str] = []
    cut = trial.finish == TRUNCATED
    if not cut:  # a reply that was cut off fails on that alone; its checks would only repeat the same news
        for check in case.checks:
            result = evaluate(check, trial.text, trial.tools)
            if not result.ok:
                reasons.append("%s: %s" % (result.name, result.reason))
    if cut:
        reasons.append("cut off: the model stopped on %r%s" % (trial.reason, " while writing a tool call" if trial.tools else ""))
    for name, args in trial.tools:
        problem = tool_args_problem(args)
        if problem:
            reasons.append("bad tool call %r: %s" % (name, problem))
    if not cut and looks_cut_json(trial.text):
        warnings.append("the reply looks like JSON that is never closed")
    if not cut and has_open_fence(trial.text):
        warnings.append("the reply has a code fence that is never closed")
    if strict:
        reasons.extend("strict: " + w for w in warnings)
    return TrialResult(trial.n, not reasons, tuple(normalize_reason(r) for r in reasons), tuple(normalize_reason(w) for w in warnings), False, cut)


def _answer_key(trial: Trial) -> str:
    tools = "".join("\x00%s=%s" % (n, a if isinstance(a, str) else repr(a)) for n, a in trial.tools)
    return trial.text + tools


def verdict_for(runs: int, passes: int, agree: Agreement | None, min_similarity: float) -> str:
    if runs < 2:
        return NO_DATA
    if passes == 0:
        return BROKEN
    if passes < runs:
        return FLAKY
    if min_similarity > 0 and agree is not None and agree.min_similarity < min_similarity:
        return UNSTEADY
    return SOLID


def analyze_case(case: Case, trials: tuple[Trial, ...], settings: Settings) -> CaseResult:
    results = tuple(evaluate_trial(case, t, settings.strict) for t in trials)
    runs = len(results)
    passes = sum(r.passed for r in results)
    answers = [_answer_key(t) for t in trials if t.error is None]
    agree = agreement(answers) if answers else None
    verdict = verdict_for(runs, passes, agree, settings.min_similarity)
    failures = Counter(reason for r in results for reason in r.reasons)
    warns = Counter(w for r in results for w in r.warnings)
    low, high = wilson(passes, runs, settings.confidence) if runs else (0.0, 0.0)
    gate = None
    more = None
    if settings.target is not None and runs:
        gate = "proven" if low >= settings.target else "below" if high < settings.target else "unsettled"
        if gate == "unsettled":
            more = more_runs_to_decide(passes, runs, settings.target, settings.confidence)
    return CaseResult(
        case.id, runs, passes, low, high, verdict,
        tuple(failures.most_common()), tuple(warns.most_common()),
        sum(r.errored for r in results), sum(r.cut_off for r in results), agree, gate, more, results,
    )


def judge(cases: tuple[CaseResult, ...], settings: Settings) -> tuple[str, tuple[str, ...]]:
    """The verdict for the whole suite, with the reasons for it."""
    reasons: list[str] = []
    if settings.target is None:
        bad = [c.id for c in cases if c.verdict != SOLID]
        if bad:
            reasons.append("%d of %d cases are not solid: %s" % (len(bad), len(cases), ", ".join(bad)))
        return (FAIL if bad else PASS), tuple(reasons)
    target = "%g%%" % (settings.target * 100)
    below = [c.id for c in cases if c.gate == "below"]
    unsteady = [c.id for c in cases if c.verdict == UNSTEADY]
    nodata = [c.id for c in cases if c.verdict == NO_DATA]
    if below:
        reasons.append("the whole range is under %s for: %s" % (target, ", ".join(below)))
    if unsteady:
        reasons.append("answers disagree too much for: %s" % ", ".join(unsteady))
    if nodata:
        reasons.append("fewer than 2 runs for: %s" % ", ".join(nodata))
    if reasons:
        return FAILED, tuple(reasons)
    unsettled = [c for c in cases if c.gate != "proven"]
    if unsettled:
        for c in unsettled:
            more = "about %d more runs would settle it" % c.more_runs if c.more_runs else "it sits too close to the target to settle with runs"
            reasons.append("%s: the range straddles %s; %s" % (c.id, target, more))
        return NOT_SETTLED, tuple(reasons)
    return PROVEN, ()


def analyze(proof: Proof, suite: Suite, settings: Settings | None = None) -> SuiteResult:
    """Check every recorded reply against the suite's checks. The proof must match the suite."""
    settings = settings or Settings()
    cases = tuple(analyze_case(suite.case(rec.id), rec.trials, settings) for rec in proof.cases)
    verdict, reasons = judge(cases, settings)
    return SuiteResult(suite.name, proof.label, proof.runs, settings, cases, verdict, reasons)


def passed(result: SuiteResult) -> bool:
    return result.verdict in (PASS, PROVEN)
