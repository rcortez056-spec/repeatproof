import unittest

from repeatproof import reply as r


class ClassifyTests(unittest.TestCase):
    def test_known_values(self):
        cases = {"stop": r.COMPLETE, "length": r.TRUNCATED, "tool_calls": r.TOOL, "end_turn": r.COMPLETE,
                 "max_tokens": r.TRUNCATED, "tool_use": r.TOOL, "MAX_TOKENS": r.TRUNCATED, "SAFETY": r.FILTERED,
                 "refusal": r.REFUSED, "pause_turn": r.PAUSED, "incomplete:max_output_tokens": r.TRUNCATED}
        for raw, want in cases.items():
            self.assertEqual(r.classify(raw), want, raw)

    def test_missing(self):
        for raw in (None, "", "   "):
            self.assertEqual(r.classify(raw), r.MISSING)

    def test_unknown_value_is_other(self):
        self.assertEqual(r.classify("something_new"), r.OTHER)


class ReplyTests(unittest.TestCase):
    def test_defaults(self):
        rep = r.Reply("hi")
        self.assertEqual((rep.finish, rep.tools), (r.UNKNOWN, ()))

    def test_rejects_bad_text(self):
        with self.assertRaises(TypeError):
            r.Reply(5)

    def test_rejects_bad_finish(self):
        with self.assertRaises(ValueError):
            r.Reply("x", "done-ish")


class CoerceTests(unittest.TestCase):
    def test_string(self):
        self.assertEqual(r.coerce("hello"), r.Reply("hello"))

    def test_reply_passes_through(self):
        rep = r.Reply("x", r.COMPLETE)
        self.assertIs(r.coerce(rep), rep)

    def test_openai_chat(self):
        rep = r.coerce({"choices": [{"message": {"content": "hi"}, "finish_reason": "length"}]})
        self.assertEqual((rep.text, rep.finish, rep.reason), ("hi", r.TRUNCATED, "length"))

    def test_openai_chat_tool_call(self):
        rep = r.coerce({"choices": [{"message": {"content": None, "tool_calls": [
            {"function": {"name": "get_weather", "arguments": '{"city": "SD"}'}}]}, "finish_reason": "tool_calls"}]})
        self.assertEqual(rep.finish, r.TOOL)
        self.assertEqual(rep.tools, (("get_weather", '{"city": "SD"}'),))
        self.assertEqual(rep.text, "")

    def test_anthropic(self):
        rep = r.coerce({"stop_reason": "max_tokens", "content": [{"type": "text", "text": "ab"}, {"type": "text", "text": "cd"}]})
        self.assertEqual((rep.text, rep.finish), ("abcd", r.TRUNCATED))

    def test_anthropic_tool_use(self):
        rep = r.coerce({"stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "send", "input": {"to": "a"}}]})
        self.assertEqual(rep.tools, (("send", {"to": "a"}),))

    def test_gemini(self):
        rep = r.coerce({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "hey"}]}}]})
        self.assertEqual((rep.text, rep.finish), ("hey", r.TRUNCATED))

    def test_gemini_function_call_becomes_tool(self):
        rep = r.coerce({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"functionCall": {"name": "f", "args": {}}}]}}]})
        self.assertEqual(rep.finish, r.TOOL)

    def test_openai_responses(self):
        rep = r.coerce({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                        "output": [{"type": "message", "content": [{"type": "output_text", "text": "cut"}]}]})
        self.assertEqual((rep.text, rep.finish), ("cut", r.TRUNCATED))

    def test_ollama(self):
        rep = r.coerce({"done": True, "done_reason": "stop", "message": {"content": "yo"}})
        self.assertEqual((rep.text, rep.finish), ("yo", r.COMPLETE))

    def test_flat_record(self):
        rep = r.coerce({"text": "t", "finish_reason": "length"})
        self.assertEqual((rep.text, rep.finish), ("t", r.TRUNCATED))

    def test_wrapped_in_a_log_line(self):
        rep = r.coerce({"id": 1, "response": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}})
        self.assertEqual((rep.text, rep.finish), ("ok", r.COMPLETE))

    def test_text_only_dict(self):
        self.assertEqual(r.coerce({"text": "just text"}), r.Reply("just text"))

    def test_unrecognized_dict_is_an_error(self):
        with self.assertRaisesRegex(TypeError, "dict"):
            r.coerce({"hello": "world"})

    def test_other_types_are_errors(self):
        for value in (None, 5, ["a"], b"bytes"):
            with self.assertRaises(TypeError, msg=repr(value)):
                r.coerce(value)


class ProblemTests(unittest.TestCase):
    def test_tool_args(self):
        self.assertIsNone(r.tool_args_problem('{"a": 1}'))
        self.assertIsNone(r.tool_args_problem({"a": 1}))
        self.assertIsNone(r.tool_args_problem(None))
        self.assertIn("empty", r.tool_args_problem("  "))
        self.assertIn("not valid JSON", r.tool_args_problem('{"a": '))
        self.assertIn("not a JSON object", r.tool_args_problem("[1]"))
        self.assertIn("int", r.tool_args_problem(5))

    def test_looks_cut_json(self):
        self.assertTrue(r.looks_cut_json('{"a": 1, "b": [1, 2'))
        self.assertTrue(r.looks_cut_json('{"a": "unfinished'))
        self.assertTrue(r.looks_cut_json('  [{"a": 1},'))

    def test_complete_json_is_not_cut(self):
        self.assertFalse(r.looks_cut_json('{"a": 1}'))
        self.assertFalse(r.looks_cut_json("plain words"))
        self.assertFalse(r.looks_cut_json(""))

    def test_broken_but_closed_json_is_not_called_cut(self):
        self.assertFalse(r.looks_cut_json('{"a": 1,}'))

    def test_a_string_left_open_after_the_brackets_closed_counts_as_cut(self):
        self.assertTrue(r.looks_cut_json('[1] "never closed'))

    def test_brackets_inside_strings_are_ignored(self):
        self.assertFalse(r.looks_cut_json('{"a": "[[["}'))
        self.assertTrue(r.looks_cut_json('{"a": "\\"[", '))

    def test_open_fence(self):
        self.assertTrue(r.has_open_fence("```python\nx = 1"))
        self.assertFalse(r.has_open_fence("```python\nx = 1\n```"))
        self.assertFalse(r.has_open_fence("no fences"))


if __name__ == "__main__":
    unittest.main()
