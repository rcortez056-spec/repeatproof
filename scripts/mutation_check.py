"""Break the code on purpose, one way at a time, and confirm the tests notice.

Run it from the repository root:  python scripts/mutation_check.py

Each line below changes one thing in a copy of the code. If the test suite still passes on a
broken copy, that change was NOT caught, and the script says so and exits with 1.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (file, exact text to find, replacement, what the change breaks)
MUTATIONS = [
    ("repeatproof/stats.py", "return NormalDist().inv_cdf((1 + confidence) / 2)", "return NormalDist().inv_cdf(confidence)", "wrong z value for the range"),
    ("repeatproof/stats.py", "modal = max(counts, key=counts.__getitem__)", "modal = min(counts, key=counts.__getitem__)", "least common answer used as the reference"),
    ("repeatproof/stats.py", "    if a == b:\n        return 1.0\n", "    if a == b:\n        return 0.0\n", "identical answers count as different"),
    ("repeatproof/checks.py", '_fold(text, spec.get("ignore_case", False))', "text", "ignore_case ignored on the reply"),
    ("repeatproof/checks.py", ' and type(found) is type(spec["value"])', "", "true accepted as 1 in json_equals"),
    ("repeatproof/checks.py", 'if key != "type" and key not in required and key not in optional:', "if False:", "misspelled check keys accepted"),
    ("repeatproof/reply.py", "return in_string or depth > 0", "return depth > 0", "reply cut inside a string not noticed"),
    ("repeatproof/reply.py", '"length": TRUNCATED', '"length": COMPLETE', "stop reason 'length' read as finished"),
    ("repeatproof/reply.py", 'return None if isinstance(parsed, dict) else "arguments are not a JSON object"', "return None", "tool arguments that are not an object accepted"),
    ("repeatproof/proof.py", 'if _need(raw, "prompt_sha256", str, where) != prompt_hash(prompt):', "if False:", "edited prompt not caught on load"),
    ("repeatproof/proof.py", "    if extra:\n", "    if False:\n", "recorded cases missing from the task file not caught"),
    ("repeatproof/proof.py", "    if n != expected_n:\n", "    if False:\n", "run numbers not checked"),
    ("repeatproof/runner.py", "        except Exception as exc:\n            ms = ", "        except ZeroDivisionError as exc:\n            ms = ", "agent errors crash the whole run"),
    ("repeatproof/runner.py", "return Trial(n, fix(reply.text),", "return Trial(n, reply.text,", "redaction skipped on replies"),
    ("repeatproof/analysis.py", "    cut = trial.finish == TRUNCATED\n", "    cut = False\n", "cut-off replies not detected"),
    ("repeatproof/analysis.py", "    if passes == 0:\n        return BROKEN\n", "    if passes == -1:\n        return BROKEN\n", "a case that never passes is not BROKEN"),
    ("repeatproof/analysis.py", "agree.min_similarity < min_similarity", "agree.min_similarity <= min_similarity", "similarity exactly at the limit counted as unsteady"),
    ("repeatproof/analysis.py", '"below" if high < settings.target else "unsettled"', '"unsettled" if high < settings.target else "below"', "below-target and unsettled swapped"),
    ("repeatproof/analysis.py", "return (FAIL if bad else PASS), tuple(reasons)", "return PASS, tuple(reasons)", "suite passes with failing cases"),
    ("repeatproof/analysis.py", 'text = re.sub(r"\\d+(?:\\.\\d+)?", "#", text)', "pass", "numbers in failure reasons not merged"),
    ("repeatproof/comparison.py", "        if a.high < b.low:\n", "        if a.high < b.high:\n", "a small drop reported as a regression"),
    ("repeatproof/cli.py", "return 0 if passed(result) else 1", "return 0", "failing runs exit 0"),
    ("repeatproof/cli.py", "    if calls > args.max_calls:\n", "    if False:\n", "the --max-calls guard does nothing"),
    ("repeatproof/report.py", 'return "%.1f%%" % (x * 100)', 'return "%.1f%%" % (x * 10)', "percentages printed wrong"),
    ("repeatproof/agents.py", "self.argv, shell=self.shell, input=prompt,", "self.argv, shell=self.shell, input=None,", "the prompt never reaches a command agent"),
    ("repeatproof/taskfile.py", "        if c.id in seen:\n", "        if False:\n", "duplicate case ids accepted"),
]


def run_tests(directory: Path) -> int:
    done = subprocess.run(
        [sys.executable, "-W", "error", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-f"],
        cwd=directory, capture_output=True, text=True, timeout=300,
    )
    return done.returncode


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "copy"
        shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.egg-info", "build", "dist"))
        if run_tests(work) != 0:
            print("the tests do not pass on the unchanged code; fix that first")
            return 2
        missed = 0
        for index, (name, old, new, what) in enumerate(MUTATIONS, 1):
            target = work / name
            original = target.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print("%2d. SKIPPED (the text to change appears %d times in %s): %s" % (index, original.count(old), name, what))
                missed += 1
                continue
            target.write_text(original.replace(old, new), encoding="utf-8")
            try:
                caught = run_tests(work) != 0
            finally:
                target.write_text(original, encoding="utf-8")
            print("%2d. %s: %s" % (index, "caught " if caught else "MISSED ", what))
            missed += 0 if caught else 1
        print("\n%d changes tried, %d caught" % (len(MUTATIONS), len(MUTATIONS) - missed))
        return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
