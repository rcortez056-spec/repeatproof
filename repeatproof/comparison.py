"""Compare two sets of runs of the same task file, such as before and after a model or prompt change."""

from __future__ import annotations

from dataclasses import dataclass

from .analysis import SuiteResult

BETTER = "better"
WORSE = "worse"
SAME = "no clear change"
ADDED = "added"
REMOVED = "removed"

REGRESSED = "REGRESSED"
IMPROVED = "IMPROVED"
NO_CHANGE = "NO CLEAR CHANGE"


@dataclass(frozen=True)
class CaseChange:
    id: str
    status: str
    before: tuple[int, int] | None  # (passes, runs)
    after: tuple[int, int] | None
    before_range: tuple[float, float] | None
    after_range: tuple[float, float] | None
    note: str = ""


@dataclass(frozen=True)
class Comparison:
    verdict: str
    changes: tuple[CaseChange, ...]

    def count(self, status: str) -> int:
        return sum(1 for c in self.changes if c.status == status)


def compare(before: SuiteResult, after: SuiteResult) -> Comparison:
    """A case counts as changed only when the likely ranges of the two pass rates do not overlap.

    Overlapping ranges mean the difference could be luck, so it is reported as no clear change.
    """
    changes: list[CaseChange] = []
    old = {c.id: c for c in before.cases}
    new = {c.id: c for c in after.cases}
    for case_id, b in old.items():
        a = new.get(case_id)
        if a is None:
            changes.append(CaseChange(case_id, REMOVED, (b.passes, b.runs), None, (b.low, b.high), None))
            continue
        notes = []
        if a.high < b.low:
            status = WORSE
        elif a.low > b.high:
            status = BETTER
        else:
            status = SAME
        if status == SAME:
            if a.cut_off > b.cut_off:
                notes.append("cut-off replies went from %d to %d" % (b.cut_off, a.cut_off))
            if a.agreement and b.agreement and a.agreement.min_similarity + 0.2 <= b.agreement.min_similarity:
                notes.append("answers vary more (lowest similarity %.2f, was %.2f)" % (a.agreement.min_similarity, b.agreement.min_similarity))
        changes.append(CaseChange(case_id, status, (b.passes, b.runs), (a.passes, a.runs), (b.low, b.high), (a.low, a.high), "; ".join(notes)))
    for case_id, a in new.items():
        if case_id not in old:
            changes.append(CaseChange(case_id, ADDED, None, (a.passes, a.runs), None, (a.low, a.high)))
    if any(c.status == WORSE for c in changes):
        verdict = REGRESSED
    elif any(c.status == BETTER for c in changes):
        verdict = IMPROVED
    else:
        verdict = NO_CHANGE
    return Comparison(verdict, tuple(changes))
