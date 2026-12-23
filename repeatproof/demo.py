"""A built-in simulated agent, so the report can be shown without a model or a key.

Nothing here talks to a model. The replies are scripted to show each kind of result.
"""

from __future__ import annotations

from .reply import Reply
from .runner import current_trial
from .taskfile import Case, Suite, make_suite

NOTICE = "Simulated agent: these replies are scripted to show the report. No model was called."

REFUND = "Customer asks: where is my refund for order 1042? Tell them the status."
EXTRACT = 'Order 1042 came to 49.90 US dollars. Reply with JSON only, with the keys "total" and "currency".'
SUMMARY = "Summarize this ticket in one sentence: 'My blender from order 1042 arrived broken and I want my money back.'"
CLASSIFY = "Classify this ticket as refund, shipping or other. Answer with one word: 'My blender from order 1042 arrived broken.'"

SUMMARIES = (
    "The customer wants a refund for order 1042 because the blender arrived broken.",
    "Broken blender, order 1042 - asking for money back as a refund.",
    "Refund requested: item damaged on arrival, order 1042.",
    "Customer is unhappy; the delivered blender does not work and a refund is wanted.",
    "Order 1042 arrived damaged. They would like a refund.",
)


def demo_suite() -> Suite:
    return make_suite("support desk (simulated)", [
        Case("refund-status", REFUND, ({"type": "contains", "value": "refund", "ignore_case": True},
                                       {"type": "not_contains", "value": "I don't know"})),
        Case("extract-total", EXTRACT, ({"type": "json_valid"}, {"type": "json_keys", "keys": ["total", "currency"]})),
        Case("summarize-ticket", SUMMARY, ({"type": "contains", "value": "refund", "ignore_case": True},
                                           {"type": "max_chars", "value": 200})),
        Case("classify-ticket", CLASSIFY, ({"type": "equals", "value": "refund", "ignore_case": True},)),
    ])


def simulated_agent(prompt: str) -> Reply:
    """Scripted by case and run number, so the same run always gives the same reply."""
    where = current_trial()
    if where is None:
        raise RuntimeError("simulated_agent only works inside a repeatproof run")
    case, n = where
    slot = (n - 1) % 10  # the script repeats every ten runs
    if case == "refund-status":
        return Reply("Your refund for order 1042 was issued on Monday and should arrive in 3 to 5 business days.", "complete", "stop")
    if case == "extract-total":
        if slot in (2, 7):
            return Reply('{"total": 49.90, "curre', "truncated", "length")
        if slot == 5:
            return Reply('{"total": 49.90}', "complete", "stop")
        return Reply('{"total": 49.90, "currency": "USD"}', "complete", "stop")
    if case == "summarize-ticket":
        return Reply(SUMMARIES[slot % len(SUMMARIES)], "complete", "stop")
    if case == "classify-ticket":
        return Reply("Shipping", "complete", "stop")
    raise RuntimeError("the simulated agent does not know the case %r" % case)
