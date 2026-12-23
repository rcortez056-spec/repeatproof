"""The command line."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Callable, Sequence

from . import __version__
from .agents import CommandAgent, load_callable
from .analysis import Settings, SuiteResult, analyze, passed
from .comparison import REGRESSED, compare
from .demo import NOTICE, demo_suite, simulated_agent
from .errors import RepeatproofError
from .proof import Proof, check_against, load, save
from .report import render_compare_json, render_compare_text, render_json, render_markdown, render_text, pct
from .runner import count_calls, run_suite
from .stats import clean_runs_for_target, runs_for_margin, wilson
from .taskfile import Suite, load_suite

DEFAULT_RUNS = 10
DEFAULT_MAX_CALLS = 1000


def _analysis_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--confidence", type=float, default=0.95, help="confidence level for the likely range (default 0.95)")
    p.add_argument("--target", type=float, help="pass only if the whole likely range of every case is above this rate, such as 0.9")
    p.add_argument("--min-similarity", type=float, default=0.8, help="lowest allowed similarity between answers, 0 to 1; 0 turns the check off (default 0.8)")
    p.add_argument("--strict", action="store_true", help="also fail runs whose reply looks cut off even though the model said it finished")
    out = p.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true", help="print machine-readable output")
    out.add_argument("--markdown", action="store_true", help="print a Markdown table for a pull request or job summary")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="repeatproof", description="Run an AI agent's tasks many times and prove how often and how steadily it gets them right.")
    p.add_argument("--version", action="version", version="repeatproof " + __version__)
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    run = sub.add_parser("run", help="run every task several times against an agent")
    run.add_argument("tasks", help="the task file (JSON)")
    which = run.add_mutually_exclusive_group(required=True)
    which.add_argument("--agent", help="a Python function: module:function or path/to/file.py:function")
    which.add_argument("--cmd", help="a command that reads the prompt on stdin and prints the reply")
    run.add_argument("-n", "--runs", type=int, default=DEFAULT_RUNS, help="runs per task (default %d)" % DEFAULT_RUNS)
    run.add_argument("-j", "--workers", type=int, default=1, help="calls at the same time (default 1)")
    run.add_argument("--save", metavar="FILE", help="save every reply to a proof file")
    run.add_argument("--label", default="", help="a name stored in the proof file")
    run.add_argument("--timeout", type=float, default=120, help="seconds before a --cmd call counts as failed (default 120)")
    run.add_argument("--cmd-json", action="store_true", help="the command prints a raw model response as JSON, so its stop reason is read")
    run.add_argument("--shell", action="store_true", help="run --cmd through your shell")
    run.add_argument("--redact", action="append", default=[], metavar="REGEX", help="replace text matching this pattern with [redacted] before saving (repeatable)")
    run.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS, help="refuse to start above this many agent calls (default %d)" % DEFAULT_MAX_CALLS)
    _analysis_flags(run)

    rep = sub.add_parser("replay", help="check a saved proof again, with no agent and no model")
    rep.add_argument("proof", help="the proof file")
    rep.add_argument("--tasks", required=True, help="the task file the proof was recorded for")
    rep.add_argument("--redact", action="append", default=[], metavar="REGEX", help="the same patterns used when recording")
    _analysis_flags(rep)

    ver = sub.add_parser("verify", help="check that a proof file is whole and unedited")
    ver.add_argument("proof")
    ver.add_argument("--tasks", help="also check that it matches this task file")
    ver.add_argument("--redact", action="append", default=[], metavar="REGEX")

    dif = sub.add_parser("diff", help="compare two proofs of the same task file")
    dif.add_argument("before")
    dif.add_argument("after")
    dif.add_argument("--tasks", required=True)
    dif.add_argument("--confidence", type=float, default=0.95)
    dif.add_argument("--min-similarity", type=float, default=0.8)
    dif.add_argument("--strict", action="store_true")
    dif.add_argument("--json", action="store_true")

    need = sub.add_parser("need", help="how many runs a claim takes (no agent needed)")
    group = need.add_mutually_exclusive_group(required=True)
    group.add_argument("--margin", type=float, help="runs to pin a pass rate within plus or minus this, such as 0.05")
    group.add_argument("--target", type=float, help="clean runs in a row needed to show this pass rate, such as 0.95")
    need.add_argument("--confidence", type=float, default=0.95)

    ci = sub.add_parser("ci", help="the likely range for a pass count (no agent needed)")
    ci.add_argument("passes", type=int)
    ci.add_argument("runs", type=int)
    ci.add_argument("--confidence", type=float, default=0.95)

    demo = sub.add_parser("demo", help="show a report from a simulated agent")
    demo.add_argument("--save", metavar="FILE", help="also save the simulated proof file")
    _analysis_flags(demo)
    return p


def _redactor(patterns: list[str]) -> Callable[[str], str] | None:
    if not patterns:
        return None
    compiled = []
    for pat in patterns:
        try:
            compiled.append(re.compile(pat))
        except re.error as exc:
            raise RepeatproofError("--redact %r is not a valid regular expression (%s)" % (pat, exc)) from None

    def redact(text: str) -> str:
        for rx in compiled:
            text = rx.sub("[redacted]", text)
        return text

    return redact


def _settings(args: argparse.Namespace) -> Settings:
    try:
        return Settings(args.confidence, getattr(args, "target", None), args.min_similarity, args.strict)
    except ValueError as exc:
        raise RepeatproofError(str(exc)) from None


def _emit(result: SuiteResult, args: argparse.Namespace, notice: str = "") -> int:
    if args.json:
        sys.stdout.write(render_json(result))
    elif args.markdown:
        sys.stdout.write(render_markdown(result))
    else:
        sys.stdout.write(render_text(result, notice))
    return 0 if passed(result) else 1


def _cmd_run(args: argparse.Namespace) -> int:
    settings = _settings(args)
    suite = load_suite(args.tasks)
    if args.runs < 2:
        raise RepeatproofError("--runs must be at least 2")
    if args.workers < 1:
        raise RepeatproofError("--workers must be at least 1")
    calls = count_calls(suite, args.runs)
    if calls > args.max_calls:
        raise RepeatproofError("this would make %d agent calls (%d cases x %d runs), over the --max-calls limit of %d; raise --max-calls if you mean it"
                               % (calls, len(suite.cases), args.runs, args.max_calls))
    redact = _redactor(args.redact)
    if args.agent:
        agent = load_callable(args.agent)
        name = args.agent
    else:
        cmd = CommandAgent(args.cmd, args.timeout, args.cmd_json, args.shell)
        agent, name = cmd, cmd.name
    print("repeatproof: making %d agent calls (%d cases x %d runs)" % (calls, len(suite.cases), args.runs), file=sys.stderr)
    proof = run_suite(suite, agent, args.runs, args.workers, redact, args.label, name)
    if args.save:
        save(proof, args.save)
        print("repeatproof: saved the proof to %s" % args.save, file=sys.stderr)
    return _emit(analyze(proof, suite, settings), args)


def _load_checked(proof_path: str, suite: Suite, redact) -> Proof:
    proof = load(proof_path)
    check_against(proof, suite, redact)
    return proof


def _cmd_replay(args: argparse.Namespace) -> int:
    settings = _settings(args)
    suite = load_suite(args.tasks)
    proof = _load_checked(args.proof, suite, _redactor(args.redact))
    notice = "Replayed from %s: no agent was called. These are the replies recorded earlier." % args.proof
    return _emit(analyze(proof, suite, settings), args, notice)


def _cmd_verify(args: argparse.Namespace) -> int:
    proof = load(args.proof)
    detail = ""
    if args.tasks:
        check_against(proof, load_suite(args.tasks), _redactor(args.redact))
        detail = " and matches %s" % args.tasks
    print("%s: %d cases x %d runs, whole and unedited%s" % (args.proof, len(proof.cases), proof.runs, detail))
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    try:
        settings = Settings(args.confidence, None, args.min_similarity, args.strict)
    except ValueError as exc:
        raise RepeatproofError(str(exc)) from None
    suite = load_suite(args.tasks)
    before = analyze(load(args.before), _suite_for(args.before, suite), settings)
    after = analyze(load(args.after), _suite_for(args.after, suite), settings)
    comparison = compare(before, after)
    sys.stdout.write(render_compare_json(before, after, comparison) if args.json else render_compare_text(before, after, comparison))
    return 1 if comparison.verdict == REGRESSED else 0


def _suite_for(proof_path: str, suite: Suite) -> Suite:
    """Both proofs are scored with the same checks, but only for the cases each one recorded."""
    recorded = {c.id for c in load(proof_path).cases}
    from .taskfile import make_suite
    cases = [c for c in suite.cases if c.id in recorded]
    if not cases:
        raise RepeatproofError("%s has none of the cases in the task file" % proof_path)
    return make_suite(suite.name, cases)


def _cmd_need(args: argparse.Namespace) -> int:
    try:
        if args.margin is not None:
            n = runs_for_margin(args.margin, 0.5, args.confidence)
            print("%d runs of each case pin its pass rate within plus or minus %s at %g%% confidence (worst case, a true rate near 50%%)."
                  % (n, pct(args.margin), args.confidence * 100))
        else:
            n = clean_runs_for_target(args.target, args.confidence)
            print("%d runs in a row with no failure are needed to show a pass rate above %s at %g%% confidence." % (n, pct(args.target), args.confidence * 100))
    except ValueError as exc:
        raise RepeatproofError(str(exc)) from None
    return 0


def _cmd_ci(args: argparse.Namespace) -> int:
    try:
        low, high = wilson(args.passes, args.runs, args.confidence)
    except ValueError as exc:
        raise RepeatproofError(str(exc)) from None
    print("%d of %d passed (%s): the true rate is likely between %s and %s at %g%% confidence."
          % (args.passes, args.runs, pct(args.passes / args.runs), pct(low), pct(high), args.confidence * 100))
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    settings = _settings(args)
    suite = demo_suite()
    proof = run_suite(suite, simulated_agent, 10, label="support desk (simulated)", agent_name="repeatproof.demo:simulated_agent")
    if args.save:
        save(proof, args.save)
    return _emit(analyze(proof, suite, settings), args, NOTICE)


COMMANDS = {"run": _cmd_run, "replay": _cmd_replay, "verify": _cmd_verify, "diff": _cmd_diff,
            "need": _cmd_need, "ci": _cmd_ci, "demo": _cmd_demo}


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # a model's reply can hold characters a console cannot print
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except RepeatproofError as exc:
        print("repeatproof: error: %s" % exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("repeatproof: interrupted", file=sys.stderr)
        return 130
