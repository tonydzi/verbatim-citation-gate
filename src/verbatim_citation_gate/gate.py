"""Stage 1 — the deterministic verbatim gate.

Zero dependencies, zero tokens. Before any model is asked whether a quote
*supports* a claim, this stage asks the cheaper, prior question: **does the
quote exist, verbatim, in the document it is attributed to?**

A bag-of-words comparison would pass frankenquotes — stitched "quotes" whose
every word appears in the source but whose sentence was never written. So the
gate matches the normalized quote as a contiguous substring. A real quote that
lives in a *different* document is flagged ``misattributed`` rather than
silently failing, which keeps that failure mode visible instead of collapsing
it into ``not_found``. A literal match below the minimum-evidence threshold
is instead ``too_short``, regardless of document attribution.

Because it is pure string work, the gate cannot be sweet-talked by a persuasive
citation, and every fabrication it rejects costs zero model calls.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from functools import lru_cache

__all__ = ["normalize", "quote_gate", "resolve_span", "span_gate", "GateResult"]

# The four outcomes the quote gate can return.
GateResult = str  # Literal["found", "misattributed", "not_found", "too_short"]

# A word broken across a line by a typesetter, as it survives copy-paste out of
# a PDF: a hyphen (or its Unicode variants) immediately before the break. The
# hyphen is an artifact of the layout, not of the word, so it is removed along
# with the break — otherwise ``Proc-\nedural`` and ``Procedural`` never match.
# A hyphen NOT followed by a line break is left alone and later becomes a space,
# so ``state-of-the-art`` keeps its internal boundaries. The repair only fires
# between two letters: ``25-\n30`` is a range broken across a line, and gluing
# it into ``2530`` would invent a number the document never states.
_LINEBREAK_HYPHEN = re.compile(r"(?<=[^\W\d_])[-‐‑‒–]\s*[\r\n\x85  ]\s*(?=[^\W\d_])")

# Characters that are visually identical to ASCII letters but encode as
# different codepoints. They arrive when text round-trips through a tool that
# swaps glyphs, or when a document mixes scripts. Only pairs that are
# indistinguishable when rendered are listed: a reader cannot tell them apart,
# so the matcher should not either. Deliberately conservative — near-lookalikes
# (Greek epsilon vs "e", Cyrillic "в" vs "b") are NOT folded, because collapsing
# genuinely different letters would invent matches that do not exist.
_HOMOGLYPHS = str.maketrans(
    {
        # Cyrillic → Latin
        "а": "a", "с": "c", "е": "e", "о": "o", "р": "p",
        "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s",
        # Greek → Latin
        "ο": "o", "α": "a", "ρ": "p", "ι": "i", "κ": "k",
        "ν": "v", "χ": "x",
    }
)

# NFKC would glue an exponent or mixed fraction onto the preceding number:
# ``10⁶`` -> ``106`` and ``5½`` -> ``51⁄2``. Make the numeric joins explicit
# first. Superscripts after letters (``m²``, ``CO₂``) still fold as before.
_NUMERIC_SUPERSCRIPT = re.compile(r"(?<=\d)[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_MIXED_FRACTION = re.compile(r"(?<=\d)([¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])")


def normalize(text: str) -> str:
    """Case/typography/whitespace-insensitive form for verbatim matching.

    Applies Unicode compatibility normalization and case folding, folds
    visually identical glyphs onto ASCII, repairs line-break hyphenation, drops
    punctuation that does not carry meaning, and collapses runs of whitespace.
    Numeric notation survives: a quote must not change or truncate a decimal,
    exponent, fraction, ratio or percentage into a different quantity.

    The ordering matters. Hyphenation is repaired while the line breaks are
    still present; zero-width and soft-hyphen formatting characters are
    *deleted* rather than turned into spaces, since a soft hyphen sits inside a
    word and a space there would split it; and glyph folding runs after case
    folding so only lowercase mappings are needed.
    """
    # Format characters (soft hyphen, zero-width space/joiners, bidi marks) are
    # invisible *inside* words. Dropping them keeps the word whole; replacing
    # them with a space would break it in two. They go before the hyphenation
    # repair, so a zero-width space between ``-`` and the line break cannot
    # hide the break from it.
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    text = _NUMERIC_SUPERSCRIPT.sub(
        lambda match: "^" + unicodedata.normalize("NFKC", match[0]), text
    )
    text = _MIXED_FRACTION.sub(r"+\1", text)
    text = unicodedata.normalize("NFKC", text)
    text = _LINEBREAK_HYPHEN.sub("", text)
    text = text.casefold()
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_HOMOGLYPHS)
    text = text.replace("⁄", "/")
    text = _SPACE_BEFORE_PERCENT.sub("%", text)
    text = _SPACE_AROUND_NUMERIC_SEPARATOR.sub(r"\1", text)
    # ``!=`` is one operator; dropping ``!`` would leave ``=``, the opposite claim.
    text = text.replace("!=", "≠")
    return " ".join(_keep_quantitative(text).split())


# ``28 %`` and ``28%`` state the same quantity; the space is house style.
_SPACE_BEFORE_PERCENT = re.compile(r"(?<=\d)\s+%")

# Require space on both sides so ``5 : 1`` matches ``5:1`` but ``Table 2: 5``
# stays separate. Do not join across line breaks.
_SPACE_AROUND_NUMERIC_SEPARATOR = re.compile(r"(?<=\d)[ \t]+([:/])[ \t]+(?=\d)")

# Comparison operators change what a number claims (``risk < 5%`` is not
# ``risk > 5%``), so they survive normalization as standalone tokens.
_OPERATORS = "<>≤≥=≠±"

# Characters that act as a minus or plus sign when written straight before a
# digit. U+2212 is the true minus sign; the en dash is not, it marks ranges.
_SIGNS = "-−+"

# These connect numeric components rather than separating words. ``+`` also
# keeps a mixed fraction (``5+1/2``) attached to its whole-number part.
_NUMERIC_JOINS = ",/:^+"


def _is_exponent_sign(text: str, i: int) -> bool:
    """A sign after a numeric exponent marker belongs to that number."""
    return i >= 2 and text[i - 1] in "e^" and text[i - 2].isdigit()


def _keep_quantitative(text: str) -> str:
    """Map every character to itself or a space, keeping what a number needs.

    Letters, digits and marks are kept, as are ``.`` and ``%``. A comma is kept
    only between two digits (``1,000``), as are fraction/ratio separators and
    exponent markers. Signs survive before digits at the start of a number
    or inside an exponent (``1e-5``); ``covid-19`` and ``25-30`` still split.
    Operators are kept with a space on each side, so
    ``p=0.05`` and ``p = 0.05`` normalize alike. Everything else is a space.
    """
    out = []
    last = len(text) - 1
    for i, char in enumerate(text):
        if char in "%." or _is_word_char(char):
            out.append(char)
        elif (
            char in _NUMERIC_JOINS
            and 0 < i < last
            and text[i - 1].isdigit()
            and (
                text[i + 1].isdigit()
                or (
                    char == "^"
                    and text[i + 1] in _SIGNS
                    and i + 2 <= last
                    and text[i + 2].isdigit()
                )
            )
        ):
            out.append(char)
        elif (
            char in _SIGNS
            and i < last
            and text[i + 1].isdigit()
            and (i == 0 or not _is_word_char(text[i - 1]) or _is_exponent_sign(text, i))
        ):
            out.append("-" if char in "-−" else "+")
        elif char in _OPERATORS:
            out.append(" " + char + " ")
        else:
            out.append(" ")
    return "".join(out)


@lru_cache(maxsize=4096)
def _normalized_cached(text: str) -> str:
    return normalize(text)


def _normalized(text: str) -> str:
    """Normalize repeated text once, retaining up to 4,096 raw inputs.

    Only exact ``str`` goes through the cache: a ``str`` subclass may be
    unhashable, and the gate promises not to raise on its inputs.
    """
    if type(text) is not str:
        return normalize(str(text))
    return _normalized_cached(text)


def _is_word_char(char: str) -> bool:
    return unicodedata.category(char)[0] in "LNM"


def _has_content(normalized: str) -> bool:
    """True when a normalized quote holds at least one letter or digit.

    Normalization keeps ``.`` and ``%``, so a "quote" of ``.`` survives it, and
    a lone period occurs in nearly every document. A quote with nothing to read
    in it quotes nothing; it must never come back ``"found"``.
    """
    return any(_is_word_char(char) for char in normalized)


def _is_boundary(text: str, i: int) -> bool:
    """Whether a match may start or end at position ``i`` of normalized ``text``.

    The cut falls between ``text[i - 1]`` and ``text[i]``. It is rejected when
    it lands inside a word, or inside a number: ``.`` between two digits is a
    decimal point (``28|.5``, ``28.|5``) and ``%`` belongs to the digit before
    it (``28|%``). Otherwise ``28`` would be "found" in ``28.5 mg``, a quote
    that states a different quantity than the source.
    """
    if i <= 0 or i >= len(text):
        return True
    left, right = text[i - 1], text[i]
    if _is_word_char(left) and _is_word_char(right):
        return False
    if left.isdigit() and right == "%":
        return False
    # A numeric join cannot end a quote halfway through the quantity. A caret
    # may introduce a signed exponent (``10|^-6``).
    if (
        left.isdigit()
        and right in "." + _NUMERIC_JOINS
        and i + 1 < len(text)
        and (text[i + 1].isdigit() or (right == "^" and text[i + 1] in _SIGNS))
    ):
        return False
    # Neither the suffix after a join nor a signed exponent is a whole number.
    # A leading-dot decimal (``.|5``) counts too.
    if right.isdigit() and left in ".-" + _NUMERIC_JOINS:
        return False
    if right in "-+" and _is_exponent_sign(text, i):
        return False
    return True


def _contains(haystack: str, needle: str) -> bool:
    """Substring test that only accepts whole-word, whole-number matches.

    Both inputs are already normalized. A hit is rejected when it starts or ends
    inside a word, so ``indicated`` is not "found" inside ``contraindicated``,
    or inside a number, so ``28`` is not "found" inside ``28.5`` or ``28%``.
    A sentence-final period is not part of a number, so ``hypertension`` still
    matches ``hypertension.`` and ``fell by 28`` matches ``fell by 28.``.
    A needle with no letter or digit never matches.
    """
    if not _has_content(needle):
        return False
    start = haystack.find(needle)
    while start != -1:
        if _is_boundary(haystack, start) and _is_boundary(haystack, start + len(needle)):
            return True
        start = haystack.find(needle, start + 1)
    return False


# Provisional coverage for written languages that commonly omit word spaces.
# Unicode names avoid a dependency and include supplementary Han ideographs.
_UNSEGMENTED_LETTER_PREFIXES = (
    "CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-",
    "HIRAGANA ", "KATAKANA ", "THAI ", "LAO ", "KHMER ", "MYANMAR ",
)
# Orthographic characters shared across scripts or named outside the prefixes:
# kana prolonged sound mark, Han iteration marks, and ideographic zero.
_UNSEGMENTED_EXTRAS = "ー々〻〇"


def _has_minimum_evidence(normalized: str) -> bool:
    """A conservative length heuristic, not evidence of semantic relevance.

    Count whitespace-delimited normalized tokens containing a letter or digit.
    For Han, Hiragana, Katakana, Thai, Lao, Khmer and Myanmar, provisionally
    accept six script characters as an alternative: letters plus the kana
    prolonged sound mark, ideographic iteration marks and ideographic zero.
    Combining marks, punctuation and unrelated letters do not count toward
    that alternative. Hyphens and apostrophes normalized to spaces separate
    tokens; a date with three numeric components can meet the token threshold.
    """
    if sum(
        any(char.isalpha() or char.isdigit() for char in token)
        for token in normalized.split()
    ) >= 3:
        return True
    return sum(
        char in _UNSEGMENTED_EXTRAS
        or (
            char.isalpha()
            and unicodedata.name(char, "").startswith(_UNSEGMENTED_LETTER_PREFIXES)
        )
        for char in normalized
    ) >= 6


def quote_gate(quote: str, cited_doc_id: str, docs: Mapping[str, str]) -> GateResult:
    """Check a quote against the document it is attributed to.

    Returns one of:

    * ``"found"``        — a sufficiently long literal match in the cited document.
    * ``"misattributed"``— a sufficiently long match in some *other* document.
    * ``"too_short"``    — a literal match anywhere, but insufficient in length.
    * ``"not_found"``    — no accepted literal match, or no quotable content.

    Matching precedes the minimum-evidence rule: at least three normalized
    tokens containing a letter or digit, or provisionally six script characters
    from Han, Hiragana, Katakana, Thai, Lao, Khmer or Myanmar (letters plus
    the kana prolonged sound mark, ideographic iteration marks and ideographic
    zero). This is a conservative heuristic, not proof of relevance. Existing
    word and numeric boundaries are unchanged, including their limitations
    for unsegmented scripts.

    Fails closed: an empty, unmatched or too-short quote, or a
    ``cited_doc_id`` absent from ``docs``, can never come back ``"found"``.
    An unknown doc id is judged on matches elsewhere: ``"misattributed"``
    for sufficient length, ``"too_short"`` for insufficient length.
    """
    if not isinstance(quote, str) or not isinstance(docs, Mapping):
        return "not_found"
    q = _normalized(quote)
    if not _has_content(q):
        return "not_found"
    try:
        cited = docs.get(cited_doc_id)
    except TypeError:  # unhashable id: it names no document, but the quote
        cited = None   # may still be real elsewhere, so keep checking
    if isinstance(cited, str) and _contains(_normalized(cited), q):
        return "found" if _has_minimum_evidence(q) else "too_short"
    if any(
        isinstance(text, str) and _contains(_normalized(text), q)
        for doc_id, text in docs.items()
        if doc_id != cited_doc_id
    ):
        return "misattributed" if _has_minimum_evidence(q) else "too_short"
    return "not_found"


def _validate_bounds(start: object, end: object, text_length: int) -> str | None:
    """Return the stable rejection reason for a half-open index pair."""
    if (
        not isinstance(start, int)
        or isinstance(start, bool)
        or not isinstance(end, int)
        or isinstance(end, bool)
    ):
        return "not_int"
    if start < 0 or end < 0:
        return "negative"
    if start > end:
        return "inverted"
    if start == end:
        return "zero_length"
    if start > text_length or end > text_length:
        return "out_of_range"
    return None


def resolve_span(
    doc_id: str,
    start: int,
    end: int,
    docs: Mapping[str, str],
    chunk: tuple[int, int] | None = None,
) -> tuple[str | None, str | None]:
    """Resolve a validated half-open character span from ``docs[doc_id]``.

    Offsets are Python string indices (Unicode code points). A valid span
    returns ``(text, None)``. Invalid input returns ``(None, reason)`` without
    raising, where ``reason`` is one of ``unknown_doc``, ``not_text`` (the
    document is not a string), ``not_int``, ``negative``, ``inverted``, ``zero_length``, ``out_of_range``, or
    ``crosses_chunk``.

    When ``chunk=(chunk_start, chunk_end)`` is supplied, the span must be fully
    contained by that half-open chunk. It is rejected rather than clipped.
    """
    if not isinstance(doc_id, str) or not isinstance(docs, Mapping) or doc_id not in docs:
        return None, "unknown_doc"

    document = docs[doc_id]
    if not isinstance(document, str):
        return None, "not_text"

    reason = _validate_bounds(start, end, len(document))
    if reason is not None:
        return None, reason

    if chunk is not None:
        if not isinstance(chunk, tuple) or len(chunk) != 2:
            return None, "not_int"
        chunk_start, chunk_end = chunk
        reason = _validate_bounds(chunk_start, chunk_end, len(document))
        if reason is not None:
            return None, reason
        if start < chunk_start or end > chunk_end:
            return None, "crosses_chunk"

    return document[start:end], None


def span_gate(
    doc_id: str,
    start: int,
    end: int,
    docs: Mapping[str, str],
    quote: str | None = None,
    chunk: tuple[int, int] | None = None,
) -> GateResult:
    """Audit a citation supplied as validated character offsets.

    A valid span returns ``"found"``. If ``quote`` is supplied, its normalized
    text must also occur inside the resolved span; an empty or whitespace-only
    quote fails closed. Every invalid offset, unknown document, chunk crossing,
    or quote mismatch fails closed as ``"not_found"``. This remains a literal
    offset verifier: the caller chose the offsets, so the minimum-evidence
    policy applies only to the quote path, not to this function.
    """
    resolved, reason = resolve_span(doc_id, start, end, docs, chunk=chunk)
    if reason is not None or resolved is None:
        return "not_found"
    if not _has_content(_normalized(resolved)):
        return "not_found"  # a span of whitespace or punctuation cites nothing
    if quote is None:
        return "found"
    if not isinstance(quote, str):
        return "not_found"
    normalized_quote = _normalized(quote)
    if _has_content(normalized_quote) and _contains(_normalized(resolved), normalized_quote):
        return "found"
    return "not_found"
