"""The LangChain example must accept a grounded answer and reject a fabricated one.

Skipped when ``langchain-core`` is not installed, so the base test run stays stdlib-only.
"""

import sys
from pathlib import Path

import pytest

pytest.importorskip("langchain_core")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples"))

import langchain_gate as ex  # noqa: E402
from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402


def _judge(n=1):
    return FakeListChatModel(responses=[ex.JUDGE_REPLY] * n)


def test_grounded_answer_passes():
    ex.guard_answer(ex.GROUNDED_ANSWER, ex.RETRIEVED, _judge())


def test_fabricated_citation_is_rejected():
    with pytest.raises(ex.CitationRejected):
        ex.guard_answer(ex.FABRICATED_ANSWER, ex.RETRIEVED, _judge(2))


def test_fabricated_citation_never_reaches_the_judge():
    calls = []
    real_call = ex.make_llm_call

    def counting(judge):
        inner = real_call(judge)

        def call(system, user):
            calls.append(user)
            return inner(system, user)

        return call

    ex.make_llm_call = counting
    try:
        with pytest.raises(ex.CitationRejected):
            ex.guard_answer(ex.FABRICATED_ANSWER, ex.RETRIEVED, _judge())
    finally:
        ex.make_llm_call = real_call
    assert len(calls) == 1  # only the real citation reached the model


def test_docs_come_from_document_metadata():
    docs = ex.docs_from_documents(ex.RETRIEVED)
    assert set(docs) == {"veltranib-rct", "restatin-meta"}
