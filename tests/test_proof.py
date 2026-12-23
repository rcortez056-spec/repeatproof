import json
import tempfile
import unittest
from pathlib import Path

from repeatproof import proof as P
from repeatproof.errors import ProofFileError, StaleProof
from repeatproof.taskfile import Case, make_suite

CHECK = {"type": "contains", "value": "x"}


def make_proof(runs=3, prompt="p"):
    trials = tuple(P.Trial(i, "x" * i, "complete", "stop", (("tool", '{"a": 1}'),), None, 5) for i in range(1, runs + 1))
    return P.Proof("label", runs, (P.CaseRecord("a", prompt, trials),), "mod:func")


def suite(prompt="p", ids=("a",)):
    return make_suite("s", [Case(i, prompt, (CHECK,)) for i in ids])


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "proof.json"

    def test_save_then_load(self):
        proof = make_proof()
        P.save(proof, self.path)
        self.assertEqual(P.load(self.path), proof)

    def test_error_trials_round_trip(self):
        trial = P.Trial(1, "", "unknown", None, (), ("TimeoutError", "too slow"), 9)
        proof = P.Proof("l", 1, (P.CaseRecord("a", "p", (trial,)),))
        P.save(proof, self.path)
        self.assertEqual(P.load(self.path).cases[0].trials[0].error, ("TimeoutError", "too slow"))

    def test_file_is_sorted_and_stable(self):
        P.save(make_proof(), self.path)
        first = self.path.read_bytes()
        P.save(make_proof(), self.path)
        self.assertEqual(first, self.path.read_bytes())
        keys = list(json.loads(first))
        self.assertEqual(keys, sorted(keys))

    def test_no_temp_file_left_behind(self):
        P.save(make_proof(), self.path)
        self.assertEqual([p.name for p in Path(self.dir.name).iterdir()], ["proof.json"])

    def test_lone_surrogates_survive(self):
        trial = P.Trial(1, "bad \ud800 text", "complete")
        proof = P.Proof("l", 1, (P.CaseRecord("a", "p \udc00", (trial,)),))
        P.save(proof, self.path)
        self.assertEqual(P.load(self.path), proof)

    def test_unwritable_path(self):
        with self.assertRaises(ProofFileError):
            P.save(make_proof(), Path(self.dir.name) / "nope" / "proof.json")


class LoadErrorTests(unittest.TestCase):
    def setUp(self):
        self.base = P.to_dict(make_proof())

    def load(self, obj):
        return P.from_dict(obj, "test")

    def edited(self, fn):
        obj = json.loads(json.dumps(self.base))
        fn(obj)
        return obj

    def test_clean_object_loads(self):
        self.assertEqual(self.load(self.base).runs, 3)

    def test_edited_prompt_is_caught(self):
        obj = self.edited(lambda o: o["cases"][0].update(prompt="changed"))
        with self.assertRaisesRegex(ProofFileError, "edited"):
            self.load(obj)

    def test_wrong_format(self):
        with self.assertRaisesRegex(ProofFileError, "format 2"):
            self.load(self.edited(lambda o: o.update(format=2)))

    def test_not_an_object(self):
        with self.assertRaises(ProofFileError):
            self.load([])

    def test_run_count_mismatch(self):
        with self.assertRaisesRegex(ProofFileError, "has 3 runs but the file says 5"):
            self.load(self.edited(lambda o: o.update(runs=5)))

    def test_runs_must_be_numbered_in_order(self):
        def swap(o):
            t = o["cases"][0]["trials"]
            t[0], t[1] = t[1], t[0]
        with self.assertRaisesRegex(ProofFileError, "numbered"):
            self.load(self.edited(swap))

    def test_unknown_finish(self):
        with self.assertRaisesRegex(ProofFileError, "finish"):
            self.load(self.edited(lambda o: o["cases"][0]["trials"][0].update(finish="maybe")))

    def test_missing_fields(self):
        for path in (["label"], ["runs"], ["cases"]):
            obj = self.edited(lambda o, p=path: o.pop(p[0]))
            with self.assertRaises(ProofFileError, msg=str(path)):
                self.load(obj)

    def test_bad_trial_fields(self):
        for key, value in (("text", 5), ("ms", -1), ("ms", True), ("tools", "x"), ("error", {"type": 1}), ("reason", 5)):
            obj = self.edited(lambda o, k=key, v=value: o["cases"][0]["trials"][0].update({k: v}))
            with self.assertRaises(ProofFileError, msg=key):
                self.load(obj)

    def test_duplicate_case_ids(self):
        def dup(o):
            o["cases"].append(o["cases"][0])
        with self.assertRaisesRegex(ProofFileError, "twice"):
            self.load(self.edited(dup))

    def test_empty_cases(self):
        with self.assertRaises(ProofFileError):
            self.load(self.edited(lambda o: o.update(cases=[])))

    def test_missing_and_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ProofFileError, "not found"):
                P.load(Path(d) / "none.json")
            bad = Path(d) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ProofFileError, "not valid JSON"):
                P.load(bad)


class StaleTests(unittest.TestCase):
    def test_matching_proof_passes(self):
        P.check_against(make_proof(), suite())

    def test_changed_prompt(self):
        with self.assertRaisesRegex(P.StaleProof, "prompts changed since recording: a"):
            P.check_against(make_proof(), suite(prompt="new"))

    def test_case_without_recording(self):
        with self.assertRaisesRegex(P.StaleProof, "no recording: b"):
            P.check_against(make_proof(), suite(ids=("a", "b")))

    def test_recorded_case_no_longer_in_tasks(self):
        proof = make_proof()
        with self.assertRaisesRegex(P.StaleProof, "no longer has: a"):
            P.check_against(proof, suite(ids=("z",)))

    def test_stale_is_a_proof_file_error(self):
        self.assertTrue(issubclass(StaleProof, ProofFileError))

    def test_redaction_is_applied_before_comparing(self):
        redact = lambda s: s.replace("SECRET", "[redacted]")
        proof = make_proof(prompt="key [redacted]")
        P.check_against(proof, suite(prompt="key SECRET"), redact)
        with self.assertRaises(StaleProof):
            P.check_against(proof, suite(prompt="key SECRET"))

    def test_prompt_hash_is_stable(self):
        self.assertEqual(P.prompt_hash("a"), P.prompt_hash("a"))
        self.assertNotEqual(P.prompt_hash("a"), P.prompt_hash("b"))


if __name__ == "__main__":
    unittest.main()
