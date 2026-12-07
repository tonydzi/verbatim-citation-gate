"""Wire the citation gate into a LangChain pipeline, offline.

LangChain hands you ``Document`` objects and a chat model that returns a
cited answer. This example shows the three pieces of glue you need:

1. build ``docs`` (a ``{doc_id: text}`` mapping) from the retrieved Documents,
2. run every citation in the model's answer through ``audit_citation``,
3. reject the answer when any citation is not ``supports``.

It runs with no API key and no network: the "model" is LangChain's
``FakeListChatModel``, and the judge is a second fake. Swap both for real
chat models (for example ``ChatOpenAI`` or ``ChatAnthropic``) and nothing else
changes.

    pip install langchain-core
    python examples/langchain_gate.py

The first answer holds only real citations and passes. The second holds one
fabricated citation, so ``guard_answer`` raises ``CitationRejected`` and the
script exits non-zero. That is the point: it doubles as a check.
"""

from __future__ import annotations

import json
from typing import Iterable

from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from verbatim_citation_gate import audit_citation

# What your retriever would return. ``doc_id`` lives in the Document metadata.
RETRIEVED = [
    Document(
        page_content=(
            "In the veltranib randomized controlled trial, fasting plasma glucose "
            "fell by 28 mg/dL in the veltranib arm. Body weight was unchanged in both arms."
        ),
        metadata={"doc_id": "veltranib-rct"},
    ),
    Document(
        page_content=(
            "Restatin reduced the relative risk of non-fatal myocardial infarction by 25%. "
            "In the low-risk subgroup the reduction was not statistically significant."
        ),
        metadata={"doc_id": "restatin-meta"},
    ),
]

JUDGE_REPLY = '{"reasoning": "the quote states it directly", "verdict": "supports", "confidence": 0.9}'

# Two canned model answers. A real chat model would produce these.
GROUNDED_ANSWER = [
    {
        "claim": "Body weight did not change on veltranib.",
        "doc_id": "veltranib-rct",
        "quote": "Body weight was unchanged in both arms.",
    },
]
FABRICATED_ANSWER = GROUNDED_ANSWER + [
    {
        "claim": "Veltranib caused rapid weight loss.",
        "doc_id": "veltranib-rct",
        "quote": "Veltranib produced dramatic weight loss.",
    },
]


class CitationRejected(Exception):
    """Raised when an answer carries a citation the gate does not accept."""


def docs_from_documents(documents: Iterable[Document]) -> dict[str, str]:
    """Turn retrieved LangChain Documents into the ``{doc_id: text}`` the gate reads."""
    return {d.metadata["doc_id"]: d.page_content for d in documents}


def make_llm_call(judge_model):
    """Adapt a LangChain chat model to the ``llm_call(system, user) -> str`` shape."""

    def llm_call(system: str, user: str) -> str:
        return judge_model.invoke([("system", system), ("human", user)]).content

    return llm_call


def guard_answer(citations: list[dict], documents: Iterable[Document], judge_model) -> None:
    """Audit every citation. Raise ``CitationRejected`` unless all are ``supports``."""
    docs = docs_from_documents(documents)
    llm_call = make_llm_call(judge_model)
    rejected = []
    for c in citations:
        verdict = audit_citation(c["claim"], c["doc_id"], c["quote"], docs, llm_call=llm_call)
        print(f"{verdict:>14}  |  {c['claim']}")
        if verdict != "supports":
            rejected.append((verdict, c["claim"]))
    if rejected:
        raise CitationRejected(f"{len(rejected)} citation(s) rejected: {rejected}")


def cited_answer(model) -> list[dict]:
    """Ask the chat model for an answer and read its citations (JSON list)."""
    return json.loads(model.invoke("Answer with citations.").content)


if __name__ == "__main__":
    print("Grounded answer:")
    model = FakeListChatModel(responses=[json.dumps(GROUNDED_ANSWER)])
    guard_answer(cited_answer(model), RETRIEVED, FakeListChatModel(responses=[JUDGE_REPLY]))
    print("accepted\n")

    print("Answer with a fabricated citation:")
    model = FakeListChatModel(responses=[json.dumps(FABRICATED_ANSWER)])
    guard_answer(cited_answer(model), RETRIEVED, FakeListChatModel(responses=[JUDGE_REPLY] * 2))
