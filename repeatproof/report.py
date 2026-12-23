"""Turn results into text for a terminal, JSON for scripts, or Markdown for a pull request."""

from __future__ import annotations

import json

from .analysis import PASS, PROVEN, VERDICTS, SuiteResult
from .comparison import Comparison


def pct(x: float) -> str:
    return "%.1f%%" % (x * 100)


def _plural(n: int, word: str) -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _table(rows: list[list[str]], header: list[str]) -> list[str]:
    widths = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    lines = ["  " + "  ".join(cell.ljust(w) for cell, w in zip(header, widths)).rstrip()]
    lines += ["  " + "  ".join(cell.ljust(w) for cell, w in zip(r, widths)).rstrip() for r in rows]
    return lines


def _rows(result: SuiteResult) -> tuple[list[str], list[list[str]]]:
    with_target = result.settings.target is not None
    header = ["case", "passed", "rate", "likely range", "alike", "verdict"] + (["vs target"] if with_target else [])
    rows = []
    for c in result.cases:
        alike = "%.2f" % c.agreement.min_similarity if c.agreement else "-"
        row = [c.id, "%d/%d" % (c.passes, c.runs), pct(c.rate), "%s - %s" % (pct(c.low), pct(c.high)), alike, c.verdict]
        if with_target:
            row.append({"proven": "proven", "below": "below", "unsettled": "not settled"}.get(c.gate or "", "-"))
        rows.append(row)
    return header, rows


def render_text(result: SuiteResult, notice: str = "") -> str:
    s = result.settings
    lines = ["repeatproof: %s - %s x %d runs each" % (result.label, _plural(len(result.cases), "case"), result.runs)]
    if notice:
        lines.append(notice)
    bits = ["%g%% confidence" % (s.confidence * 100)]
    if s.target is not None:
        bits.append("target %s" % pct(s.target))
    bits.append("steadiness check off" if s.min_similarity == 0 else "answers must be at least %.2f alike" % s.min_similarity)
    if s.strict:
        bits.append("strict")
    lines += [", ".join(bits), ""]
    header, rows = _rows(result)
    lines += _table(rows, header)
    counts = result.counts()
    lines += ["", "  ".join("%s %d" % (v.title() if v != "NO DATA" else "No data", counts[v]) for v in VERDICTS)]
    problems = [c for c in result.cases if c.failures or c.warnings]
    if problems:
        lines += ["", "what went wrong:"]
        for c in problems:
            for reason, n in c.failures[:5]:
                lines.append("  %s  %dx  %s" % (c.id, n, reason))
            for reason, n in c.warnings[:3]:
                lines.append("  %s  %dx  warning: %s" % (c.id, n, reason))
    lines += ["", "verdict: %s" % result.verdict]
    for reason in result.reasons:
        lines.append("  - " + reason)
    if result.verdict == PASS:
        lines.append("  Every case passed every run and the answers agreed. That describes these runs, not every future one.")
    elif result.verdict == PROVEN:
        lines.append("  Every case's likely range is above the target. That describes these runs, not every future one.")
    return "\n".join(lines) + "\n"


def to_json(result: SuiteResult) -> dict:
    s = result.settings
    return {
        "name": result.name, "label": result.label, "runs": result.runs, "verdict": result.verdict,
        "reasons": list(result.reasons), "counts": result.counts(),
        "settings": {"confidence": s.confidence, "target": s.target, "min_similarity": s.min_similarity, "strict": s.strict},
        "cases": [
            {
                "id": c.id, "runs": c.runs, "passes": c.passes, "rate": c.rate, "low": c.low, "high": c.high,
                "verdict": c.verdict, "gate": c.gate, "more_runs": c.more_runs, "errors": c.errors, "cut_off": c.cut_off,
                "distinct_answers": c.agreement.distinct if c.agreement else None,
                "min_similarity": c.agreement.min_similarity if c.agreement else None,
                "failures": [{"reason": r, "runs": n} for r, n in c.failures],
                "warnings": [{"reason": r, "runs": n} for r, n in c.warnings],
            }
            for c in result.cases
        ],
    }


def render_json(result: SuiteResult) -> str:
    return json.dumps(to_json(result), indent=2, sort_keys=True) + "\n"


def render_markdown(result: SuiteResult) -> str:
    """A table for a pull request comment or the GitHub Actions job summary."""
    header, rows = _rows(result)
    out = ["### repeatproof: %s" % result.verdict, "",
           "%s x %d runs each, %g%% confidence" % (_plural(len(result.cases), "case"), result.runs, result.settings.confidence * 100), "",
           "| " + " | ".join(header) + " |", "|" + "|".join(" --- " for _ in header) + "|"]
    out += ["| " + " | ".join(cell.replace("|", "\\|") for cell in r) + " |" for r in rows]
    for reason in result.reasons:
        out.append("")
        out.append("- " + reason)
    problems = [c for c in result.cases if c.failures]
    if problems:
        out += ["", "<details><summary>What went wrong</summary>", ""]
        for c in problems:
            for reason, n in c.failures[:5]:
                out.append("- `%s` %dx: %s" % (c.id, n, reason.replace("`", "'")))
        out += ["", "</details>"]
    return "\n".join(out) + "\n"


def render_compare_text(before: SuiteResult, after: SuiteResult, comparison: Comparison) -> str:
    lines = ["repeatproof diff: %s -> %s" % (before.label, after.label), "%g%% confidence; a case only counts as changed when the two likely ranges do not overlap" % (after.settings.confidence * 100), ""]
    rows = []
    for c in comparison.changes:
        was = "%d/%d" % c.before if c.before else "-"
        now = "%d/%d" % c.after if c.after else "-"
        rows.append([c.id, was, now, c.status, c.note])
    lines += _table(rows, ["case", "before", "after", "change", "note"])
    lines += ["", "verdict: %s" % comparison.verdict]
    if comparison.verdict != "NO CLEAR CHANGE":
        lines.append("  Many cases at once make a lucky difference more likely, so look at the counts before acting.")
    return "\n".join(lines) + "\n"


def render_compare_json(before: SuiteResult, after: SuiteResult, comparison: Comparison) -> str:
    data = {
        "before": before.label, "after": after.label, "verdict": comparison.verdict,
        "cases": [
            {"id": c.id, "change": c.status, "before": list(c.before) if c.before else None,
             "after": list(c.after) if c.after else None, "note": c.note}
            for c in comparison.changes
        ],
    }
    return json.dumps(data, indent=2, sort_keys=True) + "\n"
