# repeatproof

[![CI](https://github.com/rcortez056-spec/repeatproof/actions/workflows/ci.yml/badge.svg)](https://github.com/rcortez056-spec/repeatproof/actions/workflows/ci.yml)

**For developers shipping an LLM agent or prompt: run each task many times, get a pass rate with an honest range, a steadiness check and a cut-off check, then save the runs so CI can re-check them with no model, no key and no cost.**

Python 3.11+, standard library only, no install dependencies.

## The problem

An agent test that passed once proves very little. The same prompt can pass on one call and fail on the next. Three things go wrong quietly:

- **It passes some of the time.** One green run says nothing about whether the true pass rate is 99% or 60%.
- **Replies get cut off.** When a model hits its token limit the call still succeeds. The reply is just shorter than it should be, and a tool call can stop halfway through its arguments.
- **Answers drift.** Every run "passes" the checks, yet the wording, and sometimes the substance, changes from run to run.

`repeatproof` runs each task several times and reports all three in one table. Then it saves every reply in a **proof file** you commit. From then on CI re-checks the saved replies with no agent and no model, and fails the build if a check, a prompt or a threshold no longer holds.

## Try it in ten seconds

No files and no API key needed. The demo uses a **simulated** agent whose replies are scripted, so the numbers are made up; it shows what the report looks like.

```bash
python -m pip install git+https://github.com/rcortez056-spec/repeatproof.git
repeatproof demo
```

<!-- demo:start -->
```text
repeatproof: support desk (simulated) - 4 cases x 10 runs each
Simulated agent: these replies are scripted to show the report. No model was called.
95% confidence, answers must be at least 0.80 alike

  case              passed  rate    likely range    alike  verdict
  refund-status     10/10   100.0%  72.2% - 100.0%  1.00   SOLID
  extract-total     7/10    70.0%   39.7% - 89.2%   0.63   FLAKY
  summarize-ticket  10/10   100.0%  72.2% - 100.0%  0.32   UNSTEADY
  classify-ticket   0/10    0.0%    0.0% - 27.8%    1.00   BROKEN

Solid 1  Flaky 1  Unsteady 1  Broken 1  No data 0

what went wrong:
  extract-total  2x  cut off: the model stopped on 'length'
  extract-total  1x  json_keys: the JSON is missing 'currency'
  classify-ticket  10x  equals: the reply is 'Shipping', not 'refund'

verdict: FAIL
  - 3 of 4 cases are not solid: extract-total, summarize-ticket, classify-ticket
```
<!-- demo:end -->

Read it like this. `refund-status` passed all ten runs, but ten clean runs only show the true rate is probably above 72%. `extract-total` passed 7 of 10: two replies were cut off by the token limit and one was missing a key. `summarize-ticket` passed every check, yet its answers barely resemble each other (`alike` 0.32), so it is `UNSTEADY`. `classify-ticket` never passed.

## How it works

```
tasks.json  --run-->  agent (Python function or command)  --save-->  proof.json  (commit this)
                                                                         |
                          CI, no model:   replay proof.json --tasks tasks.json  -->  verdict + exit code
                          after a change: diff old-proof.json new-proof.json    -->  better / worse / no clear change
```

1. **`run`** calls your agent N times per task, checks every reply, and optionally saves all replies to a proof file.
2. **`replay`** re-checks a saved proof against the task file. It calls nothing. Change a check or a threshold and see the new verdict instantly. Change a prompt and replay refuses (`the proof is out of date`) instead of passing on stale evidence.
3. **`verify`** confirms a proof file is whole: prompt hashes match, runs are numbered, nothing was hand-edited.
4. **`diff`** compares two proofs of the same task file, such as before and after a model or prompt change. A case only counts as changed when the two likely ranges do not overlap, so luck is not reported as a regression.

## Write the tasks

A task file is JSON. Each case is a prompt and the checks its reply must pass.

```json
{
  "name": "support desk",
  "defaults": { "checks": [{ "type": "max_chars", "value": 400 }] },
  "cases": [
    {
      "id": "extract-total",
      "prompt": "Order 1042 came to 49.90 US dollars. Reply with JSON only, with the keys \"total\" and \"currency\".",
      "checks": [
        { "type": "json_valid" },
        { "type": "json_equals", "path": "total", "value": 49.9 }
      ]
    }
  ]
}
```

`defaults.checks` are added to every case. A case with no checks anywhere is refused, so a proof cannot be empty by accident. Misspelled keys are errors, not silent no-ops.

| Check | Passes when |
| --- | --- |
| `contains`, `not_contains` | the reply has (or lacks) `value`. `ignore_case` optional. |
| `equals`, `one_of` | the reply, trimmed, equals `value` (or one of `values`). |
| `starts_with`, `ends_with` | the reply starts or ends with `value`. |
| `regex`, `not_regex` | `pattern` is found (or not found) anywhere in the reply. |
| `json_valid` | the whole reply parses as JSON. `allow_fence` accepts a ```json fence. |
| `json_keys` | the JSON object has every key in `keys`. |
| `json_equals` | the value at a dotted `path` such as `items.0.sku` equals `value` (and `true` is not `1`). |
| `min_chars`, `max_chars` | the reply length is at least or at most `value`. |
| `calls_tool`, `no_tool_calls` | the agent did (or did not) call the tool `name`. |

In Python you can also pass your own function as a check: it takes the reply text and returns a bool, a `(bool, reason)` pair, or raises `AssertionError`.

## Point it at an agent

**A Python function** from a prompt string to a reply:

```bash
repeatproof run tasks.json --agent my_agent.py:answer -n 20 --save proof.json
```

**Any command** that reads the prompt on standard input and prints the reply (so the agent can be written in anything):

```bash
repeatproof run tasks.json --cmd "node agent.js" -n 20 --save proof.json
```

The command gets `REPEATPROOF_CASE` and `REPEATPROOF_RUN` in its environment. A non-zero exit or a timeout counts as a failed run.

**What the agent may return.** A plain string, a `repeatproof.Reply(text, finish, reason, tools)`, or the raw response object from OpenAI chat, OpenAI Responses, Anthropic, Gemini or Ollama (with `--cmd`, add `--cmd-json` and print the raw response). When a raw response is returned, its stop reason is read, which is how cut-off replies and broken tool-call arguments are found. A plain string carries no stop reason, so only the text-based warnings apply.

Useful options: `-n` runs per task (default 10), `-j` calls at the same time, `--target 0.9`, `--confidence 0.99`, `--min-similarity 0.8` (0 turns the steadiness check off), `--strict`, `--json`, `--markdown`, `--redact REGEX`. It prints the number of calls before it starts and refuses to go above `--max-calls` (default 1000), because every run of every task is a paid call.

## Reading the verdicts

For each case:

- **SOLID**: every run passed and the answers agreed with each other.
- **FLAKY**: some runs passed and some failed.
- **UNSTEADY**: every run passed, but the lowest similarity between any answer and the most common one is below `--min-similarity`.
- **BROKEN**: no run passed.
- **NO DATA**: fewer than two runs.

For the whole suite, without `--target` it is `PASS` only if every case is `SOLID`. With `--target 0.9` the likely range decides: `PROVEN` if every case's whole range is above 90%, `FAILED` if any case's whole range is below it (or a case is `UNSTEADY`), otherwise `NOT SETTLED`, with roughly how many more runs would decide it. Exit codes: 0 only for `PASS` or `PROVEN`, 1 otherwise, 2 for a usage error, an unreadable file or a stale proof.

The likely range is a Wilson score interval. `repeatproof need --target 0.95` shows that proving a 95% pass rate takes 73 clean runs in a row, and `repeatproof ci 9 10` turns "9 of 10" into a range (59.6% to 98.2%).

## In CI

Record the proof once, on purpose, with a real agent. Commit `proof.json`. Then CI needs no key:

```yaml
- run: python -m pip install git+https://github.com/rcortez056-spec/repeatproof.git
- run: repeatproof verify proof.json --tasks tasks.json
- run: repeatproof replay proof.json --tasks tasks.json --target 0.9 --markdown >> "$GITHUB_STEP_SUMMARY"
```

When you change the model or a prompt, record a new proof and run `repeatproof diff old-proof.json new-proof.json --tasks tasks.json`. It exits 1 on a regression.

## Measured on my own code

I pointed `repeatproof` at [json-repair](https://github.com/rcortez056-spec/json-repair) as a command (`--cmd "python3 -m json_repair --compact"`): four broken-JSON prompts (a code fence with single quotes and `True`, a reply cut off mid-array, a comment with `None`, a chatty lead-in), each checked for valid JSON and exact values, **40 runs each, 160 calls**.

```text
  case                   passed  rate    likely range    alike  verdict  vs target
  fence-quotes-literals  40/40   100.0%  91.2% - 100.0%  1.00   SOLID    proven
  cut-off-order          40/40   100.0%  91.2% - 100.0%  1.00   SOLID    proven
  comment-and-none       40/40   100.0%  91.2% - 100.0%  1.00   SOLID    proven
  chatty-lead-in         40/40   100.0%  91.2% - 100.0%  1.00   SOLID    proven

verdict: PROVEN   (target 90%, 95% confidence)
```

My first attempt used 30 runs and came back `NOT SETTLED`: 30 clean runs only put the low end at 88.6%, under the 90% target. The tool said about 5 more runs would settle it, which matches `repeatproof need --target 0.9` (35). So I ran 40. That is the point of the range: thirty green runs felt like proof and were not.

The proof is committed in [`examples/dogfood/`](examples/dogfood/), and CI re-checks it on every push without installing json-repair. **What this does and does not show:** json-repair is deterministic, so a perfect result was the expected one. It shows the whole loop works on a real program. It is not a measurement of a language model, and I have not run `repeatproof` against a live model API. A small run on Claude, through Claude Code, is below.

## One live run on a model

On 2026-12-25, a fresh Claude Haiku subagent in Claude Code (not the raw API) answered each prompt, 5 times per case.

| case | passed | alike | verdict |
| --- | --- | --- | --- |
| extract-total | 5/5 | 1.00 | SOLID |
| summarize-ticket | 5/5 | 0.75 | UNSTEADY |
| classify-ticket | 4/5 | 0.14 | FLAKY |

One run classified the broken blender as `Shipping` instead of `refund`. The summaries all passed but were worded differently enough to fall under the 0.80 line. The `refund-status` case from `examples/tasks.json` is left out: the subagents had their own tools and searched for the order, so those replies did not measure a plain model. Five runs per case give wide ranges.

```bash
repeatproof replay examples/live/proof.json --tasks examples/live/tasks.json
```

## Where it came from

This repo combines four earlier tools of mine into one workflow: the repeat-and-flag idea from [grade-wobble](https://github.com/rcortez056-spec/grade-wobble), record and replay from [llm-cassette](https://github.com/rcortez056-spec/llm-cassette), the Wilson range from [pass-rate](https://github.com/rcortez056-spec/pass-rate), and stop-reason reading from [finish-audit](https://github.com/rcortez056-spec/finish-audit). Those stay separate and smaller. If you only need one piece, use that one. This one is for when you want all of it in a single run and a single verdict.

It is a small tool, not an evaluation platform. There are no dashboards, datasets, model-graded scoring or hosted storage. If you need those, use a full evaluation framework.

## Honest limits

- **Replay checks the past.** It re-checks replies recorded earlier. It says nothing about how the model behaves today. When the model or prompt changes, record again on purpose and read the `diff`.
- **Your checks define "right".** The tool can only prove what your checks cover. Weak checks give a weak proof, and `SOLID` means the agent agreed with itself and passed them, not that it is correct.
- **Steadiness is text similarity, not meaning.** It uses `difflib` on the first 5,000 characters. Two answers with the same meaning in different words look different. Lower `--min-similarity` or set it to 0 for free-form text.
- **Runs are treated as independent.** An agent that keeps state between calls can make the range too optimistic. A `--cmd` agent starts fresh each time; a Python function may not.
- **The range is an approximation** (Wilson), a little rough near 0% and 100%. Each case is judged on its own; there is no correction for judging many cases at once.
- **`diff` is conservative.** Overlapping ranges are reported as no clear change, so small real differences are missed, and with many cases a lucky "worse" can still appear. Read the counts.
- **One prompt in, one reply out.** There is no multi-turn conversation support unless your agent function runs a whole conversation inside one call. Tool calls are recorded and checked but never executed.
- **The runs are a fixed number.** It does not stop early when a result looks clear, because stopping on a good-looking result biases the range.
- **Timeouts apply only to `--cmd`.** A Python function that hangs will hang the run. With `-j` above 1 the function must be safe to call from several threads, and providers' rate limits apply.
- **Raw API responses are read from documented shapes, not live traffic.** The readers for OpenAI, Anthropic, Gemini and Ollama responses are tested with sample responses written by hand. I have not run them against a live provider.
- **Proof files are plain text.** Prompts and replies are saved as written. `--redact` is a regular expression, not secret detection, so read a proof before you commit it. Replay applies the same pattern to prompts before comparing them.
- **Early version.** The proof format may change before 1.0. The format number is checked, so an old file fails with a clear message.
- **Not on PyPI.** Install from GitHub. The name `proofrun`, which I first considered, is taken on PyPI by an unrelated API-monitoring tool; this project is not that one.

## Tests

```bash
python -W error -m unittest discover -s tests -t . -v
python scripts/mutation_check.py
```

276 tests. `scripts/mutation_check.py` then breaks the code on purpose in 26 ways (wrong range maths, skipped prompt check, redaction skipped, cut-off replies not detected, failing runs exiting 0, and more) and confirms the tests fail for every one. CI runs both on Python 3.11, 3.12 and 3.13, smoke-tests the command line, and re-checks the committed proofs with no model.

## License

MIT. Made by [Ramon Cortez](https://www.linkedin.com/in/ramon-cortez-a227a2112).
