import re
from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import replace as dc_replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any, NamedTuple
from collections.abc import Callable

from lawvm.uk_legislation.definition_anchors import _uk_definition_term_lexical_variants
from lawvm.uk_legislation.definition_grammar import predicate_alternation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.ir import IRNode, TextOccurrenceSelection
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.replay_text import _append_definition_child_suffix_text, _range_anchor_matches
from lawvm.uk_legislation.text_matching import (
    _numeric_list_trailing_comma_replacement_text,
    _numeric_list_trailing_comma_subtree_replacement,
    _normalize_text,
    _text_patch_pattern,
)
from lawvm.uk_legislation.text_selectors import (
    AfterAnchorBeforeFinalWordSelector,
    AfterAnchorToEndSelector,
    FromChildEndSelector,
    NegativeLeftContextExceptChildrenSelector,
    OpeningWordsAfterAnchorSelector,
    RangeFromToSelector,
    RangeToEndSelector,
    ScheduleEntryChildParagraphSelector,
    selector_from_legacy_original,
)
from lawvm.uk_legislation.source_definition_fragments import (
    UK_DEFINITION_LIST_ALPHABETICAL_ORDER_RULE_ID,
)
from lawvm.uk_legislation.uk_grafter import _clean_num

type TextNodePath = tuple[int, ...]
type DocumentTextNode = tuple[TextNodePath, IRNode]
type TextNodeRewriteCandidate = tuple[TextNodePath, IRNode, str]
type TextNodeRewriteMetadataCandidate = tuple[TextNodePath, IRNode, str, Any]
type TextNodeRegexMatch = tuple[TextNodePath, IRNode, re.Match[str]]
type TextNodeExactMatch = tuple[TextNodePath, IRNode, int]
type TextNodeRegexMatchesByPath = dict[
    TextNodePath,
    tuple[IRNode, list[re.Match[str]]],
]

_EXCEPT_PHRASE_SELECTOR_PREFIX = f"TEXT_EXCEPT_PHRASE{US}"
_EXCEPT_CHILD_SELECTOR_PREFIX = f"TEXT_EXCEPT_CHILD{US}"
_EXCEPT_SOURCE_SIBLING_OCCURRENCE_SELECTOR_PREFIX = (
    f"TEXT_EXCEPT_SOURCE_SIBLING_OCCURRENCE{US}"
)
_REFERENT_QUALIFIED_SELECTOR_PREFIX = f"TEXT_REFERENT_QUALIFIED{US}"
_ALTERNATE_UNIQUE_SELECTOR_PREFIX = f"TEXT_ALTERNATE_UNIQUE{US}"
UK_REPLAY_IN_DEFINITION_BEFORE_ANCHOR_TEXT_REWRITE_RULE_ID = (
    "uk_replay_in_definition_before_anchor_text_rewrite_applied"
)
UK_REPLAY_DEFINITION_ENTRY_ARTICLE_NORMALIZED_RULE_ID = (
    "uk_replay_definition_entry_article_normalized"
)


class DefinitionTextRewriteResult(NamedTuple):
    text: str
    applied: bool
    recovery_rule_ids: tuple[str, ...]


class NumericListTrailingCommaApplyResult(NamedTuple):
    node: IRNode
    applied: bool
    anchor: str | None


class DefinitionChildTailSelectorParts(NamedTuple):
    term: str
    child_label: str
    anchor: str


class TextRangeStartIndex(NamedTuple):
    start_index: int
    recovery_rule_ids: tuple[str, ...]


class ExceptPhraseTextRewrite(NamedTuple):
    text: str
    applied: bool


class DirectChildTextRewriteMatch(NamedTuple):
    index: int
    child: IRNode


def uk_occurrence_selection(occurrence: int) -> TextOccurrenceSelection:
    """UK legacy integer: -1 is the rightmost hit once, 0 is every hit, N>0 is 1-based."""

    if occurrence == -1:
        return TextOccurrenceSelection.LAST
    if occurrence == 0:
        return TextOccurrenceSelection.EACH
    if occurrence > 0:
        return TextOccurrenceSelection.NTH
    raise ValueError(f"UK occurrence {occurrence} is not a legacy selector")


def _uk_apply_occurrence(
    occurrence: int,
    selection: TextOccurrenceSelection | None,
) -> int:
    """Map an explicit selection onto the integer this module already applies.

    A missing selection uses :func:`uk_occurrence_selection` and keeps that
    integer. UK 0 stays each-place; it is not the US first-hit reading.
    """

    chosen = selection if selection is not None else uk_occurrence_selection(occurrence)
    if chosen is TextOccurrenceSelection.EACH:
        return 0
    if chosen is TextOccurrenceSelection.LAST:
        return -1
    if chosen is TextOccurrenceSelection.FIRST:
        return 1
    if chosen is TextOccurrenceSelection.NTH:
        if occurrence < 1:
            raise ValueError("UK Nth selection requires a 1-based occurrence")
        return occurrence
    raise ValueError(f"UK text apply cannot apply selection {chosen!r}")


def _literal_regex_replacement(replacement: str) -> Callable[[re.Match[str]], str]:
    """Return source payload text literally, not as a regex replacement template."""
    return lambda _match: replacement


def _alternate_unique_literals(match: str) -> tuple[str, ...]:
    if not match.startswith(_ALTERNATE_UNIQUE_SELECTOR_PREFIX):
        return ()
    return tuple(
        literal.strip()
        for literal in match[len(_ALTERNATE_UNIQUE_SELECTOR_PREFIX) :].split(US)
        if literal.strip()
    )


def _rewrite_except_phrase_substitution(
    text: str,
    *,
    original: str,
    excluded_phrase: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> ExceptPhraseTextRewrite:
    """Replace source-matched text unless the match is inside an excluded phrase."""
    if not original or not excluded_phrase:
        return ExceptPhraseTextRewrite(text, False)
    original_pattern = _text_patch_pattern(
        original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    excluded_pattern = _text_patch_pattern(
        excluded_phrase,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    excluded_spans = tuple(match.span() for match in re.finditer(excluded_pattern, text, flags=re.I))
    matches = tuple(
        match
        for match in re.finditer(original_pattern, text, flags=re.I)
        if not any(start <= match.start() and match.end() <= end for start, end in excluded_spans)
    )
    if not matches:
        return ExceptPhraseTextRewrite(text, False)
    if occurrence > 0:
        if occurrence > len(matches):
            return ExceptPhraseTextRewrite(text, False)
        matches = (matches[occurrence - 1],)
    elif occurrence == -1:
        matches = (matches[-1],)
    new_text = text
    for match in reversed(matches):
        new_text = new_text[: match.start()] + replacement + new_text[match.end() :]
    return ExceptPhraseTextRewrite(new_text, new_text != text)


def _rewrite_literal_substitution(
    text: str,
    *,
    original: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> ExceptPhraseTextRewrite:
    if not original:
        return ExceptPhraseTextRewrite(text, False)
    pattern = _text_patch_pattern(
        original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    matches = tuple(re.finditer(pattern, text, flags=re.I))
    if not matches:
        return ExceptPhraseTextRewrite(text, False)
    if occurrence > 0:
        if occurrence > len(matches):
            return ExceptPhraseTextRewrite(text, False)
        matches = (matches[occurrence - 1],)
    elif occurrence == -1:
        matches = (matches[-1],)
    new_text = text
    for match in reversed(matches):
        new_text = new_text[: match.start()] + replacement + new_text[match.end() :]
    return ExceptPhraseTextRewrite(new_text, new_text != text)


def _rewrite_referent_qualified_substitution(
    text: str,
    *,
    original: str,
    referent: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> ExceptPhraseTextRewrite:
    if not original or not referent:
        return ExceptPhraseTextRewrite(text, False)
    if _normalize_text(referent) not in _normalize_text(text):
        return ExceptPhraseTextRewrite(text, False)
    return _rewrite_literal_substitution(
        text,
        original=original,
        replacement=replacement,
        occurrence=occurrence,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )


def _previous_word(text: str, start: int) -> str:
    cursor = start
    while cursor > 0 and text[cursor - 1].isspace():
        cursor -= 1
    end = cursor
    while cursor > 0 and text[cursor - 1].isalnum():
        cursor -= 1
    return text[cursor:end]


def _rewrite_without_left_context_substitution(
    text: str,
    *,
    original: str,
    negative_left_context: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> ExceptPhraseTextRewrite:
    if not original or not negative_left_context:
        return ExceptPhraseTextRewrite(text, False)
    pattern = _text_patch_pattern(
        original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    blocked_context = _normalize_text(negative_left_context)
    matches = tuple(
        match
        for match in re.finditer(pattern, text, flags=re.I)
        if _normalize_text(_previous_word(text, match.start())) != blocked_context
    )
    if not matches:
        return ExceptPhraseTextRewrite(text, False)
    if occurrence > 0:
        if occurrence > len(matches):
            return ExceptPhraseTextRewrite(text, False)
        matches = (matches[occurrence - 1],)
    elif occurrence == -1:
        matches = (matches[-1],)
    new_text = text
    for match in reversed(matches):
        new_text = new_text[: match.start()] + replacement + new_text[match.end() :]
    return ExceptPhraseTextRewrite(new_text, new_text != text)


def _rewrite_opening_words_after_anchor(
    text: str,
    *,
    anchor: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> ExceptPhraseTextRewrite:
    if not anchor:
        return ExceptPhraseTextRewrite(text, False)
    pattern = _text_patch_pattern(
        anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    matches = tuple(re.finditer(pattern, text, flags=re.I))
    if not matches:
        return ExceptPhraseTextRewrite(text, False)
    if occurrence > 0:
        if occurrence > len(matches):
            return ExceptPhraseTextRewrite(text, False)
        matches = (matches[occurrence - 1],)
    elif occurrence == -1:
        matches = (matches[-1],)
    elif len(matches) != 1:
        return ExceptPhraseTextRewrite(text, False)
    new_text = text
    for match in reversed(matches):
        new_text = new_text[: match.start()] + replacement + new_text[match.end() :]
    return ExceptPhraseTextRewrite(new_text, new_text != text)


# Definition predicate vocabulary is owned by definition_grammar (single source
# of truth shared with lowering). These builders reproduce the historical
# constants byte-for-byte.
_UK_DEFINITION_PREDICATE_PATTERN = predicate_alternation(with_shall=True)
_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL = predicate_alternation(with_shall=False)

_UK_NEXT_DEFINITION_PATTERN = re.compile(
    rf"""
    [;\.,]\s*
    [“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019]
    (?:\s*\([^;]*?\))*
    (?:\s+(?:and|or)\s+[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
    \s+
    (?:{_UK_DEFINITION_PREDICATE_PATTERN})\b
    """,
    flags=re.I | re.S | re.X,
)

_UK_NEXT_DEFINITION_PATTERN_WITHOUT_SHALL = re.compile(
    rf"""
    [;\.]\s*
    [“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019]
    (?:\s+(?:and|or)\s+[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
    \s+
    (?:{_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL})\b
    """,
    flags=re.I | re.S | re.X,
)

_UK_DEFINITION_LIST_ENTRY_START_RE = re.compile(
    rf"(?P<prefix>^|[;.,—]\s*)"
    r"(?P<entry>[“\"'‘])"
    r"(?P<term>[^”\"'’;\n]{1,160})"
    r"[”\"'’]"
    r"(?:\s*\([^;]*?\))*"
    r"(?:\s+(?:and|or)\s+[“\"'‘][^”\"'’;\n]{1,160}[”\"'’])*"
    rf"\s+(?:{_UK_DEFINITION_PREDICATE_PATTERN})\b",
    flags=re.I | re.S | re.X,
)


def _uk_definition_list_sort_key(term: str) -> str:
    normalized = " ".join(str(term or "").split()).strip().casefold()
    return re.sub(r"^(?:the|a|an)\s+", "", normalized)


def _insert_uk_appropriate_place_definition_entry_text(
    text: str,
    *,
    term: str,
    replacement: str,
) -> tuple[str, dict[str, Any]] | None:
    """Insert one typed definition entry after proving the live list order."""
    if not text or not term or not replacement:
        return None
    matches = list(_UK_DEFINITION_LIST_ENTRY_START_RE.finditer(text))
    if len(matches) < 2:
        return None
    entries = [" ".join(match.group("term").split()).strip() for match in matches]
    if any(not entry for entry in entries):
        return None
    keys = [_uk_definition_list_sort_key(entry) for entry in entries]
    normalized_term = " ".join(term.split()).strip()
    new_key = _uk_definition_list_sort_key(normalized_term)
    if not new_key or normalized_term.casefold() in {entry.casefold() for entry in entries}:
        return None

    # Existing UK definition lists are often no longer globally sorted after
    # earlier, source-authorized amendments (the source says "at the
    # appropriate place" but the earlier act may have inserted an entry after
    # its explicit anchor).  Requiring global sortedness would therefore make
    # a later deterministic insertion depend on an unrelated historical
    # amendment.  Instead, prove one unique *local* alphabetical boundary in
    # the live list.  If the live order yields zero or multiple boundaries, the
    # source does not determine a safe placement and the operation remains a
    # typed replay residual.
    boundary_candidates: list[int] = []
    if new_key < min(keys):
        boundary_candidates.append(0)
    for index, (left, right) in enumerate(zip(keys, keys[1:], strict=False), start=1):
        if left < new_key < right:
            boundary_candidates.append(index)
    if max(keys) < new_key:
        boundary_candidates.append(len(matches))
    if len(boundary_candidates) != 1:
        return None
    insertion_index = boundary_candidates[0]
    entry_text = " ".join(replacement.split()).strip()
    if not entry_text:
        return None
    if insertion_index < len(matches):
        insert_at = matches[insertion_index].start("entry")
        rewritten = f"{text[:insert_at]}{entry_text}, {text[insert_at:]}"
        before_term = entries[insertion_index - 1] if insertion_index else ""
        after_term = entries[insertion_index]
    else:
        terminal = re.search(r"(?P<punct>[.;])\s*$", text)
        if terminal is None:
            return None
        insert_at = terminal.start("punct")
        rewritten = f"{text[:insert_at].rstrip()}, {entry_text}{text[insert_at:]}"
        before_term = entries[-1]
        after_term = ""
    if rewritten == text:
        return None
    return rewritten, {
        "definition_term": normalized_term,
        "definition_entry_count": len(entries),
        "before_term": before_term,
        "after_term": after_term,
        "ordering_rule_id": UK_DEFINITION_LIST_ALPHABETICAL_ORDER_RULE_ID,
        "preimage_terms": tuple(entries),
    }


def _insert_uk_appropriate_place_definition_entry_structured(
    node: IRNode,
    *,
    term: str,
    replacement: str,
) -> tuple[IRNode, dict[str, Any]] | None:
    """Insert an appropriate-place definition into a typed child list.

    Enacted UK XML commonly preserves a ``Definition`` list as direct
    ``paragraph`` children under the marked subsection.  The legacy helper
    above owns the flat-text representation; this companion consumes only the
    grafter-owned ``definition_term`` attributes and creates one new paragraph
    at the unique alphabetical boundary.  It never flattens children or
    derives a slot from rendered/oracle text.
    """
    if not term or not replacement or not node.children:
        return None
    entries: list[tuple[int, IRNode, str]] = []
    for child_index, child in enumerate(node.children):
        raw_term = str(child.attrs.get("definition_term") or "").strip()
        if raw_term:
            entries.append((child_index, child, " ".join(raw_term.split()).strip()))
    if len(entries) < 2:
        return None

    normalized_term = " ".join(term.split()).strip()
    new_key = _uk_definition_list_sort_key(normalized_term)
    keys = [_uk_definition_list_sort_key(entry_term) for _, _, entry_term in entries]
    if not new_key or normalized_term.casefold() in {
        entry_term.casefold() for _, _, entry_term in entries
    }:
        return None

    # Match the flat carrier's conservative local-boundary proof.  A prior
    # source-authorized insertion may leave the entire list non-sorted, so
    # require exactly one boundary rather than assuming global order.
    boundary_candidates: list[int] = []
    if new_key < min(keys):
        boundary_candidates.append(0)
    for index, (left, right) in enumerate(zip(keys, keys[1:], strict=False), start=1):
        if left < new_key < right:
            boundary_candidates.append(index)
    if max(keys) < new_key:
        boundary_candidates.append(len(entries))
    if len(boundary_candidates) != 1:
        return None

    insertion_index = boundary_candidates[0]
    if insertion_index < len(entries):
        child_insert_index = entries[insertion_index][0]
        terminal_punctuation = ";"
        after_term = entries[insertion_index][2]
    else:
        child_insert_index = entries[-1][0] + 1
        terminal_punctuation = "."
        after_term = ""
    entry_text = " ".join(replacement.split()).strip(" ,;.")
    if not entry_text:
        return None
    entry_text = f"{entry_text}{terminal_punctuation}"
    # Carry only the definition-item carrier facts owned by this insertion;
    # copying a neighbouring child's attrs could smuggle its child label,
    # ordinal, or post-child tail onto the new entry.
    source_attrs = {
        "source_rule_id": "uk_definition_unordered_list_item_preserved",
        "source_tag": "ListItem",
        "definition_term": normalized_term,
    }
    inserted = IRNode(
        kind=entries[0][1].kind,
        label=None,
        text=entry_text,
        attrs=source_attrs,
    )
    children = list(node.children)
    children.insert(child_insert_index, inserted)
    return dc_replace(node, children=tuple(children)), {
        "definition_term": normalized_term,
        "definition_entry_count": len(entries),
        "insertion_index": insertion_index,
        "before_term": entries[insertion_index - 1][2] if insertion_index else "",
        "after_term": after_term,
        "ordering_rule_id": UK_DEFINITION_LIST_ALPHABETICAL_ORDER_RULE_ID,
        "preimage_terms": tuple(entry_term for _, _, entry_term in entries),
        "carrier": "structured_definition_children",
    }

_UK_FEE_SUM_PATTERN = re.compile(
    r"£\d+(?:,\d{3})*(?:[\.·]\d{2})?\b"
    r"|\bNIL\b"
    r"|\bsixpence\b"
    r"|\btwo\s+pence\b"
    r"|\bone\s+shilling\b"
    r"|\bthree\s+pounds\b"
    r"|\bfive\s+shillings\b"
    r"|\btwenty\s+shillings\b"
    r"|\btwo\s+shillings\s+and\s+sixpence\b"
    r"|\bten\s+shillings\b",
    flags=re.I,
)
_UK_AMENDMENT_PROGRAM_NEXT_LINE_LABEL_PATTERN = compile_classifier_regex(
    r"(?m)(?:^|\n)[ \t]*(?:[0-9]+[A-Za-z]?|[A-Za-z]{1,4})[ \t]*(?=\n|$)",
    classifier_id="uk_legislation.replay_text_apply.uk_amendment_program_next_line_label_pattern",
    enable_prefilter=False
)
_UK_AMENDMENT_PROGRAM_INSERTED_PARENT_PATTERN = compile_classifier_regex(
    r"TEXT_AMENDMENT_PROGRAM_INSERTED_PARENT_([0-9A-Za-z]+)_(BEFORE|AFTER)_([0-9A-Za-z]+)",
    classifier_id="uk_legislation.replay_text_apply.uk_amendment_program_inserted_parent_pattern",
    enable_prefilter=True
)
_UK_BRACKETED_TEXT_PATTERN = compile_classifier_regex(r"\([^()]*\)", classifier_id="uk_legislation.replay_text_apply.uk_bracketed_text_pattern", enable_prefilter=True)
_UK_TERMINAL_PUNCTUATION_PATTERN = compile_classifier_regex(r"(?P<punct>[;\.,])\s*$", classifier_id="uk_legislation.replay_text_apply.uk_terminal_punctuation_pattern", enable_prefilter=True)


def _uk_amendment_program_line_label_matches(text: str, label: str) -> list[re.Match[str]]:
    label_pattern = re.escape(str(label or "").strip().strip("()").lower().strip("."))
    if not label_pattern:
        return []
    return list(
        re.finditer(
            rf"(?m)(?:^|\n)(?P<prefix>[ \t]*){label_pattern}[ \t]*(?=\n|$)",
            text,
            flags=re.I,
        )
    )


def _uk_amendment_program_next_line_label_match(
    text: str,
    *,
    start: int,
) -> re.Match[str] | None:
    for match in _UK_AMENDMENT_PROGRAM_NEXT_LINE_LABEL_PATTERN.finditer(text, pos=start):
        return match
    return None


def _uk_apply_amendment_program_inserted_parent_child_insert(
    text: str,
    *,
    inserted_parent_label: str,
    direction: str,
    anchor_label: str,
    replacement: str,
) -> str | None:
    parent_matches = _uk_amendment_program_line_label_matches(text, inserted_parent_label)
    if len(parent_matches) != 1:
        return None
    anchor_matches = [
        match
        for match in _uk_amendment_program_line_label_matches(text, anchor_label)
        if match.start() > parent_matches[0].end()
    ]
    if len(anchor_matches) != 1:
        return None
    anchor_match = anchor_matches[0]
    if direction == "before":
        insert_at = anchor_match.start()
    elif direction == "after":
        next_label = _uk_amendment_program_next_line_label_match(
            text,
            start=anchor_match.end(),
        )
        insert_at = next_label.start() if next_label is not None else len(text)
    else:
        return None
    insertion = "\n\n" + " ".join(replacement.split()).strip() + "\n\n"
    return f"{text[:insert_at].rstrip()}{insertion}{text[insert_at:].lstrip()}"


def _definition_term_pattern(
    term: str,
    *,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> str:
    return _text_patch_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )


def _definition_entry_term_candidates(term: str) -> tuple[tuple[str, bool], ...]:
    """Return exact definition terms plus a bounded article variant.

    Source amendments sometimes name ``filing date`` while the enacted
    definition carries the drafting article ``the filing date``.  The variant
    is admitted only as a unique typed definition-entry candidate; it is not a
    general text search fallback.
    """

    cleaned = " ".join(str(term or "").split())
    if not cleaned:
        return ()
    candidates: list[tuple[str, bool]] = [(cleaned, False)]
    for variant in _uk_definition_term_lexical_variants(cleaned):
        candidates.append((variant, True))
    if cleaned.casefold().startswith("the "):
        candidates.append((cleaned[4:].strip(), True))
    else:
        candidates.append((f"the {cleaned}", True))
    return tuple(dict.fromkeys(candidates))


@lru_cache(maxsize=256)
def _compile_definition_entry_rewrite_pattern(
    term: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> re.Pattern[str]:
    """Cache the bounded definition-entry rewrite grammar per typed term."""

    term_pattern = _text_patch_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    return re.compile(
        rf"""
        (?P<prefix>(?:^|[;\.:\u2014]\s*,?\s*))
        \s*
        [“"'\u2018]?\s*{term_pattern}\s*[”"'\u2019]?
        (?:\s*\([^;]*?\))*
        (?:\s*,\s*[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019]
            (?:\s*\([^;]*?\))?)*
        (?:\s+(?:and|or)\s+[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?P<qualifier>\s*,\s*[^;]{{1,240}}?\s*,)?
        \s+
        (?P<predicate>{_UK_DEFINITION_PREDICATE_PATTERN})\b
        """,
        flags=re.I | re.S | re.X,
    )


@lru_cache(maxsize=256)
def _compile_definition_entry_start_pattern(
    term: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
    prefix_pattern: str = r"(?:^|[;\.,\u2014\u2013-]\s*)",
    predicate_pattern: str = _UK_DEFINITION_PREDICATE_PATTERN,
) -> re.Pattern[str]:
    """Cache the definition-entry start grammar per term and flag tuple.

    The pattern is the same grammar ``re.compile`` already used. It is not
    passed through ``compile_classifier_regex`` because the existing ``*?``
    groups are unbounded; bounding them would drop a longer definition entry.
    """
    term_pattern = _definition_term_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    return re.compile(
        rf"""
        (?P<prefix>{prefix_pattern})
        [“"'\u2018]?\s*{term_pattern}\s*[”"'\u2019]?
        (?:\s*\([^;]*?\))*
        (?:\s*,\s*[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?:\s+(?:and|or)\s+[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?:\s+(?:and|or)\s+[^;]{{1,180}}?)*
        \s+
        (?:{predicate_pattern})\b
        """,
        flags=re.I | re.S | re.X,
    )


@lru_cache(maxsize=256)
def _compile_definition_entry_range_pattern(
    term: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
    prefix_pattern: str = r"(?:^|[;\.]\s*)",
    predicate_pattern: str = _UK_DEFINITION_PREDICATE_PATTERN,
) -> re.Pattern[str]:
    """Cache the definition-entry range grammar per term and flag tuple.

    Match behavior is unchanged, including the trailing ``.*?`` before the
    terminator. A bound on that quantifier would miss an entry longer than
    the bound whose terminator is end-of-text.
    """
    term_pattern = _definition_term_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    return re.compile(
        rf"""
        (?P<prefix>{prefix_pattern})
        [“"'\u2018]?\s*{term_pattern}\s*[”"'\u2019]?
        (?:\s+(?:and|or)\s+[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?:\s*,\s*[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?:\s+(?:and|or)\s+[^;]{{1,180}}?)*
        \s+
        (?:{predicate_pattern})\b
        .*?
        (?P<terminator>;|$)
        """,
        flags=re.I | re.S | re.X,
    )


@lru_cache(maxsize=256)
def _compile_insert_after_definition_start_pattern(
    term: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> re.Pattern[str]:
    """Cache the insert-after definition grammar per term and flag tuple.

    The pattern is the grammar ``_insert_after_definition_text`` already
    compiled once per variant. It is not passed through
    ``compile_classifier_regex`` because the existing ``*?`` groups are
    unbounded; bounding them would drop a longer definition entry.
    """

    term_pattern = _definition_term_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    return re.compile(
        rf"""
        (?P<prefix>(?:^|[;\.,\u2014\u2013-]\s*|(?:\band\b|\bor\b)\s+))
        [“"'\u2018]?\s*{term_pattern}\s*[”"'\u2019]?
        (?P<parenthetical_translation>(?:\s*\([^;]*?\))*)
        (?P<qualifier>\s*,\s*[^;]{{1,240}}?\s*,)?
        (?:\s*,\s*[“"'\u2018][^”"'\u2019;]{{1,160}}[”"'\u2019])*
        (?:\s+(?:and|or)\s+[^;]{{1,180}}?)*
        \s+
        (?:{_UK_DEFINITION_PREDICATE_PATTERN})\b
        """,
        flags=re.I | re.S | re.X,
    )


def _flat_definition_child_bounds(
    text: str,
    *,
    term: str,
    child_label: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[int, int, int, list[re.Match[str]]] | None:
    ordinal = _child_ordinal(child_label)
    if ordinal is None or ordinal < 1:
        return None
    definition_start_pattern = _compile_definition_entry_start_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        prefix_pattern=r"(?:^|[;\.]\s*)",
        predicate_pattern=_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL,
    )
    definition_starts = list(definition_start_pattern.finditer(text))
    if len(definition_starts) != 1:
        return None
    definition_start = definition_starts[0]
    next_definition = _UK_NEXT_DEFINITION_PATTERN_WITHOUT_SHALL.search(
        text,
        definition_start.end(),
    )
    entry_end = next_definition.start() + 1 if next_definition is not None else len(text)
    body_start = definition_start.end()
    entry_body = text[body_start:entry_end]
    semicolons = list(re.finditer(r";", entry_body))
    if len(semicolons) < ordinal:
        return None
    return ordinal, body_start, entry_end, semicolons


def _definition_child_insert_payload(
    raw_replacement: str,
    *,
    term: str,
) -> tuple[str, list[IRNode]]:
    text = " ".join(raw_replacement.split()).strip(" ,.")
    if not text:
        return "", []
    anchor_suffix = ""
    suffix_match = re.match(r"^(?P<suffix>;\s+(?:or|and))\s+(?P<body>.+)$", text, flags=re.I | re.S)
    if suffix_match is not None:
        anchor_suffix = " ".join(suffix_match.group("suffix").split())
        text = suffix_match.group("body").strip()
    item_matches = list(
        re.finditer(
            r"(?:(?<=^)|(?<=;\s))(?P<label>[0-9A-Za-z]+)\s+(?P<body>[^;]+;)",
            text,
            flags=re.S,
        )
    )
    items: list[IRNode] = []
    if item_matches and item_matches[0].start() == 0:
        for item_match in item_matches:
            label = item_match.group("label").strip()
            item_text = " ".join(item_match.group("body").split()).strip()
            if not label or not item_text:
                return "", []
            items.append(
                IRNode(
                    kind=IRNodeKind.ITEM,
                    label=None,
                    text=item_text,
                    attrs={
                        "source_rule_id": "uk_definition_ordered_list_child_preserved",
                        "definition_term": term,
                        "definition_child_label": label,
                        "source_rule_detail": "uk_effect_source_carried_definition_child_insert_text_patch",
                    },
                )
            )
    return anchor_suffix, items


def _insert_after_definition_text(
    text: str,
    *,
    term: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> DefinitionTextRewriteResult:
    definition_start: re.Match[str] | None = None
    recovered_anchor = False
    recovered_parenthetical_translation = False
    recovered_qualifier_phrase = False
    recovered_conjoined_term = False
    for candidate_term in (term, *_uk_definition_term_lexical_variants(term)):
        definition_start_pattern = _compile_insert_after_definition_start_pattern(
            candidate_term,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        definition_starts = list(definition_start_pattern.finditer(text))
        if len(definition_starts) != 1:
            continue
        definition_start = definition_starts[0]
        recovered_anchor = candidate_term != term
        recovered_parenthetical_translation = bool(
            str(definition_start.group("parenthetical_translation") or "").strip()
        )
        recovered_qualifier_phrase = bool(str(definition_start.group("qualifier") or "").strip())
        recovered_conjoined_term = bool(
            re.fullmatch(
                r"\s*(?:and|or)\s+",
                str(definition_start.group("prefix") or ""),
                flags=re.I,
            )
        )
        break
    if definition_start is None:
        return DefinitionTextRewriteResult(text, False, ())
    next_definition = _UK_NEXT_DEFINITION_PATTERN.search(text, definition_start.end())
    if next_definition is not None:
        insert_at = next_definition.start() + 1
    else:
        insert_at = len(text)
    joiner = "" if replacement.startswith((" ", ",", ".", ";", ":", ")")) else " "
    new_text = f"{text[:insert_at]}{joiner}{replacement}{text[insert_at:]}"
    recovery_rule_ids = []
    if recovered_anchor:
        recovery_rule_ids.append("uk_replay_definition_anchor_lexical_variant_recovered")
    if recovered_parenthetical_translation:
        recovery_rule_ids.append("uk_replay_definition_anchor_parenthetical_translation_normalized")
    if recovered_qualifier_phrase:
        recovery_rule_ids.append("uk_replay_definition_anchor_qualifier_phrase_normalized")
    if recovered_conjoined_term:
        recovery_rule_ids.append("uk_replay_definition_anchor_conjoined_term_normalized")
    recovery_rule_ids.append("uk_replay_after_definition_text_insert_applied")
    return DefinitionTextRewriteResult(
        " ".join(new_text.split()).strip(),
        True,
        tuple(recovery_rule_ids),
    )


def _insert_before_definition_text(
    text: str,
    *,
    term: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    """Insert source-owned text immediately before one definition entry.

    The caller proves the logical definition target and applies this helper to
    one unique text carrier.  The prefix and predicate are bounded so a term
    in ordinary prose or a duplicate sibling cannot authorize an insertion.
    """
    term_pattern = _text_patch_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    definition_pattern = re.compile(
        rf"(?P<prefix>^|[;\.—–-]\s*|(?<!\w)\s*)"
        rf"(?P<body>[“\"'‘]?\s*{term_pattern}\s*[”\"'’]?)"
        # A definition may name related expressions in a bounded parenthetical
        # before its predicate (for example ``\"Exit day\" (and related
        # expressions) have the same meaning as ...``).  The parenthetical is
        # part of the typed definition-entry anchor; without it the source
        # owned before-entry selector would be downgraded to a synthetic gap
        # even though the named entry is unique.
        rf"(?:\s*\([^;]{{0,240}}?\))*"
        rf"(?:\s*,\s*[^;]{{1,240}}?\s*,|\s*[,;:]?)\s+"
        rf"(?:{_UK_DEFINITION_PREDICATE_PATTERN})\b",
        re.I | re.S | re.X,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    insert_at = definition_matches[0].start("body")
    joiner = "" if replacement.endswith(" ") else " "
    new_text = f"{text[:insert_at]}{replacement}{joiner}{text[insert_at:]}"
    return " ".join(new_text.split()).strip(), True


def _rewrite_flat_definition_child_ordinal_text(
    text: str,
    *,
    term: str,
    child_label: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    bounds = _flat_definition_child_bounds(
        text,
        term=term,
        child_label=child_label,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    if bounds is None:
        return text, False
    ordinal, body_start, _entry_end, semicolons = bounds
    segment_start = body_start
    if ordinal > 1:
        segment_start = body_start + semicolons[ordinal - 2].end()
    segment_end = body_start + semicolons[ordinal - 1].end()
    before = text[:segment_start].rstrip()
    after = text[segment_end:].lstrip()
    if replacement:
        old_segment = text[segment_start:segment_end]
        terminator = (
            ";" if old_segment.rstrip().endswith(";") and not replacement.rstrip().endswith(";") else ""
        )
        new_segment = f"{replacement.strip()}{terminator}"
        new_text = f"{before} {new_segment} {after}".strip()
    else:
        new_text = f"{before} {after}".strip()
    return " ".join(new_text.split()).strip(), True


def _rewrite_flat_definition_child_inner_text(
    text: str,
    *,
    term: str,
    child_label: str,
    pattern: str,
    replacement_text: str,
    child_after_anchor: bool,
    child_at_end: bool,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    bounds = _flat_definition_child_bounds(
        text,
        term=term,
        child_label=child_label,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    if bounds is None:
        return text, False
    ordinal, body_start, entry_end, semicolons = bounds
    segment_start = body_start
    if ordinal > 1:
        segment_start = body_start + semicolons[ordinal - 2].end()
    search_end = (
        body_start + semicolons[ordinal - 1].end()
        if child_after_anchor
        else body_start + semicolons[ordinal].end()
        if len(semicolons) > ordinal
        else entry_end
    )
    segment = text[segment_start:search_end]
    if child_at_end:
        new_segment = _append_definition_child_suffix_text(segment, replacement_text)
        new_text = f"{text[:segment_start]}{new_segment}{text[search_end:]}"
        return " ".join(new_text.split()).strip(), True
    matches = list(re.finditer(pattern, segment, flags=re.I | re.S))
    if child_after_anchor:
        required_occurrence = occurrence if occurrence > 0 else 1
        if len(matches) < required_occurrence:
            return text, False
        match_obj = matches[required_occurrence - 1]
    else:
        if len(matches) != 1:
            return text, False
        match_obj = matches[0]
    absolute_start = segment_start + match_obj.start()
    absolute_end = segment_start + match_obj.end()
    new_text = f"{text[:absolute_start]}{replacement_text}{text[absolute_end:]}"
    return " ".join(new_text.split()).strip(), True


def _node_at_path(n: IRNode, path: TextNodePath) -> IRNode:
    current = n
    for index in path:
        current = current.children[index]
    return current


def _find_descendant_path_by_kind_label(
    node: IRNode,
    *,
    kind: str,
    label: str,
) -> TextNodePath | None:
    stack: list[DocumentTextNode] = [((), node)]
    while stack:
        path, current = stack.pop()
        kind_value = current.kind.value if isinstance(current.kind, IRNodeKind) else str(current.kind)
        if kind_value == kind and _clean_num(current.label or "") == _clean_num(label):
            return path
        for index in range(len(current.children) - 1, -1, -1):
            stack.append((path + (index,), current.children[index]))
    return None


def _excluded_occurrence_span_in_child(
    node: IRNode,
    *,
    child_path: TextNodePath,
    excluded_original: str,
    excluded_occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[TextNodePath, int, int] | None:
    if excluded_occurrence <= 0:
        return None
    child = _node_at_path(node, child_path)
    pattern = _text_patch_pattern(
        excluded_original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    seen = 0
    for relative_path, text_node in _text_nodes_in_document_order(child):
        for match in re.finditer(pattern, text_node.text or "", flags=re.I):
            seen += 1
            if seen == excluded_occurrence:
                return child_path + relative_path, match.start(), match.end()
    return None


def _collect_descendant_paths_by_label_and_kinds(
    node: IRNode,
    *,
    label: str,
    allowed_kinds: set[str],
) -> list[TextNodePath]:
    matches: list[TextNodePath] = []
    stack: list[DocumentTextNode] = [((), node)]
    while stack:
        path, current = stack.pop()
        kind_value = current.kind.value if isinstance(current.kind, IRNodeKind) else str(current.kind)
        if kind_value in allowed_kinds and _clean_num(current.label or "") == _clean_num(label):
            matches.append(path)
        for index in range(len(current.children) - 1, -1, -1):
            stack.append((path + (index,), current.children[index]))
    return matches


def _collect_descendant_paths_by_kind_label_chain(
    node: IRNode,
    chain: tuple[tuple[str, str], ...],
) -> list[TextNodePath]:
    paths: list[TextNodePath] = [()]
    for kind, label in chain:
        next_paths: list[TextNodePath] = []
        for base_path in paths:
            base_node = _node_at_path(node, base_path)
            for relative_path in _collect_descendant_paths_by_label_and_kinds(
                base_node,
                label=label,
                allowed_kinds={kind},
            ):
                next_paths.append(base_path + relative_path)
        paths = next_paths
        if not paths:
            return []
    return paths


def _definition_child_nodes(
    n: IRNode,
    *,
    term: str,
    child_label: str,
    path: TextNodePath = (),
) -> list[DocumentTextNode]:
    matches: list[DocumentTextNode] = []
    normalized_term = _normalize_text(term)
    normalized_label = child_label.lower()
    for index, child in enumerate(n.children):
        child_path = path + (index,)
        # Enacted UK definition lists retain their typed ownership metadata on
        # PARAGRAPH nodes, while synthetic/legacy IR uses ITEM nodes.  Admit
        # only those two canonical kinds; the metadata still proves the term
        # and child label, so this is not a shape-based widening.
        if (
            child.kind in {IRNodeKind.ITEM, IRNodeKind.PARAGRAPH}
            and str(child.attrs.get("definition_child_label") or "").lower() == normalized_label
            and _normalize_text(str(child.attrs.get("definition_term") or "")) == normalized_term
        ):
            matches.append((child_path, child))
        matches.extend(
            _definition_child_nodes(
                child,
                term=term,
                child_label=child_label,
                path=child_path,
            )
        )
    return matches


def _child_ordinal(label: str) -> int | None:
    if len(label) == 1 and label.isalpha():
        return ord(label.lower()) - ord("a") + 1
    if label.isdigit():
        return int(label)
    return None


def _text_nodes_in_document_order(
    n: IRNode,
    path: TextNodePath = (),
) -> list[DocumentTextNode]:
    text_nodes: list[DocumentTextNode] = []
    if n.text:
        text_nodes.append((path, n))
    for index, child in enumerate(n.children):
        text_nodes.extend(_text_nodes_in_document_order(child, path + (index,)))
    return text_nodes


def _step_selector_label(match: str) -> str:
    prefix = f"TEXT_AT_END_OF_STEP{US}"
    if not match.startswith(prefix):
        return ""
    return _clean_num(match[len(prefix) :].strip().upper())


def _before_step_selector_label(match: str) -> str:
    prefix = f"TEXT_BEFORE_STEP{US}"
    if not match.startswith(prefix):
        return ""
    return _clean_num(match[len(prefix) :].strip().upper())


@lru_cache(maxsize=64)
def _step_boundary_pattern(step_label: str) -> re.Pattern[str]:
    return compile_classifier_regex(
        rf"\bStep\s*{re.escape(step_label)}\b(?![0-9A-Za-z])",
        flags=re.I,
        classifier_id="uk_legislation.replay_text_apply.step_boundary_pattern",
        enable_prefilter=False,
    )


def _step_boundary_matches(text: str, step_label: str) -> list[re.Match[str]]:
    if not step_label or "step" not in text.casefold():
        return []
    return list(_step_boundary_pattern(step_label).finditer(text))


def _text_node_matches_step_selector(node: IRNode, step_label: str) -> bool:
    if not step_label:
        return False
    source_ordinal = _clean_num(str(node.attrs.get("source_ordinal", "")).upper())
    if source_ordinal == step_label:
        return True
    text = " ".join((node.text or "").split()).casefold()
    for prefix in (f"step {step_label.casefold()}", f"step{step_label.casefold()}"):
        if text == prefix:
            return True
        if text.startswith(prefix):
            next_char = text[len(prefix) : len(prefix) + 1]
            return bool(next_char and not next_char.isalnum())
    return False


def _text_node_matches_type_selector(node: IRNode, type_label: str) -> bool:
    if not type_label:
        return False
    source_ordinal = _clean_num(str(node.attrs.get("source_ordinal", "")).upper())
    if source_ordinal == type_label:
        return True
    text = " ".join((node.text or "").split()).casefold()
    prefix = f"type {type_label.casefold()}"
    if text == prefix:
        return True
    if not text.startswith(prefix):
        return False
    next_char = text[len(prefix) : len(prefix) + 1]
    return bool(next_char and not next_char.isalnum())


def _append_text_with_boundary(text: str, insertion: str) -> str:
    joiner = (
        ""
        if not text
        or text.endswith((" ", "\t", "\n", "\r"))
        or insertion.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    return f"{text}{joiner}{insertion}"


def _insert_text_before_index(text: str, insertion: str, index: int) -> str:
    prefix = text[:index]
    suffix = text[index:]
    before = _append_text_with_boundary(prefix, insertion)
    joiner_after = (
        ""
        if not suffix
        or before.endswith((" ", "\t", "\n", "\r"))
        or suffix.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    return f"{before}{joiner_after}{suffix}"


def _rewrite_definition_entry_text(
    text: str,
    *,
    term: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> DefinitionTextRewriteResult:
    match: re.Match[str] | None = None
    recovered_article = False
    for candidate_term, is_recovery in _definition_entry_term_candidates(term):
        definition_pattern = _compile_definition_entry_rewrite_pattern(
            candidate_term,
            allow_punctuation_spacing,
            allow_word_punctuation_elision,
        )
        matches = list(definition_pattern.finditer(text))
        if len(matches) == 1:
            match = matches[0]
            recovered_article = is_recovery
            break
    if match is None:
        return DefinitionTextRewriteResult(text, False, ())
    next_definition = _UK_NEXT_DEFINITION_PATTERN.search(text, match.end())
    if next_definition is not None:
        entry_end = next_definition.start() + 1
    else:
        terminal = re.search(r";\s*$", text[match.end() :])
        entry_end = (
            match.end() + terminal.end()
            if terminal is not None
            else len(text)
        )
    predicate = " ".join(str(match.group("predicate") or "").lower().split())
    used_shall_construed = predicate == "shall be construed"
    used_qualifier = bool(str(match.group("qualifier") or "").strip())
    raw_prefix = match.group("prefix")
    used_orphan_separator = bool(re.search(r"[;\.:\u2014]\s*,\s*$", raw_prefix))
    prefix = re.sub(r"\s*,\s*$", " ", raw_prefix) if used_orphan_separator else raw_prefix
    if replacement:
        replacement_prefix = "" if match.start() == 0 else prefix
        joiner = (
            ""
            if not replacement_prefix or replacement.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        new_text = (
            f"{text[: match.start()]}{replacement_prefix}{joiner}"
            f"{replacement}{text[entry_end:]}"
        )
    else:
        replacement_prefix = "" if match.start() == 0 else prefix
        new_text = f"{text[: match.start()]}{replacement_prefix}{text[entry_end:]}"
    recovery_rule_ids = []
    if used_shall_construed:
        recovery_rule_ids.append("uk_replay_definition_predicate_shall_construed_normalized")
    if used_qualifier:
        recovery_rule_ids.append("uk_replay_definition_entry_qualifier_phrase_normalized")
    if used_orphan_separator:
        recovery_rule_ids.append("uk_replay_definition_entry_orphan_separator_normalized")
    if recovered_article:
        recovery_rule_ids.append(UK_REPLAY_DEFINITION_ENTRY_ARTICLE_NORMALIZED_RULE_ID)
    return DefinitionTextRewriteResult(
        " ".join(new_text.split()).strip(),
        True,
        tuple(recovery_rule_ids),
    )


def _remove_trailing_context_word(text: str, needle: str) -> tuple[str, bool]:
    pattern = re.compile(
        rf"(?P<prefix>.*?)(?P<sep>\s*,?\s*){re.escape(needle)}(?P<suffix>\s*[,;:]?\s*)$",
        re.I | re.S,
    )
    match = pattern.fullmatch(text)
    if not match:
        return text, False
    return (match.group("prefix").rstrip() + match.group("suffix").rstrip()).rstrip(), True


def _delete_ordinal_sentence(text: str, ordinal: int) -> tuple[str, bool]:
    if ordinal < 1:
        return text, False
    spans = list(
        re.finditer(
            r"(?P<body>.*?(?:[.!?]+(?:[\"”’')\]]+)?))(?=\s+|$)",
            text,
            flags=re.S,
        )
    )
    if len(spans) < ordinal:
        return text, False
    span = spans[ordinal - 1].span()
    new_text = f"{text[: span[0]]}{text[span[1] :]}"
    return " ".join(new_text.split()).strip(), True


def _delete_ordinal_sentence_beginning(
    text: str,
    *,
    ordinal: int,
    beginning: str,
) -> tuple[str, bool]:
    if ordinal < 1 or not beginning:
        return text, False
    spans = list(
        re.finditer(
            r"(?P<body>.*?(?:[.!?]+(?:[\"”’')\]]+)?))(?=\s+|$)",
            text,
            flags=re.S,
        )
    )
    if len(spans) < ordinal:
        return text, False
    sentence = spans[ordinal - 1].group("body")
    if not _normalize_text(sentence).startswith(_normalize_text(beginning)):
        return text, False
    span = spans[ordinal - 1].span()
    new_text = f"{text[: span[0]]}{text[span[1] :]}"
    return " ".join(new_text.split()).strip(), True


def _delete_ordinal_paragraph(text: str, ordinal: int) -> tuple[str, bool]:
    if ordinal < 1:
        return text, False
    blocks = _legal_paragraph_blocks(text)
    if len(blocks) < ordinal:
        return text, False
    span = blocks[ordinal - 1].span()
    new_text = f"{text[: span[0]]}{text[span[1] :]}"
    return " ".join(new_text.split()).strip(), True


def _insert_after_ordinal_paragraph(
    text: str,
    *,
    ordinal: int,
    replacement: str,
) -> tuple[str, bool]:
    if ordinal < 1:
        return text, False
    blocks = _legal_paragraph_blocks(text)
    if len(blocks) < ordinal:
        return text, False
    insert_at = blocks[ordinal - 1].end()
    joiner = "" if replacement.startswith((" ", ",", ".", ";", ":", ")")) else " "
    new_text = f"{text[:insert_at]}{joiner}{replacement}{text[insert_at:]}"
    return " ".join(new_text.split()).strip(), True


def _replace_ordinal_paragraph_range(
    text: str,
    *,
    start_ordinal: int,
    end_ordinal: int,
    replacement: str,
) -> tuple[str, bool]:
    if start_ordinal < 1 or end_ordinal < start_ordinal:
        return text, False
    blocks = _legal_paragraph_blocks(text)
    if len(blocks) < end_ordinal:
        return text, False
    start = blocks[start_ordinal - 1].start()
    end = blocks[end_ordinal - 1].end()
    prefix = text[:start].rstrip()
    suffix = text[end:].lstrip()
    left_joiner = "" if not prefix or replacement.startswith((" ", ",", ".", ";", ":", ")")) else " "
    right_joiner = "" if not suffix or replacement.endswith((" ", "\n", "\t")) else " "
    new_text = f"{prefix}{left_joiner}{replacement}{right_joiner}{suffix}"
    return " ".join(new_text.split()).strip(), True


def _legal_paragraph_blocks(text: str) -> list[re.Match[str]]:
    blocks = list(re.finditer(r"\S(?:.*?\S)?(?=(?:\n\s*\n)|$)", text, flags=re.S))
    if blocks and _is_ordinal_paragraph_heading_block(blocks[0].group(0)):
        return blocks[1:]
    return blocks


def _schedule_entry_child_paragraph_rewrite(
    text: str,
    *,
    selector: ScheduleEntryChildParagraphSelector,
    replacement: str,
) -> tuple[str, bool]:
    """Delete one source-labelled child paragraph from a flattened entry.

    The first blank-line block is the entry heading; subsequent blocks are the
    ordered-list child paragraphs.  The source selector owns the entry anchor
    and label, while this helper proves the live heading and boundary before
    changing the entry text.  No global text search or unlabeled ordinal is
    admitted here.
    """
    if replacement:
        return text, False
    blocks = list(re.finditer(r"\S(?:.*?\S)?(?=(?:\n\s*\n)|$)", text, flags=re.S))
    if len(blocks) < 2:
        return text, False
    anchor = _normalize_text(selector.anchor).strip(" ,;:")
    if not anchor:
        return text, False
    heading = _normalize_text(blocks[0].group(0))
    heading_pattern = rf'^[\s"“”\'‘’]*{re.escape(anchor)}(?=\s*[,;:\"“”\'‘’]|$)'
    if re.match(heading_pattern, heading, flags=re.I) is None:
        return text, False
    child_ordinal = _child_ordinal(selector.child_label.strip().strip("()"))
    if child_ordinal is None or child_ordinal < 1:
        return text, False
    child_index = child_ordinal  # block zero is the source entry heading
    if child_index >= len(blocks):
        return text, False
    child_span = blocks[child_index].span()
    new_text = f"{text[:child_span[0]]}{text[child_span[1]:]}"
    new_text = " ".join(new_text.split()).strip()
    return new_text, new_text != " ".join(text.split()).strip()


def _is_ordinal_paragraph_heading_block(text: str) -> bool:
    normalized = " ".join(text.split())
    return bool(
        re.fullmatch(
            r"(?:Article|Section|Regulation|Rule|Paragraph|Schedule)\s+[0-9A-Za-z]+",
            normalized,
            flags=re.I,
        )
        or re.fullmatch(r"\(?[0-9]+[A-Za-z]?\)?", normalized)
    )


def _delete_source_carried_child_text(
    text: str,
    *,
    original: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    if original in text:
        return text.replace(original, ""), True
    pattern = _text_patch_pattern(
        original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    new_text, count = re.subn(pattern, "", text, flags=re.I | re.S)
    return new_text, count > 0


def _replace_source_carried_child_text(
    text: str,
    *,
    original: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    if original in text:
        return text.replace(original, replacement), True
    pattern = _text_patch_pattern(
        original,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    new_text, count = re.subn(
        pattern,
        _literal_regex_replacement(replacement),
        text,
        flags=re.I | re.S,
    )
    return new_text, count > 0


def _insert_at_end_of_definition_text(
    text: str,
    *,
    term: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    definition_start_pattern = _compile_definition_entry_start_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        prefix_pattern=r"(?:^|[;\.,\u2014\u2013-]\s*)",
    )
    starts = list(definition_start_pattern.finditer(text))
    if len(starts) != 1:
        return text, False
    definition_start = starts[0]
    next_definition = _UK_NEXT_DEFINITION_PATTERN.search(text, definition_start.end())
    if next_definition is not None:
        insert_at = next_definition.start()
    else:
        terminal = re.search(r"\s*[;,.]\s*$", text)
        insert_at = terminal.start() if terminal is not None else len(text)
    joiner = (
        ""
        if insert_at == 0
        or text[:insert_at].endswith((" ", "\t", "\n", "\r"))
        or replacement.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    new_text = f"{text[:insert_at]}{joiner}{replacement}{text[insert_at:]}"
    return " ".join(new_text.split()).strip(), True


def _replace_definition_final_punctuation_text(
    text: str,
    *,
    term: str,
    original_punctuation: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    if original_punctuation not in {";", ".", ","} or replacement not in {";", ".", ","}:
        return text, False
    definition_start_pattern = _compile_definition_entry_start_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        prefix_pattern=r"(?:^|[;\.,\u2014\u2013-]\s*)",
    )
    definition_starts = list(definition_start_pattern.finditer(text))
    if len(definition_starts) != 1:
        return text, False
    definition_start = definition_starts[0]
    next_definition = _UK_NEXT_DEFINITION_PATTERN.search(text, definition_start.end())
    if next_definition is not None:
        punctuation_index = next_definition.start()
    else:
        terminal = _UK_TERMINAL_PUNCTUATION_PATTERN.search(text)
        if terminal is None:
            return text, False
        punctuation_index = terminal.start("punct")
    if text[punctuation_index] != original_punctuation:
        return text, False
    new_text = (
        f"{text[:punctuation_index]}{replacement}"
        f"{text[punctuation_index + 1:]}"
    )
    return " ".join(new_text.split()).strip(), True


def _rewrite_definition_range_to_end_text(
    text: str,
    *,
    term: str,
    start_anchor: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    definition_pattern = _compile_definition_entry_range_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    definition_match = definition_matches[0]
    entry_text = definition_match.group(0)
    start_pattern = _text_patch_pattern(
        start_anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    start_matches = list(re.finditer(start_pattern, entry_text, flags=re.I | re.S))
    start_ordinal = occurrence if occurrence > 0 else 1
    if len(start_matches) < start_ordinal:
        return text, False
    if occurrence <= 0 and len(start_matches) != 1:
        return text, False
    start_match = start_matches[start_ordinal - 1]
    terminator = str(definition_match.group("terminator") or "")
    replacement_text = replacement.strip()
    if terminator and not replacement_text.endswith(terminator):
        replacement_text = f"{replacement_text}{terminator}"
    rewritten_entry = entry_text[: start_match.start()].rstrip()
    joiner = (
        ""
        if not rewritten_entry
        or rewritten_entry.endswith((" ", "\t", "\n", "\r"))
        or replacement_text.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    rewritten_entry = f"{rewritten_entry}{joiner}{replacement_text}"
    new_text = text[: definition_match.start()] + rewritten_entry + text[definition_match.end() :]
    return " ".join(new_text.split()).strip(), True


def _rewrite_definition_range_text(
    text: str,
    *,
    term: str,
    start_anchor: str,
    end_anchor: str,
    replacement: str,
    occurrence: int,
    end_occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    definition_pattern = _compile_definition_entry_range_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    definition_match = definition_matches[0]
    entry_text = definition_match.group(0)
    start_pattern = _text_patch_pattern(
        start_anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    start_ordinal = occurrence if occurrence > 0 else 1
    start_matches = list(re.finditer(start_pattern, entry_text, flags=re.I | re.S))
    if len(start_matches) < start_ordinal:
        return text, False
    start_match = start_matches[start_ordinal - 1]
    end_pattern = _text_patch_pattern(
        end_anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    end_matches = [
        candidate
        for candidate in re.finditer(end_pattern, entry_text, flags=re.I | re.S)
        if candidate.start() >= start_match.end()
    ]
    end_ordinal = end_occurrence if end_occurrence > 0 else 1
    if len(end_matches) < end_ordinal:
        return text, False
    end_match = end_matches[end_ordinal - 1]
    rewritten_entry = (
        entry_text[: start_match.start()] + replacement + entry_text[end_match.end() :]
    )
    new_text = text[: definition_match.start()] + rewritten_entry + text[definition_match.end() :]
    return " ".join(new_text.split()).strip(), True


def _rewrite_each_anchor_in_definition_entry_text(
    text: str,
    *,
    term: str,
    anchor: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    definition_pattern = _compile_definition_entry_range_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        predicate_pattern=_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    definition_match = definition_matches[0]
    entry_text = definition_match.group(0)
    anchor_pattern = _text_patch_pattern(
        anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    anchor_matches = list(re.finditer(anchor_pattern, entry_text, flags=re.I | re.S))
    if not anchor_matches:
        return text, False
    rewritten_entry = re.sub(
        anchor_pattern,
        _literal_regex_replacement(replacement),
        entry_text,
        flags=re.I | re.S,
    )
    new_text = f"{text[:definition_match.start()]}{rewritten_entry}{text[definition_match.end():]}"
    return " ".join(new_text.split()).strip(), True


def _rewrite_anchor_in_definition_entry_text(
    text: str,
    *,
    term: str,
    anchor: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    definition_pattern = _compile_definition_entry_range_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        predicate_pattern=_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    definition_match = definition_matches[0]
    entry_text = definition_match.group(0)
    anchor_pattern = _text_patch_pattern(
        anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    anchor_matches = list(re.finditer(anchor_pattern, entry_text, flags=re.I | re.S))
    if not anchor_matches and anchor[:1] in {",", ";"}:
        # A definition list may render a source phrase such as `, police
        # authority` as a comma-separated quoted alias: `, " police
        # authority "`.  The source anchor owns the punctuation and words;
        # this bounded quote wrapper recovery preserves that ownership.
        anchor_body = anchor[1:].strip()
        anchor_body_pattern = _text_patch_pattern(
            anchor_body,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        quoted_anchor_pattern = (
            rf"{re.escape(anchor[:1])}\s*"
            rf"[“\"'\u2018]?\s*{anchor_body_pattern}\s*[”\"'\u2019]?"
        )
        anchor_matches = list(
            re.finditer(quoted_anchor_pattern, entry_text, flags=re.I | re.S)
        )
        anchor_pattern = quoted_anchor_pattern
    if len(anchor_matches) != 1:
        return text, False
    anchor_match = anchor_matches[0]
    rewritten_entry = (
        entry_text[: anchor_match.start()] + replacement + entry_text[anchor_match.end() :]
    )
    new_text = f"{text[:definition_match.start()]}{rewritten_entry}{text[definition_match.end():]}"
    return " ".join(new_text.split()).strip(), True


def _insert_before_anchor_in_definition_entry_text(
    text: str,
    *,
    term: str,
    anchor: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    """Insert source-owned text immediately before an anchor in one entry."""
    definition_pattern = _compile_definition_entry_range_pattern(
        term,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
        predicate_pattern=_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL,
    )
    definition_matches = list(definition_pattern.finditer(text))
    if len(definition_matches) != 1:
        return text, False
    definition_match = definition_matches[0]
    entry_text = definition_match.group(0)
    anchor_pattern = _text_patch_pattern(
        anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    anchor_matches = list(re.finditer(anchor_pattern, entry_text, flags=re.I | re.S))
    if len(anchor_matches) != 1:
        return text, False
    anchor_match = anchor_matches[0]
    prefix = entry_text[: anchor_match.start()]
    suffix = entry_text[anchor_match.start() :]
    insertion = replacement.strip()
    if not insertion:
        return text, False
    before_joiner = (
        ""
        if prefix.endswith((" ", "\t", "\n", "\r"))
        or insertion.startswith((",", ".", ";", ":", ")"))
        else " "
    )
    after_joiner = (
        ""
        if insertion.endswith((" ", "\t", "\n", "\r"))
        or suffix.startswith((" ", "\t", "\n", "\r", ",", ".", ";", ":", ")"))
        else " "
    )
    rewritten_entry = f"{prefix}{before_joiner}{insertion}{after_joiner}{suffix}"
    new_text = f"{text[:definition_match.start()]}{rewritten_entry}{text[definition_match.end():]}"
    return " ".join(new_text.split()).strip(), True


def _rewrite_after_anchor_to_end_text(
    text: str,
    *,
    anchor: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    ordinal = occurrence if occurrence > 0 else 1
    start = 0
    for _ in range(ordinal):
        idx = text.find(anchor, start)
        if idx == -1:
            break
        start = idx + len(anchor)
    else:
        anchor_end = start
        joiner = (
            ""
            if text[:anchor_end].endswith((" ", "\t", "\n", "\r"))
            or replacement.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        return " ".join(f"{text[:anchor_end]}{joiner}{replacement}".split()).strip(), True

    pattern = _text_patch_pattern(
        anchor,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    matches = list(re.finditer(pattern, text, flags=re.I | re.S))
    if len(matches) < ordinal:
        return text, False
    anchor_match = matches[ordinal - 1]
    joiner = (
        ""
        if text[: anchor_match.end()].endswith((" ", "\t", "\n", "\r"))
        or replacement.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    return " ".join(f"{text[: anchor_match.end()]}{joiner}{replacement}".split()).strip(), True


def _rewrite_after_anchor_to_before_final_word_text(
    text: str,
    *,
    anchor: str,
    final_word: str,
    replacement: str,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> tuple[str, bool]:
    if not anchor or not final_word or not replacement:
        return text, False
    ordinal = occurrence if occurrence > 0 else 1
    anchor_matches = list(re.finditer(re.escape(anchor), text))
    if len(anchor_matches) >= ordinal:
        anchor_match = anchor_matches[ordinal - 1]
    else:
        anchor_pattern = _text_patch_pattern(
            anchor,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        pattern_matches = list(re.finditer(anchor_pattern, text, flags=re.I | re.S))
        if len(pattern_matches) < ordinal:
            return text, False
        anchor_match = pattern_matches[ordinal - 1]

    final_pattern = rf"(?<![A-Za-z0-9]){re.escape(final_word)}(?![A-Za-z0-9])\s*[,;.]?\s*$"
    final_matches = list(re.finditer(final_pattern, text, flags=re.I))
    if len(final_matches) != 1:
        return text, False
    final_match = final_matches[0]
    if final_match.start() <= anchor_match.end():
        return text, False

    prefix = text[: anchor_match.end()]
    suffix = text[final_match.start() :]
    before_joiner = (
        ""
        if prefix.endswith((" ", "\t", "\n", "\r"))
        or replacement.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    after_joiner = (
        ""
        if replacement.endswith((" ", "\t", "\n", "\r"))
        or suffix.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    rewritten = f"{prefix}{before_joiner}{replacement}{after_joiner}{suffix}"
    return " ".join(rewritten.split()).strip(), True


def _rewrite_definition_child_tail_after_anchor_to_end_text(
    text: str,
    *,
    term: str,
    child_label: str,
    anchor: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> DefinitionTextRewriteResult:
    bounds = _flat_definition_child_bounds(
        text,
        term=term,
        child_label=child_label,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    fallback_recovery_rule_ids: tuple[str, ...] = ()
    if bounds is None:
        definition_pattern = _compile_definition_entry_range_pattern(
            term,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
            prefix_pattern=r"(?:^|[;\.]\s*)",
            predicate_pattern=_UK_DEFINITION_PREDICATE_PATTERN_WITHOUT_SHALL,
        )
        definition_matches = list(definition_pattern.finditer(text))
        if len(definition_matches) != 1:
            return DefinitionTextRewriteResult(text, False, ())
        definition_match = definition_matches[0]
        tail_start = definition_match.end(0) - len(definition_match.group(0))
        entry_end = definition_match.end()
        fallback_recovery_rule_ids = (
            "uk_replay_definition_child_tail_flat_child_boundary_unavailable_anchor_unique",
        )
    else:
        ordinal, body_start, entry_end, semicolons = bounds
        tail_start = body_start + semicolons[ordinal - 1].end()
    tail_text = text[tail_start:entry_end]

    literal_matches = list(re.finditer(re.escape(anchor), tail_text))
    if len(literal_matches) == 1:
        anchor_match = literal_matches[0]
    else:
        pattern = _text_patch_pattern(
            anchor,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        matches = list(re.finditer(pattern, tail_text, flags=re.I | re.S))
        if len(matches) != 1:
            return DefinitionTextRewriteResult(text, False, ())
        anchor_match = matches[0]

    anchor_end = tail_start + anchor_match.end()
    terminator = ""
    if entry_end > anchor_end and text[entry_end - 1] in ";,.":
        terminator = text[entry_end - 1]
    replacement_text = replacement.strip()
    if terminator and not replacement_text.endswith(terminator):
        replacement_text = f"{replacement_text} {terminator}".strip()
    joiner = (
        ""
        if text[:anchor_end].endswith((" ", "\t", "\n", "\r"))
        or replacement_text.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    rewritten = " ".join(f"{text[:anchor_end]}{joiner}{replacement_text}{text[entry_end:]}".split()).strip()
    return DefinitionTextRewriteResult(rewritten, True, fallback_recovery_rule_ids)


def _rewrite_marked_definition_post_child_tail_after_anchor(
    tail: str,
    *,
    anchor: str,
    replacement: str,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> DefinitionTextRewriteResult:
    """Rewrite a source-marked definition-item tail after one quoted anchor.

    ``_rewrite_definition_child_tail_after_anchor_to_end_text`` handles the
    legacy flat representation, where the definition and all child boundaries
    share one text field.  Enacted UK XML commonly retains the ordered-list
    children structurally and puts the continuation in a separate ``Text``
    node after that list.  The parser carries that continuation as
    ``uk_post_child_text_tail``; this helper consumes only that typed carrier,
    never the whole rendered subtree.
    """
    if not tail or not anchor:
        return DefinitionTextRewriteResult(tail, False, ())
    literal_matches = list(re.finditer(re.escape(anchor), tail))
    if len(literal_matches) == 1:
        anchor_match = literal_matches[0]
    else:
        pattern = _text_patch_pattern(
            anchor,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        matches = list(re.finditer(pattern, tail, flags=re.I | re.S))
        if len(matches) != 1:
            return DefinitionTextRewriteResult(tail, False, ())
        anchor_match = matches[0]
    terminator = tail[-1] if tail[-1] in ";,." else ""
    replacement_text = replacement.strip()
    if terminator and not replacement_text.endswith(terminator):
        replacement_text = f"{replacement_text}{terminator}"
    joiner = (
        ""
        if tail[: anchor_match.end()].endswith((" ", "\t", "\n", "\r"))
        or replacement_text.startswith((" ", ",", ".", ";", ":", ")"))
        else " "
    )
    rewritten = f"{tail[: anchor_match.end()]}{joiner}{replacement_text}"
    return DefinitionTextRewriteResult(" ".join(rewritten.split()).strip(), True, ())


def _remove_final_definition_child_connector(text: str, connector: str) -> tuple[str, bool]:
    connector = connector.strip().lower()
    if connector not in {"and", "or"}:
        return text, False
    match = re.search(
        rf"(?P<separator>[;,:]?)\s*\b{re.escape(connector)}\b\s*$",
        text,
        flags=re.I,
    )
    if match is None:
        return text, False
    rewritten = text[: match.start()].rstrip()
    separator = match.group("separator")
    if separator and not rewritten.endswith(separator):
        rewritten = f"{rewritten}{separator}"
    return " ".join(rewritten.split()).strip(), True


def _definition_child_tail_after_anchor_selector_parts(
    match: str,
) -> DefinitionChildTailSelectorParts | None:
    if not match.startswith(f"TEXT_IN_DEFINITION_CHILD_TAIL{US}"):
        return None
    parts = match.split(US)
    if len(parts) != 7 or parts[4] != "AFTER" or parts[6] != "TO_END":
        return None
    _, term, child_kind, child_label, _, anchor, _ = parts
    if child_kind not in {"paragraph", "subparagraph", "subsection"}:
        return None
    term = term.strip()
    child_label = child_label.strip()
    anchor = anchor.strip()
    if not term or not child_label or not anchor:
        return None
    return DefinitionChildTailSelectorParts(term=term, child_label=child_label, anchor=anchor)


def _find_text_range_start_index(
    full_text: str,
    start_text: str,
    *,
    occurrence: int,
    allow_punctuation_spacing: bool,
    allow_word_punctuation_elision: bool,
) -> TextRangeStartIndex:
    ordinal = occurrence if occurrence > 0 else 1
    if occurrence > 0:
        range_matches, used_word_anchor = _range_anchor_matches(full_text, start_text)
    else:
        range_matches = list(re.finditer(re.escape(start_text), full_text))
        used_word_anchor = False
    if len(range_matches) >= ordinal:
        recovery_rule_ids = (
            ("uk_replay_text_range_anchor_word_boundary_normalized",)
            if used_word_anchor
            else ()
        )
        return TextRangeStartIndex(range_matches[ordinal - 1].start(), recovery_rule_ids)
    pattern = _text_patch_pattern(
        start_text,
        allow_punctuation_spacing=allow_punctuation_spacing,
        allow_word_punctuation_elision=allow_word_punctuation_elision,
    )
    matches = list(re.finditer(pattern, full_text, flags=re.I | re.S))
    if len(matches) < ordinal:
        return TextRangeStartIndex(-1, ())
    return TextRangeStartIndex(matches[ordinal - 1].start(), ())


class UKReplayTextApplyMixin:
    if TYPE_CHECKING:

        def _replace_node_in_statute(self, old_node: IRNode, new_node: IRNode) -> bool: ...

        def _replace_descendant_at_path(
            self,
            root: IRNode,
            path: tuple[int, ...],
            new_node: IRNode,
        ) -> IRNode: ...

        def _log(self, message: str) -> None: ...

    def _apply_at_end_of_step_text_insert_on_subtree(
        self,
        node: IRNode,
        match: str,
        insertion: str,
        *,
        recovery_rule_ids_out: list[str] | None = None,
    ) -> tuple[IRNode, bool]:
        step_label = _step_selector_label(match)
        if not step_label or not insertion:
            return node, False
        step_nodes = [
            (path, text_node)
            for path, text_node in _text_nodes_in_document_order(node)
            if _text_node_matches_step_selector(text_node, step_label)
        ]
        if len(step_nodes) != 1:
            return node, False
        path, text_node = step_nodes[0]
        replacement_node = dc_replace(
            text_node,
            text=_append_text_with_boundary(text_node.text or "", insertion),
        )
        if not path:
            self._replace_node_in_statute(node, replacement_node)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_at_end_step_text_rewrite_applied")
            return replacement_node, True
        rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
        self._replace_node_in_statute(node, rebuilt)
        if recovery_rule_ids_out is not None:
            recovery_rule_ids_out.append("uk_replay_at_end_step_text_rewrite_applied")
        return rebuilt, True

    def _apply_before_step_text_insert_on_subtree(
        self,
        node: IRNode,
        match: str,
        insertion: str,
        *,
        recovery_rule_ids_out: list[str] | None = None,
    ) -> tuple[IRNode, bool]:
        step_label = _before_step_selector_label(match)
        if not step_label or not insertion:
            return node, False
        candidates: list[TextNodeRewriteCandidate] = []
        for path, text_node in _text_nodes_in_document_order(node):
            text = text_node.text or ""
            boundary_matches = _step_boundary_matches(text, step_label)
            if len(boundary_matches) == 1:
                candidates.append(
                    (
                        path,
                        text_node,
                        _insert_text_before_index(text, insertion, boundary_matches[0].start()),
                    )
                )
            elif not boundary_matches and _text_node_matches_step_selector(text_node, step_label):
                candidates.append(
                    (
                        path,
                        text_node,
                        _insert_text_before_index(text, insertion, 0),
                    )
                )
            elif len(boundary_matches) > 1:
                return node, False
        if len(candidates) != 1:
            return node, False
        path, text_node, new_text = candidates[0]
        replacement_node = dc_replace(text_node, text=new_text)
        if not path:
            self._replace_node_in_statute(node, replacement_node)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_before_step_text_rewrite_applied")
            return replacement_node, True
        rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
        self._replace_node_in_statute(node, rebuilt)
        if recovery_rule_ids_out is not None:
            recovery_rule_ids_out.append("uk_replay_before_step_text_rewrite_applied")
        return rebuilt, True

    def _apply_numeric_list_trailing_comma_anchor_on_node_text_only(
        self,
        node: IRNode,
        match: str,
        replacement: str,
        occurrence: int,
        end_occurrence: int,
    ) -> NumericListTrailingCommaApplyResult:
        """Recover a unique numeric list item whose source selector adds a comma."""

        text = node.text or ""
        text_replacement = _numeric_list_trailing_comma_replacement_text(
            text,
            match,
            replacement,
            occurrence,
            end_occurrence,
        )
        if text_replacement is None:
            return NumericListTrailingCommaApplyResult(node=node, applied=False, anchor=None)
        rebuilt = dc_replace(node, text=text_replacement.new_text)
        self._replace_node_in_statute(node, rebuilt)
        return NumericListTrailingCommaApplyResult(
            node=rebuilt,
            applied=True,
            anchor=text_replacement.anchor,
        )

    def _apply_numeric_list_trailing_comma_anchor_on_subtree(
        self,
        node: IRNode,
        match: str,
        replacement: str,
        occurrence: int,
        end_occurrence: int = 0,
    ) -> NumericListTrailingCommaApplyResult:
        """Recover one unique numeric list item across a resolved target subtree."""

        subtree_replacement = _numeric_list_trailing_comma_subtree_replacement(
            node,
            match,
            replacement,
            occurrence,
            end_occurrence,
        )
        if subtree_replacement is None:
            return NumericListTrailingCommaApplyResult(node=node, applied=False, anchor=None)
        text_node = node
        for index in subtree_replacement.path:
            text_node = text_node.children[index]
        rebuilt = self._replace_descendant_at_path(
            node,
            subtree_replacement.path,
            dc_replace(
                text_node,
                text=subtree_replacement.new_text,
            ),
        )
        self._replace_node_in_statute(node, rebuilt)
        return NumericListTrailingCommaApplyResult(
            node=rebuilt,
            applied=True,
            anchor=subtree_replacement.anchor,
        )

    def _apply_text_replace_on_node_text_only(
        self,
        node: IRNode,
        match: str,
        replacement: str,
        occurrence: int,
        end_occurrence: int = 0,
        *,
        allow_punctuation_spacing: bool = False,
        allow_word_punctuation_elision: bool = False,
        recovery_rule_ids_out: list[str] | None = None,
        selection: TextOccurrenceSelection | None = None,
    ) -> tuple[IRNode, bool]:
        """Apply a text patch only to one node's text, never to descendants."""
        occurrence = _uk_apply_occurrence(occurrence, selection)
        text = node.text or ""
        if not text:
            return node, False
        if match.startswith(f"TEXT_AT_END_OF_STEP{US}"):
            return self._apply_at_end_of_step_text_insert_on_subtree(
                node,
                match,
                replacement,
                recovery_rule_ids_out=recovery_rule_ids_out,
            )
        if match.startswith(f"TEXT_BEFORE_STEP{US}"):
            return self._apply_before_step_text_insert_on_subtree(
                node,
                match,
                replacement,
                recovery_rule_ids_out=recovery_rule_ids_out,
            )
        if match.startswith("TEXT_FEE_SUM_"):
            old_fee = match[len("TEXT_FEE_SUM_"):]
            found_matches = []
            if old_fee and old_fee != "ANY":
                pattern = _text_patch_pattern(
                    old_fee,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                found_matches = list(re.finditer(pattern, text, flags=re.I))
            if not found_matches:
                found_matches = list(_UK_FEE_SUM_PATTERN.finditer(text))
            if not found_matches:
                return node, False

            if occurrence == 0:
                new_text = text
                for m in reversed(found_matches):
                    new_text = new_text[:m.start()] + replacement + new_text[m.end():]
                rebuilt = dc_replace(node, text=new_text)
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            elif occurrence == -1:
                m = found_matches[-1]
                rebuilt = dc_replace(node, text=text[:m.start()] + replacement + text[m.end():])
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            else:
                if occurrence <= len(found_matches):
                    m = found_matches[occurrence - 1]
                    rebuilt = dc_replace(node, text=text[:m.start()] + replacement + text[m.end():])
                    self._replace_node_in_statute(node, rebuilt)
                    return rebuilt, True
                return node, False

        if match == "TEXT_UNIQUE_FEE_SUM":
            found_matches = list(_UK_FEE_SUM_PATTERN.finditer(text))
            if len(found_matches) != 1:
                return node, False
            fee_match = found_matches[0]
            rebuilt = dc_replace(
                node,
                text=f"{text[: fee_match.start()]}{replacement}{text[fee_match.end() :]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_unique_fee_sum_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_UNIQUE_LITERAL\x1f"):
            literal = match.split("\x1f", 1)[1].strip()
            if not literal:
                return node, False
            found_matches = list(re.finditer(re.escape(literal), text))
            if len(found_matches) != 1:
                return node, False
            literal_match = found_matches[0]
            rebuilt = dc_replace(
                node,
                text=f"{text[: literal_match.start()]}{replacement}{text[literal_match.end() :]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_unique_literal_text_rewrite_applied")
            return rebuilt, True

        alternate_literals = _alternate_unique_literals(match)
        if alternate_literals:
            found_matches: list[re.Match[str]] = []
            for literal in alternate_literals:
                found_matches.extend(re.finditer(re.escape(literal), text))
            if len(found_matches) != 1:
                return node, False
            literal_match = found_matches[0]
            rebuilt = dc_replace(
                node,
                text=f"{text[: literal_match.start()]}{replacement}{text[literal_match.end() :]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_alternate_unique_literal_text_rewrite_applied"
                )
            return rebuilt, True

        if match == "TEXT_ALL":
            rebuilt = dc_replace(node, text=replacement)
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True
        if match == "TEXT_BEGINNING":
            # ``TEXT_BEGINNING`` is a typed insertion selector emitted by the
            # source parser.  Heading-facet carriers are single nodes, so this
            # branch must live in the node-only lane as well as the subtree
            # lane; otherwise a proven beginning insertion is misclassified as
            # a missing preimage and silently left unapplied.
            joiner = "" if replacement.endswith((" ", "(", "/", "-")) else " "
            rebuilt = dc_replace(node, text=f"{replacement}{joiner}{text}")
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True
        if match == "TEXT_IN_BRACKETS":
            bracket_matches = list(_UK_BRACKETED_TEXT_PATTERN.finditer(text))
            if occurrence > 0:
                if occurrence > len(bracket_matches):
                    return node, False
                bracket_match = bracket_matches[occurrence - 1]
            else:
                if len(bracket_matches) != 1:
                    return node, False
                bracket_match = bracket_matches[0]
            rebuilt = dc_replace(
                node,
                text=f"{text[: bracket_match.start()]}{replacement}{text[bracket_match.end() :]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_words_in_brackets_text_rewrite_applied")
            return rebuilt, True
        if match == "TEXT_AFTER_WORDS_IN_BRACKETS":
            bracket_matches = list(_UK_BRACKETED_TEXT_PATTERN.finditer(text))
            if occurrence > 0:
                if occurrence > len(bracket_matches):
                    return node, False
                bracket_match = bracket_matches[occurrence - 1]
            else:
                if len(bracket_matches) != 1:
                    return node, False
                bracket_match = bracket_matches[0]
            rebuilt = dc_replace(
                node,
                text=f"{text[: bracket_match.end()]}{replacement}{text[bracket_match.end() :]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_after_words_in_brackets_text_rewrite_applied")
            return rebuilt, True
        if match == "TEXT_AT_END_WORDS_IN_PARENTHESES":
            bracket_matches = list(_UK_BRACKETED_TEXT_PATTERN.finditer(text))
            if occurrence > 0:
                if occurrence > len(bracket_matches):
                    return node, False
                bracket_match = bracket_matches[occurrence - 1]
            else:
                if len(bracket_matches) != 1:
                    return node, False
                bracket_match = bracket_matches[0]
            insert_at = bracket_match.end() - 1
            rebuilt = dc_replace(
                node,
                text=f"{text[:insert_at]}{replacement}{text[insert_at:]}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_at_end_words_in_parentheses_text_rewrite_applied"
                )
            return rebuilt, True
        if match.startswith("TEXT_AFTER_EACH_OTHER_OCCURRENCE\x1f"):
            anchor = match.split("\x1f", 1)[1].strip()
            if not anchor:
                return node, False
            matches = list(re.finditer(re.escape(anchor), text))
            if not matches:
                pattern = _text_patch_pattern(
                    anchor,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                matches = list(re.finditer(pattern, text, flags=re.I))
            if len(matches) <= 1:
                return node, False
            new_text = text
            for anchor_match in reversed(matches[1:]):
                joiner = (
                    ""
                    if new_text[: anchor_match.end()].endswith((" ", "\t", "\n", "\r"))
                    or replacement.startswith((" ", ",", ".", ";", ":", ")"))
                    else " "
                )
                new_text = (
                    new_text[: anchor_match.end()]
                    + joiner
                    + replacement
                    + new_text[anchor_match.end() :]
                )
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_each_other_place_after_anchor_insert_applied")
            return rebuilt, True
        if match.startswith("TEXT_EACH_OTHER_OCCURRENCE_AFTER_FIRST_SIBLING\x1f"):
            parts = match.split("\x1f", 2)
            if len(parts) != 3:
                return node, False
            sibling_replacement = parts[1].strip()
            anchor = parts[2].strip()
            if not anchor:
                return node, False
            matches = list(re.finditer(re.escape(anchor), text))
            if not matches:
                pattern = _text_patch_pattern(
                    anchor,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                matches = list(re.finditer(pattern, text, flags=re.I))
            if not matches:
                return node, False
            prefix = text[: matches[0].start()]
            sibling_seen = bool(sibling_replacement and re.search(re.escape(sibling_replacement), prefix, flags=re.I))
            if not sibling_seen and sibling_replacement:
                sibling_pattern = _text_patch_pattern(
                    sibling_replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                sibling_seen = bool(re.search(sibling_pattern, prefix, flags=re.I))
            selected_matches = matches if sibling_seen else matches[1:]
            if not selected_matches:
                return node, False
            new_text = text
            for anchor_match in reversed(selected_matches):
                new_text = (
                    new_text[: anchor_match.start()]
                    + replacement
                    + new_text[anchor_match.end() :]
                )
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_each_other_place_substitution_applied"
                )
            return rebuilt, True
        if match.startswith(f"TEXT_IN_DEFINITION_CHILD_TAIL{US}"):
            selector_parts = _definition_child_tail_after_anchor_selector_parts(match)
            if selector_parts is None:
                return node, False
            new_text, changed, fallback_recovery_rule_ids = _rewrite_definition_child_tail_after_anchor_to_end_text(
                text,
                term=selector_parts.term,
                child_label=selector_parts.child_label,
                anchor=selector_parts.anchor,
                replacement=replacement,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            if not changed:
                return node, False
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.extend(fallback_recovery_rule_ids)
                recovery_rule_ids_out.append(
                    "uk_replay_definition_child_tail_after_anchor_to_end_text_rewrite_applied"
                )
            return rebuilt, True

        after_before_final_selector = selector_from_legacy_original(match)
        if isinstance(after_before_final_selector, AfterAnchorBeforeFinalWordSelector):
            new_text, changed = _rewrite_after_anchor_to_before_final_word_text(
                text,
                anchor=after_before_final_selector.anchor,
                final_word=after_before_final_selector.final_word,
                replacement=replacement,
                occurrence=occurrence,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            if not changed:
                return node, False
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_after_anchor_before_final_word_text_rewrite_applied"
                )
            return rebuilt, True

        after_anchor_selector = selector_from_legacy_original(match)
        if isinstance(after_anchor_selector, AfterAnchorToEndSelector):
            anchor = after_anchor_selector.anchor
            if not anchor:
                return node, False
            ordinal = occurrence if occurrence > 0 else 1
            literal_matches = list(re.finditer(re.escape(anchor), text))
            if len(literal_matches) >= ordinal:
                anchor_match = literal_matches[ordinal - 1]
            else:
                pattern = _text_patch_pattern(
                    anchor,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                matches = list(re.finditer(pattern, text, flags=re.I | re.S))
                if len(matches) < ordinal:
                    return node, False
                anchor_match = matches[ordinal - 1]
            joiner = (
                ""
                if text[: anchor_match.end()].endswith((" ", "\t", "\n", "\r"))
                or replacement.startswith((" ", ",", ".", ";", ":", ")"))
                else " "
            )
            rebuilt = dc_replace(node, text=f"{text[: anchor_match.end()]}{joiner}{replacement}")
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_after_anchor_to_end_text_rewrite_applied")
            return rebuilt, True
        # Typed-selector consumer (first vertical slice): branch on the selector
        # *type* rather than re-sniffing the TEXT_FROM_*_TO_END sentinel shape.
        # selector_from_legacy_original is the single typed boundary; it yields a
        # RangeToEndSelector exactly for the strings this branch used to match.
        range_to_end_selector = selector_from_legacy_original(match)
        if isinstance(range_to_end_selector, RangeToEndSelector):
            start_text = range_to_end_selector.start
            if not start_text:
                return node, False
            ordinal = occurrence if occurrence > 0 else 1
            literal_matches = list(re.finditer(re.escape(start_text), text))
            if len(literal_matches) >= ordinal:
                start_match = literal_matches[ordinal - 1]
            else:
                pattern = _text_patch_pattern(
                    start_text,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                matches = list(re.finditer(pattern, text, flags=re.I | re.S))
                if len(matches) < ordinal:
                    return node, False
                start_match = matches[ordinal - 1]
            rebuilt = dc_replace(node, text=f"{text[: start_match.start()]}{replacement}".strip())
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_node_local_range_to_end_text_rewrite_applied")
            return rebuilt, True
        range_from_to_selector = selector_from_legacy_original(match)
        if isinstance(range_from_to_selector, RangeFromToSelector):
            start_text, end_text = range_from_to_selector.start, range_from_to_selector.end
            if not end_text:
                return node, False
            if start_text:
                start_ordinal = occurrence if occurrence > 0 else 1
                if occurrence > 0:
                    start_matches, used_word_start = _range_anchor_matches(text, start_text)
                else:
                    start_matches = list(re.finditer(re.escape(start_text), text))
                    used_word_start = False
                if len(start_matches) >= start_ordinal:
                    start_match = start_matches[start_ordinal - 1]
                    if used_word_start and recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append("uk_replay_text_range_anchor_word_boundary_normalized")
                else:
                    start_pattern = _text_patch_pattern(
                        start_text,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    start_matches = list(re.finditer(start_pattern, text, flags=re.I | re.S))
                    if len(start_matches) < start_ordinal:
                        return node, False
                    start_match = start_matches[start_ordinal - 1]
                start_start = start_match.start()
                start_end = start_match.end()
            else:
                start_start = 0
                start_end = 0

            end_ordinal = end_occurrence if end_occurrence > 0 else 0
            if end_ordinal:
                end_matches, used_word_end = _range_anchor_matches(text, end_text)
                if len(end_matches) >= end_ordinal:
                    end_match = end_matches[end_ordinal - 1]
                    if end_match.start() < start_end:
                        return node, False
                    end_end = end_match.end()
                    if used_word_end and recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append("uk_replay_text_range_anchor_word_boundary_normalized")
                else:
                    end_pattern = _text_patch_pattern(
                        end_text,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    end_matches = list(re.finditer(end_pattern, text, flags=re.I | re.S))
                    if len(end_matches) < end_ordinal:
                        return node, False
                    end_match = end_matches[end_ordinal - 1]
                    if end_match.start() < start_end:
                        return node, False
                    end_end = end_match.end()
            else:
                end_idx = text.find(end_text, start_end)
                if end_idx == -1:
                    return node, False
                end_end = end_idx + len(end_text)
            rebuilt = dc_replace(node, text=f"{text[:start_start]}{replacement}{text[end_end:]}")
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_node_local_range_text_rewrite_applied")
            return rebuilt, True
        if occurrence == -1:
            pos = text.rfind(match)
            if pos != -1:
                rebuilt = dc_replace(node, text=text[:pos] + replacement + text[pos + len(match) :])
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            pattern = _text_patch_pattern(
                match,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            matches = list(re.finditer(pattern, text, flags=re.I))
            if not matches:
                return node, False
            last = matches[-1]
            rebuilt = dc_replace(node, text=text[: last.start()] + replacement + text[last.end() :])
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True
        if occurrence == 0:
            if match in text:
                rebuilt = dc_replace(node, text=text.replace(match, replacement))
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            pattern = _text_patch_pattern(
                match,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            new_text, count = re.subn(
                pattern,
                _literal_regex_replacement(replacement),
                text,
                flags=re.I,
            )
            if count == 0:
                return node, False
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True
        start = 0
        seen = 0
        while True:
            pos = text.find(match, start)
            if pos == -1:
                break
            seen += 1
            if seen == occurrence:
                rebuilt = dc_replace(node, text=text[:pos] + replacement + text[pos + len(match) :])
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            start = pos + len(match)
        pattern = _text_patch_pattern(
            match,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        for idx, normalized_match in enumerate(re.finditer(pattern, text, flags=re.I), start=1):
            if idx == occurrence:
                rebuilt = dc_replace(
                    node,
                    text=text[: normalized_match.start()] + replacement + text[normalized_match.end() :],
                )
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
        return node, False

    def _apply_text_replace_on_marked_post_child_tail(
        self,
        node: IRNode,
        match: str,
        replacement: str,
        occurrence: int,
        *,
        allow_punctuation_spacing: bool = False,
        allow_word_punctuation_elision: bool = False,
        recovery_rule_ids_out: list[str] | None = None,
    ) -> tuple[IRNode, bool]:
        """Apply a range-to-end rewrite to parser-marked post-child local text."""
        text = node.text or ""
        post_child_tail = str(node.attrs.get("uk_post_child_text_tail") or "")
        range_to_end_selector = selector_from_legacy_original(match)
        if not text or not post_child_tail or not isinstance(range_to_end_selector, RangeToEndSelector):
            return node, False
        start_text = range_to_end_selector.start
        if not start_text:
            return node, False
        tail_start = _find_text_range_start_index(
            post_child_tail,
            start_text,
            occurrence=occurrence,
            allow_punctuation_spacing=allow_punctuation_spacing,
            allow_word_punctuation_elision=allow_word_punctuation_elision,
        )
        if tail_start.start_index == -1:
            return node, False
        tail_offset = text.rfind(post_child_tail)
        if tail_offset == -1:
            return node, False
        if recovery_rule_ids_out is not None and tail_start.recovery_rule_ids:
            recovery_rule_ids_out.extend(tail_start.recovery_rule_ids)
        rewrite_start = tail_offset + tail_start.start_index
        rebuilt = dc_replace(node, text=f"{text[:rewrite_start]}{replacement}".strip())
        self._replace_node_in_statute(node, rebuilt)
        if recovery_rule_ids_out is not None:
            recovery_rule_ids_out.append("uk_replay_node_local_range_to_end_text_rewrite_applied")
        return rebuilt, True

    def _apply_text_append_on_node_text_only(
        self,
        node: IRNode,
        insertion: str,
    ) -> tuple[IRNode, bool]:
        """Append text only to one node's text, never to descendants."""
        text = node.text or ""
        if not insertion:
            return node, False
        joiner = (
            ""
            if not text
            or text.endswith((" ", "\t", "\n", "\r"))
            or insertion.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        rebuilt = dc_replace(node, text=f"{text}{joiner}{insertion}")
        self._replace_node_in_statute(node, rebuilt)
        return rebuilt, True

    def _apply_text_append_on_subtree_text_end(
        self,
        node: IRNode,
        insertion: str,
    ) -> tuple[IRNode, bool]:
        """Append text at the target subtree end without flattening children."""
        if not insertion:
            return node, False
        if node.text or not node.children:
            return self._apply_text_append_on_node_text_only(node, insertion)

        text_nodes = _text_nodes_in_document_order(node)
        if not text_nodes:
            return node, False
        text_path, text_node = text_nodes[-1]
        text = text_node.text or ""
        joiner = (
            ""
            if not text
            or text.endswith((" ", "\t", "\n", "\r"))
            or insertion.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        replacement_node = dc_replace(text_node, text=f"{text}{joiner}{insertion}")
        if not text_path:
            self._replace_node_in_statute(text_node, replacement_node)
            return replacement_node, True
        rebuilt = self._replace_descendant_at_path(node, text_path, replacement_node)
        self._replace_node_in_statute(node, rebuilt)
        return rebuilt, True

    def _apply_text_substitution_on_node(
        self,
        node: IRNode,
        subs: list[dict[str, Any]],
    ) -> tuple[IRNode, tuple[dict[str, Any], ...]]:
        text = node.text or ""
        children = list(node.children)
        observations: list[dict[str, Any]] = []
        for s in subs:
            old, new = s["original"], s["replacement"]
            if old.startswith("FROM_") and "_TO_" in old:
                parts = old.replace("FROM_", "").split("_TO_")
                if len(parts) == 2:
                    start_label, end_label = parts[0].strip("()"), parts[1].strip("()")
                    start_idx = end_idx = -1
                    for i, child in enumerate(children):
                        if _clean_num(child.label or "") == _clean_num(start_label):
                            start_idx = i
                        if _clean_num(child.label or "") == _clean_num(end_label):
                            end_idx = i
                    if start_idx != -1 and end_idx != -1 and start_idx <= end_idx:
                        self._log(
                            f"  EXECUTOR: deleting children from '{start_label}' to '{end_label}' in {node.kind} {node.label}"
                        )
                        removed_labels = tuple(str(child.label or "") for child in children[start_idx : end_idx + 1])
                        for i in range(end_idx, start_idx - 1, -1):
                            children.pop(i)
                        observations.append(
                            {
                                "source_shape": "fragment_substitution_child_range_selector",
                                "start_label": start_label,
                                "end_label": end_label,
                                "removed_labels": removed_labels,
                                "removed_count": len(removed_labels),
                            }
                        )
                continue
            if old in text:
                text = text.replace(old, new)
            else:
                pattern = re.escape(old).replace(r"\ ", r"\s+")
                new_text, count = re.subn(
                    pattern,
                    _literal_regex_replacement(new),
                    text,
                    flags=re.I,
                )
                if count > 0:
                    text = new_text
        rebuilt = dc_replace(node, text=text, children=list(children))
        self._replace_node_in_statute(node, rebuilt)
        return rebuilt, tuple(observations)

    def _apply_unique_text_node_rewrite(
        self,
        node: IRNode,
        text_nodes: list[DocumentTextNode],
        rewrite: Callable[[str], tuple[str, bool]],
    ) -> tuple[IRNode, bool]:
        """Apply a text rewrite to root text or one unique descendant text node."""

        if node.text:
            new_text, changed = rewrite(node.text)
            if changed:
                rebuilt = dc_replace(node, text=new_text)
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True

        candidate_paths: list[TextNodeRewriteCandidate] = []
        for path, text_node in text_nodes:
            if not text_node.text:
                continue
            new_text, changed = rewrite(text_node.text)
            if changed:
                candidate_paths.append((path, text_node, new_text))
        if len(candidate_paths) != 1:
            return node, False
        path, text_node, new_text = candidate_paths[0]
        rebuilt = self._replace_descendant_at_path(
            node,
            path,
            dc_replace(text_node, text=new_text),
        )
        self._replace_node_in_statute(node, rebuilt)
        return rebuilt, True

    def _apply_unique_text_node_rewrite_with_metadata(
        self,
        node: IRNode,
        text_nodes: list[DocumentTextNode],
        rewrite: Callable[[str], tuple[str, bool, Any]],
    ) -> tuple[IRNode, bool, Any]:
        """Apply a unique text rewrite and return the rewrite's metadata."""

        if node.text:
            new_text, changed, metadata = rewrite(node.text)
            if changed:
                rebuilt = dc_replace(node, text=new_text)
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True, metadata

        candidate_paths: list[TextNodeRewriteMetadataCandidate] = []
        for path, text_node in text_nodes:
            if not text_node.text:
                continue
            new_text, changed, metadata = rewrite(text_node.text)
            if changed:
                candidate_paths.append((path, text_node, new_text, metadata))
        if len(candidate_paths) != 1:
            return node, False, None
        path, text_node, new_text, metadata = candidate_paths[0]
        rebuilt = self._replace_descendant_at_path(
            node,
            path,
            dc_replace(text_node, text=new_text),
        )
        self._replace_node_in_statute(node, rebuilt)
        return rebuilt, True, metadata

    def _apply_text_replace_on_subtree(
        self,
        node: IRNode,
        match: str,
        replacement: str,
        occurrence: int,
        end_occurrence: int = 0,
        *,
        allow_punctuation_spacing: bool = False,
        allow_word_punctuation_elision: bool = False,
        allow_flat_definition_entry_parent: bool = False,
        recovery_rule_ids_out: list[str] | None = None,
        selection: TextOccurrenceSelection | None = None,
    ) -> tuple[IRNode, bool]:
        """Walk the subtree rooted at *node*, find *match* in text fields, and substitute.

        ``selection`` overrides the legacy integer. When it is omitted, the
        integer keeps the UK reading (0 each, -1 last once, N 1-based).

        Args:
            node:        Root of the IR subtree to search.
            match:       Exact string to find (case-sensitive first, then whitespace-
                         normalized fallback, consistent with _apply_text_substitution_on_node).
            replacement: String to substitute in place of *match*.
            occurrence:  0 = replace all occurrences across the subtree.
                         N > 0 = replace only the Nth occurrence (1-based, document order).
                         -1 = replace only the last occurrence in document order.

        Returns:
            True if at least one substitution was made; False otherwise.
        """
        occurrence = _uk_apply_occurrence(occurrence, selection)
        text_nodes = _text_nodes_in_document_order(node)
        selector = selector_from_legacy_original(match)

        if isinstance(selector, ScheduleEntryChildParagraphSelector):
            # This selector is deliberately narrower than the generic
            # ``TEXT_PARAGRAPH_n`` family: only source-anchored schedule-entry
            # carriers may be considered, and exactly one live entry must
            # prove the heading and child boundary.
            schedule_entry_nodes = [
                (path, text_node)
                for path, text_node in text_nodes
                if (
                    text_node.kind.value
                    if isinstance(text_node.kind, IRNodeKind)
                    else str(text_node.kind)
                )
                == IRNodeKind.SCHEDULE_ENTRY.value
            ]
            candidates: list[TextNodeRewriteCandidate] = []
            for path, text_node in schedule_entry_nodes:
                new_text, changed = _schedule_entry_child_paragraph_rewrite(
                    text_node.text or "",
                    selector=selector,
                    replacement=replacement,
                )
                if changed:
                    candidates.append((path, text_node, new_text))
            if len(candidates) != 1:
                return node, False
            path, text_node, new_text = candidates[0]
            replacement_node = dc_replace(text_node, text=new_text)
            if not path:
                self._replace_node_in_statute(text_node, replacement_node)
                rebuilt = replacement_node
            else:
                rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
                self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_schedule_entry_child_paragraph_omission_applied"
                )
            return rebuilt, True

        if isinstance(selector, OpeningWordsAfterAnchorSelector):
            result = _rewrite_opening_words_after_anchor(
                node.text or "",
                anchor=selector.anchor,
                replacement=replacement,
                occurrence=occurrence,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            if not result.applied:
                return node, False
            rebuilt = dc_replace(node, text=result.text)
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True

        if match.startswith(f"TEXT_AT_END_OF_STEP{US}"):
            return self._apply_at_end_of_step_text_insert_on_subtree(
                node,
                match,
                replacement,
                recovery_rule_ids_out=recovery_rule_ids_out,
            )
        if match.startswith(f"TEXT_BEFORE_STEP{US}"):
            return self._apply_before_step_text_insert_on_subtree(
                node,
                match,
                replacement,
                recovery_rule_ids_out=recovery_rule_ids_out,
            )

        if match.startswith(_REFERENT_QUALIFIED_SELECTOR_PREFIX):
            parts = match.split(US, 2)
            if len(parts) != 3:
                return node, False
            original = parts[1]
            referent = parts[2]
            made_any = False
            rebuilt = node
            for path, text_node in text_nodes:
                result = _rewrite_referent_qualified_substitution(
                    text_node.text or "",
                    original=original,
                    referent=referent,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if not result.applied:
                    continue
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=result.text),
                )
                made_any = True
            if made_any:
                self._replace_node_in_statute(node, rebuilt)
            return rebuilt, made_any

        if isinstance(selector, NegativeLeftContextExceptChildrenSelector):
            excluded_paths: list[TextNodePath] = []
            for child_chain in selector.excluded_child_paths:
                matching_paths = _collect_descendant_paths_by_kind_label_chain(
                    node,
                    child_chain,
                )
                if len(matching_paths) != 1:
                    return node, False
                excluded_paths.append(matching_paths[0])
            made_any = False
            rebuilt = node
            for path, text_node in text_nodes:
                if any(path[: len(excluded_path)] == excluded_path for excluded_path in excluded_paths):
                    continue
                result = _rewrite_without_left_context_substitution(
                    text_node.text or "",
                    original=selector.original,
                    negative_left_context=selector.negative_left_context,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if not result.applied:
                    continue
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=result.text),
                )
                made_any = True
            if made_any:
                self._replace_node_in_statute(node, rebuilt)
            return rebuilt, made_any

        if match.startswith(_EXCEPT_PHRASE_SELECTOR_PREFIX):
            parts = match.split(US, 2)
            if len(parts) != 3:
                return node, False
            original = parts[1]
            excluded_phrase = parts[2]
            made_any = False
            rebuilt = node
            for path, text_node in text_nodes:
                result = _rewrite_except_phrase_substitution(
                    text_node.text or "",
                    original=original,
                    excluded_phrase=excluded_phrase,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if not result.applied:
                    continue
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=result.text),
                )
                made_any = True
            if made_any:
                self._replace_node_in_statute(node, rebuilt)
            return rebuilt, made_any

        if match.startswith(_EXCEPT_SOURCE_SIBLING_OCCURRENCE_SELECTOR_PREFIX):
            parts = match.split(US, 7)
            if len(parts) != 8:
                return node, False
            (
                _prefix,
                original,
                child_kind,
                child_label,
                excluded_original,
                excluded_occurrence_text,
                _source_sibling_kind,
                _source_sibling_label,
            ) = parts
            if not excluded_occurrence_text.isdigit():
                return node, False
            excluded_path = _find_descendant_path_by_kind_label(
                node,
                kind=child_kind,
                label=child_label,
            )
            if excluded_path is None:
                return node, False
            excluded_span = _excluded_occurrence_span_in_child(
                node,
                child_path=excluded_path,
                excluded_original=excluded_original,
                excluded_occurrence=int(excluded_occurrence_text),
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            if excluded_span is None:
                return node, False
            pattern = _text_patch_pattern(
                original,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            candidates: list[TextNodeRegexMatch] = []
            excluded_text_path, excluded_start, excluded_end = excluded_span
            for path, text_node in text_nodes:
                for candidate_match in re.finditer(pattern, text_node.text or "", flags=re.I):
                    if path == excluded_text_path and not (
                        candidate_match.end() <= excluded_start
                        or candidate_match.start() >= excluded_end
                    ):
                        continue
                    candidates.append((path, text_node, candidate_match))
            if occurrence > 0:
                if occurrence > len(candidates):
                    return node, False
                candidates = [candidates[occurrence - 1]]
            elif occurrence == -1:
                if not candidates:
                    return node, False
                candidates = [candidates[-1]]
            if not candidates:
                return node, False
            rebuilt = node
            by_path: dict[TextNodePath, tuple[IRNode, list[re.Match[str]]]] = {}
            for path, text_node, candidate_match in candidates:
                by_path.setdefault(path, (text_node, []))[1].append(candidate_match)
            for path in sorted(by_path, reverse=True):
                text_node, matches = by_path[path]
                new_text = text_node.text or ""
                for candidate_match in reversed(matches):
                    new_text = (
                        new_text[: candidate_match.start()]
                        + replacement
                        + new_text[candidate_match.end() :]
                    )
                if not path:
                    rebuilt = dc_replace(rebuilt, text=new_text)
                else:
                    rebuilt = self._replace_descendant_at_path(
                        rebuilt,
                        path,
                        dc_replace(text_node, text=new_text),
                    )
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True

        if match.startswith(_EXCEPT_CHILD_SELECTOR_PREFIX):
            parts = match.split(US, 3)
            if len(parts) != 4:
                return node, False
            original, child_kind, child_label = parts[1], parts[2], parts[3]
            excluded_paths = _collect_descendant_paths_by_label_and_kinds(
                node,
                label=child_label,
                allowed_kinds={child_kind},
            )
            if len(excluded_paths) != 1:
                return node, False
            excluded_path = excluded_paths[0]
            made_any = False
            rebuilt = node
            for path, text_node in text_nodes:
                if path[: len(excluded_path)] == excluded_path:
                    continue
                result = _rewrite_literal_substitution(
                    text_node.text or "",
                    original=original,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if not result.applied:
                    continue
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=result.text),
                )
                made_any = True
            if made_any:
                self._replace_node_in_statute(node, rebuilt)
            return rebuilt, made_any

        if match.startswith("TEXT_AMENDMENT_PROGRAM_INSERTED_PARENT_"):
            program_match = _UK_AMENDMENT_PROGRAM_INSERTED_PARENT_PATTERN.fullmatch(match)
            if program_match is None or not replacement:
                return node, False
            candidate_replacements: list[TextNodeRewriteCandidate] = []
            for path, text_node in text_nodes:
                new_text = _uk_apply_amendment_program_inserted_parent_child_insert(
                    text_node.text or "",
                    inserted_parent_label=program_match.group(1),
                    direction=program_match.group(2).lower(),
                    anchor_label=program_match.group(3),
                    replacement=replacement,
                )
                if new_text is not None:
                    candidate_replacements.append((path, text_node, new_text))
            if len(candidate_replacements) != 1:
                return node, False
            path, text_node, new_text = candidate_replacements[0]
            rebuilt = self._replace_descendant_at_path(
                node,
                path,
                dc_replace(text_node, text=new_text),
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_amendment_program_inserted_parent_child_insert_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_FEE_SUM_"):
            old_fee = match[len("TEXT_FEE_SUM_"):]
            all_matches = []
            for path, tn in text_nodes:
                text = tn.text or ""
                found_matches = []
                if old_fee and old_fee != "ANY":
                    pattern = _text_patch_pattern(
                        old_fee,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    found_matches = list(re.finditer(pattern, text, flags=re.I))
                if not found_matches:
                    found_matches = list(_UK_FEE_SUM_PATTERN.finditer(text))
                for m in found_matches:
                    all_matches.append((path, tn, m))

            if not all_matches:
                return node, False

            if occurrence == 0:
                from collections import defaultdict
                by_path = defaultdict(list)
                for path, tn, m in all_matches:
                    by_path[path].append((tn, m))
                rebuilt = node
                for path, matches_in_node in by_path.items():
                    tn = matches_in_node[0][0]
                    new_text = tn.text
                    sorted_matches = sorted(matches_in_node, key=lambda x: x[1].start(), reverse=True)
                    for _, m in sorted_matches:
                        new_text = new_text[:m.start()] + replacement + new_text[m.end():]
                    rebuilt = self._replace_descendant_at_path(
                        rebuilt,
                        path,
                        dc_replace(tn, text=new_text),
                    )
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            elif occurrence == -1:
                path, tn, m = all_matches[-1]
                rebuilt = self._replace_descendant_at_path(
                    node,
                    path,
                    dc_replace(tn, text=tn.text[:m.start()] + replacement + tn.text[m.end():]),
                )
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            else:
                if occurrence <= len(all_matches):
                    path, tn, m = all_matches[occurrence - 1]
                    rebuilt = self._replace_descendant_at_path(
                        node,
                        path,
                        dc_replace(tn, text=tn.text[:m.start()] + replacement + tn.text[m.end():]),
                    )
                    self._replace_node_in_statute(node, rebuilt)
                    return rebuilt, True
                return node, False

        if match == "TEXT_UNIQUE_FEE_SUM":
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for fee_match in _UK_FEE_SUM_PATTERN.finditer(text_node.text or ""):
                    all_matches.append((path, text_node, fee_match))
            if len(all_matches) != 1:
                return node, False
            path, text_node, fee_match = all_matches[0]
            old_text = text_node.text or ""
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[: fee_match.start()]}{replacement}{old_text[fee_match.end() :]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_unique_fee_sum_text_rewrite_applied")
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_unique_fee_sum_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_UNIQUE_LITERAL\x1f"):
            literal = match.split("\x1f", 1)[1].strip()
            if not literal:
                return node, False
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for literal_match in re.finditer(re.escape(literal), text_node.text or ""):
                    all_matches.append((path, text_node, literal_match))
            if len(all_matches) != 1:
                return node, False
            path, text_node, literal_match = all_matches[0]
            old_text = text_node.text or ""
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[: literal_match.start()]}{replacement}{old_text[literal_match.end() :]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_unique_literal_text_rewrite_applied")
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_unique_literal_text_rewrite_applied")
            return rebuilt, True

        alternate_literals = _alternate_unique_literals(match)
        if alternate_literals:
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for literal in alternate_literals:
                    for literal_match in re.finditer(
                        re.escape(literal),
                        text_node.text or "",
                    ):
                        all_matches.append((path, text_node, literal_match))
            if len(all_matches) != 1:
                return node, False
            path, text_node, literal_match = all_matches[0]
            old_text = text_node.text or ""
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[: literal_match.start()]}{replacement}{old_text[literal_match.end() :]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_alternate_unique_literal_text_rewrite_applied"
                    )
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_alternate_unique_literal_text_rewrite_applied"
                )
            return rebuilt, True

        if match == "TEXT_IN_BRACKETS":
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for bracket_match in _UK_BRACKETED_TEXT_PATTERN.finditer(text_node.text or ""):
                    all_matches.append((path, text_node, bracket_match))
            if occurrence > 0:
                if occurrence > len(all_matches):
                    return node, False
                path, text_node, bracket_match = all_matches[occurrence - 1]
            else:
                if len(all_matches) != 1:
                    return node, False
                path, text_node, bracket_match = all_matches[0]
            old_text = text_node.text or ""
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[: bracket_match.start()]}{replacement}{old_text[bracket_match.end() :]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_words_in_brackets_text_rewrite_applied")
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_words_in_brackets_text_rewrite_applied")
            return rebuilt, True
        if match == "TEXT_AFTER_WORDS_IN_BRACKETS":
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for bracket_match in _UK_BRACKETED_TEXT_PATTERN.finditer(text_node.text or ""):
                    all_matches.append((path, text_node, bracket_match))
            if occurrence > 0:
                if occurrence > len(all_matches):
                    return node, False
                path, text_node, bracket_match = all_matches[occurrence - 1]
            else:
                if len(all_matches) != 1:
                    return node, False
                path, text_node, bracket_match = all_matches[0]
            old_text = text_node.text or ""
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[: bracket_match.end()]}{replacement}{old_text[bracket_match.end() :]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_after_words_in_brackets_text_rewrite_applied")
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_after_words_in_brackets_text_rewrite_applied")
            return rebuilt, True
        if match == "TEXT_AT_END_WORDS_IN_PARENTHESES":
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                for bracket_match in _UK_BRACKETED_TEXT_PATTERN.finditer(text_node.text or ""):
                    all_matches.append((path, text_node, bracket_match))
            if occurrence > 0:
                if occurrence > len(all_matches):
                    return node, False
                path, text_node, bracket_match = all_matches[occurrence - 1]
            else:
                if len(all_matches) != 1:
                    return node, False
                path, text_node, bracket_match = all_matches[0]
            old_text = text_node.text or ""
            insert_at = bracket_match.end() - 1
            replacement_node = dc_replace(
                text_node,
                text=f"{old_text[:insert_at]}{replacement}{old_text[insert_at:]}",
            )
            if not path:
                self._replace_node_in_statute(node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_at_end_words_in_parentheses_text_rewrite_applied"
                    )
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_at_end_words_in_parentheses_text_rewrite_applied"
                )
            return rebuilt, True
        if match.startswith("TEXT_AFTER_EACH_OTHER_OCCURRENCE\x1f"):
            anchor = match.split("\x1f", 1)[1].strip()
            if not anchor:
                return node, False
            all_matches: list[TextNodeRegexMatch] = []
            for path, text_node in text_nodes:
                text = text_node.text or ""
                node_matches = list(re.finditer(re.escape(anchor), text))
                if not node_matches:
                    pattern = _text_patch_pattern(
                        anchor,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    node_matches = list(re.finditer(pattern, text, flags=re.I))
                for anchor_match in node_matches:
                    all_matches.append((path, text_node, anchor_match))
            if len(all_matches) <= 1:
                return node, False
            rebuilt = node
            by_path: TextNodeRegexMatchesByPath = {}
            for path, text_node, anchor_match in all_matches[1:]:
                existing = by_path.get(path)
                if existing is None:
                    by_path[path] = (text_node, [anchor_match])
                else:
                    existing[1].append(anchor_match)
            for path, (text_node, path_matches) in by_path.items():
                new_text = text_node.text or ""
                for anchor_match in reversed(path_matches):
                    joiner = (
                        ""
                        if new_text[: anchor_match.end()].endswith((" ", "\t", "\n", "\r"))
                        or replacement.startswith((" ", ",", ".", ";", ":", ")"))
                        else " "
                    )
                    new_text = (
                        new_text[: anchor_match.end()]
                        + joiner
                        + replacement
                        + new_text[anchor_match.end() :]
                    )
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=new_text),
                )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_each_other_place_after_anchor_insert_applied")
            return rebuilt, True
        if match.startswith("TEXT_EACH_OTHER_OCCURRENCE_AFTER_FIRST_SIBLING\x1f"):
            parts = match.split("\x1f", 2)
            if len(parts) != 3:
                return node, False
            sibling_replacement = parts[1].strip()
            anchor = parts[2].strip()
            if not anchor:
                return node, False
            all_matches: list[TextNodeRegexMatch] = []
            prefix_parts: list[str] = []
            prefix_before_first_match = ""
            for path, text_node in text_nodes:
                text = text_node.text or ""
                node_matches = list(re.finditer(re.escape(anchor), text))
                if not node_matches:
                    pattern = _text_patch_pattern(
                        anchor,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    node_matches = list(re.finditer(pattern, text, flags=re.I))
                if node_matches and not all_matches:
                    prefix_before_first_match = " ".join(
                        part for part in (*prefix_parts, text[: node_matches[0].start()]) if part
                    )
                for anchor_match in node_matches:
                    all_matches.append((path, text_node, anchor_match))
                if not all_matches:
                    prefix_parts.append(text)
            if not all_matches:
                return node, False
            sibling_seen = bool(
                sibling_replacement
                and re.search(re.escape(sibling_replacement), prefix_before_first_match, flags=re.I)
            )
            if not sibling_seen and sibling_replacement:
                sibling_pattern = _text_patch_pattern(
                    sibling_replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                sibling_seen = bool(re.search(sibling_pattern, prefix_before_first_match, flags=re.I))
            selected_matches = all_matches if sibling_seen else all_matches[1:]
            if not selected_matches:
                return node, False
            rebuilt = node
            by_path: TextNodeRegexMatchesByPath = {}
            for path, text_node, anchor_match in selected_matches:
                existing = by_path.get(path)
                if existing is None:
                    by_path[path] = (text_node, [anchor_match])
                else:
                    existing[1].append(anchor_match)
            for path, (text_node, path_matches) in by_path.items():
                new_text = text_node.text or ""
                for anchor_match in reversed(path_matches):
                    new_text = (
                        new_text[: anchor_match.start()]
                        + replacement
                        + new_text[anchor_match.end() :]
                    )
                rebuilt = self._replace_descendant_at_path(
                    rebuilt,
                    path,
                    dc_replace(text_node, text=new_text),
                )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_each_other_place_substitution_applied"
                )
            return rebuilt, True

        if match == "TEXT_OPENING_WORDS":
            if not node.text:
                return node, False
            rebuilt = dc_replace(node, text=replacement)
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True

        if match == "TEXT_BEGINNING":
            if not node.text:
                return node, False
            joiner = "" if replacement.endswith((" ", "(", "/", "-")) else " "
            rebuilt = dc_replace(node, text=f"{replacement}{joiner}{node.text}")
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True

        from_child_end_selector = selector_from_legacy_original(match)
        if isinstance(from_child_end_selector, FromChildEndSelector):
            child_kind = from_child_end_selector.child_kind
            child_label = from_child_end_selector.child_label
            start_text = from_child_end_selector.start.strip()
            if not child_kind or not child_label or not start_text:
                return node, False
            direct_child_matches = [
                (index, child)
                for index, child in enumerate(node.children)
                if (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind))
                == child_kind
                and _clean_num(child.label or "") == _clean_num(child_label)
            ]
            if len(direct_child_matches) != 1:
                return node, False
            child_index, _child = direct_child_matches[0]
            text = node.text or ""
            if not text:
                return node, False
            ordinal = occurrence if occurrence > 0 else 1
            literal_matches = list(re.finditer(re.escape(start_text), text))
            if len(literal_matches) >= ordinal:
                start_match = literal_matches[ordinal - 1]
            else:
                pattern = _text_patch_pattern(
                    start_text,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                matches = list(re.finditer(pattern, text, flags=re.I | re.S))
                if len(matches) < ordinal:
                    return node, False
                start_match = matches[ordinal - 1]
            separators = list(re.finditer(r"[—–-]", text[start_match.end() :]))
            if not separators:
                return node, False
            separator = separators[-1]
            tail_start = start_match.end() + separator.end()
            prefix = text[: start_match.start()].rstrip()
            tail = text[tail_start:].strip()
            replacement_text = replacement.strip()
            if not replacement_text:
                new_text = f"{prefix} {tail}".strip()
            else:
                joiner_before = "" if not prefix or replacement_text.startswith((" ", ",", ".", ";", ":", ")")) else " "
                joiner_after = "" if not tail or replacement_text.endswith((" ", "(", "/", "-")) else " "
                new_text = f"{prefix}{joiner_before}{replacement_text}{joiner_after}{tail}".strip()
            rebuilt = dc_replace(
                node,
                text=" ".join(new_text.split()).strip(),
                children=tuple(node.children[child_index + 1 :]),
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_labeled_child_end_range_applied")
            return rebuilt, True

        if match.startswith("TEXT_BEFORE_CHILD_"):
            child_match = re.fullmatch(
                r"TEXT_BEFORE_CHILD_([A-Za-z]+)_([0-9A-Za-z]+)",
                match,
            )
            if child_match is None:
                return node, False
            child_kind = child_match.group(1)
            child_label = child_match.group(2)
            if not node.text:
                return node, False

            direct_child_matches = [
                child
                for child in node.children
                if (
                    (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind))
                    == child_kind
                    and _clean_num(child.label or "") == _clean_num(child_label)
                )
                or (
                    child_kind == "type"
                    and (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind))
                    == IRNodeKind.SCHEDULE_ENTRY.value
                    and _text_node_matches_type_selector(child, _clean_num(child_label))
                )
            ]
            if len(direct_child_matches) != 1:
                return node, False
            rebuilt = dc_replace(node, text=replacement)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_source_carried_before_child_text_rewrite_applied")
            return rebuilt, True

        if match == "TEXT_AFTER_AMENDMENT_INSERT_TO_END":
            text = node.text or ""
            insert_matches = list(re.finditer(r"\binsert\s*[—–-]", text, flags=re.I))
            if not insert_matches or not replacement:
                return node, False
            insert_match = insert_matches[-1]
            rebuilt = dc_replace(
                node,
                text=f"{text[: insert_match.end()].rstrip()} {replacement.strip()}",
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_amendment_insert_tail_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_AMENDMENT_PROGRAM_INSERTED_PARENT_"):
            program_match = _UK_AMENDMENT_PROGRAM_INSERTED_PARENT_PATTERN.fullmatch(match)
            if program_match is None or not replacement:
                return node, False
            text = node.text or ""
            new_text = _uk_apply_amendment_program_inserted_parent_child_insert(
                text,
                inserted_parent_label=program_match.group(1),
                direction=program_match.group(2).lower(),
                anchor_label=program_match.group(3),
                replacement=replacement,
            )
            if new_text is None:
                return node, False
            rebuilt = dc_replace(node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_amendment_program_inserted_parent_child_insert_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_IN_CHILDREN_"):
            child_match = re.fullmatch(
                rf"TEXT_IN_CHILDREN_([A-Za-z]+)_([0-9A-Za-z_]+){re.escape(US)}(.+)",
                match,
                flags=re.S,
            )
            if child_match is None:
                return node, False
            child_kind = child_match.group(1)
            child_labels = tuple(label for label in child_match.group(2).split("_") if label)
            original = child_match.group(3).strip()
            if not child_labels or not original:
                return node, False
            direct_matches: dict[str, DirectChildTextRewriteMatch] = {}
            for index, child in enumerate(node.children):
                kind_value = child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind)
                label_key = _clean_num(child.label or "")
                if kind_value == child_kind and label_key in child_labels and label_key not in direct_matches:
                    direct_matches[label_key] = DirectChildTextRewriteMatch(index, child)
                elif kind_value == child_kind and label_key in child_labels:
                    return node, False
            if set(direct_matches) != set(child_labels):
                return node, False

            new_children = list(node.children)
            for label in child_labels:
                direct_match = direct_matches[label]
                if replacement:
                    new_text, changed = _replace_source_carried_child_text(
                        direct_match.child.text or "",
                        original=original,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                else:
                    new_text, changed = _delete_source_carried_child_text(
                        direct_match.child.text or "",
                        original=original,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                if not changed:
                    return node, False
                new_children[direct_match.index] = dc_replace(direct_match.child, text=new_text)
            rebuilt = dc_replace(node, children=new_children)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_source_carried_multi_child_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_PROVISO_CHILD_"):
            child_label = match[len("TEXT_PROVISO_CHILD_") :].strip()
            structured_child_matches = [
                ( (index,), child )
                for index, child in enumerate(node.children)
                if _clean_num(child.label or "") == _clean_num(child_label)
                and (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind)) in ("subparagraph", "paragraph")
            ]
            if len(structured_child_matches) == 1:
                child_path, child_node = structured_child_matches[0]
                if replacement:
                    rebuilt_child = dc_replace(child_node, text=replacement.strip())
                    rebuilt = self._replace_descendant_at_path(node, child_path, rebuilt_child)
                    self._replace_node_in_statute(node, rebuilt)
                    if recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append(
                            "uk_replay_proviso_child_structured_text_rewrite_applied"
                        )
                    return rebuilt, True

        if match.startswith("TEXT_REPLACE_CHILDREN_"):
            parts = match[len("TEXT_REPLACE_CHILDREN_") :].split("_")
            if len(parts) >= 3:
                child_kind = parts[0].lower()
                labels_to_remove = set(parts[1:])
                matching_children = [
                    (index, child)
                    for index, child in enumerate(node.children)
                    if (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind)) == child_kind
                    and _clean_num(child.label or "") in labels_to_remove
                ]
                if len(matching_children) == len(labels_to_remove):
                    indices_to_remove = {idx for idx, _ in matching_children}
                    new_children = [
                        child for idx, child in enumerate(node.children)
                        if idx not in indices_to_remove
                    ]
                    current_text = node.text or ""
                    if replacement.strip().startswith(",") or replacement.strip().startswith(";"):
                        current_text = current_text.rstrip("—: ")
                    new_text = f"{current_text} {replacement.strip()}".strip()
                    rebuilt = dc_replace(node, text=new_text, children=tuple(new_children))
                    self._replace_node_in_statute(node, rebuilt)
                    if recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append(
                            "uk_replay_children_range_replaced_with_text_applied"
                        )
                    return rebuilt, True

        if match.startswith("TEXT_AFTER_CHILD_TAIL_"):
            child_match = re.fullmatch(
                r"TEXT_AFTER_CHILD_TAIL_([A-Za-z]+)_([0-9A-Za-z]+)",
                match,
            )
            if child_match is None:
                return node, False
            child_kind = child_match.group(1)
            child_label = child_match.group(2)
            direct_child_matches = [
                (index, child)
                for index, child in enumerate(node.children)
                if (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind))
                == child_kind
                and _clean_num(child.label or "") == _clean_num(child_label)
            ]
            if len(direct_child_matches) != 1:
                return node, False
            child_index, _ = direct_child_matches[0]
            if child_index != len(node.children) - 1:
                return node, False
            text = node.text or ""
            if not text:
                return node, False
            separator_matches = list(re.finditer(r"[—–-]", text))
            if not separator_matches:
                return node, False
            separator = separator_matches[-1]
            tail = text[separator.end() :].strip()
            replacement_text = str(replacement or "").strip()
            if not tail:
                return node, False
            if not replacement_text and not re.match(r"(?:,?\s*)?(?:and|or)\b|[“\"'‘]", tail, flags=re.I):
                return node, False
            if replacement_text:
                joiner = "" if replacement_text.startswith((" ", ",", ".", ";", ":", ")")) else " "
                rebuilt_text = f"{text[: separator.end()].rstrip()}{joiner}{replacement_text}".rstrip()
            else:
                rebuilt_text = text[: separator.end()].rstrip()
            rebuilt = dc_replace(node, text=rebuilt_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_source_carried_child_tail_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_AFTER_CHILD_LIST_TAIL_"):
            child_match = re.fullmatch(
                r"TEXT_AFTER_CHILD_LIST_TAIL_([A-Za-z]+)",
                match,
            )
            if child_match is None:
                return node, False
            child_kind = child_match.group(1)
            direct_child_matches = [
                (index, child)
                for index, child in enumerate(node.children)
                if (child.kind.value if isinstance(child.kind, IRNodeKind) else str(child.kind))
                == child_kind
            ]
            if len(direct_child_matches) < 2:
                return node, False
            child_index, _ = direct_child_matches[-1]
            if child_index != len(node.children) - 1:
                return node, False
            text = node.text or ""
            if not text:
                return node, False
            separator_matches = list(re.finditer(r"[—–]", text))
            if not separator_matches:
                return node, False
            separator = separator_matches[-1]
            tail = text[separator.end() :].strip()
            if not tail:
                return node, False
            rebuilt = dc_replace(node, text=text[: separator.end()].rstrip())
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_source_carried_child_list_tail_text_rewrite_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_AFTER_CHILD_"):
            child_match = re.fullmatch(
                r"TEXT_AFTER_CHILD_([A-Za-z]+)_([0-9A-Za-z]+)",
                match,
            )
            if child_match is None:
                return node, False
            child_kind = child_match.group(1)
            child_label = child_match.group(2)
            anchor_paths = _collect_descendant_paths_by_label_and_kinds(
                node,
                label=child_label,
                allowed_kinds={child_kind},
            )
            if len(anchor_paths) != 1:
                return node, False
            anchor_path = anchor_paths[0]
            target_node = _node_at_path(node, anchor_path)
            joiner = "" if replacement.startswith((" ", ",", ".", ";", ":", ")")) else " "
            new_text = f"{(target_node.text or '').rstrip()}{joiner}{replacement}".rstrip()
            rebuilt = self._replace_descendant_at_path(
                node,
                anchor_path,
                dc_replace(target_node, text=new_text),
            )
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_source_carried_after_child_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_BEFORE_DEFINITION_"):
            term = match[len("TEXT_BEFORE_DEFINITION_") :].strip()
            if not term:
                return node, False
            # The ordinary selector target must be a flat text carrier.  The
            # only parent recovery admitted here is the executor's typed
            # ``schedule_entry``-to-explicit-schedule fallback; it proves the
            # logical entry and requires this opt-in bit, so a generic parent
            # target cannot widen into a child mutation.
            if node.children and not allow_flat_definition_entry_parent:
                return node, False
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _insert_before_definition_text(
                    text,
                    term=term,
                    replacement=replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_before_definition_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_IN_DEFINITION_") and not match.startswith("TEXT_IN_DEFINITION_CHILD_"):
            parts = match[len("TEXT_IN_DEFINITION_") :].split(US)
            if len(parts) == 2 and parts[1] == "AT_END":
                term = parts[0].strip()
                if not term:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _insert_at_end_of_definition_text(
                        text,
                        term=term,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_in_definition_at_end_text_rewrite_applied")
                return rebuilt, True

            if len(parts) == 3 and parts[1] == "FINAL_PUNCT":
                term = parts[0].strip()
                original_punctuation = parts[2].strip()
                if not term or not original_punctuation:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _replace_definition_final_punctuation_text(
                        text,
                        term=term,
                        original_punctuation=original_punctuation,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_final_punctuation_text_rewrite_applied"
                    )
                return rebuilt, True

            if len(parts) == 3 and parts[1] == "DELETE":
                term = parts[0].strip()
                anchor = parts[2].strip()
                if not term or not anchor:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _rewrite_anchor_in_definition_entry_text(
                        text,
                        term=term,
                        anchor=anchor,
                        replacement="",
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_quoted_word_delete_applied"
                    )
                return rebuilt, True

            if len(parts) == 3 and parts[1] == "REPLACE":
                term = parts[0].strip()
                anchor = parts[2].strip()
                if not term or not anchor or not replacement:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _rewrite_anchor_in_definition_entry_text(
                        text,
                        term=term,
                        anchor=anchor,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_anchor_text_rewrite_applied"
                    )
                return rebuilt, True

            if len(parts) == 3 and parts[1] == "BEFORE":
                term = parts[0].strip()
                anchor = parts[2].strip()
                if not term or not anchor:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _insert_before_anchor_in_definition_entry_text(
                        text,
                        term=term,
                        anchor=anchor,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        UK_REPLAY_IN_DEFINITION_BEFORE_ANCHOR_TEXT_REWRITE_RULE_ID
                    )
                return rebuilt, True

            if len(parts) == 4 and parts[1] == "FROM" and parts[3] == "TO_END":
                term = parts[0].strip()
                start_anchor = parts[2].strip()
                if not term or not start_anchor:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _rewrite_definition_range_to_end_text(
                        text,
                        term=term,
                        start_anchor=start_anchor,
                        replacement=replacement,
                        occurrence=occurrence,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_range_to_end_text_rewrite_applied"
                    )
                return rebuilt, True

            if len(parts) == 5 and parts[1] == "FROM" and parts[3] == "TO":
                term = parts[0].strip()
                start_anchor = parts[2].strip()
                end_anchor = parts[4].strip()
                if not term or not start_anchor or not end_anchor:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _rewrite_definition_range_text(
                        text,
                        term=term,
                        start_anchor=start_anchor,
                        end_anchor=end_anchor,
                        replacement=replacement,
                        occurrence=occurrence,
                        end_occurrence=end_occurrence,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_range_text_rewrite_applied"
                    )
                return rebuilt, True

            if len(parts) == 3 and parts[1] == "AFTER_EACH":
                term = parts[0].strip()
                anchor = parts[2].strip()
                if not term or not anchor:
                    return node, False

                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _rewrite_each_anchor_in_definition_entry_text(
                        text,
                        term=term,
                        anchor=anchor,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_after_each_text_rewrite_applied"
                    )
                return rebuilt, True

            if len(parts) != 3 or parts[1] != "AFTER":
                return node, False
            term = parts[0].strip()
            anchor = parts[2].strip()
            if not term or not anchor:
                return node, False

            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _rewrite_anchor_in_definition_entry_text(
                    text,
                    term=term,
                    anchor=anchor,
                    replacement=replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_in_definition_after_anchor_text_rewrite_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_DEFINITION_CHILD_"):
            child_selector = match[len("TEXT_DEFINITION_CHILD_") :]
            child_parts = child_selector.split(US)
            if len(child_parts) == 4 and child_parts[2] == "BEFORE_FINAL":
                kind_and_term, deleted_label, _, connector = child_parts
                child_match = re.fullmatch(r"([A-Z]+)_(.+)", kind_and_term)
                if child_match is None:
                    return node, False
                child_kind = child_match.group(1).lower()
                term = child_match.group(2).strip()
                deleted_label = deleted_label.strip()
                connector = connector.strip().lower()
                if (
                    child_kind != "paragraph"
                    or not term
                    or not deleted_label
                    or connector not in {"and", "or"}
                ):
                    return node, False
                structured_child_matches = _definition_child_nodes(
                    node,
                    term=term,
                    child_label=deleted_label,
                )
                if len(structured_child_matches) != 1:
                    return node, False
                child_path, _ = structured_child_matches[0]
                if not child_path or child_path[-1] <= 0:
                    return node, False
                parent_path = child_path[:-1]
                child_index = child_path[-1]
                parent_node = _node_at_path(node, parent_path)
                preceding_child = parent_node.children[child_index - 1]
                preceding_term = _normalize_text(
                    str(preceding_child.attrs.get("definition_term") or "")
                )
                preceding_label = str(
                    preceding_child.attrs.get("definition_child_label") or ""
                ).strip()
                if (
                    preceding_child.kind not in {IRNodeKind.ITEM, IRNodeKind.PARAGRAPH}
                    or not preceding_label
                    or preceding_term != _normalize_text(term)
                ):
                    return node, False
                new_text, changed = _remove_final_definition_child_connector(
                    preceding_child.text or "",
                    connector,
                )
                if not changed:
                    return node, False
                rebuilt_preceding = dc_replace(preceding_child, text=new_text)
                new_children = list(parent_node.children)
                new_children[child_index - 1] = rebuilt_preceding
                rebuilt_parent = dc_replace(parent_node, children=new_children)
                rebuilt = (
                    rebuilt_parent
                    if not parent_path
                    else self._replace_descendant_at_path(node, parent_path, rebuilt_parent)
                )
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_definition_child_preceding_connector_rewrite_applied"
                    )
                return rebuilt, True
            if len(child_parts) != 2:
                return node, False
            kind_and_term, child_label = child_parts
            child_match = re.fullmatch(r"([A-Z]+)_(.+)", kind_and_term)
            if child_match is None:
                return node, False
            child_kind = child_match.group(1).lower()
            term = child_match.group(2).strip()
            child_label = child_label.strip()
            if child_kind != "paragraph" or not term or not child_label:
                return node, False

            structured_child_matches = _definition_child_nodes(
                node,
                term=term,
                child_label=child_label,
            )
            if len(structured_child_matches) == 1:
                child_path, child_node = structured_child_matches[0]

                if replacement:
                    rebuilt_child = dc_replace(child_node, text=replacement.strip())
                    rebuilt = self._replace_descendant_at_path(node, child_path, rebuilt_child)
                    self._replace_node_in_statute(node, rebuilt)
                    if recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append(
                            "uk_replay_definition_child_structured_text_rewrite_applied"
                        )
                    return rebuilt, True
                parent_path = child_path[:-1]
                child_index = child_path[-1]
                parent_node = _node_at_path(node, parent_path)
                new_children = list(parent_node.children)
                new_children.pop(child_index)
                rebuilt_parent = dc_replace(parent_node, children=new_children)
                rebuilt = (
                    rebuilt_parent
                    if not parent_path
                    else self._replace_descendant_at_path(node, parent_path, rebuilt_parent)
                )
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_definition_child_structured_text_rewrite_applied"
                    )
                return rebuilt, True

            # A schedule target may contain many flattened definition text
            # nodes.  Search them only through the source-named term and
            # ordinal boundary, then require exactly one changed candidate;
            # the old ``len(text_nodes) == 1`` shortcut incorrectly rejected
            # a valid flat definition child whenever sibling definitions were
            # present in the same schedule.
            candidate_rewrites: list[TextNodeRewriteCandidate] = []
            for text_path, text_node in text_nodes:
                if not text_node.text:
                    continue
                new_text, changed = _rewrite_flat_definition_child_ordinal_text(
                    text_node.text,
                    term=term,
                    child_label=child_label,
                    replacement=replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if changed:
                    candidate_rewrites.append((text_path, text_node, new_text))
            if len(candidate_rewrites) != 1:
                return node, False
            text_path, text_node, new_text = candidate_rewrites[0]
            replacement_node = dc_replace(text_node, text=new_text)
            if not text_path:
                self._replace_node_in_statute(text_node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_definition_child_flat_ordinal_text_rewrite_applied"
                    )
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, text_path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_definition_child_flat_ordinal_text_rewrite_applied"
                )
            return rebuilt, True

        if match.startswith(f"TEXT_IN_DEFINITION_CHILD_TAIL{US}"):
            selector_parts = _definition_child_tail_after_anchor_selector_parts(match)
            if selector_parts is None:
                return node, False

            # Enacted UK definition lists keep the ordered-list children as
            # typed nodes and carry the continuation after that list on the
            # definition-item parent.  Consume that source-marked carrier
            # before the legacy flat-text resolver; scanning the flattened
            # subtree would lose the child ownership and either miss the tail
            # or broaden the rewrite to an unrelated definition.
            structured_child_matches = _definition_child_nodes(
                node,
                term=selector_parts.term,
                child_label=selector_parts.child_label,
            )
            if len(structured_child_matches) == 1:
                child_path, _child_node = structured_child_matches[0]
                parent_path = child_path[:-1]
                parent_node = _node_at_path(node, parent_path)
                child_index = child_path[-1]
                if child_index == len(parent_node.children) - 1:
                    post_child_tail = str(parent_node.attrs.get("uk_post_child_text_tail") or "")
                    if post_child_tail:
                        tail_result = _rewrite_marked_definition_post_child_tail_after_anchor(
                            post_child_tail,
                            anchor=selector_parts.anchor,
                            replacement=replacement,
                            allow_punctuation_spacing=allow_punctuation_spacing,
                            allow_word_punctuation_elision=allow_word_punctuation_elision,
                        )
                        if tail_result.applied:
                            text = parent_node.text or ""
                            tail_offset = text.rfind(post_child_tail)
                            if tail_offset == -1:
                                return node, False
                            attrs = dict(parent_node.attrs)
                            attrs["uk_post_child_text_tail"] = tail_result.text
                            rebuilt_parent = dc_replace(
                                parent_node,
                                text=f"{text[:tail_offset]}{tail_result.text}".strip(),
                                attrs=attrs,
                            )
                            rebuilt = self._replace_descendant_at_path(
                                node,
                                parent_path,
                                rebuilt_parent,
                            )
                            self._replace_node_in_statute(node, rebuilt)
                            if recovery_rule_ids_out is not None:
                                recovery_rule_ids_out.append(
                                    "uk_replay_definition_child_structured_post_child_tail_rewrite_applied"
                                )
                            return rebuilt, True

            rebuilt, applied, fallback_recovery_rule_ids = self._apply_unique_text_node_rewrite_with_metadata(
                node,
                text_nodes,
                lambda text: _rewrite_definition_child_tail_after_anchor_to_end_text(
                    text,
                    term=selector_parts.term,
                    child_label=selector_parts.child_label,
                    anchor=selector_parts.anchor,
                    replacement=replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.extend(fallback_recovery_rule_ids or ())
                recovery_rule_ids_out.append(
                    "uk_replay_definition_child_tail_after_anchor_to_end_text_rewrite_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_IN_DEFINITION_CHILD_"):
            child_selector = match[len("TEXT_IN_DEFINITION_CHILD_") :]
            child_parts = child_selector.split(US)
            child_after_anchor = ""
            child_final_connector = ""
            child_at_end = False
            if len(child_parts) == 4 and child_parts[2] == "AFTER":
                kind_and_term, child_label, _, child_after_anchor = child_parts
                original = ""
            elif len(child_parts) == 4 and child_parts[2] == "FINAL":
                kind_and_term, child_label, _, child_final_connector = child_parts
                original = ""
            elif len(child_parts) == 3:
                kind_and_term, child_label, original = child_parts
                child_at_end = original == "AT_END"
            else:
                return node, False
            child_match = re.fullmatch(r"([A-Z]+)_(.+)", kind_and_term)
            if child_match is None:
                return node, False
            child_kind = child_match.group(1).lower()
            term = child_match.group(2).strip()
            child_label = child_label.strip()
            original = original.strip()
            child_after_anchor = child_after_anchor.strip()
            child_final_connector = child_final_connector.strip().lower()
            if child_kind != "paragraph" or not term or not child_label:
                return node, False
            if (
                (child_after_anchor and original)
                or (child_final_connector and original)
                or (
                    not child_after_anchor
                    and not child_final_connector
                    and not original
                    and not child_at_end
                )
            ):
                return node, False

            structured_child_matches = _definition_child_nodes(
                node,
                term=term,
                child_label=child_label,
            )
            if child_final_connector:
                pattern = ""
            elif child_after_anchor:
                pattern = _text_patch_pattern(
                    child_after_anchor,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
            elif re.fullmatch(r"[A-Za-z0-9]+", original):
                pattern = rf"(?<![A-Za-z0-9]){re.escape(original)}(?![A-Za-z0-9])"
            else:
                pattern = _text_patch_pattern(
                    original,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
            replacement_text = replacement or ""
            if len(structured_child_matches) == 1:
                child_path, child_node = structured_child_matches[0]
                child_text = child_node.text or ""
                if not child_text:
                    return node, False
                if child_final_connector:
                    new_text, changed = _remove_final_definition_child_connector(
                        child_text,
                        child_final_connector,
                    )
                    if not changed:
                        return node, False
                elif child_at_end:
                    new_text = _append_definition_child_suffix_text(child_text, replacement_text)
                elif child_after_anchor:
                    required_occurrence = occurrence if occurrence > 0 else 1
                    matches = list(re.finditer(pattern, child_text, flags=re.I | re.S))
                    if len(matches) < required_occurrence:
                        return node, False
                    match_obj = matches[required_occurrence - 1]
                    new_text = (
                        child_text[: match_obj.start()]
                        + replacement_text
                        + child_text[match_obj.end() :]
                    )
                else:
                    new_text, count = re.subn(
                        pattern,
                        _literal_regex_replacement(replacement_text),
                        child_text,
                        count=1,
                        flags=re.I | re.S,
                    )
                    if count != 1:
                        return node, False
                rebuilt_child = dc_replace(child_node, text=" ".join(new_text.split()).strip())
                rebuilt = self._replace_descendant_at_path(node, child_path, rebuilt_child)
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_definition_child_final_connector_rewrite_applied"
                        if child_final_connector
                        else "uk_replay_in_definition_child_structured_text_rewrite_applied"
                    )
                return rebuilt, True

            if child_final_connector:
                return node, False

            candidate_rewrites: list[TextNodeRewriteCandidate] = []
            for text_path, text_node in text_nodes:
                if not text_node.text:
                    continue
                new_text, changed = _rewrite_flat_definition_child_inner_text(
                    text_node.text,
                    term=term,
                    child_label=child_label,
                    pattern=pattern,
                    replacement_text=replacement_text,
                    child_after_anchor=bool(child_after_anchor),
                    child_at_end=child_at_end,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if changed:
                    candidate_rewrites.append((text_path, text_node, new_text))
            if len(candidate_rewrites) != 1:
                return node, False
            text_path, text_node, new_text = candidate_rewrites[0]
            replacement_node = dc_replace(text_node, text=new_text)
            if not text_path:
                self._replace_node_in_statute(text_node, replacement_node)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_in_definition_child_flat_ordinal_text_rewrite_applied"
                    )
                return replacement_node, True
            rebuilt = self._replace_descendant_at_path(node, text_path, replacement_node)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_in_definition_child_flat_ordinal_text_rewrite_applied"
                )
            return rebuilt, True

        if match.startswith("TEXT_APPROPRIATE_DEFINITION_ENTRY_"):
            term = match[len("TEXT_APPROPRIATE_DEFINITION_ENTRY_") :].strip()
            if not term:
                return node, False
            # The source target may name the whole schedule while the enacted
            # IR carries the typed Definition marker on its unique
            # ``Definitions`` crossheading.  Select that exact marked carrier;
            # never broaden to the first descendant or infer a slot from raw
            # schedule text.  A direct marker remains the ordinary body-list
            # path, while a unique marked descendant handles schedule lists.
            marked_nodes: list[tuple[tuple[int, ...], IRNode]] = []

            def _collect_marked(current: IRNode, path: tuple[int, ...]) -> None:
                if str(current.attrs.get("source_definition_list_class") or "").lower() == "definition":
                    marked_nodes.append((path, current))
                    return
                for child_index, child in enumerate(current.children):
                    _collect_marked(child, path + (child_index,))

            _collect_marked(node, ())
            if len(marked_nodes) != 1:
                return node, False
            marked_path, marked_node = marked_nodes[0]
            structured_insertion = _insert_uk_appropriate_place_definition_entry_structured(
                marked_node,
                term=term,
                replacement=replacement,
            )
            if structured_insertion is not None:
                rebuilt_marked, _detail = structured_insertion
                rebuilt = (
                    rebuilt_marked
                    if not marked_path
                    else self._replace_descendant_at_path(node, marked_path, rebuilt_marked)
                )
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_appropriate_place_definition_entry_insert_resolved"
                    )
                return rebuilt, True
            if marked_path:
                # A marked structured carrier with no valid local boundary must
                # not fall back to flat text, which would flatten siblings or
                # derive an editorial placement from a rendered projection.
                return node, False
            insertion = _insert_uk_appropriate_place_definition_entry_text(
                marked_node.text or "",
                term=term,
                replacement=replacement,
            )
            if insertion is None:
                return node, False
            new_text, _detail = insertion
            rebuilt = dc_replace(marked_node, text=new_text)
            self._replace_node_in_statute(node, rebuilt)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_appropriate_place_definition_entry_insert_resolved"
                )
            return rebuilt, True

        if match.startswith("TEXT_AFTER_DEFINITION_"):
            definition_child_match = re.fullmatch(
                r"TEXT_AFTER_DEFINITION_([A-Z]+)_(.*)_AFTER_([0-9A-Za-z]+)",
                match,
            )
            if definition_child_match is not None:
                child_kind = definition_child_match.group(1).lower()
                term = definition_child_match.group(2).strip()
                child_label = definition_child_match.group(3).strip()
                if child_kind != "paragraph" or not term or not child_label:
                    return node, False

                structured_child_matches = _definition_child_nodes(
                    node,
                    term=term,
                    child_label=child_label,
                )
                if len(structured_child_matches) == 1:
                    child_path, child_node = structured_child_matches[0]
                    parent_path = child_path[:-1]
                    child_index = child_path[-1]

                    anchor_suffix, inserted_children = _definition_child_insert_payload(
                        replacement,
                        term=term,
                    )
                    if inserted_children:
                        parent_node = _node_at_path(node, parent_path)
                        new_children = list(parent_node.children)
                        if anchor_suffix:
                            anchor_text = " ".join(f"{child_node.text.rstrip()} {anchor_suffix}".split()).strip()
                            new_children[child_index] = dc_replace(child_node, text=anchor_text)
                        new_children[child_index + 1 : child_index + 1] = inserted_children
                        rebuilt_parent = dc_replace(parent_node, children=new_children)
                        rebuilt = (
                            rebuilt_parent
                            if not parent_path
                            else self._replace_descendant_at_path(node, parent_path, rebuilt_parent)
                        )
                        self._replace_node_in_statute(node, rebuilt)
                        if recovery_rule_ids_out is not None:
                            recovery_rule_ids_out.append(
                                "uk_replay_after_definition_child_structured_insert_applied"
                            )
                        return rebuilt, True

                full_text = " ".join(tn.text.strip() for _, tn in text_nodes if tn.text).strip()
                if not full_text:
                    return node, False
                term_pattern = re.escape(term).replace(r"\ ", r"\s+")
                definition_match = re.search(
                    rf"[“\"'‘]?\s*{term_pattern}\s*[”\"'’]?.*?\bmeans\b",
                    full_text,
                    flags=re.I | re.S,
                )
                if definition_match is None:
                    return node, False
                if len(child_label) == 1 and child_label.isalpha():
                    semicolon_ordinal = ord(child_label.lower()) - ord("a") + 1
                elif child_label.isdigit():
                    semicolon_ordinal = int(child_label)
                else:
                    return node, False
                tail = full_text[definition_match.end() :]
                semicolons = list(re.finditer(r";", tail))
                if len(semicolons) < semicolon_ordinal:
                    return node, False
                insert_at = definition_match.end() + semicolons[semicolon_ordinal - 1].end()
                joiner = "" if replacement.startswith((" ", ",", ".", ";", ":", ")")) else " "
                new_text = f"{full_text[:insert_at]}{joiner}{replacement}{full_text[insert_at:]}"
                rebuilt = dc_replace(node, text=" ".join(new_text.split()).strip(), children=[])
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_after_definition_child_flat_ordinal_insert_applied"
                    )
                return rebuilt, True

            term = match[len("TEXT_AFTER_DEFINITION_") :].strip()
            if not term:
                return node, False

            rebuilt, applied, recovery_rule_ids = self._apply_unique_text_node_rewrite_with_metadata(
                node,
                text_nodes,
                lambda text: _insert_after_definition_text(
                    text,
                    term=term,
                    replacement=replacement,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids and recovery_rule_ids_out is not None:
                recovery_rule_ids_out.extend(recovery_rule_ids)
            return rebuilt, True

        if match.startswith("TEXT_DEFINITION_ENTRY_"):
            term = match[len("TEXT_DEFINITION_ENTRY_") :].strip()
            if not term:
                return node, False

            rebuilt, applied, definition_recovery_rule_ids = (
                self._apply_unique_text_node_rewrite_with_metadata(
                    node,
                    text_nodes,
                    lambda text: _rewrite_definition_entry_text(
                        text,
                        term=term,
                        replacement=replacement,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    ),
                )
            )
            if not applied:
                return node, False
            if definition_recovery_rule_ids and recovery_rule_ids_out is not None:
                recovery_rule_ids_out.extend(definition_recovery_rule_ids)
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_definition_entry_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_SENTENCE_"):
            sentence_ordinal_text = match[len("TEXT_SENTENCE_") :].strip()
            sentence_beginning = ""
            if US in sentence_ordinal_text:
                sentence_parts = sentence_ordinal_text.split(US)
                if len(sentence_parts) != 3 or sentence_parts[1] != "BEGINNING":
                    return node, False
                sentence_ordinal_text = sentence_parts[0]
                sentence_beginning = sentence_parts[2]
            if not sentence_ordinal_text.isdigit():
                return node, False
            sentence_ordinal = int(sentence_ordinal_text)
            if sentence_beginning:
                rebuilt, applied = self._apply_unique_text_node_rewrite(
                    node,
                    text_nodes,
                    lambda text: _delete_ordinal_sentence_beginning(
                        text,
                        ordinal=sentence_ordinal,
                        beginning=sentence_beginning,
                    ),
                )
                if not applied:
                    return node, False
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append(
                        "uk_replay_ordinal_sentence_beginning_text_rewrite_applied"
                    )
                return rebuilt, True
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _delete_ordinal_sentence(text, sentence_ordinal),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_ordinal_sentence_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_PARAGRAPHS_"):
            paragraph_range_match = re.fullmatch(
                r"TEXT_PARAGRAPHS_([0-9]+)_TO_([0-9]+)",
                match,
            )
            if paragraph_range_match is None:
                return node, False
            start_ordinal = int(paragraph_range_match.group(1))
            end_ordinal = int(paragraph_range_match.group(2))
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _replace_ordinal_paragraph_range(
                    text,
                    start_ordinal=start_ordinal,
                    end_ordinal=end_ordinal,
                    replacement=replacement,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_ordinal_paragraph_range_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_PARAGRAPH_"):
            paragraph_ordinal_text = match[len("TEXT_PARAGRAPH_") :].strip()
            if not paragraph_ordinal_text.isdigit():
                return node, False
            paragraph_ordinal = int(paragraph_ordinal_text)
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _delete_ordinal_paragraph(text, paragraph_ordinal),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_ordinal_paragraph_text_rewrite_applied")
            return rebuilt, True

        if match.startswith("TEXT_AFTER_PARAGRAPH_"):
            paragraph_ordinal_text = match[len("TEXT_AFTER_PARAGRAPH_") :].strip()
            if not paragraph_ordinal_text.isdigit():
                return node, False
            paragraph_ordinal = int(paragraph_ordinal_text)
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _insert_after_ordinal_paragraph(
                    text,
                    ordinal=paragraph_ordinal,
                    replacement=replacement,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_after_ordinal_paragraph_insert_applied")
            return rebuilt, True

        if match.startswith("TEXT_WORD_"):
            target_contextual_match = re.fullmatch(
                r"TEXT_WORD_(.*?)_IMMEDIATELY_FOLLOWING_TARGET",
                match,
            )
            if target_contextual_match is not None:
                word = target_contextual_match.group(1)
                new_text, changed = _remove_trailing_context_word(node.text or "", word)
                if not changed:
                    return node, False
                rebuilt = dc_replace(node, text=new_text)
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_contextual_word_text_rewrite_applied")
                return rebuilt, True

            contextual_match = re.fullmatch(
                r"TEXT_WORD_(.*?)_IMMEDIATELY_(PRECEDING|FOLLOWING)_([A-Za-z]+)_([0-9A-Za-z]+)",
                match,
            )
            if contextual_match is None:
                return node, False
            word = contextual_match.group(1)
            relation = contextual_match.group(2)
            anchor_kind = contextual_match.group(3)
            anchor_label = contextual_match.group(4)
            anchor_path = _find_descendant_path_by_kind_label(
                node,
                kind=anchor_kind,
                label=anchor_label,
            )
            recovered_anchor_kind = False
            if anchor_path is None:
                allowed_anchor_kinds = {
                    "paragraph",
                    "subparagraph",
                    "item",
                    "point",
                }
                if anchor_kind.lower() not in allowed_anchor_kinds:
                    return node, False

                candidate_paths = _collect_descendant_paths_by_label_and_kinds(
                    node,
                    label=anchor_label,
                    allowed_kinds=allowed_anchor_kinds,
                )
                if len(candidate_paths) != 1:
                    return node, False
                anchor_path = candidate_paths[0]
                recovered_anchor_kind = True
            target_path = anchor_path
            if relation == "PRECEDING":
                if not anchor_path:
                    return node, False
                sibling_idx = anchor_path[-1] - 1
                if sibling_idx < 0:
                    return node, False
                target_path = anchor_path[:-1] + (sibling_idx,)
            target_node = _node_at_path(node, target_path)
            new_text, changed = _remove_trailing_context_word(target_node.text or "", word)
            if not changed:
                return node, False
            if recovered_anchor_kind and recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_contextual_word_anchor_kind_normalized")
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_contextual_word_text_rewrite_applied")
            rebuilt = self._replace_descendant_at_path(
                node,
                target_path,
                dc_replace(target_node, text=new_text),
            )
            self._replace_node_in_statute(node, rebuilt)
            return rebuilt, True

        after_before_final_selector = selector_from_legacy_original(match)
        if isinstance(after_before_final_selector, AfterAnchorBeforeFinalWordSelector):
            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _rewrite_after_anchor_to_before_final_word_text(
                    text,
                    anchor=after_before_final_selector.anchor,
                    final_word=after_before_final_selector.final_word,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append(
                    "uk_replay_after_anchor_before_final_word_text_rewrite_applied"
                )
            return rebuilt, True

        after_anchor_selector = selector_from_legacy_original(match)
        if isinstance(after_anchor_selector, AfterAnchorToEndSelector):
            anchor = after_anchor_selector.anchor
            if not anchor:
                return node, False

            rebuilt, applied = self._apply_unique_text_node_rewrite(
                node,
                text_nodes,
                lambda text: _rewrite_after_anchor_to_end_text(
                    text,
                    anchor=anchor,
                    replacement=replacement,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                ),
            )
            if not applied:
                return node, False
            if recovery_rule_ids_out is not None:
                recovery_rule_ids_out.append("uk_replay_after_anchor_to_end_text_rewrite_applied")
            return rebuilt, True

        # Dispatcher routing is type-based: every TEXT_FROM_ that reaches here is a
        # range selector (CHILD_END returned earlier), so resolve once and branch on
        # the selector type. The sub-helpers still receive the legacy match string.
        subtree_range_selector = selector_from_legacy_original(match)
        if isinstance(subtree_range_selector, (RangeToEndSelector, RangeFromToSelector)):
            is_range_from_to = isinstance(subtree_range_selector, RangeFromToSelector)
            if node.text and (is_range_from_to or not node.children):
                rebuilt, applied = self._apply_text_replace_on_node_text_only(
                    node,
                    match,
                    replacement,
                    occurrence,
                    end_occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                    recovery_rule_ids_out=recovery_rule_ids_out,
                )
                if applied:
                    return rebuilt, True

            if node.text and node.children and not is_range_from_to:
                rebuilt, applied = self._apply_text_replace_on_marked_post_child_tail(
                    node,
                    match,
                    replacement,
                    occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                    recovery_rule_ids_out=recovery_rule_ids_out,
                )
                if applied:
                    return rebuilt, True

            full_text = " ".join(tn.text.strip() for _, tn in text_nodes if tn.text).strip()
            if not full_text:
                return node, False

            if not is_range_from_to:
                start_text = subtree_range_selector.start
                start_result = _find_text_range_start_index(
                    full_text,
                    start_text,
                    occurrence=occurrence,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                if start_result.recovery_rule_ids and recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.extend(start_result.recovery_rule_ids)
                if start_result.start_index == -1:
                    return node, False
                new_text = full_text[: start_result.start_index] + replacement
                rebuilt = dc_replace(node, text=" ".join(new_text.split()).strip(), children=[])
                self._replace_node_in_statute(node, rebuilt)
                if recovery_rule_ids_out is not None:
                    recovery_rule_ids_out.append("uk_replay_subtree_range_to_end_text_rewrite_flattened")
                return rebuilt, True

            if isinstance(subtree_range_selector, RangeFromToSelector):
                # Routing is type-based above; the start/end anchors are still
                # recovered from the legacy sentinel here (a contained leftover).
                parts = match.replace("TEXT_FROM_", "", 1).split("_TO_", 1)
                if len(parts) == 2:
                    start_text, end_text = parts[0], parts[1]
                    if start_text:
                        start_result = _find_text_range_start_index(
                            full_text,
                            start_text,
                            occurrence=occurrence,
                            allow_punctuation_spacing=allow_punctuation_spacing,
                            allow_word_punctuation_elision=allow_word_punctuation_elision,
                        )
                        start_idx = start_result.start_index
                        if start_result.recovery_rule_ids and recovery_rule_ids_out is not None:
                            recovery_rule_ids_out.extend(start_result.recovery_rule_ids)
                        start_len = len(start_text)
                    else:
                        start_idx = 0
                        start_len = 0
                    end_idx = -1
                    end_end = -1
                    if start_idx != -1:
                        if end_occurrence > 0:
                            end_matches, used_word_end = _range_anchor_matches(full_text, end_text)
                            if len(end_matches) >= end_occurrence:
                                end_match = end_matches[end_occurrence - 1]
                                if end_match.start() >= start_idx + start_len:
                                    end_idx = end_match.start()
                                    end_end = end_match.end()
                                    if used_word_end and recovery_rule_ids_out is not None:
                                        recovery_rule_ids_out.append(
                                            "uk_replay_text_range_anchor_word_boundary_normalized"
                                        )
                        else:
                            end_idx = full_text.find(end_text, start_idx + start_len)
                            end_end = end_idx + len(end_text)
                    if start_idx == -1 or end_idx == -1:
                        if start_text:
                            start_pattern = _text_patch_pattern(
                                start_text,
                                allow_punctuation_spacing=allow_punctuation_spacing,
                                allow_word_punctuation_elision=allow_word_punctuation_elision,
                            )
                            start_matches = list(re.finditer(start_pattern, full_text, flags=re.I | re.S))
                            ordinal = occurrence if occurrence > 0 else 1
                            if len(start_matches) < ordinal:
                                return node, False
                            start_match = start_matches[ordinal - 1]
                            start_start = start_match.start()
                            start_end = start_match.end()
                        else:
                            start_pattern = ""
                            start_start = 0
                            start_end = 0
                        if end_occurrence > 0:
                            end_pattern = _text_patch_pattern(
                                end_text,
                                allow_punctuation_spacing=allow_punctuation_spacing,
                                allow_word_punctuation_elision=allow_word_punctuation_elision,
                            )
                            end_matches = list(re.finditer(end_pattern, full_text, flags=re.I | re.S))
                            if len(end_matches) < end_occurrence:
                                return node, False
                            end_match = end_matches[end_occurrence - 1]
                            if end_match.start() < start_end:
                                return node, False
                            new_text = full_text[:start_start] + replacement + full_text[end_match.end() :]
                        else:
                            if start_text:
                                pattern = (
                                    start_pattern
                                    + r".*?"
                                    + _text_patch_pattern(
                                        end_text,
                                        allow_punctuation_spacing=allow_punctuation_spacing,
                                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                                    )
                                )
                                m = re.search(pattern, full_text, flags=re.I | re.S)
                                if not m:
                                    return node, False
                                new_text = full_text[: m.start()] + replacement + full_text[m.end() :]
                            else:
                                end_pattern = _text_patch_pattern(
                                    end_text,
                                    allow_punctuation_spacing=allow_punctuation_spacing,
                                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                                )
                                m = re.search(end_pattern, full_text, flags=re.I | re.S)
                                if not m:
                                    return node, False
                                new_text = replacement + full_text[m.end() :]
                    else:
                        new_text = full_text[:start_idx] + replacement + full_text[end_end:]
                    rebuilt = dc_replace(node, text=" ".join(new_text.split()).strip(), children=[])
                    self._replace_node_in_statute(node, rebuilt)
                    if recovery_rule_ids_out is not None:
                        recovery_rule_ids_out.append("uk_replay_subtree_range_text_rewrite_flattened")
                    return rebuilt, True

        if occurrence == -1:
            last_exact_match: TextNodeExactMatch | None = None
            for path, tn in text_nodes:
                start = 0
                while True:
                    pos = tn.text.find(match, start)
                    if pos == -1:
                        break
                    last_exact_match = (path, tn, pos)
                    start = pos + len(match)
            if last_exact_match is not None:
                path, tn, pos = last_exact_match
                rebuilt = self._replace_descendant_at_path(
                    node,
                    path,
                    dc_replace(tn, text=tn.text[:pos] + replacement + tn.text[pos + len(match) :]),
                )
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True

            pattern = _text_patch_pattern(
                match,
                allow_punctuation_spacing=allow_punctuation_spacing,
                allow_word_punctuation_elision=allow_word_punctuation_elision,
            )
            last_normalized_match: TextNodeRegexMatch | None = None
            for path, tn in text_nodes:
                for m in re.finditer(pattern, tn.text, flags=re.I):
                    last_normalized_match = (path, tn, m)
            if last_normalized_match is not None:
                path, tn, m = last_normalized_match
                rebuilt = self._replace_descendant_at_path(
                    node,
                    path,
                    dc_replace(tn, text=tn.text[: m.start()] + replacement + tn.text[m.end() :]),
                )
                self._replace_node_in_statute(node, rebuilt)
                return rebuilt, True
            return node, False

        if occurrence == 0:
            # Replace all occurrences across all text nodes
            made_any = False
            rebuilt = node
            for path, tn in text_nodes:
                text = tn.text
                if match in text:
                    rebuilt = self._replace_descendant_at_path(
                        rebuilt,
                        path,
                        dc_replace(tn, text=text.replace(match, replacement)),
                    )
                    made_any = True
                else:
                    # Whitespace-normalized fallback (same as _apply_text_substitution_on_node)
                    pattern = _text_patch_pattern(
                        match,
                        allow_punctuation_spacing=allow_punctuation_spacing,
                        allow_word_punctuation_elision=allow_word_punctuation_elision,
                    )
                    new_text, count = re.subn(
                        pattern,
                        _literal_regex_replacement(replacement),
                        text,
                        flags=re.I,
                    )
                    if count > 0:
                        rebuilt = self._replace_descendant_at_path(
                            rebuilt,
                            path,
                            dc_replace(tn, text=new_text),
                        )
                        made_any = True
            if made_any:
                self._replace_node_in_statute(node, rebuilt)
            return rebuilt, made_any
        else:
            # Replace only the Nth occurrence (1-based) — count across all text nodes in order
            global_count = 0
            for path, tn in text_nodes:
                text = tn.text
                # Count occurrences in this node's text
                start = 0
                while True:
                    pos = text.find(match, start)
                    if pos == -1:
                        break
                    global_count += 1
                    if global_count == occurrence:
                        rebuilt = self._replace_descendant_at_path(
                            node,
                            path,
                            dc_replace(tn, text=text[:pos] + replacement + text[pos + len(match) :]),
                        )
                        self._replace_node_in_statute(node, rebuilt)
                        return rebuilt, True
                    start = pos + len(match)
            # Whitespace-normalized fallback if exact search found nothing
            if global_count == 0:
                pattern = _text_patch_pattern(
                    match,
                    allow_punctuation_spacing=allow_punctuation_spacing,
                    allow_word_punctuation_elision=allow_word_punctuation_elision,
                )
                nth_seen = 0
                for path, tn in text_nodes:
                    for m in re.finditer(pattern, tn.text, flags=re.I):
                        nth_seen += 1
                        if nth_seen == occurrence:
                            rebuilt = self._replace_descendant_at_path(
                                node,
                                path,
                                dc_replace(tn, text=tn.text[: m.start()] + replacement + tn.text[m.end() :]),
                            )
                            self._replace_node_in_statute(node, rebuilt)
                            return rebuilt, True
            return node, False
