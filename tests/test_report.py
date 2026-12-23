import json
import unittest

from repeatproof import analysis as A
from repeatproof import comparison as C
from repeatproof import report as R
from repeatproof.demo import demo_suite, simulated_agent
from repeatproof.runner import run_suite
from tests.test_analysis import HAS_X, proof_of, suite_of


def demo_result(**settings):
    proof = run_suite(demo_suite(), simulated_agent, 10, label="demo")
    return A.analyze(proof, demo_suite(), A.Settings(**settings))


class ComparisonTests(unittest.TestCase):
    def result(self, passes, runs=40):
        texts = ["x"] * passes + ["no"] * (runs - passes)
        return A.analyze(proof_of({"a": texts}), suite_of("a"))

    def test_clearly_worse(self):
        cmp = C.compare(self.result(40), self.result(10))
        self.assertEqual((cmp.verdict, cmp.changes[0].status), (C.REGRESSED, C.WORSE))

    def test_clearly_better(self):
        cmp = C.compare(self.result(10), self.result(40))
        self.assertEqual((cmp.verdict, cmp.changes[0].status), (C.IMPROVED, C.BETTER))

    def test_small_difference_is_noise(self):
        cmp = C.compare(self.result(38), self.result(35))
        self.assertEqual((cmp.verdict, cmp.changes[0].status), (C.NO_CHANGE, C.SAME))

    def test_same_results(self):
        self.assertEqual(C.compare(self.result(30), self.result(30)).verdict, C.NO_CHANGE)

    def test_added_and_removed_cases(self):
        before = A.analyze(proof_of({"a": ["x"] * 5}), suite_of("a"))
        after = A.analyze(proof_of({"b": ["x"] * 5}), suite_of("b"))
        cmp = C.compare(before, after)
        self.assertEqual(sorted((c.id, c.status) for c in cmp.changes), [("a", C.REMOVED), ("b", C.ADDED)])
        self.assertEqual(cmp.verdict, C.NO_CHANGE)

    def test_a_regression_anywhere_wins(self):
        before = A.analyze(proof_of({"a": ["x"] * 40, "b": ["no"] * 40}), suite_of("ab"))
        after = A.analyze(proof_of({"a": ["no"] * 40, "b": ["x"] * 40}), suite_of("ab"))
        self.assertEqual(C.compare(before, after).verdict, C.REGRESSED)

    def test_counts(self):
        before = A.analyze(proof_of({"a": ["x"] * 40, "b": ["no"] * 40}), suite_of("ab"))
        after = A.analyze(proof_of({"a": ["x"] * 40, "b": ["x"] * 40}), suite_of("ab"))
        cmp = C.compare(before, after)
        self.assertEqual((cmp.count(C.BETTER), cmp.count(C.SAME)), (1, 1))

    def test_more_cut_off_replies_are_noted_even_without_a_clear_change(self):
        from repeatproof.proof import CaseRecord, Proof, Trial
        def proof(cut):
            trials = tuple(Trial(i, "x", "truncated" if i <= cut else "complete", "length", (), None, 1) for i in range(1, 41))
            return Proof("L", 40, (CaseRecord("a", "p", trials),))
        cmp = C.compare(A.analyze(proof(0), suite_of("a")), A.analyze(proof(3), suite_of("a")))
        self.assertIn("cut-off replies went from 0 to 3", cmp.changes[0].note)


class TextReportTests(unittest.TestCase):
    def test_header_table_and_verdict(self):
        text = R.render_text(demo_result())
        self.assertIn("repeatproof: demo - 4 cases x 10 runs each", text)
        self.assertIn("refund-status", text)
        self.assertIn("10/10", text)
        self.assertIn("72.2% - 100.0%", text)
        self.assertIn("verdict: FAIL", text)

    def test_counts_line(self):
        self.assertIn("Solid 1  Flaky 1  Unsteady 1  Broken 1  No data 0", R.render_text(demo_result()))

    def test_what_went_wrong_section(self):
        text = R.render_text(demo_result())
        self.assertIn("what went wrong:", text)
        self.assertIn("extract-total  2x  cut off: the model stopped on 'length'", text)

    def test_notice_is_shown(self):
        self.assertIn("Simulated agent", R.render_text(demo_result(), "Simulated agent: nothing real."))

    def test_target_column_appears_with_a_target(self):
        text = R.render_text(demo_result(target=0.9))
        self.assertIn("vs target", text)
        self.assertIn("target 90.0%", text)

    def test_steadiness_off_is_said(self):
        self.assertIn("steadiness check off", R.render_text(demo_result(min_similarity=0)))

    def test_passing_report_has_the_honest_line(self):
        result = A.analyze(proof_of({"a": ["x"] * 5}), suite_of("a"))
        text = R.render_text(result)
        self.assertIn("verdict: PASS", text)
        self.assertIn("not every future one", text)
        self.assertNotIn("what went wrong", text)

    def test_warnings_are_shown(self):
        result = A.analyze(proof_of({"a": ['{"x": '] * 5}), suite_of("a"))
        self.assertIn("warning: the reply looks like JSON that is never closed", R.render_text(result))

    def test_output_is_plain_ascii_apart_from_model_text(self):
        result = A.analyze(proof_of({"a": ["x"] * 5}), suite_of("a"))
        R.render_text(result).encode("ascii")


class JsonAndMarkdownTests(unittest.TestCase):
    def test_json_is_valid_and_complete(self):
        data = json.loads(R.render_json(demo_result(target=0.5)))
        self.assertEqual((data["verdict"], data["runs"], len(data["cases"])), ("FAILED", 10, 4))
        self.assertEqual(data["counts"]["BROKEN"], 1)
        flaky = next(c for c in data["cases"] if c["id"] == "extract-total")
        self.assertEqual((flaky["passes"], flaky["cut_off"], flaky["verdict"]), (7, 2, "FLAKY"))
        self.assertEqual(data["settings"]["target"], 0.5)

    def test_json_of_a_clean_run(self):
        data = json.loads(R.render_json(A.analyze(proof_of({"a": ["x"] * 5}), suite_of("a"))))
        self.assertEqual((data["verdict"], data["cases"][0]["failures"], data["reasons"]), ("PASS", [], []))

    def test_markdown_table(self):
        md = R.render_markdown(demo_result())
        self.assertTrue(md.startswith("### repeatproof: FAIL"))
        self.assertIn("| case | passed | rate | likely range | alike | verdict |", md)
        self.assertIn("<details>", md)

    def test_markdown_escapes_pipes(self):
        result = A.analyze(proof_of({"a|b": ["x"] * 3}), suite_of(["a|b"]))
        self.assertIn("a\\|b", R.render_markdown(result))

    def test_compare_text_and_json(self):
        before = A.analyze(proof_of({"a": ["x"] * 40}), suite_of("a"))
        after = A.analyze(proof_of({"a": ["no"] * 40}), suite_of("a"))
        cmp = C.compare(before, after)
        text = R.render_compare_text(before, after, cmp)
        self.assertIn("verdict: REGRESSED", text)
        self.assertIn("40/40", text)
        data = json.loads(R.render_compare_json(before, after, cmp))
        self.assertEqual(data["cases"][0]["change"], "worse")


if __name__ == "__main__":
    unittest.main()
