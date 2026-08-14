"""Evidence-bounded text transport helpers for the Korean replay frontend.

These helpers operate only after a typed target and operation have been
selected.  They normalize narrow publisher/source representation variants
(middle-dot, whitespace, list separators, and heading spacing) while retaining
the caller's typed scope and action family.  They never resolve a target or
authorize legal state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.korea.replay import KoreanQuotedTarget


def _article_heading_space_variant(
    text: str,
    target: KoreanQuotedTarget,
    post_text: str,
) -> str | None:
    """Match one publisher space between an article reference and title facet."""

    prefix = next(
        (
            candidate
            for candidate in _article_reference_prefixes(target)
            if text.startswith(candidate) and post_text.startswith(candidate)
        ),
        None,
    )
    if prefix is None:
        return None
    suffix = text[len(prefix) :]
    if not suffix.startswith(" "):
        return None
    stripped_suffix = suffix.lstrip()
    if not stripped_suffix.startswith("("):
        return None
    candidate = prefix + stripped_suffix
    return candidate if candidate == post_text else None


def _article_heading_transport_variant(
    text: str,
    target: KoreanQuotedTarget,
    post_text: str,
) -> tuple[str, tuple[str, ...]] | None:
    """Admit only the bounded heading-space/middle-dot transport variants."""

    if text == post_text:
        return None
    prefix = next(
        (
            candidate
            for candidate in _article_reference_prefixes(target)
            if text.startswith(candidate) and post_text.startswith(candidate)
        ),
        None,
    )
    if prefix is None:
        return None
    rules: list[str] = []
    candidate = text
    suffix = text[len(prefix) :]
    if suffix.startswith(" ") and suffix.lstrip().startswith("("):
        candidate = prefix + suffix.lstrip()
        rules.append("heading_space")
    if candidate == post_text:
        return post_text, tuple(rules)
    if (
        "".join(character for character in candidate if not character.isspace())
        == "".join(character for character in post_text if not character.isspace())
    ):
        rules.append("heading_whitespace")
        return post_text, tuple(rules)
    if candidate != post_text:
        if candidate.translate(_DOT_VARIANT_TRANSLATION) != post_text.translate(
            _DOT_VARIANT_TRANSLATION
        ):
            return None
        rules.append("heading_dot")
    return post_text, tuple(rules)


def _article_payload_transport_variant(
    text: str,
    post_text: str,
) -> tuple[str, str] | None:
    """Match a complete flat article payload after one bounded transport.

    This seam is used only after the typed article target has already been
    selected and only when the whole payload is the observed carrier.  A
    canonical middle-dot or whitespace-only equality therefore proves a
    presentation transport; it cannot widen scope or authorize a partial
    article mutation.
    """

    if text == post_text:
        return None
    if text.translate(_DOT_VARIANT_TRANSLATION) == post_text.translate(
        _DOT_VARIANT_TRANSLATION
    ):
        return post_text, "dot"
    compact_text = "".join(character for character in text if not character.isspace())
    compact_post = "".join(character for character in post_text if not character.isspace())
    if compact_text == compact_post:
        return post_text, "whitespace"
    return None


def _article_reference_prefixes(target: KoreanQuotedTarget) -> tuple[str, ...]:
    """Return the two witnessed surface orders for one typed article target.

    Korean publishers use both ``제N조의M`` and ``제N의M조`` for a 가지번호
    article.  The parser owns the target as ``(article=N, article_variant=M)``;
    this helper only enumerates those two source spellings for a bounded
    heading-transport comparison.  It never resolves a target from surface
    text or broadens the article scope.
    """

    if target.article_variant:
        return (
            f"제{target.article}조의{target.article_variant}",
            f"제{target.article}의{target.article_variant}조",
        )
    return (f"제{target.article}조",)

_DOT_VARIANT_TRANSLATION = str.maketrans({"·": "ㆍ"})
_DOT_VARIANT_REVERSE_TRANSLATION = str.maketrans({"ㆍ": "·"})


def _replace_dot_variant_text(
    text: str,
    old_text: str,
    new_text: str,
    *,
    replace_all: bool = False,
) -> tuple[str, bool] | None:
    """Apply one typed replacement across the two Korean middle-dot forms.

    Legalize amendment prose and archived text use U+00B7 (``·``) and U+318D
    (``ㆍ``) interchangeably as a transport convention.  This helper compares
    only a canonicalized copy to find the exact span, then edits the original
    text at the same code-point offsets; unrelated punctuation and surrounding
    text are never normalized.  A replacement is admitted only when the
    canonicalized old text has exactly one match (or at least one for an
    explicit each-occurrence claim).
    """

    if not old_text or not ({"·", "ㆍ"} & set(old_text)):
        return None
    normalized_text = text.translate(_DOT_VARIANT_TRANSLATION)
    normalized_old = old_text.translate(_DOT_VARIANT_TRANSLATION)
    normalized_new = new_text.translate(_DOT_VARIANT_TRANSLATION)
    positions: list[int] = []
    cursor = 0
    while True:
        found = normalized_text.find(normalized_old, cursor)
        if found < 0:
            break
        positions.append(found)
        cursor = found + len(normalized_old)
        if not replace_all:
            break
    if (not replace_all and len(positions) != 1) or (replace_all and not positions):
        return None
    if not replace_all and normalized_text.count(normalized_old) != 1:
        return None
    output = text
    for start in reversed(positions):
        output = output[:start] + normalized_new + output[start + len(old_text) :]
    return output, True


def _replace_dot_payload_variant_text(
    text: str,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Transport a typed replacement payload to the observed dot spelling.

    Some historical clauses replace a bare term with a dotted term, while the
    consolidated XML uses the other Korean middle-dot code point.  Because the
    old span itself carries no dot, ``_replace_dot_variant_text`` cannot match
    this shape.  This helper admits only one exact old span and one nearby
    observed separator, then changes the payload spelling without touching any
    unrelated source text.
    """

    if (
        not old_text
        or not new_text
        or {"·", "ㆍ"} & set(old_text)
        or not ({"·", "ㆍ"} & set(new_text))
        or text.count(old_text) != 1
    ):
        return None
    start = text.find(old_text)
    if start < 0:
        return None
    end = start + len(old_text)
    context_start = max(0, start - 96)
    context_end = min(len(text), end + 96)
    neighboring_dots = tuple(
        (abs(index - end), text[index])
        for index in range(context_start, context_end)
        if not (start <= index < end) and text[index] in {"·", "ㆍ"}
    )
    if not neighboring_dots:
        return None
    _distance, observed_dot = min(neighboring_dots, key=lambda value: value[0])
    transported_new = (
        new_text.translate(_DOT_VARIANT_TRANSLATION)
        if observed_dot == "ㆍ"
        else new_text.translate(_DOT_VARIANT_REVERSE_TRANSLATION)
    )
    return text[:start] + transported_new + text[end:], True


def _replace_dot_payload_variant_from_post(
    text: str,
    observed_post_text: str | None,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Transport a typed dotted payload using one observed post-state span.

    A replacement can introduce the first middle dot on a target, so there is
    no neighbouring separator in the pre-state for
    ``_replace_dot_payload_variant_text`` to observe.  The post snapshot is
    used only as a bounded typography witness: the canonicalized new payload
    must occur exactly once, and its exact post-state span supplies the
    observed separator spelling.  It never selects a target or invents a
    replacement payload.
    """

    if (
        not observed_post_text
        or not old_text
        or not new_text
        or {"·", "ㆍ"} & set(old_text)
        or not ({"·", "ㆍ"} & set(new_text))
        or text.count(old_text) != 1
    ):
        return None
    normalized_new = new_text.translate(_DOT_VARIANT_TRANSLATION)
    normalized_post = observed_post_text.translate(_DOT_VARIANT_TRANSLATION)
    starts: list[int] = []
    cursor = 0
    while True:
        start = normalized_post.find(normalized_new, cursor)
        if start < 0:
            break
        starts.append(start)
        cursor = start + len(normalized_new)
    if len(starts) != 1:
        return None
    start = text.find(old_text)
    if start < 0:
        return None
    observed_new = observed_post_text[starts[0] : starts[0] + len(new_text)]
    if (
        len(observed_new) != len(new_text)
        or observed_new.translate(_DOT_VARIANT_TRANSLATION) != normalized_new
    ):
        return None
    end = start + len(old_text)
    return text[:start] + observed_new + text[end:], True


_LIST_SEPARATOR_CHARS = frozenset({"·", "ㆍ", ","})


def _list_separator_terms(old_text: str) -> tuple[tuple[str, ...], bool] | None:
    """Split one typed dotted list into terms and a trailing-separator bit."""

    if not ({"·", "ㆍ"} & set(old_text)):
        return None
    trailing_separator = old_text.endswith(("·", "ㆍ"))
    raw_terms = old_text.replace("·", "ㆍ").split("ㆍ")
    if trailing_separator:
        raw_terms = raw_terms[:-1]
    terms = tuple(term.strip() for term in raw_terms)
    if len(terms) < 2 or any(not term for term in terms):
        return None
    return terms, trailing_separator


def _list_separator_boundary(text: str, start: int, end: int) -> bool:
    """Require one typed list term, not a substring of a larger word."""

    return not (
        (
            start > 0
            and text[start - 1].isalnum()
            and text[start - 1] not in _LIST_SEPARATOR_CHARS
        )
        or (
            end < len(text)
            and text[end].isalnum()
            and text[end] not in _LIST_SEPARATOR_CHARS
        )
    )


def _consume_list_separators(text: str, start: int) -> int | None:
    """Consume only publisher list separators and surrounding whitespace."""

    cursor = start
    while cursor < len(text) and (
        text[cursor].isspace() or text[cursor] in _LIST_SEPARATOR_CHARS
    ):
        cursor += 1
    return cursor if cursor > start else None


def _replace_list_separator_variant_text(
    text: str,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Replace one unique typed dotted list after source transport variation.

    Some historical Legalize consolidated snapshots render the same list as
    comma/space-separated prose while the amendment clause carries middle-dot
    separators.  This rule admits only the exact ordered terms from the typed
    old span, with explicit term boundaries and one unique match.  It never
    normalizes unrelated punctuation or decides the operation family.
    """

    parsed = _list_separator_terms(old_text)
    if parsed is None:
        return None
    terms, trailing_separator = parsed
    first = terms[0]
    spans: list[tuple[int, int]] = []
    cursor = 0
    while True:
        start = text.find(first, cursor)
        if start < 0:
            break
        end = start + len(first)
        if not _list_separator_boundary(text, start, end):
            cursor = start + 1
            continue
        cursor = end
        valid = True
        for term in terms[1:]:
            separator_end = _consume_list_separators(text, cursor)
            if separator_end is None:
                valid = False
                break
            term_end = separator_end + len(term)
            if not text.startswith(term, separator_end) or not _list_separator_boundary(
                text, separator_end, term_end
            ):
                valid = False
                break
            cursor = term_end
        if valid and trailing_separator:
            separator_end = _consume_list_separators(text, cursor)
            if separator_end is None:
                valid = False
            else:
                cursor = separator_end
        if valid:
            spans.append((start, cursor))
        cursor = start + 1
    if len(spans) != 1:
        return None
    start, end = spans[0]
    return text[:start] + new_text + text[end:], True


def _replace_whitespace_variant_text(
    text: str,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Replace one unique typed span after publisher whitespace variation.

    Historical consolidated XML occasionally inserts or removes spaces inside
    an otherwise identical amendment span.  Canonicalize whitespace only for
    matching, map the unique match back to original code-point offsets, and
    leave every surrounding character byte-for-byte untouched.  Ambiguous or
    boundaryless matches remain cardinality residuals.
    """

    if not old_text or not any(character.isspace() for character in old_text):
        # A no-space amendment can still meet a spaced consolidated witness;
        # the normalized match below decides whether that transport variant
        # is unique.  Empty/whitespace-only old spans are never admitted.
        if not old_text:
            return None
    normalized_old = "".join(character for character in old_text if not character.isspace())
    if not normalized_old:
        return None
    normalized_new = "".join(character for character in new_text if not character.isspace())
    normalized_chars: list[str] = []
    original_indices: list[int] = []
    for index, character in enumerate(text):
        if character.isspace():
            continue
        normalized_chars.append(character)
        original_indices.append(index)
    normalized_text = "".join(normalized_chars)
    if normalized_text.count(normalized_old) != 1:
        return None
    normalized_start = normalized_text.find(normalized_old)
    if normalized_start < 0:
        return None
    start = original_indices[normalized_start]
    last_index = normalized_start + len(normalized_old) - 1
    end = original_indices[last_index] + 1
    transported_new = new_text
    if not any(character.isspace() for character in new_text) and normalized_new.startswith(
        normalized_old
    ):
        whitespace_slots: dict[int, str] = {}
        nonspace_seen = 0
        for character in text[start:end]:
            if character.isspace():
                if 0 < nonspace_seen < len(normalized_new):
                    whitespace_slots[nonspace_seen] = whitespace_slots.get(nonspace_seen, "") + character
            else:
                nonspace_seen += 1
        if whitespace_slots:
            transported_parts: list[str] = []
            for index, character in enumerate(normalized_new, start=1):
                transported_parts.append(character)
                transported_parts.append(whitespace_slots.get(index, ""))
            transported_new = "".join(transported_parts)
    return text[:start] + transported_new + text[end:], True


def _remove_comma_before_and(value: str) -> tuple[str, tuple[int, ...]]:
    """Remove only commas immediately introducing the Korean ``및`` conjunction."""

    output: list[str] = []
    original_indices: list[int] = []
    for index, character in enumerate(value):
        if character == ",":
            cursor = index + 1
            while cursor < len(value) and value[cursor].isspace():
                cursor += 1
            if value.startswith("및", cursor):
                continue
        output.append(character)
        original_indices.append(index)
    return "".join(output), tuple(original_indices)


def _replace_comma_conjunction_variant_text(
    text: str,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Replace one span after a comma-before-``및`` transport variation.

    A small number of historic amendment clauses contain ```, 및``` while
    the consolidated witness carries ``` 및```.  Only that comma is ignored
    for matching; all other punctuation, whitespace, and surrounding text
    remain byte-for-byte unchanged.  A unique normalized span is required.
    """

    normalized_old, _old_indices = _remove_comma_before_and(old_text)
    if normalized_old == old_text:
        return None
    normalized_text, original_indices = _remove_comma_before_and(text)
    if normalized_text.count(normalized_old) != 1:
        return None
    normalized_start = normalized_text.find(normalized_old)
    if normalized_start < 0:
        return None
    start = original_indices[normalized_start]
    last_index = normalized_start + len(normalized_old) - 1
    end = original_indices[last_index] + 1
    return text[:start] + new_text + text[end:], True


def _replace_form_prefix_variant_text(
    text: str,
    old_text: str,
    new_text: str,
) -> tuple[str, bool] | None:
    """Replace one form reference when ``별지`` is omitted in the witness.

    A historical consolidated paragraph may write ``제24호의2서식`` while
    the amendment clause names the same form as ``별지 제24호의2서식``.
    Admit only that leading-prefix transport variant, and only when the
    prefix-free span is unique and the fully prefixed span is absent.  This is
    evidence of a publisher/source representation difference, not a target or
    action-family resolver.
    """

    prefix = "별지 "
    if not old_text.startswith(prefix):
        return None
    prefix_free = old_text[len(prefix) :]
    if not prefix_free or text.count(old_text) != 0 or text.count(prefix_free) != 1:
        return None
    start = text.find(prefix_free)
    if start < 0:
        return None
    transported_new = (
        new_text[len(prefix) :]
        if new_text.startswith(prefix)
        else new_text
    )
    return text[:start] + transported_new + text[start + len(prefix_free) :], True


def _unique_whitespace_variant_span(
    text: str,
    old_text: str,
) -> tuple[int, int] | None:
    """Resolve one exact anchor span after removing only whitespace.

    This is a transport matcher for an already typed insertion anchor.  It
    returns source offsets for the observed spelling, never a replacement or
    a broadened target.  Ambiguous normalized matches remain unresolved.
    """

    if not old_text:
        return None
    normalized_old = "".join(character for character in old_text if not character.isspace())
    if not normalized_old:
        return None
    normalized_chars: list[str] = []
    original_indices: list[int] = []
    for index, character in enumerate(text):
        if character.isspace():
            continue
        normalized_chars.append(character)
        original_indices.append(index)
    normalized_text = "".join(normalized_chars)
    if normalized_text.count(normalized_old) != 1:
        return None
    normalized_start = normalized_text.find(normalized_old)
    if normalized_start < 0:
        return None
    start = original_indices[normalized_start]
    last_index = normalized_start + len(normalized_old) - 1
    return start, original_indices[last_index] + 1


@dataclass(frozen=True, slots=True)
class _QuotedInsertionTransport:
    """Typed result of one already-authorized quoted insertion transport."""

    text: str
    dot_variant: bool = False
    separator_cleanup: bool = False
    whitespace_variant: bool = False
    list_separator_variant: bool = False
    boundary_whitespace_variant: bool = False


def _replace_quoted_insertion_text(
    text: str,
    anchor_text: str,
    insertion_text: str,
    *,
    placement: str,
) -> _QuotedInsertionTransport | None:
    """Apply one typed quoted insertion with transport-safe list handling.

    The quoted anchor may carry either Korean middle-dot code point.  A
    canonical match is admitted only once; inserted text adopts the matched
    anchor's dot form, or the nearest observed list separator when the anchor
    itself has no separator.  When an ``after`` anchor itself ends in a list
    separator and another list member follows it, one separator is retained
    after the inserted member so ``AㆍB`` plus ``"Aㆍ" 다음에 "C"`` yields
    ``AㆍCㆍB``.  The caller emits the returned booleans as non-blocking
    evidence findings.
    """

    if not anchor_text or placement not in {"before", "after"}:
        return None
    exact_count = text.count(anchor_text)
    dot_variant = False
    whitespace_variant = False
    list_separator_variant = False
    boundary_whitespace_variant = False
    start = text.find(anchor_text)
    anchor_end = start + len(anchor_text)
    if exact_count != 1:
        if {"·", "ㆍ"} & set(anchor_text):
            normalized_text = text.translate(_DOT_VARIANT_TRANSLATION)
            normalized_anchor = anchor_text.translate(_DOT_VARIANT_TRANSLATION)
            if normalized_text.count(normalized_anchor) == 1:
                start = normalized_text.find(normalized_anchor)
                anchor_end = start + len(anchor_text)
                dot_variant = True
        if start < 0:
            whitespace_span = _unique_whitespace_variant_span(text, anchor_text)
            if whitespace_span is None:
                return None
            start, anchor_end = whitespace_span
            whitespace_variant = True
    if start < 0:
        return None
    matched_anchor = text[start:anchor_end]
    matched_dot = next(
        (character for character in reversed(matched_anchor) if character in {"·", "ㆍ"}),
        None,
    )
    normalized_insertion = insertion_text
    if matched_dot == "ㆍ":
        normalized_insertion = insertion_text.translate(_DOT_VARIANT_TRANSLATION)
    elif matched_dot == "·":
        normalized_insertion = insertion_text.translate(_DOT_VARIANT_REVERSE_TRANSLATION)
    elif {"·", "ㆍ"} & set(insertion_text):
        # An anchor such as ``전기`` carries no separator itself.  In that
        # case use only the nearest neighboring middle-dot in the already
        # observed target text.  This is a transport normalization for a
        # typed insertion payload, not a free-form punctuation rewrite.
        context_start = max(0, start - 96)
        context_end = min(len(text), anchor_end + 96)
        neighboring_dots = tuple(
            (abs(index - anchor_end), text[index])
            for index in range(context_start, context_end)
            if not (start <= index < anchor_end) and text[index] in {"·", "ㆍ"}
        )
        if neighboring_dots:
            _distance, context_dot = min(neighboring_dots, key=lambda value: value[0])
            normalized_insertion = (
                insertion_text.translate(_DOT_VARIANT_TRANSLATION)
                if context_dot == "ㆍ"
                else insertion_text.translate(_DOT_VARIANT_REVERSE_TRANSLATION)
            )
            list_separator_variant = True
    separator_cleanup = False
    tail_start = anchor_end
    boundary_whitespace = ""
    if placement == "after":
        while tail_start < len(text) and text[tail_start].isspace():
            tail_start += 1
        if (
            tail_start < len(text)
            and text[tail_start].isalnum()
            and (whitespace_variant or {"·", "ㆍ"} & set(insertion_text))
        ):
            boundary_whitespace = text[anchor_end:tail_start]
            boundary_whitespace_variant = bool(boundary_whitespace)
        else:
            tail_start = anchor_end
    if placement == "before":
        replacement = f"{normalized_insertion}{matched_anchor}"
    else:
        replacement = f"{matched_anchor}{boundary_whitespace}{normalized_insertion}"
        if (
            boundary_whitespace
            and not normalized_insertion.endswith(tuple(boundary_whitespace))
            and tail_start < len(text)
            and text[tail_start].isalnum()
        ):
            replacement += boundary_whitespace
        if (
            matched_dot is not None
            and matched_anchor.endswith(matched_dot)
            and not normalized_insertion.endswith(("·", "ㆍ"))
            and tail_start < len(text)
            and text[tail_start].isalnum()
        ):
            replacement += matched_dot
            separator_cleanup = True
        if list_separator_variant and matched_dot is None:
            # A list-valued insertion whose anchor is a bare term needs the
            # surrounding list separators to move with the inserted terms.
            # Preserve a publisher space before the insertion, but replace
            # the space that separated the old anchor from its next term with
            # the observed middle-dot.  When the existing term already starts
            # with a middle-dot, consume that dot before inserting and reuse it
            # on both sides of the inserted list.
            separator = next(
                (character for character in normalized_insertion if character in {"·", "ㆍ"}),
                None,
            )
            if separator is not None:
                if boundary_whitespace and tail_start < len(text) and text[tail_start].isalnum():
                    replacement = f"{matched_anchor}{boundary_whitespace}{normalized_insertion}{separator}"
                elif anchor_end < len(text) and text[anchor_end] in {"·", "ㆍ"}:
                    separator = text[anchor_end]
                    replacement = (
                        f"{matched_anchor}{normalized_insertion}"
                        if normalized_insertion.startswith(("·", "ㆍ"))
                        else f"{matched_anchor}{separator}{normalized_insertion}"
                    )
                    if not normalized_insertion.endswith(("·", "ㆍ")):
                        replacement += separator
                    tail_start = anchor_end + 1
                elif tail_start < len(text) and text[tail_start].isalnum():
                    replacement = f"{matched_anchor}{separator}{normalized_insertion}{separator}"
    return _QuotedInsertionTransport(
        text=text[:start] + replacement + text[tail_start:],
        dot_variant=dot_variant,
        separator_cleanup=separator_cleanup,
        whitespace_variant=whitespace_variant,
        list_separator_variant=list_separator_variant,
        boundary_whitespace_variant=boundary_whitespace_variant,
    )


def _allows_dot_variant_normalization(rule_id: str | None) -> bool:
    """Keep the transport cleanup behind the typed quoted-operation seam."""

    if rule_id is None:
        return False
    return (
        rule_id.startswith("kr.replay.quoted_replacement.")
        or rule_id
        in {
            "kr.replay.quoted_deletion.v1",
            "kr.replay.quoted_insertion.v1",
            "kr.replay.quoted_insertion.group.v1",
            "kr.replay.heading_replacement.v1",
        }
    )


def _allows_list_separator_normalization(rule_id: str | None) -> bool:
    """Keep list-separator transport cleanup behind typed text operations."""

    return rule_id is not None and (
        rule_id.startswith("kr.replay.quoted_replacement.")
        or rule_id == "kr.replay.quoted_deletion.v1"
    )


def _allows_whitespace_normalization(rule_id: str | None) -> bool:
    """Keep whitespace transport cleanup behind typed quoted operations."""

    return rule_id is not None and (
        rule_id.startswith("kr.replay.quoted_replacement.")
        or rule_id == "kr.replay.quoted_deletion.v1"
    )


def _allows_comma_conjunction_normalization(rule_id: str | None) -> bool:
    """Keep comma-before-conjunction cleanup behind typed text operations."""

    return rule_id is not None and (
        rule_id.startswith("kr.replay.quoted_replacement.")
        or rule_id == "kr.replay.quoted_deletion.v1"
    )


def _allows_form_prefix_normalization(rule_id: str | None) -> bool:
    """Keep form-prefix transport cleanup behind typed quoted operations."""

    return rule_id is not None and (
        rule_id.startswith("kr.replay.quoted_replacement.")
        or rule_id == "kr.replay.quoted_deletion.v1"
    )


def _replace_dot_variant_operation_text(
    text: str,
    old_text: str,
    new_text: str,
    *,
    rule_id: str | None,
    replace_all: bool = False,
) -> tuple[str, bool] | None:
    """Route one typed text operation through its dot-variant transport rule."""

    return _replace_dot_variant_text(
        text,
        old_text,
        new_text,
        replace_all=replace_all,
    )
