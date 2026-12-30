"""Minimum evidence is separate from literal matching (issue #4)."""

import pytest

from verbatim_citation_gate import audit_citation, quote_gate, span_gate


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("the", "too_short"),
        ("by", "too_short"),
        ("a", "too_short"),
        ("not recommended", "too_short"),
        ("12%", "too_short"),
        ("p = 0.05", "too_short"),
        ("HR 0.71", "too_short"),
        ("we shipped it", "found"),
        ("grew by 12%", "found"),
        ("risk was < 5%", "found"),
        ("three . %", "too_short"),
        (".", "not_found"),
        ("unseen", "not_found"),
        ("", "not_found"),
    ],
)
def test_evidence_threshold(quote, expected):
    docs = {
        "a": "The revenue grew by 12 %. A trial. Not recommended. "
        "P=0.05; HR 0.71. We shipped it. Risk was <5%. Three . %."
    }
    assert quote_gate(quote, "a", docs) == expected


def test_precedence_and_exact_match():
    docs = {"a": "we shipped it", "b": "they shipped it today; the"}
    assert quote_gate("the", "a", docs) == "too_short"
    assert quote_gate("the", "unknown", docs) == "too_short"
    assert quote_gate("shipped it", "a", docs) == "too_short"
    assert quote_gate("they shipped it", "a", docs) == "misattributed"
    assert quote_gate("we shipped today", "a", docs) == "not_found"
    assert quote_gate("it shipped", "a", docs) == "not_found"


@pytest.mark.parametrize(
    ("short", "long"),
    [
        ("甲乙丙丁戊", "甲乙丙丁戊己"),  # Han
        ("あいうえお", "あいうえおか"),  # Hiragana
        ("アイウエオ", "アイウエオカ"),  # Katakana
        ("กขคงจ", "กขคงจฉ"),  # Thai
        ("ກຂຄງຈ", "ກຂຄງຈສ"),  # Lao
        ("កខគឃង", "កខគឃងច"),  # Khmer
        ("ကခဂဃင", "ကခဂဃငစ"),  # Myanmar
        ("甲あ乙イ丙", "甲あ乙イ丙ウ"),  # mixed Japanese scripts
    ],
)
def test_unsegmented_script_threshold(short, long):
    docs = {"a": short + "。 " + long}
    assert quote_gate(short, "a", docs) == "too_short"
    assert quote_gate(long, "a", docs) == "found"
    assert quote_gate(long, "missing", docs) == "misattributed"


@pytest.mark.parametrize("quote", ["甲乙丙丁a1", "abcdef", "กขคงจ้", "한글표현입니다"])
def test_other_characters_do_not_fill_script_threshold(quote):
    assert quote_gate(quote, "a", {"a": quote}) == "too_short"


def test_whole_word_boundary_is_not_widened_for_unsegmented_scripts():
    quote = "研究結果非常重要"
    assert quote_gate(quote, "a", {"a": "本" + quote + "です"}) == "not_found"


def test_audit_does_not_call_judge_for_insufficient_evidence():
    calls = []

    def spy(system, user):
        calls.append(user)
        return '{"verdict":"supports","confidence":1,"reasoning":"yes"}'

    docs = {"a": "The revenue grew by 12 %."}
    assert audit_citation("Revenue grew", "a", "12%", docs, llm_call=spy) == "too_short"
    assert audit_citation("Revenue grew", "a", "12%", docs) == "too_short"
    assert calls == []
    assert audit_citation("Revenue grew", "a", "grew by 12%", docs, llm_call=spy) == "supports"
    assert len(calls) == 1


def test_literal_span_does_not_apply_quote_threshold():
    docs = {"a": "The revenue grew by 12%."}
    assert quote_gate("The", "a", docs) == "too_short"
    assert span_gate("a", 0, 3, docs) == "found"
    assert span_gate("a", 0, 3, docs, quote="The") == "found"
    assert span_gate("a", 0, 3, docs, quote="There") == "not_found"


@pytest.mark.parametrize(
    ("quote", "document", "expected"),
    [
        ("grew by 12%", "revenue grew by 12 %", "found"),
        ("grew by 12", "revenue grew by 12 %", "not_found"),
        ("the ratio was 5:1", "the ratio was 5 : 1 overall", "found"),
        ("the ratio was 5", "the ratio was 5 : 1 overall", "not_found"),
        ("see table 2", "see Table 2: 5 rows", "found"),
        ("see table 2:5", "see Table 2: 5 rows", "not_found"),
        ("risk was < 5%", "risk was > 5%", "not_found"),
    ],
)
def test_quantitative_boundaries_survive(quote, document, expected):
    assert quote_gate(quote, "a", {"a": document}) == expected


@pytest.mark.parametrize(
    ("short", "long"),
    [
        ("データベー", "データベース"),  # prolonged kana sound mark
        ("甲乙丙丁々", "甲乙丙丁戊々"),  # ideographic iteration mark
        ("二〇二六年", "二〇二六年末"),  # ideographic zero
        ("甲乙丙丁〻", "甲乙丙丁戊〻"),  # vertical iteration mark
    ],
)
def test_script_specific_marks_count_toward_threshold(short, long):
    docs = {"a": short + "。 " + long}
    assert quote_gate(short, "a", docs) == "too_short"
    assert quote_gate(long, "a", docs) == "found"


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("2026-12-27", "found"),
        ("2026-12", "too_short"),
        ("it's a", "found"),
        ("state-of-the-art", "found"),
    ],
)
def test_threshold_counts_normalized_tokens_not_linguistic_words(quote, expected):
    assert quote_gate(quote, "a", {"a": quote}) == expected
