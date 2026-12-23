import threading
import unittest

from repeatproof.reply import COMPLETE, TRUNCATED, UNKNOWN, Reply
from repeatproof.runner import count_calls, current_trial, run_suite, run_trial
from repeatproof.taskfile import Case, make_suite

CHECK = {"type": "contains", "value": "x"}


def suite(*ids):
    return make_suite("s", [Case(i, "prompt " + i, (CHECK,)) for i in (ids or ("a", "b"))])


class RunTrialTests(unittest.TestCase):
    def test_string_reply(self):
        t = run_trial(lambda p: "echo " + p, "a", "hi", 1)
        self.assertEqual((t.n, t.text, t.finish, t.error), (1, "echo hi", UNKNOWN, None))

    def test_reply_object_is_kept(self):
        t = run_trial(lambda p: Reply("cut", TRUNCATED, "length", (("f", "{}"),)), "a", "hi", 2)
        self.assertEqual((t.finish, t.reason, t.tools), (TRUNCATED, "length", (("f", "{}"),)))

    def test_raw_api_dict(self):
        raw = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}
        t = run_trial(lambda p: raw, "a", "hi", 1)
        self.assertEqual((t.text, t.finish), ("ok", COMPLETE))

    def test_exception_is_recorded_not_raised(self):
        def boom(prompt):
            raise TimeoutError("took 31s")
        t = run_trial(boom, "a", "hi", 1)
        self.assertEqual(t.error, ("TimeoutError", "took 31s"))
        self.assertEqual(t.text, "")

    def test_unusable_return_is_recorded_as_error(self):
        t = run_trial(lambda p: 42, "a", "hi", 1)
        self.assertEqual(t.error[0], "TypeError")
        self.assertIn("int", t.error[1])

    def test_keyboard_interrupt_is_not_swallowed(self):
        def stop(prompt):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            run_trial(stop, "a", "hi", 1)

    def test_current_trial_is_set_during_the_call_only(self):
        seen = []
        run_trial(lambda p: seen.append(current_trial()) or "x", "case-1", "hi", 4)
        self.assertEqual(seen, [("case-1", 4)])
        self.assertIsNone(current_trial())

    def test_current_trial_is_reset_after_an_error(self):
        run_trial(lambda p: 1 / 0, "a", "hi", 1)
        self.assertIsNone(current_trial())

    def test_redaction_covers_reply_error_and_tool_arguments(self):
        redact = lambda s: s.replace("SECRET", "[redacted]")
        t = run_trial(lambda p: Reply("my SECRET", COMPLETE, None, (("f", '{"k": "SECRET"}'),)), "a", "hi", 1, redact)
        self.assertEqual(t.text, "my [redacted]")
        self.assertEqual(t.tools, (("f", '{"k": "[redacted]"}'),))
        def fail(prompt):
            raise ValueError("bad SECRET")
        e = run_trial(fail, "a", "hi", 1, redact)
        self.assertEqual(e.error, ("ValueError", "bad [redacted]"))

    def test_non_json_tool_arguments_are_stored_as_text(self):
        t = run_trial(lambda p: Reply("", COMPLETE, None, (("f", object()),)), "a", "hi", 1)
        self.assertIsInstance(t.tools[0][1], str)


class RunSuiteTests(unittest.TestCase):
    def test_every_case_runs_every_time(self):
        calls = []
        proof = run_suite(suite(), lambda p: calls.append(p) or "x", 4)
        self.assertEqual(len(calls), 8)
        self.assertEqual([len(c.trials) for c in proof.cases], [4, 4])
        self.assertEqual([t.n for t in proof.cases[0].trials], [1, 2, 3, 4])

    def test_prompts_and_labels_are_recorded(self):
        proof = run_suite(suite("a"), lambda p: "x", 2, label="my label", agent_name="m:f")
        self.assertEqual((proof.label, proof.agent, proof.runs), ("my label", "m:f", 2))
        self.assertEqual(proof.cases[0].prompt, "prompt a")

    def test_label_defaults_to_suite_name(self):
        self.assertEqual(run_suite(suite(), lambda p: "x", 2).label, "s")

    def test_prompt_is_redacted_in_the_proof_but_not_sent_redacted(self):
        sent = []
        s = make_suite("s", [Case("a", "token SECRET", (CHECK,))])
        proof = run_suite(s, lambda p: sent.append(p) or "x", 2, redact=lambda t: t.replace("SECRET", "[redacted]"))
        self.assertEqual(sent, ["token SECRET"] * 2)
        self.assertEqual(proof.cases[0].prompt, "token [redacted]")

    def test_workers_keep_results_in_order(self):
        def agent(prompt):
            case, n = current_trial()
            return "%s-%d" % (case, n)
        proof = run_suite(suite("a", "b", "c"), agent, 5, workers=4)
        for rec in proof.cases:
            self.assertEqual([t.text for t in rec.trials], ["%s-%d" % (rec.id, i) for i in range(1, 6)])

    def test_workers_really_run_together(self):
        barrier = threading.Barrier(3, timeout=5)

        def agent(prompt):
            barrier.wait()  # only returns once three calls are waiting at the same moment
            return "x"
        proof = run_suite(suite("a"), agent, 3, workers=3)
        self.assertTrue(all(t.error is None for t in proof.cases[0].trials))

    def test_errors_do_not_stop_the_other_runs(self):
        def agent(prompt):
            if current_trial()[1] == 2:
                raise RuntimeError("one bad run")
            return "x"
        proof = run_suite(suite("a"), agent, 4)
        self.assertEqual([t.error is not None for t in proof.cases[0].trials], [False, True, False, False])

    def test_bad_arguments(self):
        for runs in (0, 1, -3, 2.5, True, "5"):
            with self.assertRaises(ValueError, msg=repr(runs)):
                run_suite(suite(), lambda p: "x", runs)
        for workers in (0, -1, True):
            with self.assertRaises(ValueError):
                run_suite(suite(), lambda p: "x", 2, workers=workers)

    def test_count_calls(self):
        self.assertEqual(count_calls(suite("a", "b", "c"), 7), 21)


if __name__ == "__main__":
    unittest.main()
