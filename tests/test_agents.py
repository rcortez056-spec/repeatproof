import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from repeatproof.agents import CommandAgent, load_callable
from repeatproof.errors import AgentError, AgentLoadError
from repeatproof.runner import run_suite, run_trial
from repeatproof.taskfile import Case, make_suite

PY = sys.executable


def cmd(script, **kw):
    return CommandAgent([PY, "-c", textwrap.dedent(script)], **kw)


class CommandAgentTests(unittest.TestCase):
    def test_prompt_goes_in_and_reply_comes_out(self):
        self.assertEqual(cmd("import sys; print(sys.stdin.read().upper())")("hello"), "HELLO")

    def test_only_one_trailing_newline_is_removed(self):
        self.assertEqual(cmd("print('a\\n')")("x"), "a\n")

    def test_windows_line_ending_is_removed(self):
        self.assertEqual(cmd("import sys; sys.stdout.write('a\\r\\n')")("x"), "a")

    def test_case_and_run_are_in_the_environment(self):
        agent = cmd("import os; print(os.environ['REPEATPROOF_CASE'], os.environ['REPEATPROOF_RUN'])")
        trial = run_trial(agent, "refund", "x", 7)
        self.assertEqual(trial.text, "refund 7")

    def test_nonzero_exit_is_an_error_with_the_last_stderr_line(self):
        trial = run_trial(cmd("import sys; sys.stderr.write('warming up\\nbroke here\\n'); sys.exit(3)"), "a", "x", 1)
        self.assertEqual(trial.error[0], "AgentError")
        self.assertIn("code 3", trial.error[1])
        self.assertIn("broke here", trial.error[1])

    def test_timeout(self):
        trial = run_trial(cmd("import time; time.sleep(5)", timeout=0.3), "a", "x", 1)
        self.assertEqual(trial.error[0], "TimeoutError")

    def test_command_that_does_not_exist(self):
        trial = run_trial(CommandAgent(["definitely-not-a-real-command-xyz"]), "a", "x", 1)
        self.assertEqual(trial.error[0], "AgentError")
        self.assertIn("could not start", trial.error[1])

    def test_json_output_keeps_the_stop_reason(self):
        script = "import json; print(json.dumps({'stop_reason': 'max_tokens', 'content': [{'type': 'text', 'text': 'cut'}]}))"
        trial = run_trial(cmd(script, json_output=True), "a", "x", 1)
        self.assertEqual((trial.text, trial.finish), ("cut", "truncated"))

    def test_json_output_that_is_not_json(self):
        trial = run_trial(cmd("print('plain')", json_output=True), "a", "x", 1)
        self.assertIn("valid JSON", trial.error[1])

    def test_string_command_is_split(self):
        agent = CommandAgent("%s -c \"print('ok')\"" % PY.replace("\\", "/"))
        self.assertEqual(agent("x"), "ok")

    def test_empty_command(self):
        for bad in ("", "   ", []):
            with self.assertRaises(AgentLoadError):
                CommandAgent(bad)

    def test_utf8_round_trip(self):
        self.assertEqual(cmd("import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())")("caf\u00e9 \u2713"), "caf\u00e9 \u2713")

    def test_works_inside_run_suite(self):
        s = make_suite("s", [Case("a", "hi", ({"type": "contains", "value": "HI"},))])
        proof = run_suite(s, cmd("import sys; print(sys.stdin.read().upper())"), 3)
        self.assertEqual([t.text for t in proof.cases[0].trials], ["HI"] * 3)


class LoadCallableTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)

    def write(self, name, body):
        path = self.root / name
        path.write_text(textwrap.dedent(body), encoding="utf-8")
        return path

    def test_load_from_a_file(self):
        path = self.write("my_agent.py", "def run(prompt):\n    return 'got ' + prompt\n")
        self.assertEqual(load_callable("%s:run" % path)("x"), "got x")

    def test_file_can_import_a_sibling(self):
        self.write("helper_mod_rp.py", "VALUE = 'from helper'\n")
        path = self.write("uses_helper.py", "import helper_mod_rp\ndef run(prompt):\n    return helper_mod_rp.VALUE\n")
        self.assertEqual(load_callable("%s:run" % path)("x"), "from helper")
        self.assertNotIn(str(self.root), sys.path)
        sys.modules.pop("helper_mod_rp", None)

    def test_load_from_an_installed_module(self):
        self.assertIs(load_callable("json:dumps"), json.dumps)

    def test_missing_function(self):
        path = self.write("a.py", "x = 1\n")
        with self.assertRaisesRegex(AgentLoadError, "no function called 'run'"):
            load_callable("%s:run" % path)

    def test_name_that_is_not_callable(self):
        path = self.write("a.py", "run = 5\n")
        with self.assertRaisesRegex(AgentLoadError, "no function"):
            load_callable("%s:run" % path)

    def test_missing_file(self):
        with self.assertRaisesRegex(AgentLoadError, "not found"):
            load_callable(str(self.root / "gone.py") + ":run")

    def test_missing_module(self):
        with self.assertRaisesRegex(AgentLoadError, "importing no_such_module_rp failed"):
            load_callable("no_such_module_rp:run")

    def test_file_that_fails_on_import(self):
        path = self.write("bad.py", "raise RuntimeError('boom')\n")
        with self.assertRaisesRegex(AgentLoadError, "boom"):
            load_callable("%s:run" % path)

    def test_badly_shaped_names(self):
        for spec in ("nocolon", ":run", "mod:", "", None, 5):
            with self.assertRaises(AgentLoadError, msg=repr(spec)):
                load_callable(spec)


if __name__ == "__main__":
    unittest.main()
