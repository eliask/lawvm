"""UK source-carried text-rewrite instruction parser.

This module recognizes a small drafting-instruction language used in UK
effect/source text and lowers it to legacy fragment-substitution dictionaries.
It is the grammar boundary: ``parse_fragment_substitution`` normalizes the
source text and returns ``{original, replacement, occurrence, rule_id, ...}``
dicts produced by a cached single parse.  The output is not match/no-match; it
is a lowering from a source phrase to a LawVM text operation.

The semantic grammar (families, not an exhaustive list — see the ``rule_id``
constants and ``REGEX_TO_GRAMMAR_MIGRATION.md`` for the full inventory):

    substitution:
        for Selector substitute Payload
        for Selector there is/are substituted Payload
        replace Selector with Payload
        Selector is/are replaced with Payload
        (quoted / block / passive / child-qualified / mixed body+heading)

    insertion:
        after Selector insert Payload
        before Selector insert Payload
        at the beginning / at the end insert Payload

    omission / repeal:
        omit Selector
        Selector is/are omitted / repealed / cease(s) to have effect

    range:
        from Anchor to Anchor
        from Anchor to the end
        after/following Anchor to the end

    definition:
        in / after / before the definition of Term ...
        definition child / definition-entry rewrites

    occurrence scope (the ``occurrence`` field):
        single occurrence
        all occurrences / wherever occurring / each occasion
        ordinal occurrence(s) (first..fifth, mapped to "1".."5")
        respectively-paired substitutions

Selectors: most fragments carry the selected text directly in ``original``, but
some encode a hidden selector language via ``TEXT_*`` sentinel strings
(``TEXT_FROM_X_TO_END``, ``TEXT_AFTER_<anchor>_TO_END``, ``TEXT_DEFINITION_CHILD_*``,
``TEXT_TABLE_CELL_PARAGRAPH_*``, ``TEXT_OPENING_WORDS``, ``TEXT_BEGINNING``,
``TEXT_END`` …).  These travel parser → lowering → replay and are re-parsed
downstream.  New code should prefer the typed ``UKTextSelector`` objects in
``text_selectors.py`` and serialize to legacy strings only at the
parser/lowering/replay compatibility boundary.

Rule order and span-overlap suppression (``_span_overlaps`` /
``_deduplicate_fragment_substitutions``) are part of the current semantics.  Do
NOT reorder recognizers unless parity tests show no corpus-visible change.

See AGENTS.md §1.11/§1.12 and §2.4/§2.5 for the regex discipline this module follows.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.uk_legislation.source_text_normalization import normalize_uk_parser_text
from lawvm.uk_legislation.text_selectors import (
    AfterAnchorToEndSelector,
    AfterAnchorBeforeFinalWordSelector,
    AfterChildSelector,
    BeforeChildSelector,
    DefinitionAnchorSelector,
    ExceptChildSelector,
    ExceptPhraseSelector,
    OpeningWordsAfterAnchorSelector,
    OpeningWordsSelector,
    RangeFromToSelector,
    RangeToEndSelector,
    ReferentQualifiedSelector,
    ScheduleEntryChildParagraphSelector,
    UKTextRewriteFragment,
    fragment_from_legacy_dict,
    fragment_to_legacy_dict,
)

# ASCII Unit Separator
US = "\x1f"
FragmentSubstitutionDict = dict[str, str]

_ORDINAL_OCCURRENCES = {
    "first": "1",
    "firstly": "1",
    "1st": "1",
    "second": "2",
    "secondly": "2",
    "2nd": "2",
    "third": "3",
    "thirdly": "3",
    "3rd": "3",
    "fourth": "4",
    "fourthly": "4",
    "4th": "4",
    "fifth": "5",
    "fifthly": "5",
    "5th": "5",
}

_ORDINAL_OCCURRENCE_WORDS = (
    r"first|firstly|1st|second|secondly|2nd|third|thirdly|3rd|"
    r"fourth|fourthly|4th|fifth|fifthly|5th"
)

_QUOTE_CHARS = "\"'\u201c\u201d\u2018\u2019"
_QUOTED_TERM_RE = compile_classifier_regex(r"“([^”]*)”|\"([^\"]*)\"|‘([^’]*)’|'([^']*)'", classifier_id="uk_legislation.nlp_parser.module.113", enable_prefilter=True)
_RESPECTIVELY_ALL_OCCURRENCES_SIGNAL_RE = compile_classifier_regex(
    r"\bwherever\b|\bin\s+(?:each|both)\s+places?\b",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.114",
    enable_prefilter=True,
)
_DEFINITION_ENTRY_PAYLOAD_RE = re.compile(
    r"[“\"'‘].+?[”\"'’](?:\s*\([^;]*?\))*[^;]{0,240}?"
    r"\b(?:means|includes|has\s+the\s+(?:same\s+)?meaning|is\s+to\s+be\s+construed|shall\s+be\s+construed)\b",
    re.I | re.S,
)
_COMPOUND_LETTERED_TEXT_PATCH_SOURCE_RE = compile_classifier_regex(
    r"[—-]\s*[a-z]\s+(?:\bfor\b|\bafter\b).+?\band\s+[a-z]\s+"
    r"(?:\bafter\b|\bat\s+the\s+end\b|\bbefore\b)",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.123",
    enable_prefilter=True,
)
# Character class for "any char except a quote", used to bound the
# `.*?` captures inside quote pairs in the substitution patterns. Without this
# bound a long input with many quotes but no terminal "substitute" anchor
# causes catastrophic backtracking, since the engine tries every reassignment
# of the lazy quantifiers across the quote pairs. Typical quoted fragments
# in UK drafting are well under 300 characters; 500 is generous.
_NON_QUOTE = r"[^\"'\u201c\u201d\u2018\u2019]"
# Multi-term "in each place" lists rarely exceed 5 terms in real UK drafting.
# Bounding the repeat protects against catastrophic backtracking on degenerate
# input where many quoted fragments appear without the trailing "substitute"
# anchor. Patterns that hit this bound legitimately can be widened later.
_MULTI_TERM_LIST_MAX = 5

_EXCEPT_PHRASE_SUBSTITUTED_RE = compile_classifier_regex(
    rf"for\s+[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*"
    rf"\(\s*except\s+in\s+the\s+phrase\s+[“\"'‘](?P<excluded>{_NON_QUOTE}{{1,500}})[”\"'’]\s*\)"
    r",?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.141",
    enable_prefilter=True,
)
_EACH_PLACE_EXCEPT_REFERENCE_SUBSTITUTED_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*,?\s+"
    r"in\s+each\s+place\s+except\s+in\s+the\s+reference\s+to\s+(?:the\s+)?"
    r"(?P<excluded>[^,;]{1,300}?)\s*,?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_WHEREVER_OTHERWISE_THAN_EXPRESSION_SUBSTITUTED_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    r"wherever\s+occurring\s*"
    rf"\(\s*otherwise\s+than\s+in\s+the\s+expression\s+[“\"'‘](?P<excluded>{_NON_QUOTE}{{1,500}})[”\"'’]\s*\)"
    r",?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_AT_END_WORDS_IN_PARENTHESES_INSERTED_RE = re.compile(
    r"at\s+the\s+end\s+of\s+(?:the\s+)?words?\s+in\s+parentheses,?\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*"
    r"[“”\"'‘]?(?P<replacement>[^“”\"'‘.;]{1,300})[”\"'’]?"
    r"(?:\s*,?\s*(?:and)?\s*[.;]?)?$",
    re.I,
)
_AT_END_STEP_INSERTED_RE = re.compile(
    r"at\s+the\s+end\s+of\s+Step\s+(?P<step>[0-9A-Z]{1,4}),?\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*"
    r"[—–-]?\s*[“”\"'‘]?(?P<replacement>.{1,700}?)[”\"'’]?"
    r"(?:\s*,?\s*(?:and)?\s*[.;]?)?$",
    re.I,
)
_BEFORE_STEP_INSERTED_RE = re.compile(
    r"before\s+Step\s+(?P<step>[0-9A-Z]{1,4}),?\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*"
    r"[—–-]?\s*[“”\"'‘]?(?P<replacement>.{1,900}?)[”\"'’]?"
    r"(?:\s*,?\s*(?:and)?\s*[.;]?)?$",
    re.I,
)
_BEFORE_NESTED_QUOTED_ANCHOR_INSERT_RE = re.compile(
    rf"before\s+[“\"'‘]\s*(?P<original>[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’])\s*[”\"'’]"
    r",?\s+(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
    rf"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_BEFORE_DANGLING_NESTED_QUOTED_ANCHOR_INSERT_RE = re.compile(
    rf"before\s+[“\"'‘]\s*(?P<original>[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’])\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
    rf"(?:\s+(?:the\s+)?words?)?\s+(?P<inserted>[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’])"
    r"(?P<trailing_comma>,)?[”\"'’]?",
    re.I,
)
_BEFORE_QUOTED_ANCHOR_INSERT_PREFIX_RE = re.compile(
    rf"before\s+[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]"
    r",?\s+(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
    r"(?:\s+(?:the\s+)?words?)?\s*",
    re.I,
)
_AMOUNT_SPECIFIED_SUBSTITUTED_RE = re.compile(
    r"(?:for\s+(?:(?:the\s+)?tax\s+year\s+[0-9]{4}[–-][0-9]{2},?\s+)?)?"
    r"the\s+amount\s+specified\s+in\s+(?:section|subsection)\s+[^.;]{1,240}?\s+"
    r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted|(?:is|are)\s+replaced\s+with)\s+"
    r"[“\"'‘](?P<replacement>[^“”\"'‘]{1,80})[”\"'’]",
    re.I,
)
_WHEREVER_EXCEPT_CHILD_SUBSTITUTED_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    r"wherever\s+occurring,?\s+except\s+in\s+"
    r"(?P<child_kind>subsection|paragraph|sub-paragraph|subparagraph)\s+"
    r"\((?P<child_label>[0-9A-Za-z]+)\)"
    r",?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_REFERENT_QUALIFIED_SUBSTITUTION_RE = re.compile(
    rf"for\s+(?P<originals>[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’]"
    rf"(?:\s*(?:,|and)\s*[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’]){{0,{_MULTI_TERM_LIST_MAX}}})"
    r"\s*,?\s+where\s+(?:they|it)\s+refers?\s+to\s+"
    r"(?P<referent>[^,.;]{1,240}?)\s*,?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_EACH_TIME_IT_APPEARS_SUBSTITUTION_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    r"each\s+time\s+(?:it|they|that\s+word|those\s+words?)\s+"
    r"(?:appears?|occurs?),?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_PASSIVE_QUOTED_SUBSTITUTED_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
UK_VARIED_BY_SUBSTITUTING_TEXT_PATCH_RULE_ID = (
    "uk_effect_varied_by_substituting_text_patch"
)
UK_SCHEDULE_ENTRY_CHILD_PARAGRAPH_OMISSION_RULE_ID = (
    "uk_effect_schedule_entry_child_paragraph_omission_text_patch"
)
_QUOTED_TERM_LIST_PATTERN = (
    rf"[“\"'‘]{_NON_QUOTE}{{1,120}}[”\"'’]"
    rf"(?:\s*(?:,|and)\s*[“\"'‘]{_NON_QUOTE}{{1,120}}[”\"'’]){{0,4}}"
)
_VARIED_BY_SUBSTITUTING_RE = re.compile(
    r"(?:shall\s+be|is|are)\s+varied\s+by\s+substituting\s*,?\s+for\s+"
    r"(?:(?:the\s+)?(?:words?|amounts?|sums?)(?:\s+of)?\s+)?"
    rf"(?P<originals>{_QUOTED_TERM_LIST_PATTERN})"
    r"(?:\s+in\s+(?:section|subsection|paragraph|article|regulation)\s+"
    rf"{_NON_QUOTE}{{1,240}}?)?"
    r"\s*,?\s+"
    r"(?:(?:the\s+)?(?:words?|amounts?|sums?)(?:\s+of)?\s+)?"
    rf"(?P<replacements>{_QUOTED_TERM_LIST_PATTERN})"
    r"(?:\s*,?\s*respectively)?(?=\s*(?:[,.;)]|$))",
    re.I,
)
_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?P<original>[A-Za-z][A-Za-z0-9&/().\-\s]{1,160}?)\s+"
    r"substitute\s*[—-]?\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]\s*[,.;]?",
    re.I,
)
_UNQUOTED_ANCHOR_STRUCTURAL_PREFIX_RE = compile_classifier_regex(
    r"^(?:articles?|chapters?|paragraphs?|parts?|regulations?|rules?|"
    r"schedules?|sections?|sub-?paragraphs?|subsections?|"
    r"the\s+(?:amount\s+specified|opening\s+words|"
    r"words?\s+(?:after|before|following|from|in)\b))",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.268",
    enable_prefilter=True,
)

_UK_SOURCE_ASIDE_RE = r"(?:\s+\([^)]*(?:\([^)]*\)[^)]*)?\))?"
_UK_TEXT_BOUNDARY_UNIT_RE = r"(?:regulation|paragraph|sub-paragraph|subsection|section)"
_UK_TEXT_BOUNDARY_SUFFIX_RE = r"(?:\s+[0-9A-Za-z]+)?(?:\s*\([^)]+\))*"
_UK_CARRIED_PARENT_CONTEXT_RE = (
    r"\s+of\s+(?:(?:that|the)\s+)?"
    r"(?:paragraph|sub-paragraph|subsection|section)"
    rf"{_UK_TEXT_BOUNDARY_SUFFIX_RE}"
    r"(?:\s+of\s+(?:that|the)\s+Schedule)?"
)

_UK_AT_END_TARGET_QUALIFIER_RE = (
    r"(?: of (?:(?:that|the) )?"
    rf"{_UK_TEXT_BOUNDARY_UNIT_RE}"
    rf"{_UK_TEXT_BOUNDARY_SUFFIX_RE}"
    r"(?:\s+of\s+(?:"
    rf"(?:(?:that|the)\s+)?{_UK_TEXT_BOUNDARY_UNIT_RE}{_UK_TEXT_BOUNDARY_SUFFIX_RE}|"
    r"(?:(?:that|the)\s+Schedule|Schedule\s+[0-9A-Za-z]+"
    r"(?:\s+to\s+(?:(?:the\s+)?[A-Z][^,;“”]{0,160}?\bAct(?:\s+\d{4})?|"
    r"the\s+\d{4}\s+Act))?)))?"
    r")?"
)
_UK_CARRIED_ENACTMENT_CONTEXT_RE = (
    r"(?:\s+of\s+(?:that\s+Act|(?:the\s+)?[A-Z][^,;“”]*?\bAct\s+\d{4}))?"
    rf"{_UK_SOURCE_ASIDE_RE}"
)
_UK_REQUIRED_CARRIED_ENACTMENT_CONTEXT_RE = (
    r"\s+of\s+(?:that\s+Act|(?:the\s+)?[A-Z][^,;“”]*?\bAct\s+\d{4})"
    rf"{_UK_SOURCE_ASIDE_RE}"
)
_COMPOUND_LETTERED_TEXT_PATCH_RULE_ID = (
    "uk_effect_compound_lettered_text_patch_instruction"
)
UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_ordinal_places_insert_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_ordinal_block_insert_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_space_before_comma_insert_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_INCLUDE_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_include_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_EXCEPT_CHILD_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_except_child_insert_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_closing_quote_insert_text_patch"
)
UK_BEFORE_QUOTED_ANCHOR_ALL_OCCURRENCES_INSERT_RULE_ID = (
    "uk_effect_before_quoted_anchor_all_occurrences_insert_text_patch"
)
UK_PASSIVE_BEFORE_QUOTED_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_passive_before_quoted_anchor_insert_text_patch"
)
UK_BEFORE_NESTED_QUOTED_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_before_nested_quoted_anchor_insert_text_patch"
)
UK_BEFORE_DANGLING_NESTED_QUOTED_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_before_dangling_nested_quoted_anchor_insert_text_patch"
)
UK_BEFORE_QUOTED_ANCHOR_NESTED_PAYLOAD_INSERT_RULE_ID = (
    "uk_effect_before_quoted_anchor_nested_payload_insert_text_patch"
)
UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID = (
    "uk_effect_after_reference_section_insert_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID = (
    "uk_effect_after_quoted_anchor_dangling_insert_quote_text_patch"
)
UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID = (
    "uk_effect_after_words_in_brackets_insert_text_patch"
)
UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID = (
    "uk_effect_at_end_words_in_parentheses_insert_text_patch"
)
UK_AT_END_STEP_INSERT_RULE_ID = "uk_effect_at_end_step_insert_text_patch"
UK_BEFORE_STEP_INSERT_RULE_ID = "uk_effect_before_step_insert_text_patch"
UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID = (
    "uk_effect_amount_specified_substitution_text_patch"
)
UK_IN_DEFINITION_CHILD_BEFORE_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_in_definition_child_before_anchor_insert_text_patch"
)
UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID = (
    "uk_effect_quoted_word_where_ordinal_occurrences_substitution_text_patch"
)
UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID = (
    "uk_effect_quoted_word_ordinal_places_substitution_text_patch"
)
UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID = "uk_effect_except_phrase_substitution_text_patch"
UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID = "uk_effect_except_child_substitution_text_patch"
UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID = (
    "uk_effect_referent_qualified_substitution_text_patch"
)
UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID = "uk_effect_passive_quoted_substitution_text_patch"
UK_BARE_QUOTED_SUBSTITUTION_RULE_ID = "uk_effect_bare_quoted_substitution_text_patch"
UK_REVERSED_ORDER_SUBSTITUTION_RULE_ID = (
    "uk_effect_reversed_order_substitution_text_patch"
)
UK_IS_REPLACED_WITH_SUBSTITUTION_RULE_ID = (
    "uk_effect_is_replaced_with_substitution_text_patch"
)
UK_IMPERATIVE_REPLACE_WITH_SUBSTITUTION_RULE_ID = (
    "uk_effect_imperative_replace_with_substitution_text_patch"
)
UK_IMPERATIVE_REPLACE_REFERENCE_SUBSTITUTION_RULE_ID = (
    "uk_effect_imperative_replace_reference_substitution_text_patch"
)
UK_WHEREVER_APPEARING_SUBSTITUTION_RULE_ID = (
    "uk_effect_wherever_appearing_substitution_text_patch"
)
UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RULE_ID = (
    "uk_effect_multi_wherever_occurring_substitution_text_patch"
)
UK_REFERENCE_TO_SUBSTITUTION_RULE_ID = "uk_effect_reference_to_substitution_text_patch"
UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID = (
    "uk_effect_unquoted_all_occurrences_substitution_text_patch"
)
UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID = (
    "uk_effect_unquoted_anchor_quoted_substitution_text_patch"
)
UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID = (
    "uk_effect_quoted_substitution_scope_note_text_patch"
)
UK_ALTERNATE_PREIMAGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_alternate_preimage_substitution_text_patch"
)
UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID = (
    "uk_effect_quoted_substitute_dash_quoted_payload_text_patch"
)
UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID = (
    "uk_effect_both_subsequent_occurrences_substitution_text_patch"
)
UK_FROM_BEGINNING_OMISSION_RULE_ID = "uk_effect_from_beginning_omission_text_patch"
UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID = "uk_effect_before_child_text_substitution_patch"
UK_BEFORE_CHILD_BLOCK_SUBSTITUTION_RULE_ID = (
    "uk_effect_before_child_block_text_substitution_patch"
)
UK_RANGE_TO_END_ORDINAL_BLOCK_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_to_end_ordinal_block_substitution_text_patch"
)
UK_RANGE_TO_END_QUOTED_DASH_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_to_end_quoted_dash_substitution_text_patch"
)
UK_RANGE_TO_END_MISSING_THE_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_to_end_missing_the_substitution_text_patch"
)
UK_RANGE_TO_END_BARE_QUOTED_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_to_end_bare_quoted_substitution_text_patch"
)
UK_LABELED_END_RANGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_labeled_end_range_substitution_text_patch"
)
UK_RANGE_SUBSTITUTION_RULE_ID = "uk_effect_range_substitution_text_patch"
UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_independent_end_occurrence_substitution_text_patch"
)
UK_RANGE_UNQUOTED_SUBSTITUTION_RULE_ID = "uk_effect_range_unquoted_substitution_text_patch"
UK_RANGE_WHERE_ORDINAL_SUBSTITUTION_RULE_ID = (
    "uk_effect_range_where_ordinal_substitution_text_patch"
)
UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID = (
    "uk_effect_anchor_to_end_block_substitution_text_patch"
)
UK_DEFINITION_CHILD_TAIL_AFTER_ANCHOR_TO_END_RULE_ID = (
    "uk_effect_definition_child_tail_after_anchor_to_end_text_patch"
)
UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID = (
    "uk_effect_after_anchor_before_final_word_substitution_text_patch"
)
UK_WORDS_BEFORE_QUOTED_ANCHOR_SUBSTITUTION_RULE_ID = (
    "uk_effect_words_before_quoted_anchor_substitution_text_patch"
)
UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID = (
    "uk_effect_after_anchor_to_end_unquoted_substitution_text_patch"
)
UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID = "uk_effect_after_child_text_insertion_patch"
UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID = (
    "uk_effect_at_end_unquoted_text_insertion_patch"
)
UK_AT_END_DANGLING_INSERT_QUOTE_RULE_ID = (
    "uk_effect_at_end_dangling_insert_quote_text_patch"
)
UK_AT_END_STRAY_FULL_STOP_INSERT_RULE_ID = (
    "uk_effect_at_end_stray_full_stop_insert_text_patch"
)
UK_AT_END_NOT_AS_PART_INSERT_RULE_ID = (
    "uk_effect_at_end_not_as_part_text_insertion_patch"
)
UK_AT_END_QUOTED_DASH_TEXT_INSERTION_RULE_ID = (
    "uk_effect_at_end_quoted_dash_text_insertion_patch"
)
UK_UNQUOTED_DEFINITION_RANGE_TO_END_SUBSTITUTION_RULE_ID = (
    "uk_effect_unquoted_definition_range_to_end_substitution_text_patch"
)
UK_ALL_OCCURRENCES_WORD_REPEAL_RULE_ID = (
    "uk_effect_all_occurrences_word_repeal_text_patch"
)
UK_ORDINAL_WORD_REPEAL_RULE_ID = "uk_effect_ordinal_word_repeal_text_patch"
UK_UNQUOTED_TYPE_LABEL_REPEAL_RULE_ID = "uk_effect_unquoted_type_label_repeal_text_patch"
UK_SECTION_REFERENCE_REPEAL_RULE_ID = "uk_effect_section_reference_repeal_text_patch"
# A section-reference omission is one typed grammar family.  The bounded
# label/list production covers the singular CLML form (``section 12``) and
# enumerated forms such as ``sections 181 and 182`` without consuming the
# following ``of <Act>`` qualifier or terminal punctuation.
_SECTION_REFERENCE_LABEL = r"[0-9A-Za-z]+(?:\([0-9A-Za-z]+\))*"
_OMIT_SECTION_REFERENCE_RE = re.compile(
    rf"\bomit(?:\s*[—–-])?\s+the\s+reference\s+to\s+"
    rf"(?P<reference>sections?\s+{_SECTION_REFERENCE_LABEL}"
    rf"(?:\s*(?:,|and)\s*(?:sections?\s+)?{_SECTION_REFERENCE_LABEL})*)"
    r"(?=\s*(?:of\b|[.;]|,\s*(?:and)?\b|$))",
    re.I,
)
# One canonical structural-child omission production.  This is shared by
# complete instructions and CLML child rows whose parent carries the broader
# definition/list context; source-definition scoping later refines the target
# when that typed parent witness is present.
_OMIT_PARAGRAPH_FRAGMENT_RE = re.compile(
    r"\bomit\s+paragraphs?\s+(?P<labels>"
    r"\(?[0-9A-Za-z]+\)?"
    r"(?:\s*(?:,|and|&)\s*\(?[0-9A-Za-z]+\)?)*"
    r")(?=\s*(?:[.;]|$))",
    re.I,
)
UK_RANGE_REPEAL_PRE_PREDICATE_COMMA_RULE_ID = (
    "uk_effect_range_repeal_pre_predicate_comma_text_patch"
)
UK_RANGE_REPEAL_RULE_ID = "uk_effect_range_repeal_text_patch"
UK_CEASE_EFFECT_QUOTED_WORD_REPEAL_RULE_ID = (
    "uk_effect_cease_effect_quoted_word_repeal_text_patch"
)
UK_CEASE_EFFECT_RANGE_TO_END_REPEAL_RULE_ID = (
    "uk_effect_cease_effect_range_to_end_repeal_text_patch"
)
UK_BEGINNING_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID = (
    "uk_effect_beginning_carried_parent_context_text_insertion_patch"
)
UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID = (
    "uk_effect_at_end_carried_parent_context_text_insertion_patch"
)
UK_AFTER_ORDINAL_PARAGRAPH_INSERT_RULE_ID = (
    "uk_effect_after_ordinal_paragraph_text_insertion_patch"
)
UK_IN_DEFINITION_AFTER_PARAGRAPHS_INSERT_RULE_ID = (
    "uk_effect_in_definition_after_paragraphs_insert_text_patch"
)
UK_IN_DEFINITION_AT_END_TARGET_CONTEXT_INSERT_RULE_ID = (
    "uk_effect_in_definition_at_end_target_context_insert_text_patch"
)
UK_ORDINAL_PARAGRAPH_RANGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_ordinal_paragraph_range_substitution_text_patch"
)
UK_WHEREVER_THEY_OCCUR_SUBSTITUTION_RULE_ID = (
    "uk_effect_wherever_they_occur_substitution_text_patch"
)
UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID = (
    "uk_effect_listed_word_and_range_to_end_repeal_text_patch"
)
UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID = "uk_effect_multi_quoted_word_repeal_text_patches"
UK_IN_DEFINITION_QUOTED_WORDS_REPEAL_RULE_ID = "uk_effect_in_definition_quoted_words_repeal_text_patch"
UK_ORDINAL_SENTENCE_REPEAL_RULE_ID = "uk_effect_ordinal_sentence_repeal_text_patch"
UK_ORDINAL_PARAGRAPH_REPEAL_RULE_ID = "uk_effect_ordinal_paragraph_repeal_text_patch"
UK_OPENING_WORDS_OMISSION_RULE_ID = "uk_effect_opening_words_omission_text_patch"
UK_DANGLING_PASSIVE_SUBSTITUTION_QUOTE_RULE_ID = (
    "uk_effect_dangling_passive_substitution_quote_text_patch"
)
UK_DANGLING_ACTIVE_SUBSTITUTION_QUOTE_RULE_ID = (
    "uk_effect_dangling_active_substitution_quote_text_patch"
)
UK_AFTER_QUOTED_ANCHOR_EACH_OTHER_PLACE_INSERT_RULE_ID = (
    "uk_effect_after_quoted_anchor_each_other_place_insert_text_patch"
)
UK_SIBLING_FIRST_THEN_EACH_OTHER_PLACE_SUBSTITUTION_RULE_ID = (
    "uk_effect_sibling_first_then_each_other_place_substitution_text_patch"
)
UK_MIXED_BODY_HEADING_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID = (
    "uk_effect_mixed_body_heading_all_occurrences_substitution_text_patch"
)
UK_MIXED_BODY_HEADING_SUBSTITUTION_RULE_ID = (
    "uk_effect_mixed_body_heading_substitution_split_text_patch"
)
UK_MIXED_BODY_HEADING_INSERT_SPLIT_RULE_ID = (
    "uk_effect_mixed_body_heading_insert_split_text_patch"
)
_MIXED_BODY_HEADING_INSERT_RE = re.compile(
    r"\bin\s+(?:the\s+)?heading\s+and\s+in\s+"
    r"(?:subsection|sub-?paragraph|paragraph)\s+\([0-9A-Za-z]+\)\s*,?\s+"
    r"after\s+[“\"'‘](?P<original>[^”\"'’]{1,500})[”\"'’]\s+"
    r"(?:there\s+(?:is|are|shall\s+be)\s+)?insert\s+"
    r"[“\"'‘](?P<inserted>[^”\"'’]{1,500})[”\"'’]",
    flags=re.I,
)

# Hot multi-occurrence substitution pattern. Lifted to module scope and
# bounded after a stack snapshot showed a single tight-bench worker spending
# 30+ minutes here on a tax-table-heavy statute. The bare `.*?` between
# quote pairs combined with `(...)*` over another quoted pair triggers
# catastrophic backtracking when input has many quotes but no terminal
# "substitute" anchor.
_UK_MULTI_OCCURRENCE_SUBSTITUTION_RE = re.compile(
    r"for\s+(?:(?:the\s+)?words?\s+)?"
    r"(?P<originals>"
    rf"[“”\"'‘]{_NON_QUOTE}{{0,500}}?[”\"'’]"
    rf"(?:\s*(?:,|and|or)\s*[“”\"'‘]{_NON_QUOTE}{{0,500}}?[”\"'’]){{0,{_MULTI_TERM_LIST_MAX}}}"
    r")"
    r",?\s+in\s+(?:each|both)\s+places?"
    r"(?:\s+(?:(?:where|that)\s+)?(?:(?:it|they|those|these)\s+words?\s+|(?:it|they)\s+)?"
    r"(?:occurs?|occurring|appears?|appear)(?:\s+in\s+[^,;]+)?)?"
    r"(?:\s*\))?,?\s+"
    r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
    rf"\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>{_NON_QUOTE}{{0,500}}?)[”\"'’]",
    re.I,
)
_UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RE = re.compile(
    r"for\s+(?:(?:the\s+)?words?\s+)?"
    r"(?P<originals>"
    rf"[“”\"'‘]{_NON_QUOTE}{{0,500}}?[”\"'’]"
    rf"(?:\s*(?:,|and|or)\s*[“”\"'‘]{_NON_QUOTE}{{0,500}}?[”\"'’]){{1,{_MULTI_TERM_LIST_MAX}}}"
    r")"
    r",?\s+wherever\s+occurring,?\s+substitute\s+"
    r"(?:\(\s*in\s+each\s+case\s*\)\s+)?"
    rf"(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>{_NON_QUOTE}{{0,500}}?)[”\"'’]",
    re.I,
)
_UK_WHEREVER_IT_OCCURS_PASSIVE_SUBSTITUTION_RE = re.compile(
    r"for\s+(?:(?:the\s+)?words?\s+)?"
    rf"[“”\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    r"wherever\s+(?:it|that\s+word|those\s+words?)\s+"
    r"(?:occurs?|appears?),?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    rf"(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_REFERENCE_TO_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?:the\s+)?reference\s+to\s+"
    r"(?P<original>[A-Z][A-Za-z0-9&.,'’ -]{1,250}?)"
    r"(?:\s+\((?:(?!\)\s*,?\s+there\s).){1,700}\))?,?\s+"
    r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
    r"(?:a\s+)?reference\s+to\s+"
    r"(?P<replacement>[A-Z][A-Za-z0-9&.,'’ -]{1,250}?)(?:\s*[.;]|$)",
    re.I,
)
_UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?P<original>[A-Z][A-Za-z0-9&().,'’ -]{1,250}?)\s+"
    r"(?:in|at)\s+each\s+place\s+(?:(?:where|that)\s+)?(?:it|they)\s+"
    r"(?:occurs?|appears?),?\s+"
    r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\s+"
    rf"(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}}?)[”\"'’]",
    re.I,
)
_BARE_QUOTED_SUBSTITUTION_RE = compile_classifier_regex(
    rf"(?:^|[,;]\s+)[“\"'‘](?P<original>{_NON_QUOTE}{{1,700}})[”\"'’]\s+"
    rf"substitute\s+[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,700}})[”\"'’]",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.626",
    enable_prefilter=True,
)
_IMPERATIVE_REPLACE_REFERENCE_SUBSTITUTION_RE = compile_classifier_regex(
    r"\breplace\s+the\s+"
    rf"(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+reference\s+to\s+"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s+with\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.631",
    enable_prefilter=True,
)
_IMPERATIVE_REPLACE_WITH_SUBSTITUTION_RE = re.compile(
    r"\breplace\s+(?:the\s+)?(?:words?\s+)?"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s+with\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)

_QUOTED_SUBSTITUTION_SCOPE_NOTE_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*"
    r"\((?P<scope_note>[^()]{1,500})\),?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_ALTERNATE_PREIMAGE_SUBSTITUTION_RE = re.compile(
    rf"for\s+(?:(?:the\s+)?words?\s+)?"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*"
    rf"\(\s*or\s+[“\"'‘](?P<alternate>{_NON_QUOTE}{{1,500}})[”\"'’]\s*\)"
    r",?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
# An ``(or "…")`` parenthetical is an alternate-preimage form owned by
# _ALTERNATE_PREIMAGE_SUBSTITUTION_RE, not a scope note.  The generic
# scope-note rule must not also fire on it (would emit a spurious literal
# substitution against the primary preimage alone).
_ALTERNATE_PREIMAGE_SCOPE_NOTE_RE = compile_classifier_regex(
    rf"^\s*or\s+[“\"'‘]{_NON_QUOTE}{{1,500}}[”\"'’]\s*$",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.664",
    enable_prefilter=True,
)
_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTED_RE = re.compile(
    rf"for\s+(?:the\s+)?words?\s+(?:after|following)\s+[“\"'‘]"
    rf"(?P<anchor>{_NON_QUOTE}{{1,500}})[”\"'’]\s*"
    r"\(\s*but\s+not\s+including\s+the\s+[“\"'‘]"
    rf"(?P<final_word>{_NON_QUOTE}{{1,100}})[”\"'’]\s+"
    r"at\s+the\s+end\s+of\s+(?:the\s+)?(?:paragraph|sub-paragraph|subsection|section)\s*\)"
    r",?\s+substitute\s+"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_OCCURRENCE_SCOPE_NOTE_RE = compile_classifier_regex(
    r"\b(?:each|both|first|second|third|fourth|fifth|wherever|occurr|appear|heading|body)\b",
    re.I,
    classifier_id="uk_legislation.nlp_parser.module.678",
    enable_prefilter=True,
)
_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RE = re.compile(
    rf"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    rf"in\s+the\s+(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
    rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))*)\s+places?"
    r"(?:\s+(?:where\s+)?(?:(?:it|they|those words?)\s+)?"
    r"(?:occurs?|occurring|appear)s?)?,?\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*[—-]\s+"
    r"(?P<inserted>.{1,1200}?)(?:\s+\.)?$",
    re.I,
)
_AFTER_QUOTED_ANCHOR_WHERE_IT_APPEARS_FOR_ORDINAL_BLOCK_INSERT_RE = re.compile(
    rf"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
    rf"where\s+(?:(?:it|they|those\s+words?)\s+)?"
    rf"(?:appears?|occurs?)\s+for\s+the\s+(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+time,?\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*[—-]\s+"
    r"(?P<inserted>.{1,1200}?)(?:\s+\.)?$",
    re.I,
)
_AFTER_QUOTED_ANCHOR_JOINED_INSERT_RE = re.compile(
    rf"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]"
    r"insert\s+(?:the\s+)?(?:words?\s+)?"
    rf"[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]",
    re.I,
)
_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RE = re.compile(
    rf"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]"
    r"(?P<insert_separator>\s*,?\s+)(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
    rf"(?:\s+(?:the\s+)?words?)?\s+[”’](?P<inserted>{_NON_QUOTE}{{1,500}})[”’]",
    re.I,
)
_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RE = re.compile(
    rf"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]"
    r"(?P<insert_separator>\s*,?\s+)(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
    rf"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,700}})\s*$",
    re.I,
)
_AFTER_QUOTED_ANCHOR_NESTED_PAYLOAD_INSERT_RE = compile_classifier_regex(
    # Possessive separators and a lazy, bounded payload keep this classifier
    # deterministic while retaining the historical allowance for apostrophes
    # and nested punctuation inside the inserted text.
    rf"\bafter\s+(?>(?:(?:the\s++)?+words?\s++)?+)"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}}+)[”\"'’]\s++"
    r"(?:there\s++is\s++inserted|there\s++are\s++inserted|there\s++shall\s++be\s++inserted|insert)"
    r"\s*+(?:[—–-]\s*+)?+[“\"'‘](?P<inserted>.{1,900}?)[”\"'’]"
    r"\s*+(?:,\s*+(?:and|or))?+\s*+[.;]?+\s*+$",
    re.I | re.S,
    classifier_id="uk.nlp.after_quoted_anchor_nested_payload_insert",
)
_AFTER_QUOTED_ANCHOR_PUNCTUATED_PAYLOAD_INSERT_RE = compile_classifier_regex(
    rf"\bafter\s+(?>(?:(?:the\s++)?+words?\s++)?+)"
    rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}}+)[”\"'’]\s++"
    r"(?:there\s++is\s++inserted|there\s++are\s++inserted|there\s++shall\s++be\s++inserted|insert)"
    rf"\s*+(?P<inserted>[;,]\s*+{_NON_QUOTE}{{1,900}}?)\s*+\.\s*+$",
    re.I | re.S,
    classifier_id="uk.nlp.after_quoted_anchor_punctuated_payload_insert",
)
_FROM_BEGINNING_ACTIVE_COMMA_SUBSTITUTED_RE = re.compile(
    r"(?:for|from)\s+(?:the\s+)?words?\s+from\s+the\s+beginning"
    r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
    rf"\s+to\s+[“\"'‘](?P<end>{_NON_QUOTE}{{1,500}})[”\"'’]\s*,\s+"
    r"substitute\s+(?:(?:the\s+)?words?\s+)?"
    rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,700}})[”\"'’]",
    re.I,
)
_POST_CHILD_QUOTED_WORD_PASSIVE_OMIT_RE = re.compile(
    rf"(?:the\s+)?[“\"'‘](?P<word>{_NON_QUOTE}{{1,200}})[”\"'’]\s+"
    r"after\s+(?:paragraph|sub-paragraph|subsection)\s+\([0-9A-Za-z]+\)\s+"
    r"(?:is|are|shall\s+be)\s+(?:omitted|repealed)",
    re.I,
)
_TARGET_CONTEXTUAL_WORD_REPEAL_RE = re.compile(
    rf"(?:the\s+)?(?:word\s+)?[“\"'‘](?P<word>{_NON_QUOTE}{{1,200}})[”\"'’]\s+"
    r"(?:immediately\s+following|immediately\s+after)\s+"
    r"(?P<unit_kind>subsection|paragraph|sub-paragraph)\s+"
    r"\([0-9A-Za-z]+\)\((?P<label>[0-9A-Za-z]+)\)\s+"
    r"(?:is|are)\s+(?:omitted|repealed)",
    re.I,
)
_DEEP_TARGET_CONTEXTUAL_WORD_REPEAL_RE = re.compile(
    rf"(?:the\s+)?(?:word\s+)?[“\"'‘](?P<word>{_NON_QUOTE}{{1,200}})[”\"'’]\s+"
    r"(?:immediately\s+following|immediately\s+after)\s+"
    r"(?P<unit_kind>subsection|paragraph|sub-paragraph)\s+"
    r"\([0-9A-Za-z]+\)\([0-9A-Za-z]+\)\((?P<label>[0-9A-Za-z]+)\)\s+"
    r"(?:is|are)\s+(?:omitted|repealed)",
    re.I,
)
_AFTER_REFERENCE_SECTION_INSERT_RE = re.compile(
    r"after\s+(?:the\s+)?reference\s+to\s+"
    r"(?P<anchor>section\s+[0-9]+[A-Za-z]?"
    r"(?:\s*\([^)]{1,300}\))?)\s+"
    r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*[—-]\s*"
    rf"[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,700}})[”\"'’]",
    re.I,
)


def _strip_inserted_child_label(text: str) -> str:
    """Remove an explicit inserted child label while preserving single-letter words."""
    m = re.match(r"^\(?([A-Za-z]{2,}|\d+[A-Za-z]?)\)?\s+(.+)$", text.strip())
    if not m:
        return text.strip()
    return m.group(2).strip()


def _strip_leading_source_payload_label(replacement: str, *, target_label: str) -> str:
    label = target_label.strip()
    if not label:
        return replacement
    return re.sub(rf"^\s*{re.escape(label)}\s+", "", replacement, count=1)


_OMISSION_OPERAND_SEPARATOR_TOKENS = frozenset({",", "and", "the", "word", "words"})
# Words that make a preceding quote an anchor or a defined term, not an operand.
_OMISSION_ANCHOR_PREFIX_TOKENS = frozenset(
    {
        "after",
        "before",
        "between",
        "definition",
        "following",
        "followed",
        "from",
        "preceding",
        "where",
        "wherever",
    }
)
# An operand list followed by an occurrence or position qualifier selects
# particular occurrences; a plain deletion fragment cannot carry that scope.
_OMISSION_OCCURRENCE_QUALIFIER_PREFIXES = (
    "immediately",
    "preceding",
    "following",
    "before it",
    "after it",
    "before that",
    "after that",
    "where",
    "wherever",
    "in each place",
    "in both places",
    "in every place",
    "in the first",
    "in the second",
    "in the third",
    "in the fourth",
    "in the last",
    "in each case",
    "in both cases",
    "on each occasion",
    "each time",
)
# Omission clause heads: an operative verb whose operands follow it, a passive
# predicate (whose operands precede it, or follow it in "there is omitted"),
# and the "the words" noun phrase that opens a passive or implicit list.
_OMISSION_CLAUSE_HEAD_RE = compile_classifier_regex(
    r"\b(?:(?P<verb>omit(?:ting)?|repeal)"
    r"|(?P<passive>(?:is|are|shall\s+be)\s+(?:omitted|repealed))"
    r"|(?P<words>the\s+words?))\b",
    flags=re.I,
    classifier_id="uk_legislation.nlp_parser.omission_clause_head_re",
    enable_prefilter=False,
)
_QUOTED_SPAN_RE = compile_classifier_regex(
    r"“(?P<curly>[^”]{0,2000})”|\"(?P<double>[^\"]{0,2000})\"",
    classifier_id="uk_legislation.nlp_parser.quoted_span_re",
    enable_prefilter=False,
)


@dataclass(frozen=True, slots=True)
class UKOmissionClauseOperands:
    """Quoted operands of one word-omission clause and the span they occupy."""

    operands: tuple[str, ...]
    start: int
    end: int


def _is_omission_operand_separator(gap: str) -> bool:
    """True when ``gap`` only joins two quoted omission operands."""
    return all(
        token in _OMISSION_OPERAND_SEPARATOR_TOKENS
        for token in gap.replace(",", " , ").lower().split()
    )


def _quoted_operand_run(
    text: str, start: int, end: int, *, runs_to_predicate: bool
) -> UKOmissionClauseOperands | None:
    """Return the run of quoted operands opening ``text[start:end]``.

    Every gap before and between the quoted spans may only be a separator.
    With ``runs_to_predicate`` the run must reach ``end`` (a passive
    predicate); otherwise the operand set is unproved.
    """
    operands: list[str] = []
    cursor = start
    # lawvm-regex: owning_parser quoted-span tokenizer of the omission-clause production
    for match in _QUOTED_SPAN_RE.finditer(text, start, end):
        if not _is_omission_operand_separator(text[cursor : match.start()]):
            break
        operand = match.group("curly") if match.group("curly") is not None else match.group("double")
        operand = " ".join(operand.split()).strip()
        if operand:
            operands.append(operand)
        cursor = match.end()
    if not operands:
        return None
    if runs_to_predicate and not _is_omission_operand_separator(text[cursor:end]):
        return None
    tail = text[cursor:].lstrip(" ,;").lower()
    if tail.startswith(_OMISSION_OCCURRENCE_QUALIFIER_PREFIXES):
        return None
    return UKOmissionClauseOperands(operands=tuple(operands), start=start, end=cursor)


def omission_clause_operands(
    text: str, *, implicit_verb: bool = False, verbless_quoted_list: bool = False
) -> UKOmissionClauseOperands | None:
    """Return the quoted operands of the first word-omission clause in ``text``.

    Operands are the run of quoted spans directly after ``omit``/``omitting``/
    ``repeal`` or a postposed ``is/are omitted|repealed``, or between ``the
    words`` and its ``are/is repealed|omitted`` predicate, joined only by
    commas, ``and`` and ``the words``.  ``implicit_verb`` also admits a bare
    ``the words “…”`` list.  ``verbless_quoted_list`` admits a quoted list
    after a scope phrase that contains no anchor word (a repeal-table row
    whose verb is the table's).
    A quoted term, anchor, title or citation reached through any other word
    (``following``, ``after``, ``from … to``, ``in the definition of``) is
    context, never an operand.  ``text`` is whitespace-normalized by the caller.
    """
    # lawvm-regex: owning_parser clause-head tokenizer of the omission-clause production
    heads = tuple(_OMISSION_CLAUSE_HEAD_RE.finditer(text))
    for index, head in enumerate(heads):
        if head.group("verb") is not None or head.group("passive") is not None:
            run = _quoted_operand_run(text, head.end(), len(text), runs_to_predicate=False)
            if run is not None:
                return run
            continue
        predicate = next(
            (later for later in heads[index + 1 :] if later.group("passive") is not None),
            None,
        )
        if predicate is not None:
            run = _quoted_operand_run(
                text, head.end(), predicate.start(), runs_to_predicate=True
            )
            if run is not None:
                return run
        if implicit_verb:
            run = _quoted_operand_run(text, head.end(), len(text), runs_to_predicate=False)
            if run is not None:
                return run
    if not verbless_quoted_list:
        return None
    # lawvm-regex: owning_parser locates the first quoted span of a verbless list
    first = _QUOTED_SPAN_RE.search(text)
    if first is None:
        return None
    prefix_tokens = text[: first.start()].replace(",", " ").lower().split()
    if any(token in _OMISSION_ANCHOR_PREFIX_TOKENS for token in prefix_tokens):
        return None
    run = _quoted_operand_run(text, first.start(), len(text), runs_to_predicate=False)
    if run is None:
        return None
    outside = text[: run.start] + text[run.end :]
    if "“" in outside or '"' in outside:
        return None
    return run



def _definition_repeal_clause(terms_text: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Classify the quoted span list before ``is/are omitted|repealed``.

    ``“A”, “B” and “C”`` names whole definitions: ``(terms, ())``.
    ``“X”, the words “Y” and “Z”`` omits words inside definition X:
    ``((X,), (Y, Z))``.  Any other wording between the quotes proves neither
    and returns ``None``.
    """
    terms_text = " ".join(terms_text.split())
    whole = _quoted_operand_run(terms_text, 0, len(terms_text), runs_to_predicate=True)
    if whole is None:
        return None
    # lawvm-regex: owning_parser locates the defined term that opens the definition clause
    first = _QUOTED_SPAN_RE.search(terms_text)
    if first is None:
        return None
    rest = terms_text[first.end() :]
    # lawvm-regex: owning_parser gap words between the quoted spans of the definition clause
    gaps = [gap.lower() for gap in _QUOTED_SPAN_RE.split(rest)[::3]]
    if not any("word" in gap for gap in gaps):
        return whole.operands, ()
    if "word" not in gaps[0]:
        return None
    scoped = _quoted_operand_run(terms_text, first.end(), len(terms_text), runs_to_predicate=True)
    if scoped is None:
        return None
    return (whole.operands[0],), scoped.operands

def _quoted_terms(text: str) -> list[str]:
    terms: list[str] = []
    for m in _QUOTED_TERM_RE.finditer(text):
        term = next((group for group in m.groups() if group is not None), "")
        if term.strip():
            terms.append(term.strip())
    return terms


def _last_quoted_term(text: str) -> str | None:
    terms = _quoted_terms(text)
    if not terms:
        return None
    return terms[-1]


def _before_anchor_insert_joiner(inserted: str, original: str) -> str:
    if inserted.endswith((" ", "(", "/", "-")):
        return ""
    if original.startswith((" ", ",", ".", ";", ":", ")")):
        return ""
    return " "


def _replacement_preserving_following_anchor(replacement: str, anchor: str) -> str:
    payload = replacement.strip()
    following_anchor = anchor.strip()
    if not payload:
        return following_anchor
    if not following_anchor:
        return payload
    return f"{payload}{_before_anchor_insert_joiner(payload, following_anchor)}{following_anchor}"


def _first_named_group(match: re.Match[str], names: tuple[str, ...]) -> str:
    for name in names:
        value = match.group(name)
        if value is not None:
            return value
    return ""


def _extract_balanced_quoted_payload(
    text: str,
    start: int,
    *,
    max_chars: int = 700,
) -> tuple[str, int] | None:
    pos = start
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text):
        return None
    opener = text[pos]
    close_by_open = {"\u201c": "\u201d", "\u2018": "\u2019", '"': '"', "'": "'"}
    closer = close_by_open.get(opener)
    if closer is None:
        return None
    if opener == closer:
        close = text.find(closer, pos + 1, pos + max_chars + 2)
        if close < 0:
            return None
        return text[pos + 1 : close].strip(), close + 1

    depth = 1
    payload_chars: list[str] = []
    limit = min(len(text), pos + max_chars + 2)
    for index in range(pos + 1, limit):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return "".join(payload_chars).strip(), index + 1
        payload_chars.append(char)
    return None


def _before_quoted_anchor_nested_payload_insert_fragments(
    text: str,
) -> list[dict[str, str]]:
    fragments: list[dict[str, str]] = []
    for match in _BEFORE_QUOTED_ANCHOR_INSERT_PREFIX_RE.finditer(text):
        original = match.group("original").strip()
        payload = _extract_balanced_quoted_payload(text, match.end())
        if payload is None:
            continue
        inserted, _end = payload
        if not inserted or not any(quote in inserted for quote in _QUOTE_CHARS):
            continue
        joiner = _before_anchor_insert_joiner(inserted, original)
        fragments.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": UK_BEFORE_QUOTED_ANCHOR_NESTED_PAYLOAD_INSERT_RULE_ID,
            }
        )
    return fragments


def _ordinal_occurrences_from_phrase(text: str) -> tuple[str, ...]:
    occurrences: list[str] = []
    for part in re.split(r"\s*(?:,|and)\s*", text.strip(), flags=re.I):
        ordinal = _ORDINAL_OCCURRENCES.get(part.lower())
        if ordinal is None or ordinal in occurrences:
            continue
        occurrences.append(ordinal)
    return tuple(occurrences)


def _span_overlaps(span: tuple[int, int], blocked_spans: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(start < blocked_end and blocked_start < end for blocked_start, blocked_end in blocked_spans)


def _has_respectively_all_occurrences_signal(text: str) -> bool:
    return bool(_RESPECTIVELY_ALL_OCCURRENCES_SIGNAL_RE.search(text))


def _is_non_occurrence_scope_note(text: str) -> bool:
    """Return True when a parenthetical is evidence, not occurrence scope."""
    return not bool(_OCCURRENCE_SCOPE_NOTE_RE.search(text))


def _looks_like_definition_entry_payload(text: str) -> bool:
    return bool(_DEFINITION_ENTRY_PAYLOAD_RE.search(text))


def _strip_optional_child_label(text: str, label: str) -> str:
    cleaned = text.strip()
    label_pattern = re.escape(label.strip())
    if not label_pattern:
        return cleaned
    m = re.match(rf"^\(?{label_pattern}\)?\s+(.+)$", cleaned, flags=re.I)
    if not m:
        return cleaned
    return m.group(1).strip()


def _deduplicate_fragment_substitutions(subs: list[dict[str, str]]) -> list[dict[str, str]]:
    """Remove only semantically identical fragment candidates.

    ``original`` is a legacy selector serialization, not the complete
    fragment identity.  The same selector/replacement can legitimately target
    different source children, range endpoints, suffix nodes, or connector
    tails.  Collapsing those candidates before the typed fragment waist drops
    executable scope.  Keep provenance out of the key so two recognizers that
    prove the same rewrite still coalesce, but include every semantic optional
    field carried by :class:`UKTextRewriteFragment`.
    """
    deduped: list[dict[str, str]] = []
    by_key: dict[tuple[str, ...], int] = {}
    for sub in subs:
        # ``rule_id`` is provenance, not semantic identity.  All remaining
        # fields are selector/scope semantics and must participate in the key.
        key = tuple(
            str(sub.get(field) or "")
            for field in (
                "original",
                "replacement",
                "occurrence",
                "end_occurrence",
                "source_child_kind",
                "source_child_label",
                "target_suffix_kind",
                "target_suffix_label",
                "tail_connector",
            )
        )
        existing_index = by_key.get(key)
        if existing_index is None:
            by_key[key] = len(deduped)
            deduped.append(sub)
            continue
        if "rule_id" in sub and "rule_id" not in deduped[existing_index]:
            deduped[existing_index] = sub
    return deduped


def _compound_lettered_text_patch_source(text: str) -> bool:
    """Return True for one paragraph carrying lettered sibling text patches."""
    return bool(_COMPOUND_LETTERED_TEXT_PATCH_SOURCE_RE.search(text))


def _mark_compound_lettered_text_patches(
    text: str,
    subs: list[dict[str, str]],
) -> list[dict[str, str]]:
    if not subs or not _compound_lettered_text_patch_source(text):
        return subs
    marked: list[dict[str, str]] = []
    for sub in subs:
        original = str(sub.get("original") or "")
        rule_id = str(sub.get("rule_id") or "")
        if (
            rule_id == "uk_effect_for_there_is_inserted_replacement_text_patch"
            and any(quote in original for quote in _QUOTE_CHARS)
        ):
            continue
        if rule_id in {
            "",
            "uk_effect_after_quoted_anchor_insert_text_patch",
            UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID,
        }:
            marked.append(
                {
                    **sub,
                    "rule_id": _COMPOUND_LETTERED_TEXT_PATCH_RULE_ID,
                }
            )
            continue
        marked.append(sub)
    return marked


@dataclass
class UKLegalRef:
    kind: str # 'section', 'subsection', 'paragraph', 'item'
    label: str # '1', '(a)', '(i)'

@dataclass
class UKAmendmentIntent:
    operation: str # 'substitution', 'omission', 'insertion'
    scope: list[UKLegalRef]
    targets: list[str] # literal strings or ranges like FROM_X_TO_Y

def parse_fragment_substitution(text: str) -> list[dict[str, str]]:
    """Parse source-carried fragment substitutions.

    The parser is pure but callers may mutate returned fragment dictionaries
    while adding replay-specific context. The cache holds immutable typed
    fragments; serialize a fresh dict from each on every public call.
    """
    return [fragment_to_legacy_dict(f) for f in _parse_fragment_substitution_cached(text)]


def parse_fragment_substitution_typed(text: str) -> tuple[UKTextRewriteFragment, ...]:
    """Typed view of :func:`parse_fragment_substitution`.

    Returns the same fragments as ``UKTextRewriteFragment`` objects whose
    ``selector`` carries the rewrite *meaning* as a type, instead of the legacy
    ``original`` sentinel string.  It is exactly the legacy parse re-expressed:
    ``[fragment_to_legacy_dict(f) for f in parse_fragment_substitution_typed(t)]``
    equals ``parse_fragment_substitution(t)`` for every input.  Consumers that
    want to branch on selector type (e.g. ``isinstance(f.selector,
    RangeToEndSelector)``) read this surface; the legacy dict API is unchanged.

    This is now the canonical cached form, returned directly (the dict API is its
    serialization), not a per-call reconstruction.
    """
    return _parse_fragment_substitution_cached(text)


def _parse_respectively_and_anchored_inserts(text: str, subs: list[FragmentSubstitutionDict]) -> None:
    """Recognize the ``respectively`` series and anchored-insert fragment core.

    The middle recognizer group, distinguished from the leading/trailing groups
    by owning the overlap-suppression span lists (``respectively_spans`` and the
    local ``all_occurrences_multi_spans`` / ``definition_child_tail_after_anchor_spans``)
    that gate later matches against earlier ``respectively``/multi-occurrence hits.
    Reads only ``text`` and appends to ``subs`` in order.  Extracted verbatim;
    ordering and output are unchanged.
    """
    respectively_spans: list[tuple[int, int]] = []

    for m in _VARIED_BY_SUBSTITUTING_RE.finditer(text):
        originals = _quoted_terms(m.group("originals"))
        replacements = _quoted_terms(m.group("replacements"))
        if not originals or len(originals) != len(replacements):
            continue
        for original, replacement in zip(originals, replacements, strict=True):
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "occurrence": "1",
                    "rule_id": UK_VARIED_BY_SUBSTITUTING_TEXT_PATCH_RULE_ID,
                }
            )
        respectively_spans.append(m.span())

    matches_respectively_there_is_substituted = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original_1>.*?)[”\"'’]\s+and\s+"
        r"[“\"'‘](?P<original_2>.*?)[”\"'’],?\s+"
        r"wherever\s+(?:occurring|(?:these\s+expressions|they|those\s+words?)\s+"
        r"(?:occur|occurs|appear|appears)),?\s+"
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"[“\"'‘](?P<replacement_1>.*?)[”\"'’]\s+and\s+"
        r"[“\"'‘](?P<replacement_2>.*?)[”\"'’]\s+respectively\b",
        text,
        re.I,
    )
    for m in matches_respectively_there_is_substituted:
        for original_name, replacement_name in (
            ("original_1", "replacement_1"),
            ("original_2", "replacement_2"),
        ):
            subs.append(
                {
                    "original": m.group(original_name).strip(),
                    "replacement": m.group(replacement_name).strip(),
                    "rule_id": "uk_effect_respectively_all_occurrences_substitution_text_patch",
                }
            )
        respectively_spans.append(m.span())

    matches_respectively_before_replacements = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original_1>.*?)[”\"'’]\s+and\s+"
        r"[“\"'‘](?P<original_2>.*?)[”\"'’],?\s+"
        r"wherever\s+(?:occurring|(?:these\s+expressions|they|those\s+words?)\s+"
        r"(?:occur|occurs|appear|appears)),?\s+"
        r"there\s+(?:is|are|shall\s+be)\s+substituted,?\s+respectively,?\s+"
        r"[“\"'‘](?P<replacement_1>.*?)[”\"'’]\s+and\s+"
        r"[“\"'‘](?P<replacement_2>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_respectively_before_replacements:
        for original_name, replacement_name in (
            ("original_1", "replacement_1"),
            ("original_2", "replacement_2"),
        ):
            subs.append(
                {
                    "original": m.group(original_name).strip(),
                    "replacement": m.group(replacement_name).strip(),
                    "rule_id": "uk_effect_respectively_all_occurrences_substitution_text_patch",
                }
            )
        respectively_spans.append(m.span())

    matches_respectively_series_there_is_substituted = re.finditer(
        r"\bfor\s+(?P<originals>.+?)\s+"
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?P<replacements>.+?)\s+respectively\b",
        text,
        re.I,
    )
    for m in matches_respectively_series_there_is_substituted:
        originals_text = m.group("originals")
        replacements_text = m.group("replacements")
        originals = _quoted_terms(originals_text)
        replacements = _quoted_terms(replacements_text)
        if (
            len(originals) < 2
            or len(originals) != len(replacements)
            or not _has_respectively_all_occurrences_signal(originals_text)
        ):
            continue
        for original, replacement in zip(originals, replacements, strict=True):
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": "uk_effect_respectively_all_occurrences_substitution_text_patch",
                }
            )
        respectively_spans.append(m.span())

    # Pattern 1: Substitution (Multiple possible)
    # Use non-greedy match for the fragments.
    # Allow an optional comma (and whitespace) between the quoted original and “substitute”,
    # which is the standard Scottish/UK drafting style: for “X”, substitute “Y”
    matches = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s*(?:(?:(?:in both places where|wherever) it (?:occurs|appears))[”\"'’]?,?\s*)?substitute [“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches:
        if _ALTERNATE_PREIMAGE_SUBSTITUTION_RE.search(m.group(0)):
            continue
        subs.append({"original": m.group(1), "replacement": m.group(2)})

    matches_wherever_occurring_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"wherever\s+occurring,?\s+substitute\s+[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_wherever_occurring_substituted:
        subs.append(
            {
                "original": m.group(1),
                "replacement": m.group(2),
                "rule_id": "uk_effect_wherever_occurring_substitution_text_patch",
            }
        )

    matches_wherever_appearing_substituted = re.finditer(
        rf"for\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’],?\s+"
        rf"wherever\s+appearing,?\s+substitute\s+[“”\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_wherever_appearing_substituted:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_WHEREVER_APPEARING_SUBSTITUTION_RULE_ID,
            }
        )

    matches_wherever_they_occur_substituted = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?"
        r"[“\"'‘](?P<original>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’],?\s+"
        r"wherever\s+(?:(?:it|they|those\s+words?)\s+)?"
        r"(?:occurs?|appears?)"
        r"(?:\s+in\s+(?:any|an|the)\s+enactments?)?,?\s+"
        r"substitute\s+[“\"'‘](?P<replacement>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_wherever_they_occur_substituted:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement"),
                "rule_id": UK_WHEREVER_THEY_OCCUR_SUBSTITUTION_RULE_ID,
            }
        )

    for m in _UK_WHEREVER_IT_OCCURS_PASSIVE_SUBSTITUTION_RE.finditer(text):
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_wherever_occurring_substitution_text_patch",
            }
        )

    matches_wherever_occurring_passive_substituted = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?(?P<originals>.+?),?\s+"
        r"wherever\s+occurring,?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_wherever_occurring_passive_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        replacement = m.group("replacement").strip()
        for original in _quoted_terms(m.group("originals")):
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": "uk_effect_wherever_occurring_substitution_text_patch",
                }
            )

    for m in _EXCEPT_PHRASE_SUBSTITUTED_RE.finditer(text):
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=ExceptPhraseSelector(
                        m.group("original").strip(),
                        m.group("excluded").strip(),
                    ),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID,
                    occurrence="0",
                )
            )
        )

    for m in _EACH_PLACE_EXCEPT_REFERENCE_SUBSTITUTED_RE.finditer(text):
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=ExceptPhraseSelector(
                        m.group("original").strip(),
                        " ".join(m.group("excluded").split()).strip(),
                    ),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID,
                    occurrence="0",
                )
            )
        )

    for m in _WHEREVER_OTHERWISE_THAN_EXPRESSION_SUBSTITUTED_RE.finditer(text):
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=ExceptPhraseSelector(
                        m.group("original").strip(),
                        m.group("excluded").strip(),
                    ),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID,
                    occurrence="0",
                )
            )
        )

    for m in _WHEREVER_EXCEPT_CHILD_SUBSTITUTED_RE.finditer(text):
        child_kind = m.group("child_kind").strip().lower().replace("-", "")
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=ExceptChildSelector(
                        m.group("original").strip(),
                        child_kind,
                        m.group("child_label").strip(),
                    ),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID,
                    occurrence="0",
                )
            )
        )

    for m in _REFERENT_QUALIFIED_SUBSTITUTION_RE.finditer(text):
        referent = " ".join(m.group("referent").split()).strip()
        replacement = " ".join(m.group("replacement").split()).strip()
        if not referent or not replacement:
            continue
        for original in _quoted_terms(m.group("originals")):
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=ReferentQualifiedSelector(original, referent),
                        replacement=replacement,
                        rule_id=UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID,
                        occurrence="0",
                    )
                )
            )

    for m in _EACH_TIME_IT_APPEARS_SUBSTITUTION_RE.finditer(text):
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
            }
        )

    for m in _PASSIVE_QUOTED_SUBSTITUTED_RE.finditer(text):
        original_raw = m.group("original")
        replacement_raw = m.group("replacement")
        if original_raw != original_raw.strip() or replacement_raw != replacement_raw.strip():
            continue
        subs.append(
            {
                "original": original_raw.strip(),
                "replacement": replacement_raw,
                "rule_id": UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID,
            }
        )

    for m in _BARE_QUOTED_SUBSTITUTION_RE.finditer(text):
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement"),
                "rule_id": UK_BARE_QUOTED_SUBSTITUTION_RULE_ID,
            }
        )

    matches_words_in_brackets_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+in\s+brackets\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\s+"
        r"[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_words_in_brackets_substituted:
        subs.append(
            {
                "original": "TEXT_IN_BRACKETS",
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_words_in_brackets_substitution_text_patch",
            }
        )

    matches_after_words_in_brackets_inserted = re.finditer(
        r"after\s+(?:the\s+)?words?\s+in\s+brackets\s+"
        r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*[—–-]?\s*"
        r"(?P<replacement>.{1,700}?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_after_words_in_brackets_inserted:
        replacement = re.sub(r"\s+\.$", "", m.group("replacement").strip()).strip()
        if replacement:
            subs.append(
                {
                    "original": "TEXT_AFTER_WORDS_IN_BRACKETS",
                    "replacement": f" {replacement}",
                    "rule_id": UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID,
                }
            )

    matches_at_end_words_in_parentheses_inserted = (
        _AT_END_WORDS_IN_PARENTHESES_INSERTED_RE.finditer(text)
    )
    for m in matches_at_end_words_in_parentheses_inserted:
        replacement = m.group("replacement").strip()
        if replacement:
            subs.append(
                {
                    "original": "TEXT_AT_END_WORDS_IN_PARENTHESES",
                    "replacement": f" {replacement}",
                    "rule_id": UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID,
                }
            )

    for m in _AT_END_STEP_INSERTED_RE.finditer(text):
        step = m.group("step").strip().upper()
        replacement = re.sub(r"\s+\.$", "", m.group("replacement").strip()).strip()
        if step and replacement:
            subs.append(
                {
                    "original": f"TEXT_AT_END_OF_STEP{US}{step}",
                    "replacement": replacement,
                    "rule_id": UK_AT_END_STEP_INSERT_RULE_ID,
                }
            )

    for m in _BEFORE_STEP_INSERTED_RE.finditer(text):
        step = m.group("step").strip().upper()
        replacement = re.sub(r"\s+\.$", "", m.group("replacement").strip()).strip()
        if step and replacement:
            subs.append(
                {
                    "original": f"TEXT_BEFORE_STEP{US}{step}",
                    "replacement": replacement,
                    "rule_id": UK_BEFORE_STEP_INSERT_RULE_ID,
                }
            )

    for m in _AMOUNT_SPECIFIED_SUBSTITUTED_RE.finditer(text):
        replacement = m.group("replacement").strip()
        if replacement:
            subs.append(
                {
                    "original": "TEXT_UNIQUE_FEE_SUM",
                    "replacement": replacement,
                    "rule_id": UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID,
                }
            )

    all_occurrences_multi_spans: list[tuple[int, int]] = []
    matches_multi_all_occurrences_substituted = _UK_MULTI_OCCURRENCE_SUBSTITUTION_RE.finditer(text)
    for m in matches_multi_all_occurrences_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        originals = _quoted_terms(m.group("originals"))
        if len(originals) < 2:
            continue
        all_occurrences_multi_spans.append(m.span())
        replacement = m.group("replacement")
        for original in originals:
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
                }
            )
    matches_multi_wherever_occurring_substituted = (
        _UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RE.finditer(text)
    )
    for m in matches_multi_wherever_occurring_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        originals = _quoted_terms(m.group("originals"))
        if len(originals) < 2:
            continue
        all_occurrences_multi_spans.append(m.span())
        replacement = m.group("replacement")
        for original in originals:
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RULE_ID,
                }
            )

    for m in _UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RE.finditer(text):
        original = " ".join(m.group("original").split()).strip()
        replacement = " ".join(m.group("replacement").split()).strip()
        if not original or not replacement:
            continue
        subs.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            }
        )

    for m in _REFERENCE_TO_SUBSTITUTION_RE.finditer(text):
        original = " ".join(m.group("original").split()).strip()
        replacement = " ".join(m.group("replacement").split()).strip()
        if not original or not replacement:
            continue
        subs.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": UK_REFERENCE_TO_SUBSTITUTION_RULE_ID,
            }
        )

    matches_all_occurrences_substituted = re.finditer(
        r"for (?:(?:the )?words? |the\s+)?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"(?:\(\s*)?(?:in|at) (?:each|both) places?"
        r"(?:\s+(?:(?:where|that)\s+)?(?:(?:it|they|those|these)\s+words?\s+|(?:it|they)\s+)?"
        r"(?:occurs?|occurring|appears?|appear)(?:\s+in\s+[^,;]+)?)?"
        r"(?:\s*\))?,?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_all_occurrences_substituted:
        if _span_overlaps(m.span(), all_occurrences_multi_spans):
            continue
        subs.append(
            {
                "original": m.group(1),
                "replacement": m.group(2),
                "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
            }
        )

    matches_parenthetical_each_occurrence_substituted = re.finditer(
        rf"for\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*"
        r"\(\s*at\s+each\s+place\s+where\s+(?:it|they|those\s+words?)\s+"
        r"(?:occurs?|appears?)\s*\),?\s+substitute\s+"
        rf"[“”\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_parenthetical_each_occurrence_substituted:
        subs.append(
            {
                "original": m.group("original"),
                "replacement": m.group("replacement"),
                "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
            }
        )

    matches_every_reference_substituted = re.finditer(
        rf"for\s+every\s+reference\s+to\s+[“”\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s+"
        rf"substitute\s+[“”\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_every_reference_substituted:
        subs.append(
            {
                "original": m.group("original"),
                "replacement": m.group("replacement"),
                "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
            }
        )

    matches_each_case_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"in each case(?:\s+(?:where\s+)?(?:(?:it|they|those words?)\s+)"
        r"(?:occurs?|appears?))?,?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_each_case_substituted:
        subs.append(
            {
                "original": m.group("original"),
                "replacement": m.group("replacement"),
                "rule_id": "uk_effect_all_occurrences_substitution_text_patch",
            }
        )

    matches_initial_ordinal_places_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"(?:\(\s*)?in the (?P<scope>first and second|first two|first three) places?"
        r"(?:\s+(?:where\s+)?(?:it|they|those words?)\s+(?:occurs?|appear)s?)?"
        r"(?:\s*\))?,?\s+substitute\s+[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_initial_ordinal_places_substituted:
        # Emit in descending occurrence order so sequential replay changes the
        # later original occurrences before earlier ones.
        occurrences = (
            ("3", "2", "1")
            if m.group("scope").lower() == "first three"
            else ("2", "1")
        )
        for occurrence in occurrences:
            subs.append(
                {
                    "original": m.group(1),
                    "replacement": m.group(3),
                    "occurrence": occurrence,
                    "rule_id": "uk_effect_first_second_occurrence_substitution_text_patch",
                }
            )

    matches_ordinal_substituted = re.finditer(
        r"for\s+(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"[“\"'‘](.*?)[”\"'’]\s+substitute\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_ordinal_substituted:
        subs.append(
            {
                "original": m.group(2),
                "replacement": m.group(3),
                "occurrence": _ORDINAL_OCCURRENCES[m.group(1).lower()],
                "rule_id": "uk_effect_ordinal_substitution_text_patch",
            }
        )

    matches_post_quoted_ordinal_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"\(?\s*in the (first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th) place"
        r"(?:\s+(?:where\s+)?(?:it|they|those words?)\s+(?:occurs?|appear)s?)?"
        r"(?:\s*\([^)]{1,200}\))?,?\s*\)?,?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_post_quoted_ordinal_substituted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": m.group(3).strip(),
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_post_quoted_ordinal_substitution_text_patch",
            }
        )

    matches_post_quoted_where_ordinal_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"where\s+(?:(?:it|they|those words?)\s+)?"
        r"(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs?|occurring|appears?),?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_post_quoted_where_ordinal_substituted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": m.group(3).strip(),
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_post_quoted_where_ordinal_substitution_text_patch",
            }
        )

    matches_post_quoted_where_occurs_ordinal_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’],?\s+"
        r"where\s+(?:(?:it|they|those words?)\s+)"
        r"(?:occurs?|appear)s?\s+"
        r"(?:for\s+the\s+)?"
        r"(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th),?\s+"
        r"(?:time,?\s+)?"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_post_quoted_where_occurs_ordinal_substituted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": m.group(3).strip(),
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_post_quoted_where_ordinal_substitution_text_patch",
            }
        )

    matches_parenthesized_post_quoted_where_ordinal_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](.*?)[”\"'’]\s+"
        r"\(\s*where\s+(?:(?:it|they|those words?)\s+)?"
        r"(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs?|occurring|appears?)\s*\)\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_parenthesized_post_quoted_where_ordinal_substituted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": m.group(3).strip(),
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_post_quoted_where_ordinal_substitution_text_patch",
            }
        )

    matches_post_quoted_where_ordinal_occurrences_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"where\s+(?:(?:it|they|those words?)\s+)?"
        rf"(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))+)\s+"
        r"(?:occurs?|occur|occurring|appears?|appear),?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_post_quoted_where_ordinal_occurrences_substituted:
        for occurrence in sorted(
            _ordinal_occurrences_from_phrase(m.group("ordinals")),
            key=int,
            reverse=True,
        ):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "occurrence": occurrence,
                    "rule_id": UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID,
                }
            )

    matches_post_quoted_ordinal_places_occurrences_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](?P<original>.*?)[”\"'’],?\s+"
        rf"in\s+the\s+(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))+)\s+places?"
        r"\s+where\s+(?:it|they|those words?)\s+(?:occurs?|occur|appears?|appear),?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_post_quoted_ordinal_places_occurrences_substituted:
        occurrences = _ordinal_occurrences_from_phrase(m.group("ordinals"))
        if set(occurrences) == {"1", "2"}:
            continue
        for occurrence in sorted(occurrences, key=int, reverse=True):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "occurrence": occurrence,
                    "rule_id": UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID,
                }
            )

    matches_parenthesized_ordinal_places_substituted = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<original>[^”\"'’]{1,500})[”\"'’],?\s*"
        rf"\(\s*in\s+the\s+(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))+)\s+places?"
        r"(?:\s+(?:where\s+)?(?:(?:it|they|those words?)\s+)?"
        r"(?:occurs?|occur|appears?|appear))?\s*\),?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\s+"
        r"(?:(?:the\s+)?words?\s+)?[“”\"'‘](?P<replacement>[^”\"'’]{1,500})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_parenthesized_ordinal_places_substituted:
        occurrences = _ordinal_occurrences_from_phrase(m.group("ordinals"))
        if set(occurrences) == {"1", "2"}:
            continue
        for occurrence in sorted(occurrences, key=int, reverse=True):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "occurrence": occurrence,
                    "rule_id": UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID,
                }
            )

    matches_both_subsequent_occurrences_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“”\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"where\s+(?:it|they|those words?)\s+(?:appears?|appear|occurs?|occur)"
        r"\s+in\s+both\s+subsequent\s+places,?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s+[“”\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_both_subsequent_occurrences_substituted:
        for occurrence in ("3", "2"):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "occurrence": occurrence,
                    "rule_id": UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID,
                }
            )

    matches_parenthesized_nested_quote_substituted = re.finditer(
        r"for\s+[“”\"'‘]\((?P<original>[“\"'‘].*?[”\"'’])\)\s+"
        r"substitute\s+[“”\"'‘]\((?P<replacement>.*?[“\"'‘].*?[”\"'’])\)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_parenthesized_nested_quote_substituted:
        subs.append(
            {
                "original": f"({m.group('original')})",
                "replacement": f"({m.group('replacement')})",
                "rule_id": "uk_effect_parenthesized_nested_quote_substitution_text_patch",
            }
        )

    matches_definition_range_to_end_substituted = re.finditer(
        r"in the definition of [“\"'‘](.*?)[”\"'’],?\s+"
        r"for (?:the )?words? from [“\"'‘](.*?)[”\"'’] to the end"
        r"(?: of (?:the )?(?:definition|subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_range_to_end_substituted:
        subs.append(
            {
                "original": (
                    f"TEXT_IN_DEFINITION_{m.group(1).strip()}"
                    f"{US}FROM{US}{m.group(2).strip()}{US}TO_END"
                ),
                "replacement": m.group(3).strip(),
                "rule_id": "uk_effect_definition_range_to_end_substitution_text_patch",
            }
        )

    matches_unquoted_definition_range_to_end_substituted = re.finditer(
        r"in the definition of (?P<term>[^,“”\"'‘]+?),\s+"
        r"for (?:the )?words? from [“\"'‘](?P<start>.*?)[”\"'’] to the end"
        r"(?: of (?:the )?(?:definition|subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_unquoted_definition_range_to_end_substituted:
        subs.append(
            {
                "original": (
                    f"TEXT_IN_DEFINITION_{m.group('term').strip()}"
                    f"{US}FROM{US}{m.group('start').strip()}{US}TO_END"
                ),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_UNQUOTED_DEFINITION_RANGE_TO_END_SUBSTITUTION_RULE_ID,
            }
        )

    matches_definition_range_to_end_occurrence_substituted = re.finditer(
        r"in the definition of [“\"'‘](?P<term>.*?)[”\"'’],?\s+"
        r"for (?:the )?words? from [“\"'‘](?P<start>.*?)[”\"'’],?\s+"
        rf"where\s+(?:(?:it|they|those words?)\s+)?"
        rf"(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:occurs?|occurring|appear)s?,?\s+to the end"
        r"(?: of (?:the )?(?:definition|subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_range_to_end_occurrence_substituted:
        subs.append(
            {
                "original": (
                    f"TEXT_IN_DEFINITION_{m.group('term').strip()}"
                    f"{US}FROM{US}{m.group('start').strip()}{US}TO_END"
                ),
                "replacement": m.group("replacement").strip(),
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": "uk_effect_definition_range_to_end_occurrence_substitution_text_patch",
            }
        )

    matches_same_anchor_adjacent_occurrence_range_substituted = re.finditer(
        r"for (?:the )?words? from [“\"‘](?P<start>.*?)[”\"’],?"
        r"\s+where it (?P<start_ordinal>first|1st|second|2nd|third|3rd|fourth|4th)\s+occurs,?"
        r"\s+to [“\"‘](?P<end>.*?)[”\"’],?"
        r"\s+where it (?P<end_ordinal>second|2nd|third|3rd|fourth|4th|fifth|5th)\s+occurs,?"
        r"\s+substitute\s+[“\"‘](?P<replacement>.*?)[”\"’]",
        text,
        re.I,
    )
    for m in matches_same_anchor_adjacent_occurrence_range_substituted:
        start = m.group("start").strip()
        end = m.group("end").strip()
        start_occurrence = int(_ORDINAL_OCCURRENCES[m.group("start_ordinal").lower()])
        end_occurrence = int(_ORDINAL_OCCURRENCES[m.group("end_ordinal").lower()])
        if start != end or end_occurrence != start_occurrence + 1:
            continue
        subs.append(
            {
                "original": f"TEXT_FROM_{start}_TO_{end}",
                "replacement": m.group("replacement").strip(),
                "occurrence": str(start_occurrence),
                "rule_id": "uk_effect_same_anchor_adjacent_occurrence_range_substitution_text_patch",
            }
        )

    # Pattern 1aa: "for the words from 'X' to 'Y' substitute 'Z'"
    # This is a text-span replacement across the target subtree, not a
    # structural child-label range like FROM_(a)_TO_(b).
    matches_range_substituted = re.finditer(
        r"for (?:the )?words? from\s+(?:(?:the\s+)?(?P<start_pre_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+)?[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:(?:\s+where|,\s+where)(?:\s+(?:it|they|those words?))?\s+"
        r"(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs?|occurring|appears?),?)?"
        r"(?:\s+in\s+the\s+(?P<start_place_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"\s+place\s+(?:where\s+)?(?:it|they|those words?)\s+(?:occurs?|occurring|appears?),?)?"
        r"\s+to\s+(?:(?:the\s+)?(?P<end_pre_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+)?[“\"'‘](?P<end>.*?)[”\"'’]"
        r"(?:(?:,\s+where)(?:\s+(?:it|they|those words?))?\s+"
        r"(?P<end_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs?|occurring|appears?),?)?"
        r"(?:,\s+in the (?P<end_place_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"\s+place\s+(?:it|they|those words?)\s+(?:occurs?|occurring|appears?),?)?"
        r"(?:\s+\(?\s*in the (?P<range_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th) place\s*\)?)?"
        r",?\s+(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\s+"
        r"(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_range_substituted:
        if (
            m.group("ordinal")
            and m.group("end_ordinal")
            and m.group("start").strip() == m.group("end").strip()
        ):
            continue
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
            "replacement": m.group("replacement").strip(),
            "rule_id": UK_RANGE_SUBSTITUTION_RULE_ID,
        }
        if m.group("start_pre_ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("start_pre_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_substitution_text_patch"
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_substitution_text_patch"
        if m.group("start_place_ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("start_place_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_substitution_text_patch"
        if m.group("end_pre_ordinal"):
            patch["end_occurrence"] = _ORDINAL_OCCURRENCES[m.group("end_pre_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_independent_end_occurrence_substitution_text_patch"
        if m.group("end_ordinal"):
            patch["end_occurrence"] = _ORDINAL_OCCURRENCES[m.group("end_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_independent_end_occurrence_substitution_text_patch"
        if m.group("end_place_ordinal"):
            patch["end_occurrence"] = _ORDINAL_OCCURRENCES[m.group("end_place_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_independent_end_occurrence_substitution_text_patch"
        if m.group("range_ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("range_ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_substitution_text_patch"
        subs.append(patch)

    matches_range_unquoted_substituted = re.finditer(
        r"for (?:the )?words? from [“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:,\s+where(?:\s+it)?\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|occurring),?)?"
        r"\s+to [“\"'‘](?P<end>.*?)[”\"'’]"
        r"(?:,\s+where(?:\s+it)?\s+(?P<end_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|occurring),?)?"
        rf"(?:\s*\(\s*where\s+(?P<end_paren_ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:appears?|appearing|occurs?|occurring)\s*\))?"
        r",?\s+substitute\s*[—-]?\s+"
        r"(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_range_unquoted_substituted:
        replacement = re.sub(r"^[—-]\s+(?=[a-z]\b)", "", m.group("replacement").strip())
        if replacement.startswith(("“", '"', "'", "‘")):
            continue
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
            "replacement": re.sub(r"\s+\.$", "", replacement).strip(),
            "rule_id": UK_RANGE_UNQUOTED_SUBSTITUTION_RULE_ID,
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = UK_RANGE_WHERE_ORDINAL_SUBSTITUTION_RULE_ID
        if m.group("end_ordinal"):
            patch["end_occurrence"] = _ORDINAL_OCCURRENCES[m.group("end_ordinal").lower()]
            patch["rule_id"] = UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID
        if m.group("end_paren_ordinal"):
            patch["end_occurrence"] = _ORDINAL_OCCURRENCES[
                m.group("end_paren_ordinal").lower()
            ]
            patch["rule_id"] = UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID
        subs.append(patch)

    matches_bare_range_unquoted_substituted = re.finditer(
        r"(?<!words )(?<!word )\bfrom [“\"'‘](?P<start>.*?)[”\"'’]"
        r"\s+to [“\"'‘](?P<end>.*?)[”\"'’],?\s+substitute\s*[—-]?\s+"
        r"(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_bare_range_unquoted_substituted:
        replacement = m.group("replacement").strip()
        if replacement.startswith(("“", '"', "'", "‘")):
            continue
        subs.append(
            {
                "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
                "replacement": re.sub(r"\s+\.$", "", replacement).strip(),
                "rule_id": "uk_effect_bare_range_unquoted_substitution_text_patch",
            }
        )

    matches_labeled_end_range_substituted = re.finditer(
        r"for (?:(?:the )?words?\s+from\s+)?[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:,?\s+where it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears),?)?"
        r" to the end of (?P<kind>sub-?paragraph|paragraph|subsection)\s*"
        r"\((?P<label>[0-9A-Za-z]+)\),?\s+"
        r"(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\s+"
        r"[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_labeled_end_range_substituted:
        suffix_kind = m.group("kind").lower().replace("-", "")
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
            "replacement": m.group("replacement").strip(),
            "target_suffix_kind": suffix_kind,
            "target_suffix_label": m.group("label").strip(),
            "rule_id": UK_LABELED_END_RANGE_SUBSTITUTION_RULE_ID,
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
        subs.append(patch)

    matches_labeled_end_range_block_substituted = re.finditer(
        r"for (?:(?:the )?words?\s+from\s+)?[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:,?\s+where it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears),?)?"
        r" to the end of (?P<kind>sub-?paragraph|paragraph|subsection)\s*"
        r"\((?P<label>[0-9A-Za-z]+)\),?\s+"
        r"substitute(?:\s*[—-])?\s+(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_labeled_end_range_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement.startswith(("“", '"', "'", "‘")):
            continue
        suffix_kind = m.group("kind").lower().replace("-", "")
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
            "replacement": re.sub(r"\s+\.$", "", replacement).strip(),
            "target_suffix_kind": suffix_kind,
            "target_suffix_label": m.group("label").strip(),
            "rule_id": UK_LABELED_END_RANGE_SUBSTITUTION_RULE_ID,
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
        subs.append(patch)

    matches_range_to_end_substituted = re.finditer(
        r"for (?:(?P<words_prefix>(?:the\s+)?words?(?:\s+from)?\s+))?"
        r"(?:the\s+(?P<pre_ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"\s+occurrence\s+of\s+)?"
        r"[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:\s*\(\s*where\s+it\s+"
        r"(?:(?P<paren_ordinal_pre>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears)|(?:occurs|appears)\s+"
        r"(?P<paren_ordinal_post>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th))\s*\))?"
        r"(?:\s+where it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears))?"
        r" (?:(?P<to_end>to\s+(?P<end_article>the\s+)?end)"
        r"(?: of (?:(?:the|that) )?(?:subsection|paragraph|sub-paragraph|section))?|onwards),?\s+"
        r"(?P<verb>substitute|there\s+(?:is|are|shall\s+be)\s+substituted)"
        r"\s*(?P<dash>[—-])?\s+"
        r"(?:(?:the\s+)?words?\s+)?"
        r"[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_range_to_end_substituted:
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
            "replacement": m.group("replacement").strip(),
        }
        if m.group("verb").lower().startswith("there"):
            patch["rule_id"] = "uk_effect_range_to_end_there_is_substituted_text_patch"
        elif m.group("dash"):
            patch["rule_id"] = UK_RANGE_TO_END_QUOTED_DASH_SUBSTITUTION_RULE_ID
        elif m.group("to_end") and not m.group("end_article"):
            patch["rule_id"] = UK_RANGE_TO_END_MISSING_THE_SUBSTITUTION_RULE_ID
        elif not m.group("words_prefix"):
            patch["rule_id"] = UK_RANGE_TO_END_BARE_QUOTED_SUBSTITUTION_RULE_ID
        paren_ordinal = m.group("paren_ordinal_pre") or m.group("paren_ordinal_post")
        if paren_ordinal:
            patch["rule_id"] = "uk_effect_range_to_end_parenthetical_occurrence_substitution_text_patch"
        ordinal = m.group("ordinal") or m.group("pre_ordinal") or paren_ordinal
        if ordinal:
            patch["occurrence"] = _ORDINAL_OCCURRENCES[ordinal.lower()]
        subs.append(patch)

    matches_anchor_to_end_substituted = re.finditer(
        r"(?<!words )(?<!word )\bfrom [“\"'‘](.*?)[”\"'’] to the end"
        r"(?: of (?:(?:the|that) )?(?:subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_anchor_to_end_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeToEndSelector(m.group(1).strip()),
                    replacement=m.group(2).strip(),
                    rule_id="uk_effect_anchor_to_end_substitution_text_patch",
                )
            )
        )

    matches_quoted_anchor_to_end_block_substituted = re.finditer(
        r"for\s+[“\"'‘](.*?)[”\"'’]\s+to the end"
        r"(?: of (?:the )?(?:subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute[—-]?\s+(.+)$",
        text,
        re.I,
    )
    for m in matches_quoted_anchor_to_end_block_substituted:
        replacement = m.group(2).strip()
        if replacement:
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=RangeToEndSelector(m.group(1).strip()),
                        replacement=replacement,
                        rule_id="uk_effect_quoted_anchor_to_end_block_substitution_text_patch",
                    )
                )
            )

    matches_quoted_words_anchor_to_end_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+[“\"'‘](?P<anchor>.*?)[”\"'’]\s+to the end"
        r"(?: of (?:the )?(?:subsection|paragraph|sub-paragraph|section))?"
        r",?\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_quoted_words_anchor_to_end_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeToEndSelector(m.group("anchor").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_quoted_words_anchor_to_end_substitution_text_patch",
                )
            )
        )

    matches_anchor_to_end_block_substituted = re.finditer(
        r"(?:for (?:the )?words?\s+)?(?:from\s+)?[“\"'‘](.*?)[”\"'’]"
        r"(?:\s+to\s+the\s+end(?: of (?:(?:the|that) )?(?:subsection|paragraph|sub-paragraph|section))?|\s+onwards)"
        r",?\s+substitute\s*[—-]?\s+(.+?)(?:\s+[.;])?$",
        text,
        re.I,
    )
    for m in matches_anchor_to_end_block_substituted:
        replacement = m.group(2).strip()
        if replacement and not replacement.startswith(("“", '"', "'", "‘")):
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=RangeToEndSelector(m.group(1).strip()),
                        replacement=replacement,
                        rule_id=UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID,
                    )
                )
            )

    matches_words_following_anchor_block_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+following\s+[“\"'‘](?P<anchor>.*?)[”\"'’]"
        r"\s+substitute\s*[—-]?\s+(?P<replacement>.+?)(?:\s*[.;])?$",
        text,
        re.I,
    )
    for m in matches_words_following_anchor_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement and not replacement.startswith(("“", '"', "'", "‘")):
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=AfterAnchorToEndSelector(m.group("anchor").strip()),
                        replacement=replacement,
                        rule_id=UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID,
                    )
                )
            )

    matches_range_to_end_open_quote_block_substituted = re.finditer(
        r"for (?:the )?words? from [“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:\s+where it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears))?"
        r" to the end(?: of (?:(?:the|that) )?(?:subsection|paragraph|sub-paragraph|section))?,?\s+"
        r"substitute\s+[“\"'‘]\s*[—-]\s+(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_range_to_end_open_quote_block_substituted:
        replacement = m.group("replacement").strip()
        if not replacement or replacement.endswith(("”", '"', "'", "’")):
            continue
        occurrence = (
            _ORDINAL_OCCURRENCES[m.group("ordinal").lower()] if m.group("ordinal") else ""
        )
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeToEndSelector(m.group("start").strip()),
                    replacement=re.sub(r"\s+\.$", "", replacement).strip(),
                    rule_id="uk_effect_range_to_end_open_quote_block_substitution_text_patch",
                    occurrence=occurrence,
                )
            )
        )

    matches_range_to_end_block_substituted = re.finditer(
        r"for (?:the )?words? from [“\"'‘](?P<start>.*?)[”\"'’]"
        r",?\s+where it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears),?"
        r"\s+to the end(?: of (?:(?:the|that) )?(?:subsection|paragraph|sub-paragraph|section))?,?\s+"
        r"substitute(?:\s*[—-])?\s+(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_range_to_end_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement.startswith(("“", '"', "'", "‘")):
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeToEndSelector(m.group("start").strip()),
                    replacement=re.sub(r"\s+\.$", "", replacement).strip(),
                    rule_id=UK_RANGE_TO_END_ORDINAL_BLOCK_SUBSTITUTION_RULE_ID,
                    occurrence=_ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                )
            )
        )

    definition_child_tail_after_anchor_spans: list[tuple[int, int]] = []
    matches_definition_child_tail_after_anchor_substituted = re.finditer(
        r"in the definition of\s+(?:the\s+)?[“\"'‘](?P<term>.*?)[”\"'’]"
        r"\s*,?\s+in the words following\s+"
        r"(?P<child_kind>paragraph|sub-paragraph|subsection)\s+\((?P<child_label>[0-9A-Za-z]+)\)"
        r"\s*,?\s+for (?:the )?words? (?:after|following) [“\"'‘](?P<anchor>.*?)[”\"'’]"
        r"\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_child_tail_after_anchor_substituted:
        term = m.group("term").strip()
        child_kind = m.group("child_kind").strip().lower().replace("-", "")
        child_label = m.group("child_label").strip()
        anchor = m.group("anchor").strip()
        replacement = m.group("replacement").strip()
        if not term or not child_kind or not child_label or not anchor:
            continue
        definition_child_tail_after_anchor_spans.append(m.span())
        subs.append(
            {
                "original": (
                    f"TEXT_IN_DEFINITION_CHILD_TAIL{US}{term}{US}{child_kind}"
                    f"{US}{child_label}{US}AFTER{US}{anchor}{US}TO_END"
                ),
                "replacement": replacement,
                "rule_id": UK_DEFINITION_CHILD_TAIL_AFTER_ANCHOR_TO_END_RULE_ID,
            }
        )

    for m in _AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTED_RE.finditer(text):
        anchor = m.group("anchor").strip()
        final_word = m.group("final_word").strip()
        replacement = m.group("replacement").strip()
        if not anchor or not final_word or not replacement:
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterAnchorBeforeFinalWordSelector(anchor, final_word),
                    replacement=replacement,
                    rule_id=UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID,
                )
            )
        )

    matches_after_anchor_substituted = re.finditer(
        r"for (?:the )?words? (?:after|following) [“\"'‘](.*?)[”\"'’]"
        r"\s+substitute\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_anchor_substituted:
        if any(start <= m.start() and m.end() <= end for start, end in definition_child_tail_after_anchor_spans):
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterAnchorToEndSelector(m.group(1).strip()),
                    replacement=m.group(2).strip(),
                    rule_id="uk_effect_after_anchor_to_end_substitution_text_patch",
                )
            )
        )

    matches_after_anchor_passive_substituted = re.finditer(
        r"for (?:the )?words? (?:after|following) [“\"'‘]"
        rf"(?P<anchor>{_NON_QUOTE}{{1,500}})[”\"'’]"
        r"\s+there\s+(?:is|are|shall\s+be)\s+substituted"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘]"
        rf"(?P<replacement>{_NON_QUOTE}{{1,1000}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_anchor_passive_substituted:
        if any(start <= m.start() and m.end() <= end for start, end in definition_child_tail_after_anchor_spans):
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterAnchorToEndSelector(m.group("anchor").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_after_anchor_to_end_passive_substitution_text_patch",
                )
            )
        )

    matches_after_anchor_unquoted_substituted = re.finditer(
        r"for (?:the )?words? (?:after|following) [“\"'‘]"
        rf"(?P<anchor>{_NON_QUOTE}{{1,250}})[”\"'’]"
        r"\s+substitute(?:\s*[—-])?\s+(?![“\"'‘])"
        r"(?P<replacement>[\s\S]{1,1800}?)\s*$",
        text,
        re.I,
    )
    for m in matches_after_anchor_unquoted_substituted:
        if any(
            start <= m.start() and m.end() <= end
            for start, end in definition_child_tail_after_anchor_spans
        ):
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterAnchorToEndSelector(m.group("anchor").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID,
                )
            )
        )



    matches_opening_words_substituted = re.finditer(
        r"for (?:the )?opening words substitute [“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_opening_words_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=OpeningWordsSelector(),
                    replacement=m.group(1).strip(),
                    rule_id="uk_effect_opening_words_substitution_text_patch",
                )
            )
        )

    matches_words_before_quoted_anchor_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+before\s+"
        r"(?:“(?P<anchor_curly>[^”]{1,500})”|\"(?P<anchor_double>[^\"]{1,500})\"|"
        r"‘(?P<anchor_left_single>[^’]{1,500})’|'(?P<anchor_single>[^']{1,500})')"
        r"\s+substitute\s+"
        r"(?:“(?P<replacement_curly>[^”]{1,1000})”|\"(?P<replacement_double>[^\"]{1,1000})\"|"
        r"‘(?P<replacement_left_single>[^’]{1,1000})’|'(?P<replacement_single>[^']{1,1000})')"
        r"(?:\s*,?\s*(?:and)?\s*[.;]?)?",
        text,
        re.I,
    )
    for m in matches_words_before_quoted_anchor_substituted:
        anchor = _first_named_group(
            m,
            ("anchor_curly", "anchor_double", "anchor_left_single", "anchor_single"),
        ).strip()
        replacement = _first_named_group(
            m,
            (
                "replacement_curly",
                "replacement_double",
                "replacement_left_single",
                "replacement_single",
            ),
        ).strip()
        if not anchor:
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", anchor),
                    replacement=_replacement_preserving_following_anchor(replacement, anchor),
                    rule_id=UK_WORDS_BEFORE_QUOTED_ANCHOR_SUBSTITUTION_RULE_ID,
                )
            )
        )

    matches_words_before_child_substituted = re.finditer(
        r"for (?:the )?words? before "
        r"(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\),?\s+"
        r"substitute\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_words_before_child_substituted:
        unit_kind = m.group(1).lower().replace("-", "")
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=BeforeChildSelector(unit_kind, m.group(2).strip()),
                    replacement=m.group(3).strip(),
                    rule_id=UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID,
                )
            )
        )

    matches_words_before_type_substituted = re.finditer(
        r"for (?:the )?words? before Type\s+(?P<label>[0-9A-Z]{1,4}),?\s+"
        r"substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_words_before_type_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=BeforeChildSelector("type", m.group("label").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id=UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID,
                )
            )
        )

    matches_words_before_child_block_substituted = re.finditer(
        r"for (?:the )?words? before "
        r"(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\),?\s+"
        r"substitute\s*[—-]\s+(?P<replacement>.+?)(?:\s+[.;])?$",
        text,
        re.I,
    )
    for m in matches_words_before_child_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement.startswith(("“", '"', "'", "‘")):
            continue
        target_label_match = re.search(
            r"\bin\s+(?:paragraph|sub-paragraph|subsection)\s+\((?P<label>[0-9A-Za-z]+)\)\s*$",
            text[: m.start()],
            re.I,
        )
        if target_label_match:
            replacement = _strip_leading_source_payload_label(
                replacement,
                target_label=target_label_match.group("label"),
            )
        unit_kind = m.group(1).lower().replace("-", "")
        subs.append(
            {
                "original": f"TEXT_BEFORE_CHILD_{unit_kind}_{m.group(2).strip()}",
                "replacement": re.sub(r"\s+\.$", "", replacement).strip(),
                "rule_id": UK_BEFORE_CHILD_BLOCK_SUBSTITUTION_RULE_ID,
            }
        )

    matches_for_there_is_inserted = re.finditer(
        r"for [“\"'‘]([^“”\"'‘’]*?)[”\"'’]\s+"
        r"there\s+(?:is|are|shall\s+be)\s+inserted\s+"
        r"[“\"'‘]([^“”\"'‘’]*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_for_there_is_inserted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": m.group(2).strip(),
                "rule_id": "uk_effect_for_there_is_inserted_replacement_text_patch",
            }
        )

    matches_for_insert = re.finditer(
        r"for [“\"'‘](.*?)[”\"'’]\s+insert\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_for_insert:
        original = m.group(1).strip()
        inserted = m.group(2).strip()
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_for_insert_text_insertion_patch",
            }
        )

    matches_from_beginning_substituted = re.finditer(
        r"(?:for|from)\s+(?:the\s+)?words?\s+from\s+the\s+beginning\s+to\s+"
        r"[“\"'‘](.*?)[”\"'’]\s+substitute\s+[“\"'‘](.*)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_from_beginning_substituted:
        subs.append(
            {
                "original": f"TEXT_FROM__TO_{m.group(1).strip()}",
                "replacement": m.group(2).strip(),
            }
        )

    for m in _FROM_BEGINNING_ACTIVE_COMMA_SUBSTITUTED_RE.finditer(text):
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_from_beginning_passive_substitution_text_patch",
                )
            )
        )

    matches_from_beginning_active_substituted = re.finditer(
        r"\bfrom\s+the\s+beginning"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        rf"\s+to\s+(?:the\s+)?words?\s+[“\"'‘](?P<end>{_NON_QUOTE}{{1,500}})[”\"'’]\s+"
        r"substitute\s+(?:(?:the\s+)?words?\s+)?"
        rf"[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,700}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_from_beginning_active_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_from_beginning_passive_substitution_text_patch",
                )
            )
        )

    matches_bare_from_beginning_end_occurrence_substituted = re.finditer(
        r"\bfrom\s+the\s+beginning\s+to\s+"
        r"[“\"'‘](?P<end>.*?)[”\"'’]\s+"
        r"where\s+it\s+(?:(?P<ordinal_pre>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:occurs|appears)|(?:occurs|appears)\s+"
        r"(?P<ordinal_post>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)),?\s+"
        r"substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_bare_from_beginning_end_occurrence_substituted:
        ordinal = m.group("ordinal_pre") or m.group("ordinal_post")
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_from_beginning_end_anchor_occurrence_substitution_text_patch",
                    occurrence=_ORDINAL_OCCURRENCES[ordinal.lower()],
                )
            )
        )

    matches_from_beginning_passive_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+from\s+the\s+beginning"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’]\s+"
        r"(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_from_beginning_passive_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_from_beginning_passive_substitution_text_patch",
                )
            )
        )

    matches_from_beginning_there_shall_be_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+from\s+the\s+beginning"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’]\s+"
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_from_beginning_there_shall_be_substituted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement=m.group("replacement").strip(),
                    rule_id="uk_effect_from_beginning_passive_substitution_text_patch",
                )
            )
        )

    matches_from_beginning_unit_block_substituted = re.finditer(
        r"for\s+(?:the\s+)?words?\s+from\s+the\s+beginning"
        r"\s+of\s+(?:(?:the|that)\s+)?"
        r"(?:subsection|paragraph|sub-paragraph|section)(?:\s*[0-9A-Za-z]+)?(?:\s*\([0-9A-Za-z]+\))*"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’]\s+"
        r"substitute\s*[—-]?\s+(?P<replacement>.+?)(?:\s*[.;])?$",
        text,
        re.I,
    )
    for m in matches_from_beginning_unit_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement and not replacement.startswith(("“", '"', "'", "‘")):
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=RangeFromToSelector("", m.group("end").strip()),
                        replacement=replacement,
                        rule_id="uk_effect_from_beginning_block_substitution_text_patch",
                    )
                )
            )

    matches_ordinal_paragraph_range_substituted = re.finditer(
        rf"for\s+(?:the\s+)?(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))+)\s+"
        r"(?:sub-?paragraphs?|paragraphs?)\s+substitute\s*[—-]?\s+"
        r"(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_ordinal_paragraph_range_substituted:
        occurrences = tuple(int(value) for value in _ordinal_occurrences_from_phrase(m.group("ordinals")))
        if not occurrences or sorted(occurrences) != list(range(min(occurrences), max(occurrences) + 1)):
            continue
        replacement = m.group("replacement").strip()
        if replacement:
            subs.append(
                {
                    "original": f"TEXT_PARAGRAPHS_{min(occurrences)}_TO_{max(occurrences)}",
                    "replacement": replacement,
                    "rule_id": UK_ORDINAL_PARAGRAPH_RANGE_SUBSTITUTION_RULE_ID,
                }
            )

    matches_from_beginning_omitted = re.finditer(
        r"omit\s+(?:(?:the\s+)?words?\s+)?from\s+the\s+beginning"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_from_beginning_omitted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=RangeFromToSelector("", m.group("end").strip()),
                    replacement="",
                    rule_id=UK_FROM_BEGINNING_OMISSION_RULE_ID,
                )
            )
        )

    matches_from_beginning_block_substituted = re.finditer(
        r"(?:for|from)\s+(?:the\s+)?words?\s+from\s+the\s+beginning\s+to\s+"
        r"[“\"'‘](.*?)[”\"'’]\s+substitute\s*[—-]?\s+(.+?)(?:\s+[.;])?$",
        text,
        re.I,
    )
    for m in matches_from_beginning_block_substituted:
        replacement = m.group(2).strip()
        replacement_prefix = text[m.start() : m.start(2)]
        quoted_replacement = replacement.startswith(tuple(_QUOTE_CHARS))
        if quoted_replacement and not re.search(r"substitute\s*[—-]\s*$", replacement_prefix, re.I):
            continue
        closing_quote = {"“": "”", '"': '"', "'": "'", "‘": "’"}.get(replacement[:1])
        if closing_quote and replacement.endswith(closing_quote):
            replacement = replacement[1:-1].strip()
        if replacement:
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=RangeFromToSelector("", m.group(1).strip()),
                        replacement=replacement,
                        rule_id="uk_effect_from_beginning_block_substitution_text_patch",
                    )
                )
            )

    matches_proviso_child_substituted = re.finditer(
        r"for\s+paragraph\s+\(?([a-zA-Z0-9]+)\)?\s+of\s+the\s+proviso\s+substitute\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_proviso_child_substituted:
        subs.append(
            {
                "original": f"TEXT_PROVISO_CHILD_{m.group(1).strip()}",
                "replacement": m.group(2).strip(),
                "rule_id": "uk_effect_proviso_child_substitution_text_patch",
            }
        )

    matches_paragraphs_substituted = re.finditer(
        r"for\s+paragraphs?\s+(?P<labels>[a-zA-Z0-9\s\(\),&and]+)\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_paragraphs_substituted:
        labels_str = m.group("labels")
        labels = [lbl.strip("() ") for lbl in re.split(r",|\band\b|&", labels_str) if lbl.strip()]
        if labels:
            labels_suffix = "_".join(labels)
            subs.append(
                {
                    "original": f"TEXT_REPLACE_CHILDREN_PARAGRAPH_{labels_suffix}",
                    "replacement": m.group("replacement").strip(),
                    "rule_id": "uk_effect_paragraphs_range_substitution_text_patch",
                }
            )

    # Pattern 1a: "for the words 'X' are substituted the words 'Y'"
    matches_are_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’](?:\s*\([^)]*\))?\s+(?:is|are|shall\s+be)\s+substituted\s+(?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_are_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append({"original": m.group(1), "replacement": m.group(2)})

    matches_preposed_passive_substituted = re.finditer(
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"for\s+(?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"(?:(?:the )?words? )?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_preposed_passive_substituted:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_preposed_passive_substitution_text_patch",
            }
        )

    matches_missing_space_there_is_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]"
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?:(?:the )?words? )?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_missing_space_there_is_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_missing_space_there_is_substituted_text_patch",
            }
        )

    matches_there_is_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’](?:\s*\([^)]*\))?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+(?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_there_is_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append({"original": m.group(1), "replacement": m.group(2)})

    matches_target_qualified_passive_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"in\s+(?:paragraph|sub-paragraph|subsection)\s+\(?[A-Za-z0-9]+\)?,?\s+"
        r"there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?:(?:the )?words? )?[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_target_qualified_passive_substituted:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_target_qualified_passive_substitution_text_patch",
            }
        )

    matches_dangling_passive_substitution_quote = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]"
        r"(?:\s*\([^)]*\))?\s+there\s+(?:is|are|shall\s+be)\s+substituted\s+"
        r"(?:(?:the )?words? )?[“\"'‘](?P<replacement>[^”\"'’]+?)\s*$",
        text,
        re.I,
    )
    for m in matches_dangling_passive_substitution_quote:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_DANGLING_PASSIVE_SUBSTITUTION_QUOTE_RULE_ID,
            }
        )

    matches_dangling_active_substitution_quote = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]"
        r"(?:\s*\([^)]*\))?\s+substitute\s+"
        r"(?:(?:the )?words? )?[“\"'‘](?P<replacement>[^”\"'’]+?)\s*$",
        text,
        re.I,
    )
    for m in matches_dangling_active_substitution_quote:
        if _span_overlaps(m.span(), respectively_spans):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_DANGLING_ACTIVE_SUBSTITUTION_QUOTE_RULE_ID,
            }
        )


def _parse_leading_substitutions(text: str, subs: list[FragmentSubstitutionDict]) -> None:
    """Recognize the leading ``for "X" substitute "Y"`` substitution family.

    The first contiguous group of independent ``re.finditer`` recognizers in the
    fragment parser, covering the core quoted-anchor substitution forms before
    the ``respectively`` overlap-suppression machinery begins.  Reads only
    ``text`` (already UK-normalized by the caller) and appends to ``subs`` in
    order.  Extracted verbatim; ordering and output are unchanged.
    """
    lower_text = text.lower()
    if "replace" in lower_text and " with " in lower_text:
        for m in _IMPERATIVE_REPLACE_REFERENCE_SUBSTITUTION_RE.finditer(text):
            ordinal = m.group("ordinal").lower()
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "occurrence": _ORDINAL_OCCURRENCES[ordinal],
                    "rule_id": UK_IMPERATIVE_REPLACE_REFERENCE_SUBSTITUTION_RULE_ID,
                }
            )

        for m in _IMPERATIVE_REPLACE_WITH_SUBSTITUTION_RE.finditer(text):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": m.group("replacement").strip(),
                    "rule_id": UK_IMPERATIVE_REPLACE_WITH_SUBSTITUTION_RULE_ID,
                }
            )

    matches_nested_quote_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.+)[”\"'’],?\s+"
        r"substitute\s*[—-]?\s+[“\"'‘](?P<replacement>.+)[”\"'’]\s*[,;]?$",
        text,
        re.I,
    )
    for m in matches_nested_quote_substituted:
        original = m.group("original").strip()
        replacement = m.group("replacement").strip()
        if any(q in original + replacement for q in ("“", "”", '"', "‘", "’", "'")) and not re.search(
            r"\b(?:in both places where|wherever)\b",
            original,
            re.I,
        ):
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": "uk_effect_nested_quote_substitution_text_patch",
                }
            )

    matches_quoted_dash_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"substitute\s*[—-]\s+[“\"'‘](?P<replacement>.*?)[”\"'’]\s*[,;]?$",
        text,
        re.I,
    )
    for m in matches_quoted_dash_substituted:
        original = m.group("original").strip()
        replacement = m.group("replacement").strip()
        if original and replacement:
            subs.append(
                {
                    "original": original,
                    "replacement": replacement,
                    "rule_id": UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID,
                }
            )

    matches_quoted_anchor_block_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"substitute\s*[—-]?\s+(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_quoted_anchor_block_substituted:
        replacement = m.group("replacement").strip()
        if replacement and not replacement.startswith(("“", '"', "'", "‘")):
            subs.append(
                {
                    "original": m.group("original").strip(),
                    "replacement": re.sub(r"\s+\.$", "", replacement).strip(),
                    "rule_id": "uk_effect_quoted_anchor_block_substitution_text_patch",
                }
            )

    for m in _UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RE.finditer(text):
        original = m.group("original").strip(" \t\r\n,.;")
        if _UNQUOTED_ANCHOR_STRUCTURAL_PREFIX_RE.match(original):
            continue
        subs.append(
            {
                "original": original,
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID,
            }
        )

    for m in _ALTERNATE_PREIMAGE_SUBSTITUTION_RE.finditer(text):
        originals = tuple(
            part.strip()
            for part in (m.group("original"), m.group("alternate"))
            if part.strip()
        )
        if len(originals) < 2:
            continue
        subs.append(
            {
                "original": f"TEXT_ALTERNATE_UNIQUE{US}{US.join(originals)}",
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_ALTERNATE_PREIMAGE_SUBSTITUTION_RULE_ID,
            }
        )

    for m in _QUOTED_SUBSTITUTION_SCOPE_NOTE_RE.finditer(text):
        if not _is_non_occurrence_scope_note(m.group("scope_note")):
            continue
        if _ALTERNATE_PREIMAGE_SCOPE_NOTE_RE.match(m.group("scope_note")):
            # Owned by the alternate-preimage rule; do not double-emit.
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID,
            }
        )

    matches_child_qualified_quoted_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"in\s+(?P<child_kind>paragraph|sub-paragraph|subsection|section)\s+"
        r"\(?(?P<child_label>[0-9A-Za-z]+)\)?\s+"
        r"substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_child_qualified_quoted_substituted:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "source_child_kind": m.group("child_kind").strip().lower(),
                "source_child_label": m.group("child_label").strip(),
                "rule_id": "uk_effect_child_qualified_quoted_substitution_text_patch",
            }
        )

    matches_mixed_body_heading_all_occurrences_substituted = re.finditer(
        r"for (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s*"
        r"\((?P<scope>[^)]*\bin\s+each\s+place\b[^)]*)\)\s+"
        r"substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I | re.S,
    )
    for m in matches_mixed_body_heading_all_occurrences_substituted:
        # The archived drafting family uses both ``in the heading`` and
        # ``including the heading`` (often after ``in each place it appears``).
        # They carry the same typed mixed body/heading scope; treating the
        # latter as an unrelated parenthetical all-occurrences patch leaves a
        # deterministic source instruction unlowered.
        heading_scope = r"\bin\s+(?:the\s+)?(?:italic\s+)?heading\b"
        including_heading_scope = (
            r"\bincluding\s+(?:in\s+)?(?:the\s+)?(?:italic\s+)?heading\b"
        )
        excluded_heading_scope = (
            r"\bexcept\s+(?:in\s+)?(?:the\s+)?(?:italic\s+)?heading\b"
        )
        scope_text = m.group("scope")
        if re.search(excluded_heading_scope, scope_text, re.I):
            # ``except in the heading`` is an exclusion, not evidence that the
            # same replacement owns the heading facet.
            continue
        if not (
            re.search(heading_scope, scope_text, re.I)
            or re.search(including_heading_scope, scope_text, re.I)
            or re.search(heading_scope, text[: m.start()], re.I)
            or re.search(including_heading_scope, text[: m.start()], re.I)
        ):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_MIXED_BODY_HEADING_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            }
        )

    matches_mixed_body_heading_each_place_substituted = re.finditer(
        rf"for\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s+"
        r"in\s+(?:each|both)\s+places?\s*"
        r"\((?P<scope>[^)]{1,300}\bheading\b[^)]{0,300})\)\s+"
        rf"substitute\s+[“\"'‘](?P<replacement>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_mixed_body_heading_each_place_substituted:
        if not re.search(r"\b(?:including\s+)?(?:in\s+)?(?:the\s+)?(?:italic\s+)?heading\b", m.group("scope"), re.I):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_MIXED_BODY_HEADING_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            }
        )

    matches_mixed_body_heading_substituted = re.finditer(
        r"for\s+(?:(?:the\s+)?words?\s+)?"
        r"[“\"'‘](?P<original>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’]\s*"
        r"\((?P<scope>[^)]{1,500})\)\s+substitute\s+"
        r"[“\"'‘](?P<replacement>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’]",
        text,
        re.I | re.S,
    )
    for m in matches_mixed_body_heading_substituted:
        scope = m.group("scope")
        if re.search(r"\bin\s+each\s+place\b", scope, re.I):
            continue
        if not re.search(r"\bincluding\s+in\s+(?:the\s+)?(?:italic\s+)?heading\b", scope, re.I):
            continue
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": UK_MIXED_BODY_HEADING_SUBSTITUTION_RULE_ID,
            }
        )

    matches_respectively_all_occurrences_substituted = re.finditer(
        r"[“\"](?P<original_1>.*?)[”\"]\s+and\s+"
        r"[“\"](?P<original_2>.*?)[”\"],?\s+"
        r"wherever\s+(?:these\s+expressions|they|those\s+words?)\s+"
        r"(?:occur|occurs|appear|appears),?\s+"
        r"become,?\s+respectively,?\s+"
        r"[“\"](?P<replacement_1>.*?)[”\"]\s+and\s+"
        r"[“\"](?P<replacement_2>.*?)[”\"]",
        text,
        re.I,
    )
    for m in matches_respectively_all_occurrences_substituted:
        for original_name, replacement_name in (
            ("original_1", "replacement_1"),
            ("original_2", "replacement_2"),
        ):
            subs.append(
                {
                    "original": m.group(original_name).strip(),
                    "replacement": m.group(replacement_name).strip(),
                    "rule_id": "uk_effect_respectively_all_occurrences_substitution_text_patch",
                }
            )


def _parse_trailing_inserts(text: str, subs: list[FragmentSubstitutionDict]) -> None:
    """Recognize the trailing insertion fragment family.

    A contiguous group of independent ``re.finditer`` recognizers for the
    ``insert`` / ``replaced with`` / anchored-insert drafting forms.  Reads
    only ``text`` and appends fragment dicts to ``subs`` in order.  Extracted
    verbatim from ``_parse_fragment_substitution_cached``; ordering and output
    are unchanged.
    """
    matches_is_replaced_with = re.finditer(
        r"(?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’]\s+(?:is|are)\s+replaced\s+with\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_is_replaced_with:
        subs.append(
            {
                "original": m.group(1),
                "replacement": m.group(2),
                "rule_id": UK_IS_REPLACED_WITH_SUBSTITUTION_RULE_ID,
            }
        )

    # A single instruction may explicitly apply the same quoted insertion to
    # a provision heading and to its numbered child (for example, ``in the
    # heading and in subsection (1), after “250” insert “, 252A”``).  Preserve
    # one typed fragment carrying the split witness; the lowering seam emits
    # the body and heading operations separately.  The generic anchor parser
    # below is skipped only for this bounded overlap, so it cannot duplicate
    # the fragment or collapse the two proven scopes into one body write.
    mixed_body_heading_insert = _MIXED_BODY_HEADING_INSERT_RE.search(text)
    if mixed_body_heading_insert is not None:
        original = mixed_body_heading_insert.group("original").strip()
        inserted = mixed_body_heading_insert.group("inserted")
        if original and inserted.strip():
            joiner = (
                ""
                if original.endswith((" ", "\t", "\n", "\r"))
                or inserted.startswith((" ", ",", ".", ";", ":", ")"))
                else " "
            )
            subs.append(
                {
                    "original": original,
                    "replacement": f"{original}{joiner}{inserted}",
                    "rule_id": UK_MIXED_BODY_HEADING_INSERT_SPLIT_RULE_ID,
                }
            )

    # Pattern 1b: Insertion after a quoted fragment.
    # Treat this as a text replacement on the matched fragment so replay can
    # materialize the inserted words without inventing structural descendants.
    matches_opening_words_after_insert = re.finditer(
        rf"after (?:(?:the )?words? )?[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]"
        r"\s*,?\s+in the opening words"
        r"\s*,?\s+(?:there is inserted|there are inserted|there shall be inserted|insert)"
        rf"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_opening_words_after_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=OpeningWordsAfterAnchorSelector(original),
                    replacement=f"{original}{joiner}{inserted}",
                    rule_id="uk_effect_opening_words_after_quoted_anchor_insert_text_patch",
                )
            )
        )

    matches_after_include = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]"
        r"(?:\s+\([^)]*(?:\([^)]*\)[^)]*)*\))?"
        r"\s*,?\s+include\b"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_include:
        if re.search(r"in the definition of [“\"'‘].*?[”\"'’],?\s*$", text[: m.start()], re.I):
            continue
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": UK_AFTER_QUOTED_ANCHOR_INCLUDE_INSERT_RULE_ID,
            }
        )

    matches_after_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’]"
        r"(?:\s+\([^)]*(?:\([^)]*\)[^)]*)*\))?"
        r"(?P<all_occurrences>,?\s+(?:wherever\s+occurring|"
        r"in (?:(?:each|both) places?|each place|each of the two places)"
        r"(?:\s+(?:(?:where|that)\s+)?(?:(?:it|they|those|these)\s+words?\s+|(?:it|they)\s+)?"
        r"(?:occurs?|occurring|appear)s?(?:\s+in\s+[^,;]+)?)?))?"
        r"(?P<insert_separator>\s*,?\s+)(?:there is inserted|there are inserted|there shall be inserted|there is entered|there are entered|there shall be entered|insert|enter)"
        r"(?:\s*,)?(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_insert:
        if (
            mixed_body_heading_insert is not None
            and m.start() < mixed_body_heading_insert.end()
            and m.end() > mixed_body_heading_insert.start()
        ):
            continue
        if re.search(r"in the definition of [“\"'‘].*?[”\"'’],?\s*$", text[: m.start()], re.I):
            continue
        original = m.group(1)
        inserted = m.group(4)
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        patch = {
            "original": original,
            "replacement": f"{original}{joiner}{inserted}",
        }
        insert_separator = m.group("insert_separator")
        if m.group("all_occurrences"):
            patch["rule_id"] = "uk_effect_after_quoted_anchor_all_occurrences_insert_text_patch"
        elif insert_separator.startswith((" ", "\t", "\n", "\r")) and "," in insert_separator:
            patch["rule_id"] = UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID
        else:
            patch["rule_id"] = "uk_effect_after_quoted_anchor_insert_text_patch"
        subs.append(patch)

    for m in _AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RE.finditer(text):
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID,
            }
        )

    for m in _AFTER_QUOTED_ANCHOR_JOINED_INSERT_RE.finditer(text):
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_after_quoted_anchor_insert_text_patch",
            }
        )

    for m in _AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RE.finditer(text):
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID,
            }
        )

    matches_bare_quoted_anchor_insert = re.finditer(
        r"^\s*(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+){0,2}"
        r"(?:the\s+words?\s+)?"
        r"[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]"
        r"\s*[;,]?\s*(?:and)?\s*\.?\s*$",
        text,
        re.I,
    )
    for m in matches_bare_quoted_anchor_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_bare_quoted_anchor_insert_text_patch",
            }
        )

    matches_after_parenthesized_anchor_insert = re.finditer(
        r"\bafter\s+\((?P<original>[0-9A-Za-z]+)\),?\s+"
        r"(?:there\s+(?:is|are|shall\s+be)\s+inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_parenthesized_anchor_insert:
        original = f"({m.group('original').strip()})"
        inserted = m.group("inserted").strip()
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_after_parenthesized_anchor_insert_text_patch",
            }
        )

    matches_after_each_occurrence_insert = re.finditer(
        r"after\s+each\s+occurrence\s+of\s+[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"insert\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_each_occurrence_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_after_quoted_anchor_all_occurrences_insert_text_patch",
            }
        )

    matches_after_each_occasion_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"on each occasion where (?:it|they|those words?)\s+(?:appears?|occurs?),?\s+"
        r"insert\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_each_occasion_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_after_quoted_anchor_each_occasion_insert_text_patch",
            }
        )

    matches_after_anchor_block_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s*[—-]\s+"
        r"(?P<inserted>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_after_anchor_block_insert:
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        if inserted and not inserted.startswith(("“", '"', "'", "‘")):
            joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
            subs.append(
                {
                    "original": original,
                    "replacement": f"{original}{joiner}{inserted}",
                    "rule_id": "uk_effect_after_quoted_anchor_block_insert_text_patch",
                }
            )
        elif inserted and re.search(
            r"^[“\"'‘].*?[”\"'’]\s+(?:means|has\s+the\s+same\s+meaning\s+as|includes)\b",
            inserted,
            re.I,
        ):
            joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
            subs.append(
                {
                    "original": original,
                    "replacement": f"{original}{joiner}{inserted}",
                    "rule_id": "uk_effect_after_quoted_anchor_definition_entry_block_insert_text_patch",
                }
            )

    # Some archived P3 rows put a nested quoted expression inside the payload
    # quote (for example ``“ Member (in the expression “member State”); ”``).
    # The ordinary quoted-payload recognizer intentionally stops at the inner
    # quote, and the block recognizer rejects a quoted payload.  This bounded,
    # whole-row production owns that source shape instead of letting a later
    # source-carried fallback treat the row label/instruction as payload.
    for m in _AFTER_QUOTED_ANCHOR_NESTED_PAYLOAD_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        if _compound_lettered_text_patch_source(text) and re.search(
            r"[;,]\s*(?:and\s+)?[a-z]\s+(?:after\b|at\s+the\s+end\b|before\b)",
            inserted,
            flags=re.I,
        ):
            # The nested-payload recognizer is intentionally broad so it can
            # retain quoted expressions inside one payload.  In a compound
            # lettered instruction it can also consume the next sibling's
            # ``and b after ...`` clause; that overlap is not a payload and
            # must remain owned by the two lettered fragment matches above.
            continue
        nested_quote_pair = (
            ("“" in inserted and "”" in inserted)
            or ("‘" in inserted and "’" in inserted)
            or inserted.count('"') >= 2
            or inserted.count("'") >= 2
        )
        if not original or not inserted or not nested_quote_pair:
            continue
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        definition_prefix = re.search(
            r"in\s+the\s+definition\s+of\s+[“\"'‘](?P<term>[^”\"'’]{1,300})[”\"'’]"
            r"\s*,?\s*$",
            text[: m.start()],
            flags=re.I | re.S,
        )
        if definition_prefix is not None:
            term = definition_prefix.group("term").strip()
            original = f"TEXT_IN_DEFINITION_{term}{US}AFTER{US}{original}"
            rule_id = "uk_effect_in_definition_after_anchor_insert_text_patch"
        else:
            rule_id = "uk_effect_after_quoted_anchor_insert_text_patch"
        subs.append(
            {
                "original": original,
                "replacement": f"{m.group('original').strip()}{joiner}{inserted}",
                "rule_id": rule_id,
            }
        )

    # A smaller archived variant starts the inserted payload with punctuation
    # rather than an em dash (``insert ; The Treaties ... .``).  Keep that
    # punctuation in the payload; it is legal text, not a separator to discard.
    for m in _AFTER_QUOTED_ANCHOR_PUNCTUATED_PAYLOAD_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        if not original or not inserted:
            continue
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "rule_id": "uk_effect_after_quoted_anchor_insert_text_patch",
            }
        )

    for m in _AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = re.sub(r"\s+\.$", "", m.group("inserted").strip()).strip()
        if not inserted or inserted.startswith(("“", '"', "'", "‘")):
            continue
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        for occurrence in sorted(
            _ordinal_occurrences_from_phrase(m.group("ordinals")),
            key=int,
            reverse=True,
        ):
            subs.append(
                {
                    "original": original,
                    "replacement": f"{original}{joiner}{inserted}",
                    "occurrence": occurrence,
                    "rule_id": UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID,
                }
            )

    for m in _AFTER_QUOTED_ANCHOR_WHERE_IT_APPEARS_FOR_ORDINAL_BLOCK_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = re.sub(r"\s+\.$", "", m.group("inserted").strip()).strip()
        if not inserted or inserted.startswith(("“", '"', "'", "‘")):
            continue
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID,
            }
        )

    for m in _AFTER_REFERENCE_SECTION_INSERT_RE.finditer(text):
        anchor = " ".join(m.group("anchor").split()).strip()
        inserted = " ".join(m.group("inserted").split()).strip()
        if not anchor or not inserted:
            continue
        original = f"{anchor},"
        subs.append(
            {
                "original": original,
                "replacement": f"{original} {inserted}",
                "rule_id": UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID,
            }
        )

    matches_after_ordinal_places_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’]\s*,?\s+"
        rf"in\s+the\s+(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))*)\s+places?"
        r"\s+where\s+(?:it|they|those words?)\s+(?:occurs?|appear)s?,?\s+"
        r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_ordinal_places_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        for occurrence in sorted(
            _ordinal_occurrences_from_phrase(m.group("ordinals")),
            key=int,
            reverse=True,
        ):
            subs.append(
                {
                    "original": original,
                    "replacement": f"{original}{joiner}{inserted}",
                    "occurrence": occurrence,
                    "rule_id": UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID,
                }
            )

    matches_after_ordinal_occurrence_insert = re.finditer(
        rf"after\s+the\s+(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+occurrence\s+of\s+"
        rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]\s*,?\s+"
        r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
        rf"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_ordinal_occurrence_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": "uk_effect_after_quoted_anchor_ordinal_insert_text_patch",
            }
        )

    matches_after_ordinal_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’]\s*,?\s+"
        r"in the (first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th) place"
        r"(?:\s+(?:it|they|those words?)\s+(?:occurs?|appear)s?)?,?\s+"
        r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_ordinal_insert:
        original = m.group(1)
        inserted = m.group(3)
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_after_quoted_anchor_ordinal_insert_text_patch",
            }
        )

    matches_after_where_ordinal_nested_quote_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
        rf"where\s+(?:(?:it|they|those words?)\s+)?"
        rf"(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:occurs?|occurring|appear)s?,?\s+(?:there\s+(?:is|are|shall\s+be)\s+inserted|insert)\s+"
        r"[“\"'‘](?P<inserted>.+)[”\"'’]\s*(?:[,.;]|$)",
        text,
        re.I,
    )
    for m in matches_after_where_ordinal_nested_quote_insert:
        original = m.group("original")
        inserted = m.group("inserted")
        if not any(q in inserted for q in ("“", "”", '"', "‘", "’", "'")):
            continue
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": "uk_effect_after_quoted_anchor_where_ordinal_nested_quote_insert_text_patch",
            }
        )

    matches_after_where_ordinal_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’],?\s+"
        rf"where\s+(?:(?:it|they|those words?)\s+)?"
        rf"({_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:occurs?|occurring|appear)s?,?\s+(?:there\s+(?:is|are|shall\s+be)\s+inserted|insert)\s+"
        r"[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_where_ordinal_insert:
        if re.match(r"\s*[^\s,.;]", text[m.end() :]):
            continue
        original = m.group(1)
        inserted = m.group(3)
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
                "rule_id": "uk_effect_after_quoted_anchor_where_ordinal_insert_text_patch",
            }
        )

    matches_word_inserted_after_word_where_ordinal = re.finditer(
        r"(?:the\s+)?word\s+[“\"'‘](?P<inserted>.*?)[”\"'’]\s+"
        r"(?:is|are)\s+inserted\s+after\s+(?:the\s+)?word\s+[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"where\s+it\s+(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
        r"(?:appears?|occurs?)",
        text,
        re.I,
    )
    for m in matches_word_inserted_after_word_where_ordinal:
        original = m.group("original")
        inserted = m.group("inserted")
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": "uk_effect_word_inserted_after_word_where_ordinal_text_patch",
            }
        )

    matches_after_where_last_insert = re.finditer(
        r"after (?:(?:the )?words? )?[“\"'‘](.*?)[”\"'’],?\s+"
        r"where\s+last\s+occurring,?\s+insert\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_where_last_insert:
        original = m.group(1)
        inserted = m.group(2)
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": "-1",
                "rule_id": "uk_effect_after_quoted_anchor_last_occurrence_insert_text_patch",
            }
        )

    matches_after_definition_insert = re.finditer(
        r"after the definition of (?:the\s+)?[“\"'‘](.*?)[”\"'’],?\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_after_definition_insert:
        inserted = re.sub(r"\s+\.$", "", m.group(2).strip()).strip()
        if inserted:
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=DefinitionAnchorSelector(m.group(1).strip(), "after"),
                        replacement=inserted,
                        rule_id="uk_effect_after_definition_text_insertion_patch",
                    )
                )
            )

    matches_after_definitions_insert = re.finditer(
        r"after the definitions of (?P<terms>.+?)\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s*[—-]?\s+"
        r"(?P<inserted>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_after_definitions_insert:
        anchor = _last_quoted_term(m.group("terms"))
        inserted = re.sub(r"\s+\.$", "", m.group("inserted").strip()).strip()
        if anchor and inserted:
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=DefinitionAnchorSelector(anchor, "after"),
                        replacement=inserted,
                        rule_id="uk_effect_after_definitions_text_insertion_patch",
                    )
                )
            )

    matches_before_definition_insert = re.finditer(
        r"before the definition of (?:the\s+)?"
        r"(?:[“\"'‘](?P<quoted>.*?)[”\"'’]|(?P<bare>.+?)),?\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_before_definition_insert:
        anchor = (m.group("quoted") or m.group("bare") or "").strip()
        inserted = re.sub(r"\s+\.$", "", m.group(3).strip()).strip()
        if inserted:
            subs.append(
                fragment_to_legacy_dict(
                    UKTextRewriteFragment(
                        selector=DefinitionAnchorSelector(anchor, "before"),
                        replacement=inserted,
                        rule_id="uk_effect_before_definition_text_insertion_patch",
                    )
                )
            )

    matches_definition_entry_insert = re.finditer(
        r"(?P<direction>before|after)\s+(?:the\s+)?entry\s+for\s+"
        r"(?:[“\"'‘](?P<quoted>.*?)[”\"'’]|(?P<bare>.+?))\s*,?\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert(?:ed)?)"
        r"(?:\s+(?:the\s+)?words?)?\s*[—-]?\s+"
        r"(?P<inserted>.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_definition_entry_insert:
        inserted = re.sub(r"\s+\.$", "", m.group("inserted").strip()).strip()
        if not _looks_like_definition_entry_payload(inserted):
            continue
        anchor = (m.group("quoted") or m.group("bare") or "").strip()
        if not anchor:
            continue
        direction = "before" if m.group("direction").lower() == "before" else "after"
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=DefinitionAnchorSelector(anchor, direction),
                    replacement=inserted,
                    rule_id=f"uk_effect_{direction}_definition_entry_text_insertion_patch",
                )
            )
        )

    matches_definition_entry_substituted = re.finditer(
        r"for the definition of (?:the\s+)?[“\"'‘](.*?)[”\"'’],?\s+substitute[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_definition_entry_substituted:
        replacement = re.sub(r"\s+\.$", "", m.group(2).strip()).strip()
        if replacement:
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{m.group(1).strip()}",
                    "replacement": replacement,
                    "rule_id": "uk_effect_definition_entry_substitution_text_patch",
                }
            )

    matches_after_entry_for_insert = re.finditer(
        r"after the entry for [“\"'‘](.*?)[”\"'’]\s+of\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_entry_for_insert:
        original = m.group(1).strip()
        inserted = m.group(2).strip()
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
            }
        )

    matches_after_child_insert = re.finditer(
        r"after\s+(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\),?\s+"
        r"insert\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_child_insert:
        unit_kind = m.group(1).lower().replace("-", "")
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterChildSelector(unit_kind, m.group(2).strip()),
                    replacement=m.group(3).strip(),
                    rule_id=UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID,
                )
            )
        )

    matches_after_child_unquoted_insert = re.finditer(
        r"after\s+(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\),?\s+"
        r"insert\s*[—-]\s*(and|or|but)\b(?P<tail>[^;]+?)\s*(?:;|$)",
        text,
        re.I,
    )
    for m in matches_after_child_unquoted_insert:
        unit_kind = m.group(1).lower().replace("-", "")
        inserted = f"{m.group(3).strip()} {m.group('tail').strip()}".strip()
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterChildSelector(unit_kind, m.group(2).strip()),
                    replacement=inserted,
                    rule_id=UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID,
                )
            )
        )

    matches_insert_after_child = re.finditer(
        r"insert\s+[“\"'‘](.*?)[”\"'’]\s+after\s+"
        r"(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\)",
        text,
        re.I,
    )
    for m in matches_insert_after_child:
        unit_kind = m.group(2).lower().replace("-", "")
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=AfterChildSelector(unit_kind, m.group(3).strip()),
                    replacement=m.group(1).strip(),
                    rule_id=UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID,
                )
            )
        )

    matches_after_compound_subsection_child_insert = re.finditer(
        r"after\s+subsection\s+\([0-9A-Za-z]+\)\([a-z]\)\(([ivxlcdm0-9A-Za-z]+)\),?\s+"
        r"insert\s+[“\"'‘](.+?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_compound_subsection_child_insert:
        subs.append(
            {
                "original": f"TEXT_AFTER_CHILD_subparagraph_{m.group(1).strip()}",
                "replacement": m.group(2).strip(),
                "rule_id": "uk_effect_after_compound_subsection_child_text_insertion_patch",
            }
        )

    matches_after_definition_child_insert = re.finditer(
        r"in the definition of [“\"'‘](.*?)[”\"'’],\s+"
        r"after\s+(paragraph)\s+\(([0-9A-Za-z]+)\)\s+insert\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_after_definition_child_insert:
        inserted = _strip_inserted_child_label(m.group(4))
        if inserted:
            subs.append(
                {
                    "original": (
                        f"TEXT_AFTER_DEFINITION_{m.group(2).strip().upper()}_"
                        f"{m.group(1).strip()}_AFTER_{m.group(3).strip()}"
                    ),
                    "replacement": inserted,
                    "rule_id": "uk_effect_after_definition_child_text_insertion_patch",
                }
            )

    matches_definition_at_end_insert = re.finditer(
        r"at\s+the\s+end\s+of\s+the\s+definition\s+of\s+[“\"'‘](?P<term>.*?)[”\"'’],?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_at_end_insert:
        inserted = m.group("inserted").strip()
        term = m.group("term").strip()
        if inserted and term:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AT_END",
                    "replacement": inserted,
                    "rule_id": "uk_effect_in_definition_at_end_insert_text_patch",
                }
            )

    matches_definition_at_end_unquoted_insert_prefix = re.finditer(
        r"at\s+the\s+end\s+of\s+the\s+definition\s+of\s+"
        r"[“\"'‘](?P<term>[^“”\"'‘’]{1,300})[”\"'’],?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"\s*[—-]?\s+(?P<inserted>.{1,1200}?)(?:\s+\.)?$",
        text,
        re.I | re.S,
    )
    for m in matches_definition_at_end_unquoted_insert_prefix:
        inserted = m.group("inserted").strip()
        term = m.group("term").strip()
        if inserted.startswith(tuple(_QUOTE_CHARS)):
            continue
        if inserted and term:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AT_END",
                    "replacement": inserted,
                    "rule_id": "uk_effect_in_definition_at_end_insert_text_patch",
                }
            )

    matches_definition_at_end_target_context_insert = re.finditer(
        r"at\s+the\s+end\s+of\s+the\s+definition\s+of\s+"
        r"[“\"'‘](?P<term>[^“”\"'‘’]{1,300})[”\"'’]\s+"
        r"in\s+(?:subsection|paragraph|sub-paragraph|section)\s+\([^)]{1,40}\),?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘]"
        rf"(?P<inserted>{_NON_QUOTE}{{1,1200}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_at_end_target_context_insert:
        inserted = m.group("inserted").strip()
        term = m.group("term").strip()
        if inserted and term:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AT_END",
                    "replacement": inserted,
                    "rule_id": UK_IN_DEFINITION_AT_END_TARGET_CONTEXT_INSERT_RULE_ID,
                }
            )

    matches_definition_at_end_unquoted_insert = re.finditer(
        r"in the definition of [“\"'‘](?P<term>.*?)[”\"'’]\s+"
        r"at\s+the\s+end\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"\s+(?P<inserted>[^.;]+?)\s*\.?$",
        text,
        re.I,
    )
    for m in matches_definition_at_end_unquoted_insert:
        inserted = m.group("inserted").strip()
        term = m.group("term").strip()
        if inserted and term:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AT_END",
                    "replacement": inserted,
                    "rule_id": "uk_effect_in_definition_at_end_insert_text_patch",
                }
            )

    matches_in_definition_after_paragraphs_insert = re.finditer(
        r"in\s+the\s+definition\s+of\s+[“\"'‘](?P<term>[^“”\"'‘’]{1,300})[”\"'’],?\s+"
        r"after\s+the\s+paragraphs,?\s+"
        r"(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)\s*[—-]?\s+"
        r"(?P<inserted>.{1,1200}?)(?:\s+\.)?$",
        text,
        re.I | re.S,
    )
    for m in matches_in_definition_after_paragraphs_insert:
        inserted = re.sub(r"(?:\s+\.){1,2}$", "", m.group("inserted").strip()).strip()
        term = m.group("term").strip()
        if inserted and term:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AT_END",
                    "replacement": inserted,
                    "rule_id": UK_IN_DEFINITION_AFTER_PARAGRAPHS_INSERT_RULE_ID,
                }
            )

    matches_after_ordinal_paragraph_insert = re.finditer(
        rf"after\s+(?:the\s+)?(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:sub-?paragraph|paragraph),?\s+insert\s*[—-]?\s+"
        r"(?P<inserted>.+?)(?:\s*[.;])?$",
        text,
        re.I,
    )
    for m in matches_after_ordinal_paragraph_insert:
        occurrences = _ordinal_occurrences_from_phrase(m.group("ordinal"))
        if len(occurrences) != 1:
            continue
        inserted = m.group("inserted").strip()
        if inserted:
            subs.append(
                {
                    "original": f"TEXT_AFTER_PARAGRAPH_{occurrences[0]}",
                    "replacement": inserted,
                    "rule_id": UK_AFTER_ORDINAL_PARAGRAPH_INSERT_RULE_ID,
                }
            )

    matches_definition_child_substituted = re.finditer(
        r"in the definition of [“\"'‘](.*?)[”\"'’],?\s+"
        r"for\s+(paragraph)\s+\(([0-9A-Za-z]+)\)\s+substitute\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_definition_child_substituted:
        replacement = _strip_optional_child_label(m.group(4), m.group(3))
        replacement = re.sub(r"\s+\.$", "", replacement).strip()
        if replacement:
            subs.append(
                {
                    "original": (
                        f"TEXT_DEFINITION_CHILD_{m.group(2).strip().upper()}_"
                        f"{m.group(1).strip()}{US}{m.group(3).strip()}"
                    ),
                    "replacement": replacement,
                    "rule_id": "uk_effect_definition_child_substitution_text_patch",
                }
            )

    definition_child_omission_spans: list[tuple[int, int]] = []
    matches_definition_child_repeal = re.finditer(
        r"in the definition of [“\"'‘](.*?)[”\"'’],?\s+"
        r"omit\s+(paragraph)\s+\(([0-9A-Za-z]+)\)",
        text,
        re.I,
    )
    for m in matches_definition_child_repeal:
        definition_child_omission_spans.append(m.span())
        subs.append(
            {
                "original": (
                    f"TEXT_DEFINITION_CHILD_{m.group(2).strip().upper()}_"
                    f"{m.group(1).strip()}{US}{m.group(3).strip()}"
                ),
                "replacement": "",
                "rule_id": "uk_effect_definition_child_repeal_text_patch",
            }
        )

    matches_definition_child_repeal_postpositive = re.finditer(
        r"omit\s+(paragraph)\s+\(([0-9A-Za-z]+)\)\s+"
        r"of\s+the\s+definition\s+of\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_definition_child_repeal_postpositive:
        definition_child_omission_spans.append(m.span())
        subs.append(
            {
                "original": (
                    f"TEXT_DEFINITION_CHILD_{m.group(1).strip().upper()}_"
                    f"{m.group(3).strip()}{US}{m.group(2).strip()}"
                ),
                "replacement": "",
                "rule_id": "uk_effect_definition_child_repeal_text_patch",
            }
        )
    matches_omit_paragraphs = _OMIT_PARAGRAPH_FRAGMENT_RE.finditer(text)
    for m in matches_omit_paragraphs:
        # A generic ``omit paragraph`` recognizer overlaps a scoped
        # definition-child production for the same source clause.  Suppress
        # only that overlapping surface hit; a later, independently scoped
        # paragraph omission with the same label must remain visible.
        if _span_overlaps(m.span(), definition_child_omission_spans):
            continue
        labels_str = m.group("labels")
        labels = [lbl.strip("() ") for lbl in re.split(r",|\band\b|&", labels_str) if lbl.strip()]
        for lbl in labels:
            if lbl:
                subs.append(
                    {
                        "original": f"TEXT_OMIT_PARAGRAPH_{lbl}",
                        "replacement": "",
                        "rule_id": "uk_effect_omit_paragraph_fragment_patch",
                    }
                )


    matches_definition_child_substituted_postpositive = re.finditer(
        r"for\s+(paragraph)\s+\(([0-9A-Za-z]+)\)\s+"
        r"of\s+the\s+definition\s+of\s+[“\"'‘](.*?)[”\"'’]\s+"
        r"substitute\s*[—-]?\s+(.+?)(?:\s+\.)?$",
        text,
        re.I,
    )
    for m in matches_definition_child_substituted_postpositive:
        replacement = _strip_optional_child_label(m.group(4), m.group(2))
        replacement = re.sub(r"\s+\.$", "", replacement).strip()
        if replacement:
            subs.append(
                {
                    "original": (
                        f"TEXT_DEFINITION_CHILD_{m.group(1).strip().upper()}_"
                        f"{m.group(3).strip()}{US}{m.group(2).strip()}"
                    ),
                    "replacement": replacement,
                    "rule_id": "uk_effect_definition_child_substitution_text_patch",
                }
            )

    matches_definition_child_and_tail_substituted = re.finditer(
        r"for\s+(paragraph)\s+\((?P<label>[0-9A-Za-z]+)\)\s+"
        r"of\s+the\s+definition\s+of\s+[“\"'‘](?P<term>.*?)[”\"'’]\s+"
        r"and\s+the\s+[“\"'‘]?(?P<tail_connector>or|and)[”\"'’]?\s+"
        r"at\s+the\s+end\s+of\s+that\s+paragraph\s+"
        r"substitute\s*[—–-]?\s+(?P<replacement>.+?)(?:\s+\.)?$",
        text,
        re.I | re.S,
    )
    for m in matches_definition_child_and_tail_substituted:
        replacement = _strip_optional_child_label(m.group("replacement"), m.group("label"))
        replacement = re.sub(r"\s+\.$", "", replacement).strip()
        if replacement:
            subs.append(
                {
                    "original": (
                        f"TEXT_DEFINITION_CHILD_{m.group(1).strip().upper()}_"
                        f"{m.group('term').strip()}{US}{m.group('label').strip()}"
                    ),
                    "replacement": replacement,
                    "tail_connector": m.group("tail_connector").strip().lower(),
                    "rule_id": "uk_effect_definition_child_and_tail_substitution_text_patch",
                }
            )

    matches_in_definition_after_all_occurrences_insert = re.finditer(
        r"in the definition of [“\"'‘](?P<term>.*?)[”\"'’],?\s+"
        r"after\s+[“\"'‘](?P<anchor>.*?)[”\"'’],?\s+"
        r"in (?:each|both) places? where (?:it|they|those words?)\s+(?:appears?|occurs?),?\s+"
        r"insert\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_in_definition_after_all_occurrences_insert:
        term = m.group("term").strip()
        anchor = m.group("anchor").strip()
        inserted = m.group("inserted").strip()
        if term and anchor and inserted:
            joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AFTER_EACH{US}{anchor}",
                    "replacement": f"{anchor}{joiner}{inserted}",
                    "rule_id": "uk_effect_in_definition_after_anchor_all_occurrences_insert_text_patch",
                }
            )

    matches_in_definition_after_insert = re.finditer(
        r"in the definition of [“\"'‘](?P<term>.*?)[”\"'’],?\s+"
        r"after\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<anchor>.*?)[”\"'’]"
        r"(?:\s+\([^)]*(?:\([^)]*\)[^)]*)*\))?,?\s+"
        r"(?P<verb>there is inserted|there are inserted|there shall be inserted|insert|add)"
        r"(?:\s+(?:the\s+)?words?)?\s*;?\s+[“\"'‘](?P<inserted>.+?)[”\"'’]"
        r"\s*(?:[,;]\s*(?:and)?|\.)?\s*$",
        text,
        re.I,
    )
    for m in matches_in_definition_after_insert:
        term = m.group("term").strip()
        anchor = m.group("anchor").strip()
        inserted = m.group("inserted").strip()
        if term and anchor and inserted:
            joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}AFTER{US}{anchor}",
                    "replacement": f"{anchor}{joiner}{inserted}",
                    "rule_id": (
                        "uk_effect_in_definition_after_anchor_add_text_patch"
                        if m.group("verb").lower() == "add"
                        else "uk_effect_in_definition_after_anchor_insert_text_patch"
                    ),
                }
            )

    matches_in_definition_child_before_insert = re.finditer(
        r"in the definition of [“\"'‘](?P<term>.*?)[”\"'’],?\s+"
        r"(?:at the end of\s+)?paragraph\s+\((?P<label>[0-9A-Za-z]+)\),?\s+"
        r"before\s+(?:the\s+)?[“\"'‘](?P<anchor>.*?)[”\"'’]\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_in_definition_child_before_insert:
        term = m.group("term").strip()
        label = m.group("label").strip()
        anchor = m.group("anchor").strip()
        inserted = m.group("inserted").strip()
        if term and label and anchor and inserted:
            joiner = "" if inserted.endswith((" ", "(", "/", "-")) else " "
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_{term}{US}{label}{US}{anchor}",
                    "replacement": f"{inserted}{joiner}{anchor}",
                    "rule_id": UK_IN_DEFINITION_CHILD_BEFORE_ANCHOR_INSERT_RULE_ID,
                }
            )

    matches_after_insert = re.finditer(
        r"after [“\"'‘](.*?)[”\"'’]"
        r"(?:\s+\([^)]*(?:\([^)]*\)[^)]*)*\))?"
        r"(?P<all_occurrences>,?\s+in (?:(?:each|both) places?|each of the two places)"
        r"(?:\s+(?:(?:where|that)\s+)?(?:(?:it|they|those words?)\s+)?"
        r"(?:occurs?|appear)s?(?:\s+in\s+[^,;]+)?)?)?"
        r"(?P<insert_separator>\s*,?\s+)(?:there is inserted|there are inserted|there shall be inserted|there is entered|there are entered|there shall be entered|insert|enter)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    mixed_body_heading_insert = _MIXED_BODY_HEADING_INSERT_RE.search(text)
    for m in matches_after_insert:
        if (
            mixed_body_heading_insert is not None
            and m.start() < mixed_body_heading_insert.end()
            and m.end() > mixed_body_heading_insert.start()
        ):
            continue
        if re.search(r"in the definition of [“\"'‘].*?[”\"'’],?\s*$", text[: m.start()], re.I):
            continue
        original = m.group(1)
        inserted = m.group(4)
        joiner = (
            ""
            if original.endswith((" ", "\t", "\n", "\r"))
            or inserted.startswith((" ", ",", ".", ";", ":", ")"))
            else " "
        )
        patch = {
            "original": original,
            "replacement": f"{original}{joiner}{inserted}",
        }
        insert_separator = m.group("insert_separator")
        if m.group("all_occurrences"):
            patch["rule_id"] = "uk_effect_after_quoted_anchor_all_occurrences_insert_text_patch"
        elif insert_separator.startswith((" ", "\t", "\n", "\r")) and "," in insert_separator:
            patch["rule_id"] = UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID
        else:
            patch["rule_id"] = "uk_effect_after_quoted_anchor_insert_text_patch"
        subs.append(patch)

    matches_after_ordinal_insert = re.finditer(
        r"after\s+(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+[“\"'‘](.*?)[”\"'’]\s+"
        r"(?:there is inserted|there are inserted|there shall be inserted|insert)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_after_ordinal_insert:
        original = m.group(2)
        inserted = m.group(3)
        joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{original}{joiner}{inserted}",
                "occurrence": _ORDINAL_OCCURRENCES[m.group(1).lower()],
                "rule_id": "uk_effect_after_prefixed_quoted_anchor_ordinal_insert_text_patch",
            }
        )

    matches_before_nested_quoted_anchor_block_insert = re.finditer(
        r"before\s+[“\"'‘]\s*(?P<original>[“\"'‘].+?[”\"'’])\s*[”\"'’]"
        r",?\s+(?:insert|there\s+(?:is|are|shall\s+be)\s+inserted)"
        r"\s*[—-]\s*(?P<inserted>[“\"'‘].+?[”\"'’])",
        text,
        re.I,
    )
    for m in matches_before_nested_quoted_anchor_block_insert:
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        joiner = "" if inserted.endswith((" ", "(", "/", "-")) else " "
        subs.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": "uk_effect_before_nested_quoted_anchor_block_insert_text_patch",
            }
        )

    for m in _BEFORE_DANGLING_NESTED_QUOTED_ANCHOR_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        if m.group("trailing_comma"):
            inserted = f"{inserted},"
        joiner = _before_anchor_insert_joiner(inserted, original)
        subs.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": UK_BEFORE_DANGLING_NESTED_QUOTED_ANCHOR_INSERT_RULE_ID,
            }
        )

    for m in _BEFORE_NESTED_QUOTED_ANCHOR_INSERT_RE.finditer(text):
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        joiner = _before_anchor_insert_joiner(inserted, original)
        subs.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": UK_BEFORE_NESTED_QUOTED_ANCHOR_INSERT_RULE_ID,
            }
        )

    subs.extend(_before_quoted_anchor_nested_payload_insert_fragments(text))

    matches_before_insert = re.finditer(
        rf"before\s+(?:"
        rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]|"
        rf"[“](?P<original_curly>[^”]{{1,500}})[”]|"
        rf"\"(?P<original_double>[^\"]{{1,500}})\""
        rf")"
        rf"(?:(?P<ordinal_scope>,\s+in\s+the\s+(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})"
        r"\s+place\s+it\s+(?:occurs|appears))|"
        r"(?P<all_occurrences>,?\s+(?:\(\s*)?in\s+(?:each|both)\s+places?"
        r"(?:\s+(?:(?:where|that)\s+)?"
        r"(?:(?:it|they)\s+|(?:those|these)\s+words?\s+)?"
        r"(?:occurs?|occurring|appears?|appear)(?:\s+in\s+[^,;()]+)?)?(?:\s*\))?))?"
        r",?\s+(?:there is inserted|there are inserted|there shall be inserted|insert)"
        rf"(?:\s+(?:the\s+)?words?)?\s+(?:"
        rf"[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]|"
        rf"[“](?P<inserted_curly>[^”]{{1,500}})[”]|"
        rf"\"(?P<inserted_double>[^\"]{{1,500}})\""
        rf")",
        text,
        re.I,
    )
    for m in matches_before_insert:
        if re.search(
            r"\bin\s+the\s+definition\s+of\s+[“\"'‘].*?[”\"'’]"
            r"(?:(?!\bin\s+the\s+definition\b).){0,260}?"
            r"\bparagraph\s+\([0-9A-Za-z]+\)",
            text[: m.start()],
            re.I | re.S,
        ):
            continue
        original = _first_named_group(
            m,
            ("original_curly", "original_double", "original"),
        )
        inserted = _first_named_group(
            m,
            ("inserted_curly", "inserted_double", "inserted"),
        )
        safe_quote_fallback = any(
            m.group(name) is not None
            for name in (
                "original_curly",
                "original_double",
                "inserted_curly",
                "inserted_double",
            )
        )
        if safe_quote_fallback and not any(
            char in f"{original}{inserted}" for char in ("'", "’")
        ):
            # The broad curly/double fallback exists solely for an apostrophe
            # inside the quoted term.  Without this guard it would also accept
            # malformed nested-quote shapes owned by the dedicated recognizers.
            continue
        joiner = _before_anchor_insert_joiner(inserted, original)
        patch = {
            "original": original,
            "replacement": f"{inserted}{joiner}{original}",
        }
        if m.group("ordinal_scope"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_before_quoted_anchor_ordinal_insert_text_patch"
        elif m.group("all_occurrences"):
            patch["rule_id"] = UK_BEFORE_QUOTED_ANCHOR_ALL_OCCURRENCES_INSERT_RULE_ID
        else:
            patch["rule_id"] = "uk_effect_before_quoted_anchor_insert_text_patch"
        subs.append(patch)

    matches_quoted_payload_before_anchor_insert = re.finditer(
        r"\binsert\s+(?:the\s+)?(?:word|words)?\s*"
        rf"[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,500}})[”\"'’]\s+"
        r"before\s+(?:the\s+)?(?:word|words)?\s*"
        rf"[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_quoted_payload_before_anchor_insert:
        inserted = m.group("inserted").strip()
        original = m.group("original").strip()
        if not inserted or not original:
            continue
        joiner = _before_anchor_insert_joiner(inserted, original)
        subs.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": "uk_effect_before_quoted_anchor_insert_text_patch",
            }
        )

    matches_passive_before_insert = re.finditer(
        r"(?:the\s+)?words?\s+"
        r"(?:“(?P<inserted_curly>[^”]{1,500})”|\"(?P<inserted_double>[^\"]{1,500})\"|"
        r"‘(?P<inserted_left_single>[^’]{1,500})’|'(?P<inserted_single>[^']{1,500})')"
        r"\s+(?:is|are|shall\s+be)\s+inserted\s+before\s+(?:the\s+)?words?\s+"
        r"(?:“(?P<original_curly>[^”]{1,500})”|\"(?P<original_double>[^\"]{1,500})\"|"
        r"‘(?P<original_left_single>[^’]{1,500})’|'(?P<original_single>[^']{1,500})')",
        text,
        re.I,
    )
    for m in matches_passive_before_insert:
        inserted = _first_named_group(
            m,
            (
                "inserted_curly",
                "inserted_double",
                "inserted_left_single",
                "inserted_single",
            ),
        ).strip()
        original = _first_named_group(
            m,
            (
                "original_curly",
                "original_double",
                "original_left_single",
                "original_single",
            ),
        ).strip()
        if not inserted or not original:
            continue
        joiner = _before_anchor_insert_joiner(inserted, original)
        subs.append(
            {
                "original": original,
                "replacement": f"{inserted}{joiner}{original}",
                "rule_id": UK_PASSIVE_BEFORE_QUOTED_ANCHOR_INSERT_RULE_ID,
            }
        )

    matches_immediately_before_word_insert = re.finditer(
        r"immediately\s+before\s+(?:the\s+)?word\s+[“\"'‘](?P<original>.*?)[”\"'’]"
        r"(?:,\s+where\s+it\s+occurs\s+for\s+the\s+"
        r"(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+time)?"
        r",?\s+insert\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_immediately_before_word_insert:
        original = m.group("original").strip()
        inserted = m.group("inserted").strip()
        joiner = "" if inserted.endswith((" ", "(", "/", "-")) else " "
        patch = {
            "original": original,
            "replacement": f"{inserted}{joiner}{original}",
            "rule_id": "uk_effect_immediately_before_word_insert_text_patch",
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_immediately_before_word_ordinal_insert_text_patch"
        subs.append(patch)

    matches_at_beginning_carried_parent_insert = re.finditer(
        r"at the beginning(?: of (?:(?:that|the) )?"
        rf"{_UK_TEXT_BOUNDARY_UNIT_RE}"
        rf"{_UK_TEXT_BOUNDARY_SUFFIX_RE}(?:\s+\([^)]*\))?"
        rf"{_UK_CARRIED_PARENT_CONTEXT_RE}{_UK_SOURCE_ASIDE_RE}),?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_beginning_carried_parent_insert:
        subs.append(
            {
                "original": "TEXT_BEGINNING",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_BEGINNING_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
            }
        )

    matches_at_beginning_insert = re.finditer(
        rf"at the beginning(?: of (?:(?:that|the) )?{_UK_TEXT_BOUNDARY_UNIT_RE}{_UK_TEXT_BOUNDARY_SUFFIX_RE}(?:\s+\([^)]*\))?)?,?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_beginning_insert:
        subs.append(
            {
                "original": "TEXT_BEGINNING",
                "replacement": m.group(1).strip(),
                "rule_id": "uk_effect_beginning_text_insertion_patch",
            }
        )

    matches_preposed_at_beginning_insert = re.finditer(
        r"(?:there is inserted|there are inserted|there shall be inserted)\s+"
        r"at the beginning(?: of (?:(?:that|the) )?"
        rf"{_UK_TEXT_BOUNDARY_UNIT_RE}{_UK_TEXT_BOUNDARY_SUFFIX_RE}"
        r"(?:\s+\([^)]*\))?)?,?\s+"
        r"(?:the\s+)?words?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_preposed_at_beginning_insert:
        subs.append(
            {
                "original": "TEXT_BEGINNING",
                "replacement": m.group("inserted").strip(),
                "rule_id": "uk_effect_preposed_beginning_text_insertion_patch",
            }
        )

    matches_at_end_carried_parent_insert = re.finditer(
        r"at the end(?: of (?:(?:that|the) )?"
        rf"{_UK_TEXT_BOUNDARY_UNIT_RE}"
        rf"{_UK_TEXT_BOUNDARY_SUFFIX_RE}(?:\s+\([^)]*\))?"
        rf"{_UK_CARRIED_PARENT_CONTEXT_RE}{_UK_CARRIED_ENACTMENT_CONTEXT_RE}),?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_end_carried_parent_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
            }
        )

    matches_at_end_cited_target_insert = re.finditer(
        r"at the end of (?:(?:that|the) )?"
        rf"{_UK_TEXT_BOUNDARY_UNIT_RE}{_UK_TEXT_BOUNDARY_SUFFIX_RE}"
        rf"{_UK_REQUIRED_CARRIED_ENACTMENT_CONTEXT_RE},?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        rf"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,800}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_end_cited_target_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
            }
        )

    matches_at_end_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE},?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_end_insert:
        inserted = m.group(1).strip()
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": inserted,
                "rule_id": "uk_effect_at_end_text_insertion_patch",
            }
        )

    matches_at_end_stray_full_stop_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE},?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s*\.\s*[“\"'‘]"
        rf"(?P<inserted>{_NON_QUOTE}{{1,800}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_at_end_stray_full_stop_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_STRAY_FULL_STOP_INSERT_RULE_ID,
            }
        )

    matches_at_end_dangling_quote_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE},?\s+"
        r"(?:insert|there is inserted|there are inserted|there shall be inserted)"
        r"(?:\s+(?:the\s+)?words?)?\s+[“\"'‘]"
        rf"(?P<inserted>{_NON_QUOTE}{{1,800}})\s*$",
        text,
        re.I,
    )
    for m in matches_at_end_dangling_quote_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_DANGLING_INSERT_QUOTE_RULE_ID,
            }
        )

    matches_preposed_at_end_insert = re.finditer(
        r"(?:there is inserted|there are inserted|there shall be inserted)\s+"
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE},?\s+"
        r"(?:the\s+)?words?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_preposed_at_end_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": "uk_effect_preposed_at_end_text_insertion_patch",
            }
        )

    matches_at_end_quoted_dash_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE}"
        r"(?:\s+\([^)]*\))?,?\s+"
        r"insert(?:\s+the\s+following\s+sentence)?\s*[—-]\s+"
        rf"[“\"'‘](?P<inserted>{_NON_QUOTE}{{1,800}})[”\"'’]\s*\.?\s*$",
        text,
        re.I,
    )
    for m in matches_at_end_quoted_dash_insert:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_QUOTED_DASH_TEXT_INSERTION_RULE_ID,
            }
        )

    matches_at_end_unquoted_dash_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE}"
        r"(?:\s+\([^)]*\))?,?\s+"
        r"insert\s*[—-]\s+(?P<inserted>.{1,1200}?)\s*;?\s*(?:and)?\s*$",
        text,
        re.I,
    )
    for m in matches_at_end_unquoted_dash_insert:
        inserted = re.sub(r"\s*\.$", "", m.group("inserted").strip()).strip()
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": inserted,
                "rule_id": UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID,
            }
        )

    matches_at_end_unquoted_sentence_insert = re.finditer(
        rf"at the end{_UK_AT_END_TARGET_QUALIFIER_RE},?\s+"
        r"insert(?:\s+(?:the\s+)?words?)?\s+"
        r"(?!(?:the\s+)?words?\s+[“\"'‘])"
        r"(?P<inserted>[A-Za-z][^.;]+?)\s*\."
        r"(?=\s+(?:[0-9]+[A-Z]?|[a-z])\s+[A-Z]|\s*$)",
        text,
        re.I,
    )
    for m in matches_at_end_unquoted_sentence_insert:
        inserted = m.group("inserted").strip()
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": inserted,
                "rule_id": UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID,
            }
        )

    matches_insert_at_end = re.finditer(
        r"insert at the end [“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_insert_at_end:
        inserted = m.group(1).strip()
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": inserted,
                "rule_id": "uk_effect_at_end_text_insertion_patch",
            }
        )

    matches_insert_at_end_not_as_part = re.finditer(
        r"insert at the end\s+"
        r"\(not as part of (?P<qualifier>[^()]{1,80}\([^()]{1,20}\))\)"
        r"\s*[—-]?\s+[“\"'‘]"
        rf"(?P<inserted>{_NON_QUOTE}{{1,1600}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_insert_at_end_not_as_part:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": UK_AT_END_NOT_AS_PART_INSERT_RULE_ID,
            }
        )

    matches_insert_text_at_end = re.finditer(
        r"\binsert(?:\s+(?:the\s+)?words?)?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]"
        r"\s+at\s+the\s+end(?:\s+of\s+[^.;]+)?",
        text,
        re.I,
    )
    for m in matches_insert_text_at_end:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": "uk_effect_insert_text_at_end_patch",
            }
        )

    matches_passive_insert_text_at_end = re.finditer(
        r"(?:the\s+)?words?\s+[“\"'‘](?P<inserted>.*?)[”\"'’]\s+"
        r"(?:is|are|shall\s+be)\s+inserted\s+"
        r"at\s+the\s+end(?:\s+of\s+[^.;]+)?",
        text,
        re.I,
    )
    for m in matches_passive_insert_text_at_end:
        subs.append(
            {
                "original": "TEXT_FROM__TO_END",
                "replacement": m.group("inserted").strip(),
                "rule_id": "uk_effect_passive_insert_text_at_end_patch",
            }
        )


def _parse_trailing_repeals_and_omissions(text: str, subs: list[FragmentSubstitutionDict]) -> None:
    """Recognize the trailing repeal / omission / leave-out fragment family.

    A contiguous group of independent ``re.finditer`` recognizers that read
    only ``text`` and append fragment dicts to ``subs`` in order.  Extracted
    verbatim from ``_parse_fragment_substitution_cached`` to make the recognizer
    group legible; ordering and behavior are unchanged.
    """
    # Child-row extraction can expose only ``b omit paragraph (ea);`` while
    # the parent owns the surrounding definition/list instruction.  Keep the
    # canonical omission grammar available on that standalone row.  Complete
    # definition instructions are parsed by ``_parse_leading_substitutions``;
    # skipping them here preserves its overlap suppression and avoids a second
    # competing definition recognizer.
    lowered_text = text.lower()
    if "definition of" not in lowered_text and "entry that begins" not in lowered_text:
        for match in _OMIT_PARAGRAPH_FRAGMENT_RE.finditer(text):
            labels = match.group("labels")
            for label in (
                item.strip("() ")
                for item in re.split(r",|\band\b|&", labels)
                if item.strip()
            ):
                if label:
                    subs.append(
                        {
                            "original": f"TEXT_OMIT_PARAGRAPH_{label}",
                            "replacement": "",
                            "rule_id": "uk_effect_omit_paragraph_fragment_patch",
                        }
                    )

    matches_leave_out_and_insert = re.finditer(
        r"\bleave out\s+[“\"'‘](?P<original>.*?)[”\"'’]\s+"
        r"and insert\s+[“\"'‘](?P<replacement>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_leave_out_and_insert:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": m.group("replacement").strip(),
                "rule_id": "uk_effect_leave_out_and_insert_text_patch",
            }
        )

    # A compact definition-child repeal can carry the final list connector in
    # the same parenthetical witness (``omit paragraph (c) (and the “or”
    # before it)``).  Keep that connector typed on the child fragment so the
    # source-definition context elaborator can split it into one child repeal
    # and one bounded final-connector rewrite; without the typed field the
    # clause falls through to the generic overlap residual.
    matches_definition_child_repeal_with_tail_connector = re.finditer(
        r"\b(?:omit|repeal)\s+(?:the\s+)?(?:paragraph|sub-?paragraph)\s+"
        r"\((?P<label>[0-9A-Za-z]+)\)\s*\(\s*and\s+the\s+"
        r"[“\"'‘]?(?P<tail_connector>or|and)[”\"'’]?\s+before\s+it\s*\)"
        r"\s*[.;,]?\s*$",
        text,
        re.I,
    )
    for m in matches_definition_child_repeal_with_tail_connector:
        subs.append(
            {
                "original": f"TEXT_OMIT_PARAGRAPH_{m.group('label').strip()}",
                "replacement": "",
                "tail_connector": m.group("tail_connector").strip().lower(),
                "rule_id": "uk_effect_definition_child_repeal_text_patch",
            }
        )

    # A schedule-list entry can carry an ordered child list while the grafter
    # exposes only the entry's flattened text.  Preserve both source anchors
    # in one typed selector so replay can prove the entry and child boundary;
    # the generic ``omit paragraph`` production must not lose that ownership.
    matches_schedule_entry_child_omission = re.finditer(
        r"\bin\s+the\s+entry\s+that\s+begins\s+"
        r"[“\"'‘](?P<anchor>[^”\"'’]{1,300})[”\"'’]\s*,?\s*"
        r"omit\s+(?:the\s+)?paragraph\s+\((?P<label>[0-9A-Za-z]+)\)",
        text,
        re.I,
    )
    for m in matches_schedule_entry_child_omission:
        anchor = m.group("anchor").strip()
        label = m.group("label").strip()
        if not anchor or not label:
            continue
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=ScheduleEntryChildParagraphSelector(anchor, label),
                    replacement="",
                    rule_id=UK_SCHEDULE_ENTRY_CHILD_PARAGRAPH_OMISSION_RULE_ID,
                )
            )
        )

    matches_all_occurrences_word_repeal = re.finditer(
        r"(?:the\s+)?word\s+[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
        r"in\s+each\s+place\s+where\s+it\s+occurs\s+"
        r"(?:is|are|shall\s+be)\s+(?:repealed|omitted)",
        text,
        re.I,
    )
    for m in matches_all_occurrences_word_repeal:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": "",
                "rule_id": UK_ALL_OCCURRENCES_WORD_REPEAL_RULE_ID,
            }
        )

    matches_imperative_all_occurrences_word_repeal = re.finditer(
        r"\bomit\s*,\s+"
        r"in\s+(?:each|both)\s+places?\s*,\s+"
        rf"(?:the\s+)?(?:word|words)?\s*[“\"'‘](?P<original>{_NON_QUOTE}{{1,500}})[”\"'’]",
        text,
        re.I,
    )
    for m in matches_imperative_all_occurrences_word_repeal:
        original = m.group("original").strip()
        if not original:
            continue
        subs.append(
            {
                "original": original,
                "replacement": "",
                "rule_id": UK_ALL_OCCURRENCES_WORD_REPEAL_RULE_ID,
            }
        )

    matches_ordinal_word_repeal = re.finditer(
        r"(?:the\s+)?word\s+[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
        rf"in\s+the\s+(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"place\s+where\s+it\s+occurs\s+"
        r"(?:is|are|shall\s+be)\s+(?:repealed|omitted)",
        text,
        re.I,
    )
    for m in matches_ordinal_word_repeal:
        subs.append(
            {
                "original": m.group("original").strip(),
                "replacement": "",
                "occurrence": _ORDINAL_OCCURRENCES[m.group("ordinal").lower()],
                "rule_id": UK_ORDINAL_WORD_REPEAL_RULE_ID,
            }
        )

    matches_unquoted_type_label_repeal = re.finditer(
        r"\bomit\s+(?P<label>Type\s+[0-9A-Z]{1,4})\b\s*[.;]?",
        text,
        re.I,
    )
    for m in matches_unquoted_type_label_repeal:
        label = m.group("label").strip()
        subs.append(
            {
                "original": f"TEXT_UNIQUE_LITERAL{US}{label}",
                "replacement": "",
                "rule_id": UK_UNQUOTED_TYPE_LABEL_REPEAL_RULE_ID,
            }
        )

    matches_ordinal_sentence_repeal = re.finditer(
        rf"\bomit\s+(?:the\s+)?(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))*)\s+sentences?\b"
        r"(?!\s+beginning\b)",
        text,
        re.I,
    )
    for m in matches_ordinal_sentence_repeal:
        occurrences = _ordinal_occurrences_from_phrase(m.group("ordinals"))
        for occurrence in sorted(occurrences, key=int, reverse=True):
            subs.append(
                {
                    "original": f"TEXT_SENTENCE_{occurrence}",
                    "replacement": "",
                    "rule_id": UK_ORDINAL_SENTENCE_REPEAL_RULE_ID,
                }
            )

    matches_ordinal_paragraph_repeal = re.finditer(
        rf"\bomit\s+(?:the\s+)?(?P<ordinals>(?:{_ORDINAL_OCCURRENCE_WORDS})"
        rf"(?:\s*(?:,|and)\s*(?:{_ORDINAL_OCCURRENCE_WORDS}))*)\s+"
        r"(?:unnumbered\s+)?paragraphs?\b",
        text,
        re.I,
    )
    for m in matches_ordinal_paragraph_repeal:
        occurrences = _ordinal_occurrences_from_phrase(m.group("ordinals"))
        for occurrence in sorted(occurrences, key=int, reverse=True):
            subs.append(
                {
                    "original": f"TEXT_PARAGRAPH_{occurrence}",
                    "replacement": "",
                    "rule_id": UK_ORDINAL_PARAGRAPH_REPEAL_RULE_ID,
                }
            )

    matches_opening_words_omitted = re.finditer(
        r"\bomit\s+(?:the\s+)?opening\s+words\b",
        text,
        re.I,
    )
    for _m in matches_opening_words_omitted:
        subs.append(
            fragment_to_legacy_dict(
                UKTextRewriteFragment(
                    selector=OpeningWordsSelector(),
                    replacement="",
                    rule_id=UK_OPENING_WORDS_OMISSION_RULE_ID,
                )
            )
        )

    matches_listed_word_and_range_to_end_repeal = re.finditer(
        r"(?:the\s+)?words?\s*[—-]\s*"
        r"(?:[ivxlcdm]+|[0-9A-Za-z]+)\s+[“\"'‘](?P<word>.*?)[”\"'’],?\s+and\s+"
        r"(?:[ivxlcdm]+|[0-9A-Za-z]+)\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]\s+"
        r"to\s+the\s+end,?\s+(?:are|is|shall\s+be)\s+(?:repealed|omitted)",
        text,
        re.I,
    )
    for m in matches_listed_word_and_range_to_end_repeal:
        subs.extend(
            [
                {
                    "original": m.group("word").strip(),
                    "replacement": "",
                    "rule_id": UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID,
                },
                {
                    "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
                    "replacement": "",
                    "rule_id": UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID,
                },
            ]
        )

    matches_listed_quoted_word_omission = re.finditer(
        r"\bomit\s*[—-]\s*(?P<items>.{1,1200}?)(?:[.;]|$)",
        text,
        re.I | re.S,
    )
    for m in matches_listed_quoted_word_omission:
        terms = _quoted_terms(m.group("items"))
        if len(terms) < 2:
            continue
        subs.extend(
            {
                "original": term,
                "replacement": "",
                "rule_id": UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID,
            }
            for term in terms
        )

    matches_imperative_contextual_word_omission = re.finditer(
        r"\bomit\s+(?:the\s+)?(?:word\s+)?[“\"'‘](.*?)[”\"'’]\s+"
        r"((?:immediately\s+)?(?:preceding|following)|after|before)\s+"
        r"(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\)",
        text,
        re.I,
    )
    for m in matches_imperative_contextual_word_omission:
        relation = m.group(2).lower()
        relation_key = (
            "PRECEDING"
            if relation in {"preceding", "immediately preceding", "before"}
            else "FOLLOWING"
        )
        unit_kind = m.group(3).lower().replace("-", "")
        subs.append(
            {
                "original": (
                    f"TEXT_WORD_{m.group(1).strip()}_IMMEDIATELY_"
                    f"{relation_key}_{unit_kind}_{m.group(4).strip()}"
                ),
                "replacement": "",
                "rule_id": "uk_effect_contextual_adjacent_word_omit_text_patch",
            }
        )

    # Pattern 2: Omission from A to B
    matches_direct_quoted_word_omission = re.finditer(
        r"\bomit\s+(?:the\s+)?(?:words?\s+)?[“\"'‘](.*?)[”\"'’]"
        r"(?!\s+(?:immediately\s+)?(?:preceding|following|after|before)\s+"
        r"(?:paragraph|sub-paragraph|subsection)\s+\([0-9A-Za-z]+\))"
        r"(?:\s+at the end(?: of [^.;]+)?)?",
        text,
        re.I,
    )
    for m in matches_direct_quoted_word_omission:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": "",
                "rule_id": "uk_effect_direct_quoted_word_omission_text_patch",
            }
        )

    matches_repeal_quoted_words = re.finditer(
        r"\brepeal\s+(?:the\s+)?words?\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_repeal_quoted_words:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": "",
                "rule_id": "uk_effect_repeal_quoted_words_text_patch",
            }
        )

    matches_cease_effect_quoted_words = re.finditer(
        r"(?:the\s+)?words?\s+[“\"'‘](?P<words>.*?)[”\"'’]\s+"
        r"shall\s+cease\s+to\s+have\s+effect",
        text,
        re.I,
    )
    for m in matches_cease_effect_quoted_words:
        subs.append(
            {
                "original": m.group("words").strip(),
                "replacement": "",
                "rule_id": UK_CEASE_EFFECT_QUOTED_WORD_REPEAL_RULE_ID,
            }
        )

    matches_repeal_range = re.finditer(
        r"(?:the\s+)?words?\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:\s+\(\s*(?:where\s+)?(?:it\s+)?(?:in\s+)?(?:the\s+)?"
        r"(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"(?:\s+place\s+where\s+it\s+occurs|\s+occurring)\s*\))?"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’](?P<pre_predicate_comma>,)?\s+"
        r"(?:are|is|shall\s+be)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_repeal_range:
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
            "replacement": "",
            "rule_id": UK_RANGE_REPEAL_RULE_ID,
        }
        if m.group("pre_predicate_comma"):
            patch["rule_id"] = UK_RANGE_REPEAL_PRE_PREDICATE_COMMA_RULE_ID
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_repeal_text_patch"
        subs.append(patch)

    matches_repeal_range_end_occurrence = re.finditer(
        r"(?:the\s+)?words?\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’],?\s+"
        rf"where\s+(?:(?:it|they|those words?)\s+)?(?P<end_ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+"
        r"(?:occurs?|occurring|appear)s?,?\s+"
        r"(?:are|is|shall\s+be)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_repeal_range_end_occurrence:
        subs.append(
            {
                "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
                "replacement": "",
                "end_occurrence": _ORDINAL_OCCURRENCES[m.group("end_ordinal").lower()],
                "rule_id": "uk_effect_range_independent_end_occurrence_repeal_text_patch",
            }
        )

    matches_passive_repeal_to_end = re.finditer(
        r"(?:the\s+)?words?\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]"
        rf"(?:,?\s+where\s+(?P<ordinal>{_ORDINAL_OCCURRENCE_WORDS})\s+occurring)?"
        r",?\s+to\s+the\s+end"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        r"\s+(?:are|is|shall\s+be)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_passive_repeal_to_end:
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
            "replacement": "",
            "rule_id": "uk_effect_range_to_end_passive_repeal_text_patch",
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_to_end_passive_ordinal_repeal_text_patch"
        subs.append(patch)

    matches_cease_effect_range_to_end = re.finditer(
        r"(?:the\s+)?words?\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]\s+"
        r"to\s+the\s+end"
        r"(?:\s+of\s+(?:(?:the|that)\s+)?(?:subsection|paragraph|sub-paragraph|section))?"
        r"\s+shall\s+cease\s+to\s+have\s+effect",
        text,
        re.I,
    )
    for m in matches_cease_effect_range_to_end:
        subs.append(
            {
                "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
                "replacement": "",
                "rule_id": UK_CEASE_EFFECT_RANGE_TO_END_REPEAL_RULE_ID,
            }
        )

    matches_passive_repeal_onwards = re.finditer(
        r"(?:the\s+)?words?\s+from\s+[“\"'‘](?P<start>.*?)[”\"'’]\s+"
        r"onwards\s+(?:are|is|shall\s+be)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_passive_repeal_onwards:
        subs.append(
            {
                "original": f"TEXT_FROM_{m.group('start').strip()}_TO_END",
                "replacement": "",
                "rule_id": "uk_effect_range_to_end_passive_repeal_text_patch",
            }
        )

    matches_omit = re.finditer(r"from [“\"'‘](.*?)[”\"'’] to [“\"'‘](.*?)[”\"'’] (?:are omitted|is omitted|omit)", text, re.I)
    for m in matches_omit:
        subs.append({"original": f"FROM_{m.group(1)}_TO_{m.group(2)}", "replacement": ""})

    matches_omit_range = re.finditer(
        r"\bomit\s+(?:(?:the\s+)?words?\s+)?from\s+[“\"'‘](?P<start>.*?)[”\"'’]"
        r"(?:\s+\(\s*(?:where\s+)?(?:it\s+)?(?:in\s+)?(?:the\s+)?"
        r"(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)"
        r"(?:\s+place\s+where\s+it\s+occurs|\s+occurring)\s*\))?"
        r"\s+to\s+[“\"'‘](?P<end>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_omit_range:
        patch = {
            "original": f"TEXT_FROM_{m.group('start').strip()}_TO_{m.group('end').strip()}",
            "replacement": "",
            "rule_id": "uk_effect_omit_quoted_range_text_patch",
        }
        if m.group("ordinal"):
            patch["occurrence"] = _ORDINAL_OCCURRENCES[m.group("ordinal").lower()]
            patch["rule_id"] = "uk_effect_range_occurrence_repeal_text_patch"
        subs.append(patch)

    matches_omit_after_anchor = re.finditer(
        r"\bomit\s+(?:the\s+)?words?\s+after\s+[“\"'‘](?P<anchor>.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_omit_after_anchor:
        subs.append(
            {
                "original": f"TEXT_AFTER_{m.group('anchor').strip()}_TO_END",
                "replacement": "",
                "rule_id": "uk_effect_after_anchor_to_end_omission_text_patch",
            }
        )

    for m in _OMIT_SECTION_REFERENCE_RE.finditer(text):
        subs.append(
            {
                "original": " ".join(m.group("reference").split()).strip(),
                "replacement": "",
                "rule_id": UK_SECTION_REFERENCE_REPEAL_RULE_ID,
            }
        )

    matches_omit_to_end = re.finditer(
        r"omit (?:(?:the )?words? )?from [“\"'‘](.*?)[”\"'’] to the end",
        text,
        re.I,
    )
    for m in matches_omit_to_end:
        subs.append({"original": f"TEXT_FROM_{m.group(1).strip()}_TO_END", "replacement": ""})

    matches_omit_to_end_ordinal = re.finditer(
        r"(?:omit\s+)?(?:(?:the )?words? )?from [“\"'‘](.*?)[”\"'’]\s+in the\s+(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+place where it occurs to the end\s+(?:are|is)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_omit_to_end_ordinal:
        subs.append(
            {
                "original": f"TEXT_FROM_{m.group(1).strip()}_TO_END",
                "replacement": "",
                "occurrence": _ORDINAL_OCCURRENCES[m.group(2).lower()],
            }
        )

    matches_final_quoted_word_omitted = re.finditer(
        r"omit\s+(?:the\s+)?final\s+[“\"'‘](.*?)[”\"'’]",
        text,
        re.I,
    )
    for m in matches_final_quoted_word_omitted:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": "",
                "occurrence": "-1",
                "rule_id": "uk_effect_final_quoted_word_omit_text_patch",
            }
        )

    matches_definition_repeal = re.finditer(
        r"(?:the )?definitions? of (?P<terms>.+?)\s+"
        r"(?:is|are|shall\s+be)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    # ``in the definition of “X”, the words “Y” are repealed`` omits words
    # inside one entry; it must not lower as a repeal of the whole entry X.
    in_definition_word_repeal_spans: list[tuple[int, int]] = []
    for m in matches_definition_repeal:
        definition_clause = _definition_repeal_clause(m.group("terms"))
        if definition_clause is None:
            continue
        defined_terms, scoped_operands = definition_clause
        if not scoped_operands:
            for term in defined_terms:
                subs.append(
                    {
                        "original": f"TEXT_DEFINITION_ENTRY_{term}",
                        "replacement": "",
                        "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                    }
                )
            continue
        in_definition_word_repeal_spans.append((m.start(), m.end()))
        for operand in scoped_operands:
            subs.append(
                {
                    "original": f"TEXT_IN_DEFINITION_{defined_terms[0]}{US}DELETE{US}{operand}",
                    "replacement": "",
                    "rule_id": UK_IN_DEFINITION_QUOTED_WORDS_REPEAL_RULE_ID,
                }
            )

    matches_imperative_definition_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?definitions?\s+of\s*[—:-]?\s+(.+?)(?:[.;]|$)",
        text,
        re.I,
    )
    for m in matches_imperative_definition_repeal:
        for term in _quoted_terms(m.group(1)):
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                }
            )

    matches_quoted_imperative_definition_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?definitions?\s+of\s*[—:-]?\s+"
        r"(?P<terms>(?:[“\"'‘][^”\"'’]+[”\"'’]"
        r"(?:\s*(?:,|and)\s*)?)+)\s*(?:[.;]|$)",
        text,
        re.I,
    )
    for m in matches_quoted_imperative_definition_repeal:
        for term in _quoted_terms(m.group("terms")):
            normalized_term = term.rstrip(";:").strip()
            if normalized_term:
                subs.append(
                    {
                        "original": f"TEXT_DEFINITION_ENTRY_{normalized_term}",
                        "replacement": "",
                        "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                    }
                )

    matches_entry_defining_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?entr(?:y|ies)\s+defining\s+"
        r"(?P<terms>.{1,700}?)(?:[.;]|,\s*(?:and)?|$)",
        text,
        re.I | re.S,
    )
    for m in matches_entry_defining_repeal:
        for term in _quoted_terms(m.group("terms")):
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                }
            )

    matches_following_definition_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?following\s+definitions?\s*[—:-]\s*"
        r"(?P<terms>.{1,700}?)(?:[.;]|$)",
        text,
        re.I | re.S,
    )
    for m in matches_following_definition_repeal:
        for term in _quoted_terms(m.group("terms")):
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                }
            )

    matches_quoted_entry_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?entr(?:y|ies)\s+"
        r"(?:for|relating\s+to)\s+(?P<terms>.{1,700}?)(?:[.;]|$)",
        text,
        re.I | re.S,
    )
    for m in matches_quoted_entry_repeal:
        for term in _quoted_terms(m.group("terms")):
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                }
            )

    matches_imperative_definition_relating_repeal = re.finditer(
        r"\bomit\s+(?:the\s+)?definition\s+relating\s+to\s+"
        r"(?P<term>[A-Za-z][A-Za-z0-9&'(). /-]{1,140}?)"
        r"(?:\s*,\s*(?:and)?|[.;]|$)",
        text,
        re.I,
    )
    for m in matches_imperative_definition_relating_repeal:
        term = " ".join(m.group("term").split()).strip()
        if term:
            subs.append(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "rule_id": "uk_effect_definition_entry_repeal_text_patch",
                }
            )

    matches_words_are_omitted = re.finditer(
        r"(?:the )?words? [“\"'‘](.*?)[”\"'’]\s+(?:is|are)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_words_are_omitted:
        if any(start <= m.start() < end for start, end in in_definition_word_repeal_spans):
            continue
        subs.append({"original": m.group(1).strip(), "replacement": ""})

    matches_words_shall_be_omitted = re.finditer(
        r"(?:the )?words? [“\"'‘](.*?)[”\"'’]\s+shall\s+be\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_words_shall_be_omitted:
        if any(start <= m.start() < end for start, end in in_definition_word_repeal_spans):
            continue
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": "",
                "rule_id": "uk_effect_quoted_word_passive_omit_text_patch",
            }
        )

    for m in _POST_CHILD_QUOTED_WORD_PASSIVE_OMIT_RE.finditer(text):
        subs.append(
            {
                "original": m.group("word").strip(),
                "replacement": "",
                "rule_id": "uk_effect_quoted_word_passive_omit_text_patch",
            }
        )

    matches_final_word_repealed = re.finditer(
        r"(?:the\s+)?word\s+[“\"'‘](.*?)[”\"'’]\s+at the end(?: of [^.;]+)?\s+"
        r"(?:is|are)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_final_word_repealed:
        subs.append(
            {
                "original": m.group(1).strip(),
                "replacement": "",
                "occurrence": "-1",
                "rule_id": "uk_effect_final_quoted_word_repeal_text_patch",
            }
        )

    matches_final_bare_quoted_word_repealed = re.finditer(
        r"(?:the\s+)?[“\"'‘](?P<word>.*?)[”\"'’]\s+at the end(?: of [^.;]+)?\s+"
        r"(?:is|are)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_final_bare_quoted_word_repealed:
        subs.append(
            {
                "original": m.group("word").strip(),
                "replacement": "",
                "occurrence": "-1",
                "rule_id": "uk_effect_final_bare_quoted_word_repeal_text_patch",
            }
        )

    matches_contextual_word_repeal = re.finditer(
        r"(?:the )?word [“\"'‘](.*?)[”\"'’]\s+"
        r"(?:(immediately preceding|immediately following)|which (?:immediately )?follows|which appears immediately after)\s+"
        r"(paragraph|sub-paragraph|subsection)\s+\(([0-9A-Za-z]+)\)\s+"
        r"(?:is|are)\s+(?:omitted|repealed)",
        text,
        re.I,
    )
    for m in matches_contextual_word_repeal:
        relation = m.group(2) or "immediately following"
        relation_key = "PRECEDING" if "preceding" in relation.lower() else "FOLLOWING"
        unit_kind = m.group(3).lower().replace("-", "")
        subs.append(
            {
                "original": (
                    f"TEXT_WORD_{m.group(1).strip()}_IMMEDIATELY_"
                    f"{relation_key}_{unit_kind}_{m.group(4).strip()}"
                ),
                "replacement": "",
                "rule_id": "uk_effect_contextual_adjacent_word_repeal_text_patch",
            }
        )

    for m in _TARGET_CONTEXTUAL_WORD_REPEAL_RE.finditer(text):
        unit_kind = m.group("unit_kind").lower().replace("-", "")
        if unit_kind == "subsection":
            anchor_kind = "paragraph"
        elif unit_kind == "paragraph":
            anchor_kind = "subparagraph"
        else:
            anchor_kind = "item"
        subs.append(
            {
                "original": f"TEXT_WORD_{m.group('word').strip()}_IMMEDIATELY_FOLLOWING_{anchor_kind}_{m.group('label').strip()}",
                "replacement": "",
                "rule_id": "uk_effect_contextual_nested_word_repeal_text_patch",
            }
        )
    for m in _DEEP_TARGET_CONTEXTUAL_WORD_REPEAL_RE.finditer(text):
        unit_kind = m.group("unit_kind").lower().replace("-", "")
        if unit_kind == "subsection":
            anchor_kind = "subparagraph"
        elif unit_kind == "paragraph":
            anchor_kind = "item"
        else:
            anchor_kind = "subitem"
        subs.append(
            {
                "original": f"TEXT_WORD_{m.group('word').strip()}_IMMEDIATELY_FOLLOWING_{anchor_kind}_{m.group('label').strip()}",
                "replacement": "",
                "rule_id": "uk_effect_contextual_nested_word_repeal_text_patch",
            }
        )


@lru_cache(maxsize=8192)
def _parse_fragment_substitution_cached(text: str) -> tuple[UKTextRewriteFragment, ...]:
    """NLP-enhanced fragment extraction; returns typed rewrite fragments.

    The recognizers build legacy dicts internally, but the cached result is the
    typed-fragment form — that is the canonical parse fact. The public dict API
    (:func:`parse_fragment_substitution`) is the serialization of these fragments,
    not the other way round.
    'for "the Lord Chancellor" substitute "the Secretary of State"'
    'from "(a)" to "(b)" are omitted'
    """
    # Every pattern this function evaluates requires at least one of the
    # operative verbs below somewhere in the input. Skipping the function
    # entirely for inputs that contain none eliminates the catastrophic-
    # backtracking case observed on tax-table-heavy statutes, where the
    # regex engine would scan thousands of bytes of quoted strings looking
    # for an anchor that does not exist.
    lower_text = text.lower()
    if not any(
        verb in lower_text
        for verb in (
            "substitut",
            "insert",
            "omit",
            "replac",
            "become",
            "repeal",
            "cease",
            "add",
            "include",
        )
    ):
        return ()

    subs = []

    text = normalize_uk_parser_text(text)
    normalized_lower_text = text.lower()
    if (
        "for " in normalized_lower_text
        or ("replace" in normalized_lower_text and " with " in normalized_lower_text)
        # "… become, respectively, …" substitutions carry no "for"/"replace …
        # with" cue but are recognized inside _parse_leading_substitutions.
        or "become" in normalized_lower_text
    ):
        _parse_leading_substitutions(text, subs)

    if any(
        cue in normalized_lower_text
        for cue in ("for ", "after ", "from ", "definition")
        + ("at the end", "before ", "substitute", "replaced with")
    ):
        _parse_respectively_and_anchored_inserts(text, subs)

    if any(
        cue in normalized_lower_text
        for cue in ("insert", "include", "add", "replac", "definition")
    ):
        _parse_trailing_inserts(text, subs)

    if any(
        cue in normalized_lower_text
        for cue in ("omit", "repeal", "cease", "revok", "delete", "leave out", "definition")
    ):
        _parse_trailing_repeals_and_omissions(text, subs)

    # Pattern 3: Reversed-order substitution: substitute "X" for "Y"
    # Requires that the original (after "for") starts with a quote character —
    # this prevents false positives when "for" appears inside the replacement text,
    # e.g. 'substitute "the Commissioner for Public Appointments" ...' would
    # otherwise split on the "for" inside the quoted string.
    if not subs:
        m = re.search(r"substitute (.*?) for ([\"'\u201c\u201d\u2018\u2019].*)", text, re.I)
        if m:
            subs.append(
                {
                    "original": m.group(2).strip(),
                    "replacement": m.group(1).strip(),
                    "rule_id": UK_REVERSED_ORDER_SUBSTITUTION_RULE_ID,
                }
            )

    subs = _mark_compound_lettered_text_patches(text, subs)
    return tuple(
        fragment_from_legacy_dict(sub) for sub in _deduplicate_fragment_substitutions(subs)
    )
