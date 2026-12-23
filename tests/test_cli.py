import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from repeatproof.cli import main
from repeatproof.demo import demo_suite

ROOT = Path(__file__).resolve().parent.parent


def cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:  # argparse exits on a usage error
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class WorkDirCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)

    def path(self, name):
        return str(self.root / name)

    def write(self, name, text):
        p = self.root / name
        p.write_text(text, encoding="utf-8")
        return str(p)


class DemoTests(unittest.TestCase):
    def test_demo_exits_1_because_the_simulated_agent_is_flawed(self):
        code, out, _ = cli("demo")
        self.assertEqual(code, 1)
        self.assertIn("Simulated agent", out)
        self.assertIn("verdict: FAIL", out)

    def test_demo_json(self):
        code, out, _ = cli("demo", "--json")
        self.assertEqual((code, json.loads(out)["verdict"]), (1, "FAIL"))

    def test_demo_markdown(self):
        self.assertTrue(cli("demo", "--markdown")[1].startswith("### repeatproof"))

    def test_json_and_markdown_cannot_be_combined(self):
        code, _, err = cli("demo", "--json", "--markdown")
        self.assertEqual(code, 2)
        self.assertIn("not allowed", err)

    def test_demo_with_a_low_target_against_the_flaky_case_still_fails(self):
        self.assertEqual(cli("demo", "--target", "0.5")[0], 1)

    def test_demo_save_writes_a_proof(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "p.json")
            cli("demo", "--save", target)
            self.assertEqual(json.loads(Path(target).read_text(encoding="utf-8"))["runs"], 10)


class CalculatorTests(unittest.TestCase):
    def test_ci(self):
        code, out, _ = cli("ci", "9", "10")
        self.assertEqual(code, 0)
        self.assertIn("9 of 10 passed (90.0%)", out)
        self.assertIn("59.6% and 98.2%", out)

    def test_ci_rejects_impossible_counts(self):
        code, _, err = cli("ci", "11", "10")
        self.assertEqual(code, 2)
        self.assertIn("error", err)

    def test_need_target(self):
        code, out, _ = cli("need", "--target", "0.95")
        self.assertEqual(code, 0)
        self.assertIn("73 runs in a row", out)

    def test_need_margin(self):
        self.assertIn("381 runs", cli("need", "--margin", "0.05")[1])

    def test_need_requires_one_option(self):
        self.assertEqual(cli("need")[0], 2)

    def test_need_rejects_bad_numbers(self):
        self.assertEqual(cli("need", "--target", "1.5")[0], 2)

    def test_version(self):
        code, out, _ = cli("--version")
        self.assertEqual(code, 0)


class RunTests(WorkDirCase):
    def setUp(self):
        super().setUp()
        self.tasks = self.write("tasks.json", json.dumps({"name": "t", "cases": [
            {"id": "a", "prompt": "say yes", "checks": [{"type": "contains", "value": "yes"}]}]}))
        self.agent = self.write("agent.py", "def good(p):\n    return 'yes'\n\ndef bad(p):\n    return 'no'\n")

    def run_cli(self, fn="good", *extra):
        return cli("run", self.tasks, "--agent", "%s:%s" % (self.agent, fn), "-n", "5", *extra)

    def test_good_agent_passes(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("verdict: PASS", out)
        self.assertIn("making 5 agent calls", err)

    def test_bad_agent_fails(self):
        code, out, _ = self.run_cli("bad")
        self.assertEqual(code, 1)
        self.assertIn("contains: the reply does not contain 'yes'", out)

    def test_save_and_replay_give_the_same_verdict_without_the_agent(self):
        proof = self.path("p.json")
        self.assertEqual(self.run_cli("good", "--save", proof)[0], 0)
        os.remove(self.agent)  # replay must not need the agent at all
        code, out, _ = cli("replay", proof, "--tasks", self.tasks)
        self.assertEqual(code, 0)
        self.assertIn("no agent was called", out)

    def test_replay_catches_a_changed_prompt(self):
        proof = self.path("p.json")
        self.run_cli("good", "--save", proof)
        changed = self.write("t2.json", json.dumps({"name": "t", "cases": [
            {"id": "a", "prompt": "say YES loudly", "checks": [{"type": "contains", "value": "yes"}]}]}))
        code, _, err = cli("replay", proof, "--tasks", changed)
        self.assertEqual(code, 2)
        self.assertIn("out of date", err)

    def test_replay_applies_new_checks_to_old_replies(self):
        proof = self.path("p.json")
        self.run_cli("good", "--save", proof)
        stricter = self.write("t3.json", json.dumps({"name": "t", "cases": [
            {"id": "a", "prompt": "say yes", "checks": [{"type": "equals", "value": "yes please"}]}]}))
        code, out, _ = cli("replay", proof, "--tasks", stricter)
        self.assertEqual(code, 1)
        self.assertIn("BROKEN", out)

    def test_edited_proof_is_refused(self):
        proof = self.path("p.json")
        self.run_cli("good", "--save", proof)
        text = Path(proof).read_text(encoding="utf-8").replace("say yes", "say no", 1)
        Path(proof).write_text(text, encoding="utf-8")
        code, _, err = cli("verify", proof)
        self.assertEqual(code, 2)
        self.assertIn("edited", err)

    def test_verify_ok(self):
        proof = self.path("p.json")
        self.run_cli("good", "--save", proof)
        code, out, _ = cli("verify", proof, "--tasks", self.tasks)
        self.assertEqual(code, 0)
        self.assertIn("whole and unedited and matches", out)

    def test_max_calls_guard(self):
        code, _, err = self.run_cli("good", "--max-calls", "3")
        self.assertEqual(code, 2)
        self.assertIn("over the --max-calls limit of 3", err)

    def test_cmd_agent(self):
        import sys
        code, out, _ = cli("run", self.tasks, "--cmd", '%s -c "print(\'yes\')"' % sys.executable.replace("\\", "/"), "-n", "3")
        self.assertEqual(code, 0)

    def test_agent_and_cmd_are_exclusive_and_one_is_required(self):
        self.assertEqual(cli("run", self.tasks)[0], 2)
        self.assertEqual(cli("run", self.tasks, "--agent", "a:b", "--cmd", "c")[0], 2)

    def test_too_few_runs(self):
        code, _, err = cli("run", self.tasks, "--agent", "%s:good" % self.agent, "-n", "1")
        self.assertEqual((code, "at least 2" in err), (2, True))

    def test_missing_task_file(self):
        code, _, err = cli("run", self.path("nope.json"), "--agent", "a:b")
        self.assertEqual(code, 2)
        self.assertIn("task file not found", err)

    def test_missing_agent_function(self):
        code, _, err = cli("run", self.tasks, "--agent", "%s:nothing" % self.agent)
        self.assertEqual(code, 2)
        self.assertIn("no function called 'nothing'", err)

    def test_bad_settings_are_a_usage_error(self):
        self.assertEqual(self.run_cli("good", "--confidence", "2")[0], 2)
        self.assertEqual(self.run_cli("good", "--target", "1")[0], 2)

    def test_redact_hides_text_in_the_saved_proof(self):
        proof = self.path("p.json")
        secret_agent = self.write("s.py", "def a(p):\n    return 'yes, key sk-12345'\n")
        cli("run", self.tasks, "--agent", "%s:a" % secret_agent, "-n", "2", "--save", proof, "--redact", r"sk-\d+")
        saved = Path(proof).read_text(encoding="utf-8")
        self.assertNotIn("sk-12345", saved)
        self.assertIn("[redacted]", saved)

    def test_bad_redact_pattern(self):
        code, _, err = self.run_cli("good", "--redact", "(")
        self.assertEqual(code, 2)
        self.assertIn("not a valid regular expression", err)

    def test_target_mode(self):
        code, out, _ = cli("run", self.tasks, "--agent", "%s:good" % self.agent, "-n", "5", "--target", "0.5")
        self.assertEqual(code, 0)
        self.assertIn("verdict: PROVEN", out)

    def test_workers(self):
        self.assertEqual(self.run_cli("good", "-j", "3")[0], 0)
        self.assertEqual(self.run_cli("good", "-j", "0")[0], 2)

    def test_agent_that_crashes_every_time_is_a_failure_not_a_crash(self):
        crash = self.write("c.py", "def a(p):\n    raise RuntimeError('boom')\n")
        code, out, _ = cli("run", self.tasks, "--agent", "%s:a" % crash, "-n", "3")
        self.assertEqual(code, 1)
        self.assertIn("error: RuntimeError: boom", out)


class DiffTests(WorkDirCase):
    def setUp(self):
        super().setUp()
        self.tasks = self.write("tasks.json", json.dumps({"name": "t", "cases": [
            {"id": "a", "prompt": "say yes", "checks": [{"type": "contains", "value": "yes"}]}]}))
        self.good = self.write("g.py", "def a(p):\n    return 'yes'\n")
        self.bad = self.write("b.py", "def a(p):\n    return 'no'\n")

    def record(self, agent, name):
        proof = self.path(name)
        cli("run", self.tasks, "--agent", "%s:a" % agent, "-n", "20", "--save", proof)
        return proof

    def test_regression_exits_1(self):
        before, after = self.record(self.good, "1.json"), self.record(self.bad, "2.json")
        code, out, _ = cli("diff", before, after, "--tasks", self.tasks)
        self.assertEqual(code, 1)
        self.assertIn("verdict: REGRESSED", out)

    def test_improvement_exits_0(self):
        before, after = self.record(self.bad, "1.json"), self.record(self.good, "2.json")
        code, out, _ = cli("diff", before, after, "--tasks", self.tasks)
        self.assertEqual(code, 0)
        self.assertIn("IMPROVED", out)

    def test_no_change(self):
        a, b = self.record(self.good, "1.json"), self.record(self.good, "2.json")
        self.assertIn("NO CLEAR CHANGE", cli("diff", a, b, "--tasks", self.tasks)[1])

    def test_diff_json(self):
        a, b = self.record(self.good, "1.json"), self.record(self.bad, "2.json")
        data = json.loads(cli("diff", a, b, "--tasks", self.tasks, "--json")[1])
        self.assertEqual(data["verdict"], "REGRESSED")

    def test_diff_with_a_missing_file(self):
        code, _, err = cli("diff", self.path("x.json"), self.path("y.json"), "--tasks", self.tasks)
        self.assertEqual(code, 2)


class ExampleFilesTests(unittest.TestCase):
    def test_example_task_file_matches_the_built_in_demo_suite(self):
        data = json.loads((ROOT / "examples" / "tasks.json").read_text(encoding="utf-8"))
        self.assertEqual(data, demo_suite().to_dict())

    def test_example_proof_is_whole_and_matches_its_tasks(self):
        code, out, _ = cli("verify", str(ROOT / "examples" / "proof.json"), "--tasks", str(ROOT / "examples" / "tasks.json"))
        self.assertEqual(code, 0, out)

    def test_example_proof_is_exactly_what_the_example_agent_records_today(self):
        with tempfile.TemporaryDirectory() as d:
            fresh = os.path.join(d, "fresh.json")
            cli("run", str(ROOT / "examples" / "tasks.json"), "--agent", "%s:support_agent" % (ROOT / "examples" / "agent.py"),
                "-n", "10", "--save", fresh, "--label", "support desk (simulated)")
            old = json.loads((ROOT / "examples" / "proof.json").read_text(encoding="utf-8"))
            new = json.loads(Path(fresh).read_text(encoding="utf-8"))
        for doc in (old, new):  # only the clock and the path differ between recordings
            doc["agent"] = ""
            for case in doc["cases"]:
                for trial in case["trials"]:
                    trial["ms"] = 0
        self.assertEqual(old, new)

    def test_committed_json_repair_proof_is_proven_against_a_90_percent_target(self):
        base = ROOT / "examples" / "dogfood"
        code, out, _ = cli("replay", str(base / "proof.json"), "--tasks", str(base / "tasks.json"), "--target", "0.9")
        self.assertEqual(code, 0, out)
        self.assertIn("verdict: PROVEN", out)
        self.assertEqual(json.loads((base / "proof.json").read_text(encoding="utf-8"))["runs"], 40)

    def test_replaying_the_example_proof_matches_the_demo_verdicts(self):
        code, out, _ = cli("replay", str(ROOT / "examples" / "proof.json"), "--tasks", str(ROOT / "examples" / "tasks.json"), "--json")
        data = json.loads(out)
        verdicts = {c["id"]: c["verdict"] for c in data["cases"]}
        self.assertEqual(verdicts, {"refund-status": "SOLID", "extract-total": "FLAKY",
                                    "summarize-ticket": "UNSTEADY", "classify-ticket": "BROKEN"})
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
