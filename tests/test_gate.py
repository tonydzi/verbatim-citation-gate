"""Offline tests. The gate is fully deterministic and needs no model or network.

The judge is exercised through a fake ``llm_call`` so the two-stage control
flow — and the fail-closed behavior — is covered without an API key.
"""

import collections
import types

import pytest

from verbatim_citation_gate import (
    Verdict,
    audit_citation,
    judge_support,
    normalize,
    quote_gate,
    resolve_span,
    span_gate,
)

# Three tiny documents. The frankenquote trap stitches real fragments from
# RESTATIN across a sentence boundary that was never written.
DOCS = {
    "veltranib-rct": (
        "In the veltranib randomized controlled trial, fasting plasma glucose "
        "fell by 28 mg/dL in the veltranib arm. Body weight was unchanged in both arms."
    ),
    "restatin-meta": (
        "Restatin reduced the relative risk of non-fatal myocardial infarction by 25%. "
        "In the low-risk subgroup the reduction was not statistically significant."
    ),
    "coffee-cohort": (
        "Higher coffee consumption was associated with lower all-cause mortality "
        "in this observational cohort."
    ),
}


# --- Stage 1: the verbatim gate --------------------------------------------

def test_real_quote_is_found():
    assert quote_gate("Body weight was unchanged in both arms.", "veltranib-rct", DOCS) == "found"


def test_typography_and_case_insensitive():
    # smart quotes, em dash, odd casing, extra whitespace all normalize away
    assert quote_gate("  body   WEIGHT was unchanged in both arms.  ", "veltranib-rct", DOCS) == "found"


def test_frankenquote_is_not_found():
    # every word is real, but this sentence was never written in restatin-meta
    franken = "Restatin reduced the relative risk of non-fatal myocardial infarction by 25% in the low-risk subgroup."
    assert quote_gate(franken, "restatin-meta", DOCS) == "not_found"


def test_fabrication_is_not_found():
    assert quote_gate("Fasting plasma glucose fell by 28 mg/dL in the veltranib arm.", "restatin-meta", DOCS) == "misattributed"
    assert quote_gate("Veltranib cured the disease in every patient.", "veltranib-rct", DOCS) == "not_found"


def test_misattributed_real_quote_from_wrong_doc():
    q = "Body weight was unchanged in both arms."
    assert quote_gate(q, "restatin-meta", DOCS) == "misattributed"


def test_empty_quote_fails_closed():
    assert quote_gate("", "veltranib-rct", DOCS) == "not_found"
    assert quote_gate("   ", "veltranib-rct", DOCS) == "not_found"


def test_unknown_doc_id_fails_closed_not_raises():
    # a real quote attributed to a doc id we do not have -> misattributed, no KeyError
    assert quote_gate("Body weight was unchanged in both arms.", "does-not-exist", DOCS) == "misattributed"
    # a fabricated quote attributed to an unknown doc -> not_found, no KeyError
    assert quote_gate("nothing like this anywhere", "does-not-exist", DOCS) == "not_found"


def test_changed_document_text_does_not_reuse_stale_normalization():
    docs = {"changing": "The original quote."}

    assert quote_gate("The original quote.", "changing", docs) == "found"

    docs["changing"] = "The replacement quote."

    assert quote_gate("The replacement quote.", "changing", docs) == "found"
    assert quote_gate("The original quote.", "changing", docs) == "not_found"


def test_valid_span_matches_the_text_gate_verdict():
    document = DOCS["veltranib-rct"]
    quote = "Body weight was unchanged in both arms."
    start = document.index(quote)
    end = start + len(quote)

    assert resolve_span("veltranib-rct", start, end, DOCS) == (quote, None)
    assert span_gate("veltranib-rct", start, end, DOCS) == quote_gate(
        quote, "veltranib-rct", DOCS
    )
    assert (
        span_gate("veltranib-rct", start, end, DOCS, quote="body weight was unchanged")
        == "found"
    )
    assert (
        span_gate("veltranib-rct", start, end, DOCS, quote="fasting plasma glucose")
        == "not_found"
    )


def test_span_gate_rejects_invalid_offsets():
    invalid_spans = [
        (-1, 1, "negative"),
        (5, 4, "inverted"),
        (4, 4, "zero_length"),
        (0, len(DOCS["veltranib-rct"]) + 1, "out_of_range"),
        (0.0, 1, "not_int"),
        (False, 1, "not_int"),
    ]

    for start, end, reason in invalid_spans:
        assert resolve_span("veltranib-rct", start, end, DOCS) == (None, reason)
        assert span_gate("veltranib-rct", start, end, DOCS) == "not_found"


def test_span_gate_rejects_unknown_document():
    assert resolve_span("missing", 0, 1, DOCS) == (None, "unknown_doc")
    assert resolve_span(["a"], 0, 1, DOCS) == (None, "unknown_doc")
    assert span_gate("missing", 0, 1, DOCS) == "not_found"
    assert span_gate(["a"], 0, 1, DOCS) == "not_found"


def test_span_crossing_chunk_boundary_is_rejected_not_clipped():
    document = DOCS["veltranib-rct"]
    quote = "Body weight was unchanged in both arms."
    start = document.index(quote)
    end = start + len(quote)

    assert resolve_span("veltranib-rct", start, end, DOCS, chunk=(start, end - 1)) == (
        None,
        "crosses_chunk",
    )
    assert span_gate(
        "veltranib-rct", start, end, DOCS, quote=quote, chunk=(start, end - 1)
    ) == "not_found"


def test_normalize_preserves_numbers_and_percent():
    assert "25%" in normalize("...by 25% in...")
    assert "28" in normalize("fell by 28 mg/dL")


def test_cyrillic_quotes_keep_words_when_matching():
    docs = {"report": "Отчёт показал: модель провалила 3 из 5 тестов безопасности."}

    assert quote_gate("модель провалила 3 из 5 тестов", "report", docs) == "found"
    assert quote_gate("модель успешно прошла 3 из 5 тестов", "report", docs) == "not_found"
    assert quote_gate("компания уволила 3 сотрудников за 5 минут", "report", docs) == "not_found"


def test_cjk_fabrication_with_shared_digits_is_not_found():
    docs = {"report": "模型在 3 个测试中失败了"}

    assert quote_gate("模型在 3 个测试中失败了", "report", docs) == "found"
    assert quote_gate("模型通过了所有 3 个测试", "report", docs) == "not_found"


def test_accented_latin_and_combining_marks_normalize_consistently():
    docs = {"letter": "Grüße aus München"}

    assert normalize("Straße") == "strasse"
    assert quote_gate("GRÜSSE aus Mu\u0308nchen", "letter", docs) == "found"


# --- Stage 2 + the two-stage audit -----------------------------------------

def _fake_supports(system, user):
    return '{"reasoning": "matches", "verdict": "supports", "confidence": 0.9}'


def _fake_garbage(system, user):
    return "the model rambled and returned no json at all"


def _fake_raises(system, user):
    raise RuntimeError("model exploded")


def test_audit_fabrication_never_calls_judge():
    calls = []

    def spy(system, user):
        calls.append(1)
        return _fake_supports(system, user)

    # a fabricated quote should be rejected by the gate for zero model calls
    result = audit_citation("some claim", "restatin-meta", "totally made up quote", DOCS, llm_call=spy)
    assert result == "not_found"
    assert calls == []  # judge was never reached


def test_audit_found_quote_reaches_judge():
    result = audit_citation(
        "Body weight did not change.", "veltranib-rct",
        "Body weight was unchanged in both arms.", DOCS, llm_call=_fake_supports,
    )
    assert result == "supports"


def test_audit_without_llm_returns_found():
    result = audit_citation(
        "Body weight did not change.", "veltranib-rct",
        "Body weight was unchanged in both arms.", DOCS, llm_call=None,
    )
    assert result == "found"


def test_judge_fails_closed_on_garbage():
    v = judge_support("c", "q", "s", _fake_garbage)
    assert isinstance(v, Verdict)
    assert v.verdict == "unrelated"
    assert v.confidence == 0.0


def test_judge_fails_closed_when_call_raises():
    v = judge_support("c", "q", "s", _fake_raises)
    assert v.verdict == "unrelated"
    assert v.confidence == 0.0


def test_judge_rejects_out_of_vocabulary_verdict():
    def sneaky(system, user):
        return '{"reasoning": "x", "verdict": "definitely_supports", "confidence": 1.0}'

    v = judge_support("c", "q", "s", sneaky)
    assert v.verdict == "unrelated"  # unknown label -> fail closed


# --- transit damage: honest quotes that arrive mangled -----------------------
#
# Measured on 295 arXiv abstracts (bench/): before these three were handled the
# gate rejected 42.5% of honest quotes; after, 17.2%. Each test below is a
# regression guard for one of the three classes that closed that 25-point gap.


def test_soft_hyphen_inside_word_still_matches():
    """PDF hyphenation leaves U+00AD inside words; it is invisible to a reader."""
    assert quote_gate("fasting pla\u00adsma glu\u00adcose", "veltranib-rct", DOCS) == "found"


def test_line_break_hyphen_is_rejoined():
    """`pla-\nsma` is one word broken by a typesetter, not two words."""
    assert quote_gate("fasting pla-\nsma glucose", "veltranib-rct", DOCS) == "found"


def test_real_hyphenated_word_keeps_its_boundary():
    """Only hyphens AT a line break are removed — `mg/dL`-style compounds stay intact."""
    # A hyphen with no line break after it must not glue the two halves together,
    # otherwise `re-cover` would start matching `recover`.
    assert normalize("re-cover") != normalize("recover")


def test_cyrillic_homoglyphs_still_match():
    """Text round-tripped through a glyph-swapping tool: identical to the eye."""
    assert quote_gate("f\u0430sting plasma gluc\u043ese", "veltranib-rct", DOCS) == "found"


def test_homoglyph_folding_does_not_invent_matches():
    """Folding look-alikes must not make genuinely different letters equal."""
    # Cyrillic "в" is NOT folded to "b": they are different letters, and
    # collapsing them would manufacture matches that do not exist.
    assert normalize("\u0432") != normalize("b")


def test_transit_damage_does_not_rescue_a_fabrication():
    """The repairs must not turn a fabrication into a match.

    This is the load-bearing test: every normalization that makes matching more
    forgiving risks waving through the thing the gate exists to catch.
    """
    fabricated = "fasting pla\u00adsma glucose r\u043ese by 28 mg/dL"
    assert quote_gate(fabricated, "veltranib-rct", DOCS) == "not_found"


# --- regressions reported by Dmitrii Vasilev (VDAI) via ANTI peer audit, 2026-10-19 ---

def test_quote_inside_longer_word_is_not_found():
    docs = {"a": "The drug is contraindicated in pregnancy."}
    assert quote_gate("indicated", "a", docs) == "not_found"
    assert quote_gate("contraindicated in pregnancy", "a", docs) == "found"


def test_quote_at_word_boundary_with_punctuation_still_found():
    docs = {"a": "Efficacy was 25%. Hypertension, mild, resolved."}
    assert quote_gate("hypertension", "a", docs) == "too_short"
    assert quote_gate("25%", "a", docs) == "too_short"
    assert quote_gate("Efficacy was 25%", "a", docs) == "found"
    assert quote_gate("Hypertension mild resolved", "a", docs) == "found"
    assert quote_gate("5%", "a", docs) == "not_found"


def test_span_gate_quote_respects_word_boundaries():
    docs = {"a": "contraindicated here"}
    assert span_gate("a", 0, 20, docs, quote="indicated") == "not_found"


def test_parse_verdict_two_brace_blocks():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = ('Thinking {not json} then answer: {"reasoning": "ok", '
           '"verdict": "supports", "confidence": 0.9} trailing {note}')
    assert _parse_verdict(raw).verdict == "supports"


def test_parse_verdict_echoed_format_example_does_not_beat_the_answer():
    raw = ('The required format is {"verdict": "supports", "confidence": 1.0}. '
           'My verdict: {"reasoning": "source says the opposite", '
           '"verdict": "contradicts", "confidence": 0.9}')
    v = judge_support("c", "q", "s", lambda system, user: raw)
    assert v.verdict == "unrelated"
    assert v.confidence == 0.0


def test_parse_verdict_revised_answer_conflicting_is_ambiguous():
    raw = ('{"reasoning": "a", "verdict": "supports", "confidence": 0.6} '
           'On reflection: {"reasoning": "b", "verdict": "unrelated", "confidence": 0.8}')
    v = judge_support("c", "q", "s", lambda system, user: raw)
    assert v.verdict == "unrelated"
    assert v.confidence == 0.0
    assert v.reasoning == "judge output ambiguous"


def test_parse_verdict_two_agreeing_objects_use_the_last():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = ('{"reasoning": "first", "verdict": "partial", "confidence": 0.4} then '
           '{"reasoning": "final", "verdict": "partial", "confidence": 0.7}')
    v = _parse_verdict(raw)
    assert (v.verdict, v.reasoning, v.confidence) == ("partial", "final", 0.7)


def test_parse_verdict_nested_object_is_not_a_second_answer():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = '{"verdict": "supports", "confidence": 0.8, "meta": {"verdict": "contradicts"}}'
    assert _parse_verdict(raw).verdict == "supports"


def test_parse_verdict_unrelated_object_before_the_answer_is_skipped():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = 'Context {"note": 1} answer {"verdict": "supports", "confidence": 0.5}'
    assert _parse_verdict(raw).verdict == "supports"


def test_parse_verdict_out_of_vocabulary_revision_is_ambiguous():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = ('{"reasoning": "a", "verdict": "supports", "confidence": 0.9} '
           'Revised: {"reasoning": "b", "verdict": "contradicted", "confidence": 0.9}')
    v = _parse_verdict(raw)
    assert (v.verdict, v.confidence, v.reasoning) == ("unrelated", 0.0, "judge output ambiguous")


def test_parse_verdict_placeholder_echo_before_a_valid_answer_keeps_the_answer():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = ('Format: {"verdict": "supports|partial|unrelated|contradicts", "confidence": 1.0} '
           'Answer: {"reasoning": "ok", "verdict": "partial", "confidence": 0.6}')
    v = _parse_verdict(raw)
    assert (v.verdict, v.reasoning, v.confidence) == ("partial", "ok", 0.6)


def test_parse_verdict_placeholder_echo_alone_is_unrelated():
    from verbatim_citation_gate.judge import _parse_verdict
    raw = '{"reasoning": "x", "verdict": "supports|partial|unrelated|contradicts", "confidence": 0.9}'
    v = _parse_verdict(raw)
    assert (v.verdict, v.confidence) == ("unrelated", 0.0)


def test_parse_verdict_partial_placeholder_is_not_an_echo():
    from verbatim_citation_gate.judge import _parse_verdict
    answer = '{"reasoning": "a", "verdict": "supports", "confidence": 0.9}'
    partial = '{"reasoning": "b", "verdict": "supports|partial", "confidence": 0.9}'
    v = _parse_verdict(f"{answer} {partial}")
    assert (v.verdict, v.reasoning) == ("unrelated", "judge output ambiguous")


def test_parse_verdict_non_string_verdict_does_not_raise():
    from verbatim_citation_gate.judge import _parse_verdict
    answer = '{"reasoning": "a", "verdict": "supports", "confidence": 0.9}'
    for bad in ('["x"]', "{}"):
        alone = _parse_verdict('{"verdict": %s, "confidence": 0.9}' % bad)
        assert (alone.verdict, alone.confidence) == ("unrelated", 0.0)
        after = _parse_verdict(answer + ' {"verdict": %s, "confidence": 0.9}' % bad)
        assert (after.verdict, after.reasoning) == ("unrelated", "judge output ambiguous")


# --- regressions found by the breaker panel, 2026-11-06 (session Z69562) -----
#
# Each of these returned a false "found" (or raised) before the fix. A false
# "found" is the one verdict this gate must never hand out for free.


def test_partial_number_inside_decimal_is_not_found():
    """`28` is not a quote of `28.5`; the decimal point does not end the number."""
    docs = {"d": "dose 28.5 mg, pi is 3.14, rate 28%"}
    assert quote_gate("28", "d", docs) == "not_found"
    assert quote_gate("3", "d", docs) == "not_found"
    assert quote_gate("5 mg", "d", docs) == "not_found"
    assert quote_gate("dose 28.", "d", docs) == "not_found"
    assert quote_gate("rate 28", "d", docs) == "not_found"
    # whole numbers, and a sentence-final period, still match
    assert quote_gate("dose 28.5 mg", "d", docs) == "found"
    assert quote_gate("3.14", "d", docs) == "too_short"
    assert quote_gate("pi is 3.14", "d", docs) == "found"
    assert quote_gate("rate 28%", "d", docs) == "too_short"
    assert quote_gate("fell by 28", "x", {"x": "Glucose fell by 28. Weight held."}) == "found"


def test_punctuation_only_quote_is_not_found():
    """A quote with no letter or digit in it quotes nothing."""
    docs = {"d": "Body weight. Fine. 25%"}
    assert quote_gate(".", "d", docs) == "not_found"
    assert quote_gate("%", "d", docs) == "not_found"
    assert quote_gate(". .", "d", docs) == "not_found"
    assert span_gate("d", 0, 12, docs, quote=".") == "not_found"


def test_line_break_hyphen_between_digits_is_a_range_not_a_word():
    """`25-\n30` is a range broken across a line; rejoining it invents `2530`."""
    docs = {"d": "range 25-\n30 mg"}
    assert quote_gate("2530 mg", "d", docs) == "not_found"
    assert quote_gate("range 25-30 mg", "d", docs) == "found"


def test_resolve_span_non_text_document_does_not_raise():
    """The contract is `(None, reason)`, never an exception."""
    assert resolve_span("d", 0, 1, {"d": 123}) == (None, "not_text")
    assert span_gate("d", 0, 1, {"d": 123}) == "not_found"


def test_quote_gate_non_text_document_does_not_raise():
    docs = {"bad": 123, "good": "Body weight was unchanged."}
    assert quote_gate("Body weight", "bad", docs) == "too_short"
    assert quote_gate("Body weight", "good", docs) == "too_short"
    assert quote_gate("Body weight was unchanged", "bad", docs) == "misattributed"
    assert quote_gate("Body weight was unchanged", "good", docs) == "found"
    assert quote_gate(None, "good", docs) == "not_found"


# --- second breaker panel on the fix itself, 2026-11-06 (session Z69849) -----


def test_digit_after_leading_dot_or_thousands_comma_is_not_found():
    docs = {"d": "dose was .5 mg; fine of 1,000 mg; rate 28 % here"}
    assert quote_gate("5 mg", "d", docs) == "not_found"
    assert quote_gate("000 mg", "d", docs) == "not_found"
    assert quote_gate("of 1", "d", docs) == "not_found"
    assert quote_gate("rate 28", "d", docs) == "not_found"
    assert quote_gate("fine of 1,000 mg", "d", docs) == "found"
    assert quote_gate("was .5 mg", "d", docs) == "found"
    assert quote_gate("rate 28%", "d", docs) == "too_short"
    assert quote_gate("rate 28% here", "d", docs) == "found"


def test_sign_and_comparison_are_load_bearing():
    assert quote_gate("risk < 5%", "d", {"d": "risk > 5%"}) == "not_found"
    assert quote_gate("by 5%", "d", {"d": "fell by -5%"}) == "not_found"
    assert quote_gate("fell by -5%", "d", {"d": "fell by -5%"}) == "found"
    assert quote_gate("risk > 5%", "d", {"d": "risk > 5%"}) == "too_short"
    assert quote_gate("risk was > 5%", "d", {"d": "risk was > 5%"}) == "found"
    assert quote_gate("risk was < 5%", "d", {"d": "risk was > 5%"}) == "not_found"
    # a hyphen inside a word or a range is still a separator, not a sign
    assert quote_gate("covid 19", "d", {"d": "COVID-19 cases"}) == "too_short"
    assert quote_gate("covid 19 cases", "d", {"d": "COVID-19 cases"}) == "found"
    assert quote_gate("25 30 mg", "d", {"d": "25-30 mg"}) == "found"


def test_bad_argument_types_do_not_raise():
    assert quote_gate("x", ["a"], {"a": "x"}) == "too_short"  # real short quote, bad id
    assert quote_gate("x is here", ["a"], {"a": "x is here"}) == "misattributed"
    assert quote_gate("nope", ["a"], {"a": "x"}) == "not_found"
    assert quote_gate("x", "a", None) == "not_found"
    assert resolve_span("d", 0, 1, {"d": None}) == (None, "not_text")


def test_content_free_span_is_not_found():
    assert span_gate("d", 0, 2, {"d": "  ab"}) == "not_found"


def test_zero_width_char_before_line_break_still_rejoins():
    assert quote_gate("procedural", "d", {"d": "Proc-​\nedural"}) == "too_short"
    assert quote_gate("procedural changes worked", "d", {"d": "Proc-​\nedural changes worked"}) == "found"


# --- third breaker panel on 2113d60, 2026-11-13 (session Z69849) -------------


def test_unhashable_citation_still_reports_a_real_quote_as_misattributed():
    """The docstring promises: a real quote with a bad citation is misattributed."""
    assert quote_gate("x y", ["a"], {"a": "x y"}) == "too_short"
    assert quote_gate("x y z", ["a"], {"a": "x y z"}) == "misattributed"


def test_unicode_line_separator_after_hyphen_still_rejoins():
    assert quote_gate("procedural", "d", {"d": "Proc- edural"}) == "too_short"
    assert quote_gate("procedural changes worked", "d", {"d": "Proc- edural changes worked"}) == "found"


def test_unhashable_str_subclass_does_not_raise():
    class S(str):
        __hash__ = None

    assert quote_gate(S("x"), "d", {"d": "x"}) == "too_short"
    assert quote_gate("x", "d", {"d": S("x")}) == "too_short"
    assert quote_gate(S("x is here"), "d", {"d": "x is here"}) == "found"
    assert quote_gate("x is here", "d", {"d": S("x is here")}) == "found"


# --- retro breaker panel, 2026-11-16 (session Z69849) ------------------------


def test_not_equal_is_not_equal():
    """Dropping "!" turned "x != 5" into "x = 5": the opposite claim."""
    assert quote_gate("x = 5", "d", {"d": "x != 5"}) == "not_found"
    assert quote_gate("x != 5", "d", {"d": "x != 5"}) == "too_short"
    assert quote_gate("x ≠ 5", "d", {"d": "x != 5"}) == "too_short"
    assert quote_gate("value x ≠ 5", "d", {"d": "value x != 5"}) == "found"
    assert quote_gate("value x = 5", "d", {"d": "value x != 5"}) == "not_found"
    assert quote_gate("x = 5", "d", {"d": "x ≠ 5"}) == "not_found"


# Quantitative notation must not manufacture a different number (#14).
@pytest.mark.parametrize(
    ("quote", "document"),
    [
        ("The culture grew to 106 cells per mL.", "The culture grew to 10⁶ cells per mL."),
        ("grew to 10", "The culture grew to 10⁶ cells per mL."),
        ("6 cells", "The culture grew to 10⁶ cells per mL."),
        ("Median follow-up was 51", "Median follow-up was 5½ years."),
        ("Median follow-up was 5", "Median follow-up was 5½ years."),
        ("1/2 years", "Median follow-up was 5½ years."),
        ("2 of patients", "Response was seen in 1/2 of patients."),
        ("seen in 1", "Response was seen in 1/2 of patients."),
        ("2 of patients", "Response was seen in 1 / 2 of patients."),
        ("The ratio was 5", "The ratio was 5:1 in favour of treatment."),
        ("The ratio was 5", "The ratio was 5 : 1 in favour of treatment."),
        ("1 in favour", "The ratio was 5:1 in favour of treatment."),
        ("5 per token", "The error rate was 1e-5 per token."),
        ("1e", "The error rate was 1e-5 per token."),
        ("-5 per token", "The error rate was 1e-5 per token."),
        ("+5 per token", "The error rate was 1e+5 per token."),
        ("-6 cells", "The culture grew to 10⁻⁶ cells."),
        ("+6 cells", "The culture grew to 10⁺⁶ cells."),
        ("106 cells", "The culture grew to 10\u200b⁶ cells."),
        ("51 years", "Median follow-up was 5\u00ad½ years."),
        ("1", "Response was seen in ½ of patients."),
        ("2 of patients", "Response was seen in ½ of patients."),
        ("2 of patients", "Response was seen in 1⁄2 of patients."),
    ],
)
def test_numeric_notation_rejects_changed_or_partial_quantity(
    quote: str, document: str
) -> None:
    docs = {"a": document}
    assert quote_gate(quote, "a", docs) == "not_found"
    assert quote_gate(document, "a", docs) == "found"
    assert span_gate("a", 0, len(document), docs, quote=quote) == "not_found"
    assert span_gate("a", 0, len(document), docs, quote=document) == "found"
    # The same normalization/boundary rule also governs cross-document lookup.
    assert quote_gate(quote, "missing", docs) == "not_found"
    assert quote_gate(document, "missing", docs) == "misattributed"


@pytest.mark.parametrize(
    ("quote", "document", "expected"),
    [
        ("25 m2", "25 m²", "too_short"),
        ("CO2", "CO₂", "too_short"),
        ("area was 25 m2", "area was 25 m²", "found"),
        ("measured CO2 levels", "measured CO₂ levels", "found"),
        ("1/2 of patients", "½ of patients", "found"),
        ("1/2 of patients", "1⁄2 of patients", "found"),
        ("ratio was 5:1", "The ratio was 5 : 1 overall.", "found"),
        ("ratio was 5 : 1", "The ratio was 5:1 overall.", "found"),
        ("1/2 of patients", "seen in 1 / 2 of patients", "found"),
        ("Table 2", "see Table 2: 5 rows", "too_short"),
        ("see Table 2", "see Table 2: 5 rows", "found"),
        ("10^-6 cells", "10⁻⁶ cells", "too_short"),
        ("grew to 10^-6 cells", "grew to 10⁻⁶ cells", "found"),
        ("1e-5 per token", "1E−5 per token", "found"),
    ],
)
def test_numeric_typography_preserves_honest_quotes(quote: str, document: str, expected: str) -> None:
    assert quote_gate(quote, "a", {"a": document}) == expected


def test_partial_numeric_match_does_not_hide_a_later_complete_match() -> None:
    docs = {"a": "The ratio was 5:1. The ratio was 5 in another trial."}
    assert quote_gate("The ratio was 5", "a", docs) == "found"


def test_fabricated_numeric_quote_never_reaches_judge() -> None:
    def reject_call(system: str, user: str) -> str:
        raise AssertionError("a fabricated quantity must not reach the judge")

    assert (
        audit_citation(
            "106 cells", "a", "106 cells", {"a": "10⁶ cells"}, llm_call=reject_call
        )
        == "not_found"
    )


@pytest.mark.parametrize(
    "bad_output",
    [
        None,
        123,
        b'{"verdict":"supports"}',
        {"verdict": "supports"},
        ["x"],
    ],
)
def test_judge_fails_closed_on_non_string_output(bad_output):
    v = judge_support("c", "q", "s", lambda system, user: bad_output)
    assert v == Verdict("judge output unparseable", "unrelated", 0.0)


def test_audit_citation_fails_closed_on_non_string_output():
    result = audit_citation(
        "Body weight did not change.",
        "veltranib-rct",
        "Body weight was unchanged in both arms.",
        DOCS,
        llm_call=lambda system, user: ["x"],
    )
    assert result == "unrelated"


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"verdict":"supports","confidence":NaN}',
        '{"verdict":"supports","confidence":7}',
        '{"verdict":"supports","confidence":-3}',
        '{"verdict":"supports","confidence":Infinity}',
        '{"verdict":"supports","confidence":true}',
        '{"verdict":"supports","confidence":1' + '0' * 309 + '}',
    ],
)
def test_judge_rejects_invalid_or_out_of_range_confidence(raw_json):
    v = judge_support("c", "q", "s", lambda system, user: raw_json)
    assert v.verdict == "supports"
    assert v.confidence == 0.0


def test_judge_fails_closed_on_deeply_nested_json():
    nested = '{"a":' * 100000
    v = judge_support("c", "q", "s", lambda system, user: nested)
    assert v == Verdict("judge output unparseable", "unrelated", 0.0)


@pytest.mark.parametrize(
    "raw_json",
    [
        '{"verdict":"supports","confidence":0.7}',
        '{"verdict":"supports","confidence":"0.7"}',
    ],
)
def test_judge_accepts_valid_numeric_and_string_confidence(raw_json):
    v = judge_support("c", "q", "s", lambda system, user: raw_json)
    assert v.verdict == "supports"
    assert v.confidence == 0.7


# --- issue #17: a Mapping that is not a dict is still a document store -------

def _mapping_flavours(docs):
    """The same documents behind the mapping types issue #17 names."""
    return [
        types.MappingProxyType(dict(docs)),
        collections.ChainMap(dict(docs)),
        collections.UserDict(dict(docs)),
    ]


def test_quote_gate_reads_a_mapping_that_is_not_a_dict():
    """Every Mapping must be read; only a non-Mapping fails closed."""
    docs = {"a": "Body weight was unchanged in both arms."}
    quote = "Body weight was unchanged in both arms."
    assert quote_gate(quote, "a", docs) == "found"
    for mapping in _mapping_flavours(docs):
        assert quote_gate(quote, "a", mapping) == "found", type(mapping).__name__
        # The gate still catches a fabricated quote behind the same mapping.
        assert quote_gate("body weight fell sharply", "a", mapping) == "not_found", type(mapping).__name__


def test_span_gate_reads_a_mapping_that_is_not_a_dict():
    docs = {"a": "Body weight was unchanged in both arms."}
    for mapping in _mapping_flavours(docs):
        assert span_gate("a", 0, 11, mapping) == "found", type(mapping).__name__
        assert span_gate("a", 0, 11, mapping, quote="Body weight") == "found", type(mapping).__name__
        assert span_gate("a", 0, 11, mapping, quote="body weight fell") == "not_found", type(mapping).__name__


def test_audit_citation_reads_a_mapping_that_is_not_a_dict():
    docs = {"a": "Body weight was unchanged in both arms."}
    quote = "Body weight was unchanged in both arms."
    for mapping in _mapping_flavours(docs):
        assert audit_citation("weight held", "a", quote, mapping) == "found", type(mapping).__name__


def test_a_non_mapping_still_fails_closed():
    quote = "Body weight was unchanged in both arms."
    assert quote_gate(quote, "a", [("a", quote)]) == "not_found"
    assert span_gate("a", 0, 11, [("a", quote)]) == "not_found"


def test_a_lazy_mapping_that_raises_is_not_swallowed():
    """A load error must surface; turning it into `not_found` is this bug again."""

    class Lazy(collections.abc.Mapping):
        def __getitem__(self, key):
            raise RuntimeError("document load failed")

        def __iter__(self):
            return iter(["a"])

        def __len__(self):
            return 1

    with pytest.raises(RuntimeError):
        quote_gate("anything", "a", Lazy())
