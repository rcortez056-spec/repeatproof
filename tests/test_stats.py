import unittest

from repeatproof import stats


class WilsonTests(unittest.TestCase):
    def test_all_passed(self):
        low, high = stats.wilson(10, 10)
        self.assertAlmostEqual(low, 0.7225, places=3)
        self.assertEqual(high, 1.0)

    def test_none_passed(self):
        low, high = stats.wilson(0, 10)
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 0.2775, places=3)

    def test_middle(self):
        low, high = stats.wilson(7, 10)
        self.assertAlmostEqual(low, 0.3968, places=3)
        self.assertAlmostEqual(high, 0.8922, places=3)

    def test_more_confidence_is_wider(self):
        a = stats.wilson(5, 10, 0.90)
        b = stats.wilson(5, 10, 0.99)
        self.assertLess(b[0], a[0])
        self.assertGreater(b[1], a[1])

    def test_more_runs_is_narrower(self):
        small = stats.wilson(8, 10)
        large = stats.wilson(80, 100)
        self.assertLess(large[1] - large[0], small[1] - small[0])

    def test_one_run(self):
        low, high = stats.wilson(1, 1)
        self.assertGreater(low, 0.0)
        self.assertEqual(high, 1.0)

    def test_bounds_stay_in_range(self):
        for runs in (1, 2, 5, 50):
            for passes in range(runs + 1):
                low, high = stats.wilson(passes, runs)
                self.assertTrue(0.0 <= low <= passes / runs <= high <= 1.0)

    def test_rejects_bad_counts(self):
        for args in ((-1, 5), (6, 5), (1, 0), (True, 5), (1.5, 5), (1, "5")):
            with self.assertRaises(ValueError, msg=str(args)):
                stats.wilson(*args)

    def test_rejects_bad_confidence(self):
        for c in (0, 1, -0.5, 1.5, True, "0.95", None):
            with self.assertRaises(ValueError, msg=str(c)):
                stats.wilson(5, 10, c)

    def test_z_for_95(self):
        self.assertAlmostEqual(stats.z_for(0.95), 1.96, places=2)


class PlanningTests(unittest.TestCase):
    def test_clean_runs_for_95(self):
        self.assertEqual(stats.clean_runs_for_target(0.95), 73)

    def test_clean_runs_for_90(self):
        self.assertEqual(stats.clean_runs_for_target(0.90), 35)

    def test_clean_runs_really_reach_target(self):
        n = stats.clean_runs_for_target(0.9)
        self.assertGreaterEqual(stats.wilson(n, n)[0], 0.9)
        self.assertLess(stats.wilson(n - 1, n - 1)[0], 0.9)

    def test_clean_runs_rejects_bad_target(self):
        for t in (0, 1, -1, 2, True, "0.9"):
            with self.assertRaises(ValueError):
                stats.clean_runs_for_target(t)

    def test_runs_for_margin(self):
        self.assertEqual(stats.runs_for_margin(0.05), 381)
        self.assertEqual(stats.runs_for_margin(0.1), 93)

    def test_runs_for_margin_shrinks_when_rate_is_extreme(self):
        self.assertLess(stats.runs_for_margin(0.05, rate=0.95), stats.runs_for_margin(0.05, rate=0.5))

    def test_runs_for_margin_rejects_bad_input(self):
        for margin in (0, -0.1, 0.6, True):
            with self.assertRaises(ValueError):
                stats.runs_for_margin(margin)
        with self.assertRaises(ValueError):
            stats.runs_for_margin(0.1, rate=1.5)

    def test_more_runs_to_decide(self):
        self.assertEqual(stats.more_runs_to_decide(9, 10, 0.8), 44)

    def test_more_runs_none_when_hopeless(self):
        self.assertIsNone(stats.more_runs_to_decide(90, 100, 0.9))

    def test_more_runs_already_decided_costs_one(self):
        self.assertGreaterEqual(stats.more_runs_to_decide(0, 20, 0.9), 1)


class AnswerTests(unittest.TestCase):
    def test_normalize_collapses_space_and_case(self):
        self.assertEqual(stats.normalize_answer("  Hello \n  WORLD "), "hello world")

    def test_similarity_identical(self):
        self.assertEqual(stats.similarity("abc", "abc"), 1.0)

    def test_similarity_partial(self):
        self.assertAlmostEqual(stats.similarity("abc", "abd"), 2 / 3)

    def test_similarity_empty_against_text(self):
        self.assertEqual(stats.similarity("", "abc"), 0.0)

    def test_similarity_both_empty(self):
        self.assertEqual(stats.similarity("", ""), 1.0)

    def test_agreement_all_same(self):
        a = stats.agreement(["Yes", "yes", " YES "])
        self.assertEqual((a.answers, a.distinct, a.modal_share, a.min_similarity), (3, 1, 1.0, 1.0))

    def test_agreement_split(self):
        a = stats.agreement(["a", "a", "b"])
        self.assertEqual(a.distinct, 2)
        self.assertAlmostEqual(a.modal_share, 2 / 3)
        self.assertEqual(a.min_similarity, 0.0)

    def test_agreement_tie_goes_to_first_seen(self):
        a = stats.agreement(["abcd", "abce"])
        self.assertAlmostEqual(a.min_similarity, 0.75)

    def test_agreement_needs_answers(self):
        with self.assertRaises(ValueError):
            stats.agreement([])

    def test_agreement_uses_lowest_similarity(self):
        a = stats.agreement(["same text here", "same text here", "same text her", "zzzzzzzz"])
        self.assertLess(a.min_similarity, 0.2)


if __name__ == "__main__":
    unittest.main()
