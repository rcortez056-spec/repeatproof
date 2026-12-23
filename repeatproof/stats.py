"""Plain arithmetic on counts and on answers. Nothing in here calls an agent."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from statistics import NormalDist

MAX_MORE_RUNS = 100_000
MAX_RUNS = 10_000_000
SIMILARITY_CAP = 5000  # only the first 5,000 characters of an answer are compared


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def z_for(confidence: float) -> float:
    """The z value for a two-sided interval, for example 1.96 for 0.95."""
    if not _is_number(confidence) or not 0 < confidence < 1:
        raise ValueError("confidence must be a number between 0 and 1, such as 0.95")
    return NormalDist().inv_cdf((1 + confidence) / 2)


def wilson(passes: int, runs: int, confidence: float = 0.95) -> tuple[float, float]:
    """The Wilson score interval for the true pass rate, as (low, high) between 0 and 1.

    It is an approximation, but a good one at small counts and near 0% and 100%,
    where the textbook "rate plus or minus" formula breaks down.
    """
    for name, value in (("passes", passes), ("runs", runs)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s must be a whole number" % name)
    if runs < 1:
        raise ValueError("runs must be at least 1")
    if not 0 <= passes <= runs:
        raise ValueError("passes must be between 0 and runs")
    z = z_for(confidence)
    z2 = z * z
    p = passes / runs
    denom = 1 + z2 / runs
    center = (p + z2 / (2 * runs)) / denom
    half = z * math.sqrt(p * (1 - p) / runs + z2 / (4 * runs * runs)) / denom
    low = 0.0 if passes == 0 else max(0.0, center - half)
    high = 1.0 if passes == runs else min(1.0, center + half)
    return low, high


def _expected_passes(rate: float, runs: int) -> int:
    return min(runs, max(0, int(rate * runs + 0.5)))


def runs_for_margin(margin: float, rate: float = 0.5, confidence: float = 0.95) -> int:
    """How many runs it takes to pin the true rate down to within plus or minus `margin`."""
    if not _is_number(margin) or not 0 < margin <= 0.5:
        raise ValueError("margin must be a number above 0 and at most 0.5, such as 0.05")
    if not _is_number(rate) or not 0 <= rate <= 1:
        raise ValueError("rate must be a number between 0 and 1")
    z = z_for(confidence)
    n = max(1, int(0.8 * z * z * rate * (1 - rate) / (margin * margin)))
    while n <= MAX_RUNS:
        low, high = wilson(_expected_passes(rate, n), n, confidence)
        if (high - low) / 2 <= margin:
            return n
        n += 1
    raise ValueError("that margin needs more than %d runs" % MAX_RUNS)


def clean_runs_for_target(target: float, confidence: float = 0.95) -> int:
    """How many runs in a row must pass before the interval's low end reaches `target`."""
    if not _is_number(target) or not 0 < target < 1:
        raise ValueError("target must be a number above 0 and below 1, such as 0.95")
    z2 = z_for(confidence) ** 2
    n = max(1, math.ceil(target * z2 / (1 - target)))
    while wilson(n, n, confidence)[0] < target:
        n += 1
    while n > 1 and wilson(n - 1, n - 1, confidence)[0] >= target:
        n -= 1
    return n


def more_runs_to_decide(passes: int, runs: int, target: float, confidence: float = 0.95) -> int | None:
    """How many more runs would settle the case against `target`, if the pass rate stays the same.

    Returns None when even 100,000 more runs would not settle it, which happens when the
    observed rate sits very close to the target.
    """
    rate = passes / runs
    for n in range(runs + 1, runs + MAX_MORE_RUNS + 1):
        low, high = wilson(_expected_passes(rate, n), n, confidence)
        if low >= target or high < target:
            return n - runs
    return None


def normalize_answer(text: str) -> str:
    """Make answers that differ only in case or whitespace compare equal."""
    return re.sub(r"\s+", " ", text).strip().casefold()


def similarity(a: str, b: str) -> float:
    """How alike two already-normalized answers are, from 0.0 (nothing shared) to 1.0 (same)."""
    if a == b:
        return 1.0
    return SequenceMatcher(None, a[:SIMILARITY_CAP], b[:SIMILARITY_CAP], autojunk=False).ratio()


@dataclass(frozen=True)
class Agreement:
    answers: int  # how many answers were compared
    distinct: int  # how many different answers there were, ignoring case and spacing
    modal_share: float  # the share of answers that equal the most common answer
    min_similarity: float  # the lowest similarity of any answer to the most common one


def agreement(answers: list[str]) -> Agreement:
    """How much a set of answers to the same prompt agree with each other."""
    if not answers:
        raise ValueError("no answers to compare")
    counts = Counter(normalize_answer(a) for a in answers)
    modal = max(counts, key=counts.__getitem__)  # first seen wins a tie
    low = min(similarity(modal, other) for other in counts)
    return Agreement(len(answers), len(counts), counts[modal] / len(answers), low)
