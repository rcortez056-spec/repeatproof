import json
import tempfile
import unittest
from pathlib import Path

from repeatproof.errors import TaskFileError
from repeatproof.taskfile import Case, load_suite, make_suite, parse_suite

CHECK = {"type": "contains", "value": "x"}


def one(**over):
    case = {"id": "a", "prompt": "p", "checks": [CHECK]}
    case.update(over)
    return {"cases": [case]}


class ParseTests(unittest.TestCase):
    def test_minimal(self):
        suite = parse_suite(one())
        self.assertEqual(suite.name, "tasks")
        self.assertEqual(suite.cases[0], Case("a", "p", (CHECK,), ()))

    def test_name_and_tags(self):
        suite = parse_suite({"name": "bot", "cases": one(tags=["t"])["cases"]})
        self.assertEqual((suite.name, suite.cases[0].tags), ("bot", ("t",)))

    def test_default_checks_come_first(self):
        default = {"type": "max_chars", "value": 9}
        suite = parse_suite({"defaults": {"checks": [default]}, "cases": one()["cases"]})
        self.assertEqual(suite.cases[0].checks, (default, CHECK))

    def test_default_checks_alone_are_enough(self):
        suite = parse_suite({"defaults": {"checks": [CHECK]}, "cases": [{"id": "a", "prompt": "p"}]})
        self.assertEqual(suite.cases[0].checks, (CHECK,))

    def test_case_lookup(self):
        suite = parse_suite(one())
        self.assertEqual(suite.case("a").prompt, "p")
        with self.assertRaises(KeyError):
            suite.case("zzz")

    def test_rejects_wrong_shapes(self):
        bad = [
            [], {"cases": []}, {"cases": "x"}, {"cases": [5]}, {"nope": 1, "cases": one()["cases"]},
            one(id=""), one(id=5), one(prompt=""), one(prompt="  "), one(prompt=3), one(checks=[]),
            one(checks="x"), one(tags="x"), one(tags=[1]), one(extra=1), {"name": 5, "cases": one()["cases"]},
            {"defaults": {"nope": 1}, "cases": one()["cases"]}, {"defaults": {"checks": "x"}, "cases": one()["cases"]},
        ]
        for obj in bad:
            with self.assertRaises(TaskFileError, msg=json.dumps(obj)):
                parse_suite(obj)

    def test_duplicate_ids(self):
        obj = {"cases": one()["cases"] * 2}
        with self.assertRaisesRegex(TaskFileError, "share the id 'a'"):
            parse_suite(obj)

    def test_bad_check_names_the_case(self):
        with self.assertRaisesRegex(TaskFileError, "case 'a'.*unknown check type"):
            parse_suite(one(checks=[{"type": "nope"}]))

    def test_no_checks_anywhere_is_refused(self):
        with self.assertRaisesRegex(TaskFileError, "no checks"):
            parse_suite({"cases": [{"id": "a", "prompt": "p"}]})


class MakeSuiteTests(unittest.TestCase):
    def test_python_checks_allowed(self):
        suite = make_suite("s", [Case("a", "p", (lambda t: True,))])
        self.assertEqual(len(suite.cases), 1)

    def test_python_checks_cannot_be_saved(self):
        suite = make_suite("s", [Case("a", "p", (lambda t: True,))])
        with self.assertRaisesRegex(TaskFileError, "Python"):
            suite.to_dict()

    def test_needs_a_name_and_cases(self):
        with self.assertRaises(TaskFileError):
            make_suite("", [Case("a", "p", (CHECK,))])
        with self.assertRaises(TaskFileError):
            make_suite("s", [])

    def test_round_trip_through_dict(self):
        suite = parse_suite({"name": "n", "cases": one(tags=["t"])["cases"]})
        self.assertEqual(parse_suite(suite.to_dict()), suite)


class LoadTests(unittest.TestCase):
    def test_load_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.json"
            path.write_text(json.dumps(one()), encoding="utf-8")
            self.assertEqual(load_suite(path).cases[0].id, "a")

    def test_missing_file(self):
        with self.assertRaisesRegex(TaskFileError, "not found"):
            load_suite("/no/such/file.json")

    def test_bad_json(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.json"
            path.write_text("{oops", encoding="utf-8")
            with self.assertRaisesRegex(TaskFileError, "not valid JSON"):
                load_suite(path)

    def test_not_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.json"
            path.write_bytes(b"\xff\xfe\x00")
            with self.assertRaisesRegex(TaskFileError, "could not read"):
                load_suite(path)

    def test_directory_instead_of_file(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(TaskFileError):
                load_suite(d)


if __name__ == "__main__":
    unittest.main()
