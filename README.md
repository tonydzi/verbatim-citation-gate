# verbatim-citation-gate

Checks that a quote an AI cites really appears word for word in the source document, before the answer reaches the user.

**Who it's for:** developers whose chatbot or RAG system (a bot that answers from your documents) shows citations.
**What you get:** a free, instant verdict per quote (found, not found, quoted from the wrong document, or too short to be useful), plus an optional second check by a model of your choice.

## Quick start
1. Install Python 3.9 or newer.
2. Run `pip install verbatim-citation-gate`.
3. Run the short example under "Quickstart - 30 seconds" in Details below. Or, from a clone of the repo, run `pip install -e .` and then `python examples/demo.py` (the demo fails with `ModuleNotFoundError` if the package is not installed).

**Done when:** `quote_gate` returns `not_found` for the made-up quote and `found` for the real one (wrap the calls in `print(...)` if you run the example as a script). `examples/demo.py` also runs a stand-in judge, so its real quote prints `supports`. No API key or internet is needed for this first check.

> Want an AI agent to do it for you? Paste this to Claude Code / Codex / Cursor:
> "Read the 'For AI agents' section of https://github.com/tonydzi/verbatim-citation-gate and set it up for me."

## For AI agents

### Preconditions
- Python 3.9 to 3.13 (git only to install from source). The gate has zero dependencies. Install from PyPI: `pip install verbatim-citation-gate` (0.3.5 on PyPI, checked 2026-12-14).
- The optional judge stage needs a model you already use. Ask the human which model and where its API key lives. Never invent a key.

### Install
```bash
pip install verbatim-citation-gate
# latest main instead of the release:
pip install "git+https://github.com/tonydzi/verbatim-citation-gate"
# from a clone, with the test extra:
pip install -e ".[test]"
```

### Configure
- Stage 1 needs nothing: `quote_gate(quote, doc_id, docs)` where `docs` is a dict of doc id to full text.
- Stage 2 is optional: pass `llm_call=<function(system, user) -> str>` to `audit_citation(...)`. Wire it to the human's own model client. See `examples/quickstart.py`.
- Unparseable judge output fails closed: it never counts as support.

### Verify
```bash
python -c "from verbatim_citation_gate import quote_gate; d={'a':'Body weight was unchanged in both arms.'}; print(quote_gate('Body weight was unchanged in both arms.','a',d), quote_gate('Dramatic weight loss.','a',d))"
# expected: found not_found
pytest -q          # from a clone, after the test extra: 158 passed, 1 skipped (without optional LangChain)
```
Without installing, from a clone: `PYTHONPATH=src python examples/demo.py` (PowerShell: `$env:PYTHONPATH="src"; python examples/demo.py`) prints, among other lines, `4 citations audited - 3 rejected for free, 1 reached the model` and exits 0. Without `PYTHONPATH` and without installing it exits 1 with `ModuleNotFoundError`. Both Verify commands can fail: the one-liner prints something other than `found not_found` if the gate is broken, and `pytest -q` reports failures; `pytest` needs `pip install -e ".[test]"` first (or `PYTHONPATH=src python -m pytest -q tests`).

### Uninstall / rollback
```bash
pip uninstall verbatim-citation-gate
```

### Rules for the agent
- Do not add dependencies to the gate and do not loosen the fail-closed rule.
- Keep API keys out of the repo, out of commits and out of logs.
- A `found` verdict means a literal match meets the minimum length heuristic. It does not mean the claim is true.
- Publishing to PyPI or bumping the version needs the human's approval.

## Details

[![tests](https://github.com/tonydzi/verbatim-citation-gate/actions/workflows/tests.yml/badge.svg)](https://github.com/tonydzi/verbatim-citation-gate/actions/workflows/tests.yml)
[![python](https://img.shields.io/badge/python-3.9%20%E2%80%93%203.13-blue)](https://github.com/tonydzi/verbatim-citation-gate/blob/master/pyproject.toml)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![docs](https://img.shields.io/badge/docs-github.io-8a63d2)](https://tonydzi.github.io/verbatim-citation-gate/)

**Catch fabricated RAG citations before they reach the user.** A two-stage, framework-agnostic auditor for quote-style citations.
The deterministic half is `src/verbatim_citation_gate/gate.py`: zero dependencies, zero tokens.
The model half is `src/verbatim_citation_gate/judge.py`, and plugs into whatever LLM your pipeline already speaks.

![Four cited claims audited: a fabrication, a frankenquote and a misattributed quote are rejected for zero tokens; only the one real quote reaches the model.](docs/demo.gif)

## Quickstart — 30 seconds, no API key

```bash
pip install verbatim-citation-gate
```

```python
from verbatim_citation_gate import quote_gate

docs = {"veltranib-rct": "... Body weight was unchanged in both arms."}

quote_gate("Body weight was unchanged in both arms.", "veltranib-rct", docs)  # 'found'
quote_gate("Veltranib produced dramatic weight loss.", "veltranib-rct", docs)  # 'not_found'
```

That is stage 1, and it is the whole offline half: no key, no network, no tokens.
The run in the animation above is [`examples/demo.py`](examples/demo.py) — `python examples/demo.py`
reproduces it, model calls counted by the demo itself.
Stage 2 (the judge) needs a model and is one argument away — see [Use](#use) below.

📖 **Docs: <https://tonydzi.github.io/verbatim-citation-gate/>** — the two stages, the API, the verdicts, and every known limit with its issue.

RAG systems love to cite. The problem is *how they fail* — a quote that reads as authoritative and word-for-word can still be one of three things, each with its own case in `tests/test_gate.py`:

- **fabricated** — a plausible sentence that appears in no source (`test_fabrication_is_not_found`),
- a **frankenquote** — every word is real, but the sentence was stitched together and never actually written (`test_frankenquote_is_not_found`), or
- **misattributed** — a real quote lifted from a *different* document (`test_misattributed_real_quote_from_wrong_doc`).

A judge model, asked "does this quote support this claim?", waves all three through: they read as fluent and supportive.
The fix is to ask the cheaper, prior question first, deterministically — that is `src/verbatim_citation_gate/gate.py`.

## The two stages

```
                 ┌─────────────────────────┐
 claim + quote → │ 1. verbatim gate (free)  │ → not_found / misattributed / too_short   (rejected, 0 tokens)
   + doc id      └─────────────┬───────────┘
                               │ found
                               ▼
                 ┌─────────────────────────┐
                 │ 2. skeptical judge (LLM) │ → supports / partial / unrelated / contradicts
                 └─────────────────────────┘
```

**Stage 1 — the verbatim gate**, all of it in `src/verbatim_citation_gate/gate.py`.
Pure `re` + substring matching over a normalized form: case, smart quotes, dashes and whitespace folded, numbers and `%` preserved (`test_normalize_preserves_numbers_and_percent` in `tests/test_gate.py`).
It cannot be sweet-talked, and every fabrication it rejects costs zero model calls — proven by `test_audit_fabrication_never_calls_judge` in `tests/test_gate.py`.
Frankenquotes fail because the match is contiguous, not bag-of-words, and a sufficiently long real quote from the wrong document is surfaced as `misattributed` rather than collapsed into `not_found` — the two need different fixes upstream (`src/verbatim_citation_gate/gate.py`).

**Minimum evidence (#4).** After literal matching, a quote must contain at least three
normalized whitespace-delimited tokens with a letter or digit (operators alone do not count).
For Han, Hiragana, Katakana, Thai, Lao, Khmer and Myanmar, six script characters
are a provisional alternative: letters plus kana prolonged sound, ideographic iteration
marks and ideographic zero; combining marks and punctuation do not count. A matched quote below both thresholds is `too_short`,
even if it matches only another document; an absent quote stays `not_found`.
For example, “the” or “12%” is too short, while “we shipped it” or “grew by 12%” can pass.
Tokens are not linguistic words: hyphens and apostrophes normalized to spaces split tokens,
so “it's a”, “state-of-the-art” and “2026-12-27” can meet the three-token threshold.
This is a length heuristic, not proof of relevance. Existing word boundaries can still
reject a real fragment embedded in continuous unsegmented text; normalization and
matching are unchanged. `span_gate` remains a literal offset verifier, not a length gate.
`audit_citation` returns `too_short` unchanged, without invoking the judge.

**Compatibility:** callers must allow only affirmative verdicts they recognize (e.g.
`found` for the deterministic check, `supports` for the full audit). Code rejecting
only `not_found` and `misattributed` must also reject `too_short`.

**Stage 2 — the skeptical judge**, all of it in `src/verbatim_citation_gate/judge.py`.
For quotes that exist and meet the minimum length, a burden-of-proof prompt decides whether the passage actually establishes the claim. All three rules below live in that file's prompt:

1. **Default-refute** (`judge.py`) — the verdict starts at *unsupported*; the quote must
   earn `supports`, and ties break against the claim.
2. **Outside knowledge is inadmissible** (`judge.py`) — a claim can be true in the world
   and still unsupported by *this* source.
3. **Full-strength support** (`judge.py`) — same population, direction, magnitude and
   certainty, or the verdict caps at `partial`
   (subgroup→everyone, correlation→causation, "may"→"does").

If the judge's output does not parse it **fails closed** (`src/verbatim_citation_gate/judge.py`):
an unverifiable citation never counts as support.

## Install

From PyPI:

```bash
pip install verbatim-citation-gate

# or the latest main from the repository:
pip install "git+https://github.com/tonydzi/verbatim-citation-gate"

# from a clone, with the test extra:
pip install -e ".[test]" && pytest -q
```

<!-- pypi-install-marker -->

Pure stdlib: the gate pulls in nothing, and the judge takes whatever `llm_call`
you already have.

## Use

```python
from verbatim_citation_gate import audit_citation

docs = {"veltranib-rct": "... Body weight was unchanged in both arms."}

# Stage 1 only — no model, no key, fully offline:
audit_citation("Body weight did not change.", "veltranib-rct",
               "Body weight was unchanged in both arms.", docs)   # -> "found"

# Both stages — supply any model as llm_call(system, user) -> str:
def llm_call(system, user):
    return client.messages.create(              # Anthropic shown; any vendor works
        model="claude-haiku-4-5", system=system, max_tokens=1024,
        messages=[{"role": "user", "content": user}],
    ).content[0].text

audit_citation("Body weight did not change.", "veltranib-rct",
               "Body weight was unchanged in both arms.", docs, llm_call=llm_call)
# -> "supports" | "partial" | "unrelated" | "contradicts" | "not_found" | "misattributed" | "too_short"
```

`llm_call` is deliberately the smallest possible contract — `(system, user) → text`
— so the judge wires to Claude, GPT, Gemini, Mistral, Cohere, or a local Qwen
without adapters. OpenAI, Cohere, and other one-liners are in
[`examples/quickstart.py`](https://github.com/tonydzi/verbatim-citation-gate/blob/main/examples/quickstart.py).

## Why the gate goes first

The number you page on for a citation auditor is **recall of unfaithful
citations** — the fraction of bad citations you actually catch. The gate lifts
that recall for free on the three failure modes a judge is *worst* at
(fabricated, franken, misattributed), because those are exactly the ones that
look supportive. What reaches the model is only the genuinely ambiguous case:
a real quote that passed the length heuristic but whose *semantic sufficiency* is a judgment call.

## Scope

For citations expressed as character offsets, use the same fail-closed gate via
`span_gate(doc_id, start, end, docs)`. Offsets are Python string indices and use
the half-open interval `[start, end)`. Pass `chunk=(chunk_start, chunk_end)` when
the retriever returned one chunk; spans outside it are rejected rather than
silently clipped. An optional `quote=` must match inside the resolved span:

```python
from verbatim_citation_gate import span_gate

span_gate("report", 10, 42, docs, quote="the cited text", chunk=(0, 100))
```

A runnable LangChain example, with no API key needed, is in
[`examples/langchain_gate.py`](examples/langchain_gate.py) (`pip install langchain-core`).
Contributions wiring the gates into other frameworks (Haystack, LlamaIndex,
Cohere, Qwen-Agent, …) are welcome.

## Roadmap

**Now — [v0.1.0](https://github.com/tonydzi/verbatim-citation-gate/releases/tag/v0.1.0).**
The deterministic gate (`gate.py`) and the burden-of-proof judge (`judge.py`), 24 tests green,
install from git. Known limits are open issues, not footnotes — read them before you rely on it,
especially [#1](https://github.com/tonydzi/verbatim-citation-gate/issues/1).

**Next**, in the order we would take them:

| What | Why it matters | Issue |
|---|---|---|
| Citations by doc id / offset | the gate presumes quote-style citations | [#9](https://github.com/tonydzi/verbatim-citation-gate/issues/9) |

**Shipped from this table** — all three fixed by outside contributor [Guan Tong](https://github.com/happykawayigt),
who claimed them off the issue list and had the first PR open within the hour: Unicode-aware normalization
([#1](https://github.com/tonydzi/verbatim-citation-gate/issues/1) — before it, the gate's
core promise was silently off in every non-Latin script), corpus normalization cached
([#2](https://github.com/tonydzi/verbatim-citation-gate/issues/2)), and the `py.typed` marker
([#3](https://github.com/tonydzi/verbatim-citation-gate/issues/3)).

Every noticeable change ships as a new release, so the
[release feed](https://github.com/tonydzi/verbatim-citation-gate/releases)
is the honest record of how far along this is — not the commit graph.

## What "working" means here — the metrics we actually track

Stars are free and prove nothing. From 2026-08 this project is measured on three
numbers, reviewed monthly, target horizon 4–8 months:

1. **Weekly unique clones** — people pulling the code, not applauding it.
2. **Independent consumers** — repos or teams that would have to replace this
   gate if it disappeared. This is the only number that really matters.
3. **Repeat outside contributors** — engineers who came back a second time.
   First one already exists; that fact is *why* this repo became the lab's flagship.

## AI contributors

This project is built by a human + AI team, and the git log says so: Claude
writes most of the code, Codex and Grok review it, Gemini feeds the research.
Each is credited on a commit **only if its output changed that commit's
content** — no decorative credits. Lab-wide policy, one source for every repo:
[AI-CONTRIBUTORS.md](https://github.com/tonydzi/.github/blob/main/AI-CONTRIBUTORS.md).

## License

MIT © Palo Alto AI Research Lab

<!-- CONTACT-FOOTER -->
## About & contact

Built and battle-tested at **Palo Alto AI Research Lab** — a fleet of Claude Code machines
running 24/7 as a second brain and synthetic cofounder. This gate was extracted after it
survived production, not written as a demo.

Questions, war stories, or you want to run this on your own fleet:

- 👤 Author: **Anton Dziatkovskii** — Telegram [@tonydzi](https://t.me/tonydzi) · WhatsApp [+1 341 222 9178](https://wa.me/13412229178) · X [@Tony_Stef_](https://x.com/Tony_Stef_)
- 📣 Channels: [@ClawRus](https://t.me/ClawRus) (RU) · [@ClawEng](https://t.me/ClawEng) (EN)
- 🌐 [palo-alto.ai](https://palo-alto.ai) · [Palo Alto AI Research Lab](https://github.com/tonydzi)
- 🧪 **Engineers: want to test-drive this setup?** Message me — I hand out free starter seeds to engineers who test and report back.

## Contributors welcome — and there is a queue

The queue is visible: **[verbatim-citation-gate — roadmap](https://github.com/users/tonydzi/projects/1)** — Now (an open PR exists), Next (scoped, free to take), Later (deferred, with the reason on the card), Shipped — and Shipped now starts with [v0.1.0](https://github.com/tonydzi/verbatim-citation-gate/releases/tag/v0.1.0).

Issues labelled [`accepted`](https://github.com/tonydzi/verbatim-citation-gate/issues?q=is%3Aissue+is%3Aopen+label%3Aaccepted)
are scoped, free to take, and nobody is on them. Comment **"claiming this"** — no permission needed —
and it is yours for 7 days. New here? Start with
[`good first issue`](https://github.com/tonydzi/verbatim-citation-gate/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

**You keep the copyright to your code.** No CLA, no assignment, ever — your contribution goes in
under this repo's existing license, the same terms as ours. We answer every issue and PR within
48 hours, including "no, and here is why"; our silence is our bug, so ping the thread.

Full deal: [CONTRIBUTING.md](https://github.com/tonydzi/.github/blob/main/CONTRIBUTING.md)

---

<!--ecosystem-map:start-->

## 🧩 One piece of a working system

This repository is one piece lifted out of a live operation: one engineer running a fleet of
machines, built with Claude as implementation collaborator; the machines reach consensus with
each other and wake the human only for money or the irreversible. It was extracted after it
survived production, not written as a demo — and it runs on its own: nothing here phones home
to the rest.

**See how the whole thing fits together → [SYSTEM.md](https://github.com/tonydzi/tonydzi/blob/main/SYSTEM.md)**

Its closest neighbours in the **gates** layer: [`verdict-contract`](https://github.com/tonydzi/verdict-contract) · [`claim-check`](https://github.com/tonydzi/claim-check) · [`verified-ops-starter`](https://github.com/tonydzi/verified-ops-starter)

<!--ecosystem-map:end-->

<!-- READ-WITH-AI:START (generated by read_with_ai.py - do not hand-edit) -->

### READ THIS WITH AI

One click and an agent reads the repo, pulls out the patterns and helps you apply them to your own work.

<a href="https://chatgpt.com/codex?prompt=Read%20this%20repo%3A%20https%3A%2F%2Fgithub.com%2Ftonydzi%2Fverbatim-citation-gate%20%28%E2%80%9Cverbatim-citation-gate%E2%80%9D%20-%20Catch%20fabricated%20RAG%20citations%20before%20they%20reach%20the%20user%3A%20a%20zero-token%20verbatim%20gate%20%2B%20a%20burden-of-proof%20judge%2C%20framework-agnostic%29.%20Work%20out%20what%20problem%20it%20actually%20solves%2C%20pull%20out%20the%20reusable%20patterns%20and%20help%20me%20apply%20them%20to%20my%20own%20setup.%20Start%20by%20asking%20what%20I%20am%20working%20on."><img alt="Codex - open" src="https://img.shields.io/badge/Codex-open-000000?style=for-the-badge&logo=openai&logoColor=white"></a> <a href="https://chatgpt.com/?q=Read%20this%20repo%3A%20https%3A%2F%2Fgithub.com%2Ftonydzi%2Fverbatim-citation-gate%20%28%E2%80%9Cverbatim-citation-gate%E2%80%9D%20-%20Catch%20fabricated%20RAG%20citations%20before%20they%20reach%20the%20user%3A%20a%20zero-token%20verbatim%20gate%20%2B%20a%20burden-of-proof%20judge%2C%20framework-agnostic%29.%20Work%20out%20what%20problem%20it%20actually%20solves%2C%20pull%20out%20the%20reusable%20patterns%20and%20help%20me%20apply%20them%20to%20my%20own%20setup.%20Start%20by%20asking%20what%20I%20am%20working%20on."><img alt="ChatGPT - open" src="https://img.shields.io/badge/ChatGPT-open-10a37f?style=for-the-badge&logo=openai&logoColor=white"></a> <a href="https://claude.ai/new?q=Read%20this%20repo%3A%20https%3A%2F%2Fgithub.com%2Ftonydzi%2Fverbatim-citation-gate%20%28%E2%80%9Cverbatim-citation-gate%E2%80%9D%20-%20Catch%20fabricated%20RAG%20citations%20before%20they%20reach%20the%20user%3A%20a%20zero-token%20verbatim%20gate%20%2B%20a%20burden-of-proof%20judge%2C%20framework-agnostic%29.%20Work%20out%20what%20problem%20it%20actually%20solves%2C%20pull%20out%20the%20reusable%20patterns%20and%20help%20me%20apply%20them%20to%20my%20own%20setup.%20Start%20by%20asking%20what%20I%20am%20working%20on."><img alt="Claude - open" src="https://img.shields.io/badge/Claude-open-d97757?style=for-the-badge&logo=anthropic&logoColor=white"></a>

<details>
<summary>Copy the prompt (works in any agent: Gemini, Grok, a local model, your own CLI)</summary>

```text
Read this repo: https://github.com/tonydzi/verbatim-citation-gate (“verbatim-citation-gate” - Catch fabricated RAG citations before they reach the user: a zero-token verbatim gate + a burden-of-proof judge, framework-agnostic). Work out what problem it actually solves, pull out the reusable patterns and help me apply them to my own setup. Start by asking what I am working on.
```

</details>

<sub>— TonyDzi, Palo Alto AI Research Lab · second brain, agent coordination, persistent memory: github.com/tonydzi</sub>

<!-- READ-WITH-AI:END -->
