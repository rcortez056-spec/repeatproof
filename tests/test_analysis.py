import unittest

from repeatproof import analysis as A
from repeatproof.proof import CaseRecord, Proof, Trial
from repeatproof.reply import COMPLETE, TRUNCATED, UNKNOWN
from repeatproof.taskfile import Case, make_suite

HAS_X = {"type": "contains", "value": "x"}


def case(*checks):
    return Case("c", "p", tuple(checks) or (HAS_X,))


def trial(n=1, text="x", finish=COMPLETE, reason="stop", tools=(), error=None):
    return Trial(n, text, finish, reason, tools, error, 1)


class EvaluateTrialTests(unittest.TestCase):
    def test_pass(self):
        r = A.evaluate_trial(case(), trial())
        self.assertEqual((r.passed, r.reasons, r.warnings), (True, (), ()))

    def test_failed_check_gives_reason(self):
        r = A.evaluate_trial(case(), trial(text="nope"))
        self.assertFalse(r.passed)
        self.assertEqual(r.reasons, ("contains: the reply does not contain 'x'",))

    def test_every_failed_check_is_listed(self):
        r = A.evaluate_trial(case(HAS_X, {"type": "min_chars", "value": 50}), trial(text="nope"))
        self.assertEqual(len(r.reasons), 2)

    def test_error_trial_fails_without_running_checks(self):
        r = A.evaluate_trial(case(), trial(text="", finish=UNKNOWN, error=("TimeoutError", "took 31s")))
        self.assertEqual((r.passed, r.errored), (False, True))
        self.assertEqual(r.reasons, ("error: TimeoutError: took #s",))

    def test_error_without_message(self):
        r = A.evaluate_trial(case(), trial(error=("KeyError", "")))
        self.assertEqual(r.reasons, ("error: KeyError",))

    def test_truncated_reply_fails_even_if_checks_would_pass(self):
        r = A.evaluate_trial(case(), trial(text="x", finish=TRUNCATED, reason="length"))
        self.assertFalse(r.passed)
        self.assertTrue(r.cut_off)
        self.assertEqual(r.reasons, ("cut off: the model stopped on 'length'",))

    def test_truncated_while_calling_a_tool(self):
        r = A.evaluate_trial(case(), trial(finish=TRUNCATED, reason="max_tokens", tools=(("send", '{"to"'),)))
        self.assertIn("while writing a tool call", r.reasons[0])

    def test_bad_tool_arguments_fail_the_run(self):
        r = A.evaluate_trial(case(), trial(tools=(("send", '{"to": '),)))
        self.assertFalse(r.passed)
        self.assertIn("bad tool call 'send': arguments are not valid JSON", r.reasons)

    def test_good_tool_arguments_pass(self):
        self.assertTrue(A.evaluate_trial(case(), trial(tools=(("send", '{"to": "a"}'),))).passed)

    def test_cut_json_is_only_a_warning(self):
        r = A.evaluate_trial(case({"type": "contains", "value": "a"}), trial(text='{"a": 1, "b": '))
        self.assertTrue(r.passed)
        self.assertEqual(len(r.warnings), 1)

    def test_open_fence_is_only_a_warning(self):
        r = A.evaluate_trial(case({"type": "contains", "value": "x"}), trial(text="x\n```py\ncode"))
        self.assertTrue(r.passed)
        self.assertIn("code fence", r.warnings[0])

    def test_strict_turns_warnings_into_failures(self):
        r = A.evaluate_trial(case({"type": "contains", "value": "a"}), trial(text='{"a": 1, "b": '), strict=True)
        self.assertFalse(r.passed)
        self.assertTrue(r.reasons[0].startswith("strict: "))

    def test_numbers_in_reasons_are_normalized(self):
        a = A.evaluate_trial(case(), trial(error=("TimeoutError", "took 31s")))
        b = A.evaluate_trial(case(), trial(error=("TimeoutError", "took 45s")))
        self.assertEqual(a.reasons, b.reasons)

    def test_python_check_is_used(self):
        r = A.evaluate_trial(case(lambda t: len(t) > 3), trial(text="ab"))
        self.assertFalse(r.passed)


class VerdictTests(unittest.TestCase):
    def agree(self, sim):
        from repeatproof.stats import Agreement
        return Agreement(5, 2, 0.6, sim)

    def test_each_verdict(self):
        v = A.verdict_for
        self.assertEqual(v(1, 1, None, 0.8), A.NO_DATA)
        self.assertEqual(v(10, 0, self.agree(1), 0.8), A.BROKEN)
        self.assertEqual(v(10, 7, self.agree(1), 0.8), A.FLAKY)
        self.assertEqual(v(10, 10, self.agree(0.5), 0.8), A.UNSTEADY)
        self.assertEqual(v(10, 10, self.agree(0.9), 0.8), A.SOLID)

    def test_similarity_exactly_at_the_limit_is_steady(self):
        self.assertEqual(A.verdict_for(10, 10, self.agree(0.8), 0.8), A.SOLID)

    def test_steadiness_check_can_be_turned_off(self):
        self.assertEqual(A.verdict_for(10, 10, self.agree(0.0), 0), A.SOLID)

    def test_flaky_wins_over_unsteady(self):
        self.assertEqual(A.verdict_for(10, 9, self.agree(0.1), 0.8), A.FLAKY)


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        s = A.Settings()
        self.assertEqual((s.confidence, s.target, s.min_similarity, s.strict), (0.95, None, 0.8, False))

    def test_bad_values(self):
        for kw in ({"confidence": 1}, {"confidence": True}, {"target": 1}, {"target": 0}, {"target": True},
                   {"min_similarity": 1.5}, {"min_similarity": -0.1}):
            with self.assertRaises(ValueError, msg=str(kw)):
                A.Settings(**kw)


def proof_of(rows):
    """rows: {case id: list of texts}"""
    cases = tuple(CaseRecord(i, "p", tuple(Trial(n, t, COMPLETE, "stop", (), None, 1) for n, t in enumerate(texts, 1))) for i, texts in rows.items())
    return Proof("L", len(next(iter(rows.values()))), cases)


def suite_of(ids, check=HAS_X):
    return make_suite("S", [Case(i, "p", (check,)) for i in ids])


class AnalyzeTests(unittest.TestCase):
    def test_all_solid_passes(self):
        r = A.analyze(proof_of({"a": ["x"] * 5, "b": ["xx"] * 5}), suite_of("ab"))
        self.assertEqual((r.verdict, r.reasons), (A.PASS, ()))
        self.assertTrue(A.passed(r))
        self.assertEqual(r.counts()[A.SOLID], 2)

    def test_one_flaky_case_fails_the_suite(self):
        r = A.analyze(proof_of({"a": ["x"] * 5, "b": ["x", "x", "no", "x", "x"]}), suite_of("ab"))
        self.assertEqual(r.verdict, A.FAIL)
        self.assertIn("b", r.reasons[0])
        self.assertEqual(r.case("b").verdict, A.FLAKY)
        self.assertEqual(r.case("b").passes, 4)

    def test_failures_are_grouped_and_counted(self):
        r = A.analyze(proof_of({"a": ["no", "no", "x", "zz", "x"]}), suite_of("a"))
        self.assertEqual(r.case("a").failures, (("contains: the reply does not contain 'x'", 3),))

    def test_unsteady_when_all_pass_but_answers_differ(self):
        texts = ["x apples and pears", "x completely different words", "x lorem ipsum dolor", "x zzz", "x qqq"]
        r = A.analyze(proof_of({"a": texts}), suite_of("a"))
        self.assertEqual(r.case("a").verdict, A.UNSTEADY)

    def test_result_has_range(self):
        c = A.analyze(proof_of({"a": ["x"] * 10}), suite_of("a")).case("a")
        self.assertAlmostEqual(c.low, 0.7225, places=3)
        self.assertEqual((c.rate, c.high), (1.0, 1.0))

    def test_proof_with_unknown_case_is_an_error(self):
        with self.assertRaises(KeyError):
            A.analyze(proof_of({"zzz": ["x"] * 3}), suite_of("a"))

    def test_error_trials_are_counted(self):
        trials = (Trial(1, "x", COMPLETE, None, (), None, 1), Trial(2, "", UNKNOWN, None, (), ("OSError", "down"), 1))
        r = A.analyze(Proof("L", 2, (CaseRecord("a", "p", trials),)), suite_of("a"))
        self.assertEqual((r.case("a").errors, r.case("a").passes), (1, 1))

    def test_cut_off_trials_are_counted(self):
        trials = (Trial(1, "x", COMPLETE, "stop", (), None, 1), Trial(2, "x", TRUNCATED, "length", (), None, 1))
        c = A.analyze(Proof("L", 2, (CaseRecord("a", "p", trials),)), suite_of("a")).case("a")
        self.assertEqual((c.cut_off, c.passes), (1, 1))

    def test_all_error_trials_make_a_broken_case_with_no_agreement(self):
        trials = tuple(Trial(i, "", UNKNOWN, None, (), ("OSError", "down"), 1) for i in (1, 2))
        c = A.analyze(Proof("L", 2, (CaseRecord("a", "p", trials),)), suite_of("a")).case("a")
        self.assertEqual(c.verdict, A.BROKEN)
        self.assertIsNone(c.agreement)


class TargetTests(unittest.TestCase):
    def settings(self, target=0.9):
        return A.Settings(target=target)

    def test_proven(self):
        r = A.analyze(proof_of({"a": ["x"] * 40}), suite_of("a"), self.settings())
        self.assertEqual((r.verdict, r.case("a").gate), (A.PROVEN, "proven"))
        self.assertTrue(A.passed(r))

    def test_not_settled_says_how_many_more_runs(self):
        r = A.analyze(proof_of({"a": ["x"] * 10}), suite_of("a"), self.settings())
        self.assertEqual((r.verdict, r.case("a").gate), (A.NOT_SETTLED, "unsettled"))
        self.assertIsNotNone(r.case("a").more_runs)
        self.assertIn("more runs", r.reasons[0])
        self.assertFalse(A.passed(r))

    def test_failed_when_the_whole_range_is_below(self):
        r = A.analyze(proof_of({"a": ["no"] * 10}), suite_of("a"), self.settings())
        self.assertEqual((r.verdict, r.case("a").gate), (A.FAILED, "below"))
        self.assertIn("under 90%", r.reasons[0])

    def test_a_flaky_case_can_still_be_proven_against_a_low_target(self):
        rows = {"a": ["x"] * 45 + ["no"] * 5}
        r = A.analyze(proof_of(rows), suite_of("a"), self.settings(0.7))
        self.assertEqual((r.case("a").verdict, r.verdict), (A.FLAKY, A.PROVEN))

    def test_unsteady_still_fails_with_a_target(self):
        texts = ["x " + w * 8 for w in "abcdefghijklmnopqrstuvwxyzabcdefghijklmn"]
        r = A.analyze(proof_of({"a": texts}), suite_of("a"), self.settings())
        self.assertEqual(r.verdict, A.FAILED)
        self.assertIn("disagree", r.reasons[0])

    def test_settings_are_kept_on_the_result(self):
        r = A.analyze(proof_of({"a": ["x"] * 5}), suite_of("a"), self.settings())
        self.assertEqual(r.settings.target, 0.9)


if __name__ == "__main__":
    unittest.main()
