import unittest

from repeatproof.checks import CHECKS, evaluate, validate_spec
from repeatproof.errors import CheckCrashed


def ok(spec, text, tools=()):
    return evaluate(spec, text, tools).ok


class TextCheckTests(unittest.TestCase):
    def test_contains(self):
        self.assertTrue(ok({"type": "contains", "value": "refund"}, "your refund is here"))
        self.assertFalse(ok({"type": "contains", "value": "refund"}, "nothing"))

    def test_contains_is_case_sensitive_by_default(self):
        self.assertFalse(ok({"type": "contains", "value": "Refund"}, "refund"))
        self.assertTrue(ok({"type": "contains", "value": "Refund", "ignore_case": True}, "refund"))

    def test_not_contains(self):
        self.assertTrue(ok({"type": "not_contains", "value": "sorry"}, "all good"))
        result = evaluate({"type": "not_contains", "value": "sorry"}, "so sorry")
        self.assertFalse(result.ok)
        self.assertIn("contains", result.reason)

    def test_equals_ignores_outer_space(self):
        self.assertTrue(ok({"type": "equals", "value": "yes"}, "  yes\n"))
        self.assertFalse(ok({"type": "equals", "value": "yes"}, "yes."))

    def test_equals_ignore_case(self):
        self.assertTrue(ok({"type": "equals", "value": "Yes", "ignore_case": True}, "yES"))

    def test_one_of(self):
        spec = {"type": "one_of", "values": ["a", "b"]}
        self.assertTrue(ok(spec, " b "))
        self.assertFalse(ok(spec, "c"))

    def test_starts_with(self):
        self.assertTrue(ok({"type": "starts_with", "value": "{"}, "  {x}"))
        self.assertFalse(ok({"type": "starts_with", "value": "{"}, "x{"))

    def test_ends_with(self):
        self.assertTrue(ok({"type": "ends_with", "value": "."}, "done.\n"))
        self.assertFalse(ok({"type": "ends_with", "value": "."}, "done"))

    def test_regex(self):
        self.assertTrue(ok({"type": "regex", "pattern": r"order \d+"}, "see order 1042"))
        self.assertFalse(ok({"type": "regex", "pattern": r"order \d+"}, "see order"))
        self.assertTrue(ok({"type": "regex", "pattern": "ORDER", "ignore_case": True}, "order"))

    def test_not_regex(self):
        self.assertTrue(ok({"type": "not_regex", "pattern": r"\bTODO\b"}, "finished"))
        self.assertFalse(ok({"type": "not_regex", "pattern": r"\bTODO\b"}, "a TODO left"))

    def test_length_limits(self):
        self.assertTrue(ok({"type": "min_chars", "value": 3}, "abc"))
        self.assertFalse(ok({"type": "min_chars", "value": 4}, "abc"))
        self.assertTrue(ok({"type": "max_chars", "value": 3}, "abc"))
        self.assertFalse(ok({"type": "max_chars", "value": 2}, "abc"))

    def test_failure_reason_is_plain(self):
        result = evaluate({"type": "equals", "value": "yes"}, "no")
        self.assertEqual(result.name, "equals")
        self.assertEqual(result.reason, "the reply is 'no', not 'yes'")

    def test_long_text_is_shortened_in_reason(self):
        result = evaluate({"type": "equals", "value": "x"}, "y" * 500)
        self.assertLess(len(result.reason), 200)


class JsonCheckTests(unittest.TestCase):
    def test_json_valid(self):
        self.assertTrue(ok({"type": "json_valid"}, ' {"a": 1} '))
        self.assertFalse(ok({"type": "json_valid"}, '{"a": 1'))

    def test_json_valid_fence_needs_opt_in(self):
        fenced = '```json\n{"a": 1}\n```'
        self.assertFalse(ok({"type": "json_valid"}, fenced))
        self.assertTrue(ok({"type": "json_valid", "allow_fence": True}, fenced))

    def test_json_keys(self):
        spec = {"type": "json_keys", "keys": ["a", "b"]}
        self.assertTrue(ok(spec, '{"a": 1, "b": 2, "c": 3}'))
        result = evaluate(spec, '{"a": 1}')
        self.assertFalse(result.ok)
        self.assertIn("'b'", result.reason)

    def test_json_keys_needs_object(self):
        self.assertFalse(ok({"type": "json_keys", "keys": ["a"]}, "[1]"))

    def test_json_keys_on_bad_json(self):
        self.assertFalse(ok({"type": "json_keys", "keys": ["a"]}, "nope"))

    def test_json_equals_path(self):
        text = '{"order": {"items": [{"sku": "A1"}]}}'
        self.assertTrue(ok({"type": "json_equals", "path": "order.items.0.sku", "value": "A1"}, text))
        self.assertFalse(ok({"type": "json_equals", "path": "order.items.0.sku", "value": "B2"}, text))

    def test_json_equals_missing_path(self):
        result = evaluate({"type": "json_equals", "path": "a.b", "value": 1}, '{"a": {}}')
        self.assertFalse(result.ok)
        self.assertIn("nothing at", result.reason)

    def test_json_equals_does_not_confuse_true_and_one(self):
        self.assertFalse(ok({"type": "json_equals", "path": "a", "value": 1}, '{"a": true}'))

    def test_json_equals_bad_index(self):
        self.assertFalse(ok({"type": "json_equals", "path": "a.9", "value": 1}, '{"a": [1]}'))


class ToolCheckTests(unittest.TestCase):
    def test_calls_tool(self):
        tools = (("search", "{}"), ("send", "{}"))
        self.assertTrue(ok({"type": "calls_tool", "name": "send"}, "", tools))
        self.assertFalse(ok({"type": "calls_tool", "name": "delete"}, "", tools))

    def test_no_tool_calls(self):
        self.assertTrue(ok({"type": "no_tool_calls"}, "hi"))
        result = evaluate({"type": "no_tool_calls"}, "hi", (("delete", "{}"),))
        self.assertFalse(result.ok)
        self.assertIn("delete", result.reason)


class ValidationTests(unittest.TestCase):
    def test_every_check_has_a_working_example(self):
        examples = {
            "contains": {"value": "a"}, "not_contains": {"value": "a"}, "equals": {"value": "a"},
            "one_of": {"values": ["a"]}, "starts_with": {"value": "a"}, "ends_with": {"value": "a"},
            "regex": {"pattern": "a"}, "not_regex": {"pattern": "a"}, "json_valid": {},
            "json_keys": {"keys": ["a"]}, "json_equals": {"path": "a", "value": 1},
            "min_chars": {"value": 1}, "max_chars": {"value": 1}, "calls_tool": {"name": "a"}, "no_tool_calls": {},
        }
        self.assertEqual(set(examples), set(CHECKS))
        for kind, params in examples.items():
            validate_spec({"type": kind, **params})

    def test_unknown_type(self):
        with self.assertRaisesRegex(ValueError, "unknown check type 'nope'"):
            validate_spec({"type": "nope"})

    def test_not_an_object(self):
        with self.assertRaises(ValueError):
            validate_spec("contains")

    def test_missing_key(self):
        with self.assertRaisesRegex(ValueError, "needs 'value'"):
            validate_spec({"type": "contains"})

    def test_typo_in_key_is_caught(self):
        with self.assertRaisesRegex(ValueError, "does not take 'valeu'"):
            validate_spec({"type": "contains", "value": "a", "valeu": "b"})

    def test_wrong_value_types(self):
        for spec in (
            {"type": "contains", "value": 5},
            {"type": "contains", "value": "a", "ignore_case": "yes"},
            {"type": "one_of", "values": []},
            {"type": "one_of", "values": [1]},
            {"type": "json_keys", "keys": "a"},
            {"type": "min_chars", "value": -1},
            {"type": "min_chars", "value": True},
            {"type": "max_chars", "value": 1.5},
            {"type": "calls_tool", "name": 3},
        ):
            with self.assertRaises(ValueError, msg=str(spec)):
                validate_spec(spec)

    def test_bad_regex_is_caught_early(self):
        with self.assertRaisesRegex(ValueError, "not a valid regular expression"):
            validate_spec({"type": "regex", "pattern": "("})


class PythonCheckTests(unittest.TestCase):
    def test_bool_return(self):
        def has_digit(text):
            return any(c.isdigit() for c in text)
        self.assertTrue(evaluate(has_digit, "a1").ok)
        result = evaluate(has_digit, "a")
        self.assertFalse(result.ok)
        self.assertEqual(result.name, "has_digit")

    def test_tuple_return_gives_reason(self):
        result = evaluate(lambda t: (False, "too rude"), "x")
        self.assertEqual((result.ok, result.reason), (False, "too rude"))

    def test_assertion_error_is_a_failure(self):
        def strict(text):
            assert "ok" in text, "missing ok"
        result = evaluate(strict, "no")
        self.assertEqual((result.ok, result.reason), (False, "missing ok"))

    def test_other_errors_are_not_hidden(self):
        def broken(text):
            raise KeyError("x")
        with self.assertRaises(CheckCrashed):
            evaluate(broken, "a")


if __name__ == "__main__":
    unittest.main()
