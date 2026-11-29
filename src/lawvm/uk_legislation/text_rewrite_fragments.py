"""UK text-rewrite fragment provenance helpers."""

import json
import re
from lxml import etree as ET
from dataclasses import dataclass
from typing import Any, cast
from collections.abc import Mapping

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _addr_container
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.nlp_parser import (
    UK_DANGLING_ACTIVE_SUBSTITUTION_QUOTE_RULE_ID,
    UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID,
    UK_AFTER_QUOTED_ANCHOR_EXCEPT_CHILD_INSERT_RULE_ID,
    UK_BARE_QUOTED_SUBSTITUTION_RULE_ID,
    UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID,
    UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID,
    UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID,
    UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID,
    UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID,
    UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID,
    UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID,
    UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID,
    UK_BEFORE_QUOTED_ANCHOR_ALL_OCCURRENCES_INSERT_RULE_ID,
    UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID,
    UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID,
    UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID,
    UK_AT_END_STEP_INSERT_RULE_ID,
    UK_BEFORE_STEP_INSERT_RULE_ID,
    UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID,
    UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID,
    UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID,
    UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID,
    UK_IN_DEFINITION_CHILD_BEFORE_ANCHOR_INSERT_RULE_ID,
    UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID,
    UK_AT_END_DANGLING_INSERT_QUOTE_RULE_ID,
    UK_AT_END_NOT_AS_PART_INSERT_RULE_ID,
    UK_AT_END_STRAY_FULL_STOP_INSERT_RULE_ID,
    UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID,
    UK_AT_END_QUOTED_DASH_TEXT_INSERTION_RULE_ID,
    UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
    UK_BEFORE_CHILD_BLOCK_SUBSTITUTION_RULE_ID,
    UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID,
    UK_BEGINNING_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
    UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID,
    UK_CEASE_EFFECT_QUOTED_WORD_REPEAL_RULE_ID,
    UK_CEASE_EFFECT_RANGE_TO_END_REPEAL_RULE_ID,
    UK_DANGLING_PASSIVE_SUBSTITUTION_QUOTE_RULE_ID,
    UK_FROM_BEGINNING_OMISSION_RULE_ID,
    UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID,
    UK_RANGE_REPEAL_RULE_ID,
    UK_RANGE_SUBSTITUTION_RULE_ID,
    UK_RANGE_TO_END_BARE_QUOTED_SUBSTITUTION_RULE_ID,
    UK_RANGE_UNQUOTED_SUBSTITUTION_RULE_ID,
    UK_RANGE_TO_END_MISSING_THE_SUBSTITUTION_RULE_ID,
    UK_RANGE_TO_END_QUOTED_DASH_SUBSTITUTION_RULE_ID,
    UK_RANGE_TO_END_ORDINAL_BLOCK_SUBSTITUTION_RULE_ID,
    UK_RANGE_WHERE_ORDINAL_SUBSTITUTION_RULE_ID,
    US,
    UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID,
    UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID,
    UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID,
    UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID,
    UK_ALL_OCCURRENCES_WORD_REPEAL_RULE_ID,
    UK_ORDINAL_WORD_REPEAL_RULE_ID,
    UK_UNQUOTED_TYPE_LABEL_REPEAL_RULE_ID,
    UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID,
    UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID,
    UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RULE_ID,
    UK_RANGE_REPEAL_PRE_PREDICATE_COMMA_RULE_ID,
    UK_REFERENCE_TO_SUBSTITUTION_RULE_ID,
    UK_SECTION_REFERENCE_REPEAL_RULE_ID,
    UK_VARIED_BY_SUBSTITUTING_TEXT_PATCH_RULE_ID,
    UK_IN_DEFINITION_AT_END_TARGET_CONTEXT_INSERT_RULE_ID,
    UK_UNQUOTED_DEFINITION_RANGE_TO_END_SUBSTITUTION_RULE_ID,
    UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
    UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID,
    _COMPOUND_LETTERED_TEXT_PATCH_RULE_ID,
)
from lawvm.uk_legislation.provenance_notes import NOTE_FRAGMENT_SUB, NOTE_TEXT_REWRITE_RULE
from lawvm.uk_legislation.phase_discipline import UK_PHASE_CANONICAL_OP_COMPILATION
from lawvm.uk_legislation.source_amendment_program_fragments import (
    UK_AMENDMENT_PROGRAM_INSERTED_PARENT_CHILD_INSERT_RULE_ID,
)
from lawvm.uk_legislation.witness_sidecars import _witness_for_op

UK_METADATA_CARRIED_QUOTED_WORDS_REPEAL_RULE_ID = (
    "uk_effect_metadata_carried_quoted_words_repeal_text_patch"
)
UK_METADATA_CARRIED_OMITTING_WORDS_REPEAL_RULE_ID = (
    "uk_effect_metadata_carried_omitting_words_repeal_text_patch"
)
UK_METADATA_CARRIED_SUBSTITUTING_WORDS_RULE_ID = (
    "uk_effect_metadata_carried_substituting_words_text_patch"
)
UK_MIXED_STRUCTURAL_TEXT_REWRITE_TEXT_HALF_REPEAL_RULE_ID = (
    "uk_effect_mixed_structural_text_rewrite_text_half_repeal"
)
UK_METADATA_CARRIED_AFTER_ORDINAL_INSERT_RULE_ID = (
    "uk_effect_metadata_carried_after_ordinal_insert_text_patch"
)
UK_METADATA_CARRIED_AFTER_SUBSTITUTE_INSERT_RULE_ID = (
    "uk_effect_metadata_carried_after_substitute_insert_text_patch"
)
UK_AFTER_ANCHOR_SUBSTITUTE_TAIL_SUBSTITUTION_RULE_ID = (
    "uk_effect_after_anchor_substitute_tail_substitution_text_patch"
)
UK_NEGATIVE_LEFT_CONTEXT_EXCLUDED_CHILDREN_SUBSTITUTION_RULE_ID = (
    "uk_effect_negative_left_context_excluded_children_substitution_text_patch"
)
UK_METADATA_CARRIED_AT_END_SUBSTITUTE_INSERT_RULE_ID = (
    "uk_effect_metadata_carried_at_end_substitute_insert_text_patch"
)
UK_METADATA_CARRIED_AT_END_ADD_INSERT_RULE_ID = (
    "uk_effect_metadata_carried_at_end_add_insert_text_patch"
)
UK_METADATA_CARRIED_AT_END_INSERT_QUOTED_RULE_ID = (
    "uk_effect_metadata_carried_at_end_insert_quoted_text_patch"
)
UK_METADATA_CARRIED_RANGE_INSERT_SUBSTITUTION_RULE_ID = (
    "uk_effect_metadata_carried_range_insert_substitution_text_patch"
)
UK_TARGET_SCOPED_EACH_CHILD_AFTER_WORD_INSERT_RULE_ID = (
    "uk_effect_target_scoped_each_child_after_word_insert_text_patch"
)
UK_SOURCE_PARENT_CARRIED_AFTER_WORD_ORDINAL_INSERT_RULE_ID = (
    "uk_effect_source_parent_carried_after_word_ordinal_insert_text_patch"
)
UK_CONTEXTUAL_ADJACENT_WORD_OMIT_RULE_ID = "uk_effect_contextual_adjacent_word_omit_text_patch"
UK_RANGE_TO_END_THERE_IS_SUBSTITUTED_RULE_ID = "uk_effect_range_to_end_there_is_substituted_text_patch"
UK_AFTER_ANCHOR_TO_END_OMISSION_RULE_ID = "uk_effect_after_anchor_to_end_omission_text_patch"
UK_QUOTED_WORDS_ANCHOR_TO_END_SUBSTITUTION_RULE_ID = (
    "uk_effect_quoted_words_anchor_to_end_substitution_text_patch"
)
UK_MISSING_SPACE_THERE_IS_SUBSTITUTED_RULE_ID = (
    "uk_effect_missing_space_there_is_substituted_text_patch"
)
UK_RANGE_INDEPENDENT_END_OCCURRENCE_REPEAL_RULE_ID = (
    "uk_effect_range_independent_end_occurrence_repeal_text_patch"
)
UK_SOURCE_CARRIED_CHILD_TAIL_REPEAL_RULE_ID = "uk_effect_source_carried_child_tail_repeal_text_patch"
UK_SOURCE_CARRIED_DEICTIC_CHILD_TAIL_REPEAL_RULE_ID = (
    "uk_effect_source_carried_deictic_child_tail_repeal_text_patch"
)
UK_SOURCE_CARRIED_CHILD_LIST_TAIL_REPEAL_RULE_ID = (
    "uk_effect_source_carried_child_list_tail_repeal_text_patch"
)
UK_SOURCE_CARRIED_FOLLOWING_WORDS_REPEAL_RULE_ID = (
    "uk_effect_source_carried_following_words_repeal_text_patch"
)
UK_SOURCE_CARRIED_SUBPARAGRAPH_TAIL_REPEAL_RULE_ID = (
    "uk_effect_source_carried_subparagraph_tail_repeal_text_patch"
)
UK_SOURCE_CARRIED_CHILD_TAIL_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_carried_child_tail_substitution_text_patch"
)
UK_SOURCE_CARRIED_BETWEEN_PARAGRAPHS_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_carried_between_paragraphs_substitution_text_patch"
)
UK_SOURCE_CARRIED_MULTI_SUBUNIT_REPEAL_RULE_ID = (
    "uk_effect_source_carried_multi_subunit_repeal_text_patch"
)
UK_SOURCE_CARRIED_MULTI_SUBUNIT_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_carried_multi_subunit_substitution_text_patch"
)
UK_DEFINITION_CHILD_AND_TAIL_SUBSTITUTION_RULE_ID = (
    "uk_effect_definition_child_and_tail_substitution_text_patch"
)
UK_IN_DEFINITION_AFTER_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_in_definition_after_anchor_insert_text_patch"
)
UK_IN_DEFINITION_AFTER_ANCHOR_ADD_RULE_ID = (
    "uk_effect_in_definition_after_anchor_add_text_patch"
)
UK_IN_DEFINITION_AFTER_PARAGRAPHS_INSERT_RULE_ID = (
    "uk_effect_in_definition_after_paragraphs_insert_text_patch"
)
UK_WHEREVER_THEY_OCCUR_SUBSTITUTION_RULE_ID = (
    "uk_effect_wherever_they_occur_substitution_text_patch"
)
UK_MIXED_BODY_HEADING_SUBSTITUTION_RULE_ID = (
    "uk_effect_mixed_body_heading_substitution_split_text_patch"
)
UK_AMENDMENT_INSERTED_TEXT_SUBSTITUTION_RULE_ID = (
    "uk_effect_amendment_inserted_text_substitution_text_patch"
)
UK_RANGE_INDEPENDENT_END_OCCURRENCE_RULE_ID = (
    "uk_effect_range_independent_end_occurrence_text_patch"
)
UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID = (
    "uk_effect_source_range_definition_entry_insert_text_patch"
)
UK_INTERPRETATION_ENTRIES_RELATING_REPEAL_RULE_ID = (
    "uk_effect_interpretation_entries_relating_repeal_text_patch"
)
UK_CHILD_QUALIFIED_RANGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_child_qualified_range_substitution_text_patch"
)
UK_METADATA_CARRIED_DEFINITION_ENTRY_REPEAL_RULE_ID = (
    "uk_effect_metadata_carried_definition_entry_repeal_text_patch"
)
UK_METADATA_CARRIED_DEFINITION_QUOTED_WORD_REPEAL_RULE_ID = (
    "uk_effect_metadata_carried_definition_quoted_word_repeal_text_patch"
)
UK_DEFINITION_ANCHOR_FINAL_PUNCTUATION_SUBSTITUTION_RULE_ID = (
    "uk_effect_definition_anchor_final_punctuation_substitution_text_patch"
)
UK_DEFINITION_ANCHOR_TAIL_INSERT_RULE_ID = (
    "uk_effect_definition_anchor_tail_insert_text_patch"
)
UK_COMPOUND_LETTERED_TEXT_PATCH_RULE_ID = _COMPOUND_LETTERED_TEXT_PATCH_RULE_ID

UK_ALL_OCCURRENCES_TEXT_REWRITE_RULE_IDS = frozenset(
    {
        "uk_effect_after_quoted_anchor_all_occurrences_insert_text_patch",
        "uk_effect_after_quoted_anchor_each_occasion_insert_text_patch",
        "uk_effect_all_occurrences_substitution_text_patch",
        UK_BEFORE_QUOTED_ANCHOR_ALL_OCCURRENCES_INSERT_RULE_ID,
        "uk_effect_mixed_body_heading_all_occurrences_substitution_text_patch",
        UK_ALL_OCCURRENCES_WORD_REPEAL_RULE_ID,
        "uk_effect_in_definition_after_anchor_all_occurrences_insert_text_patch",
        UK_MULTI_WHEREVER_OCCURRING_SUBSTITUTION_RULE_ID,
        UK_UNQUOTED_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
        "uk_effect_respectively_all_occurrences_substitution_text_patch",
        "uk_effect_source_parent_grouped_after_anchor_all_occurrences_insert_text_patch",
        "uk_effect_source_parent_each_provision_substitution_text_patch",
        "uk_effect_wherever_occurring_substitution_text_patch",
        UK_WHEREVER_THEY_OCCUR_SUBSTITUTION_RULE_ID,
    }
)

_SCOPE_NOTE_QUOTED_SUBSTITUTION_RX = re.compile(
    r"for\s+(?:the\s+word\s+|the\s+words\s+|word\s+|words\s+)?"
    r"[“\"'‘](?P<original>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’]\s*"
    r"\((?P<scope_note>[^()]{1,500})\),?\s+substitute\s+"
    r"[“\"'‘](?P<replacement>[^\"'\u201c\u201d\u2018\u2019]{1,500})[”\"'’]",
    re.I,
)

@dataclass(frozen=True)
class UKLabeledChildEndRangeLowering:
    primary: dict[str, Any]
    curr_action: str | None
    skip_effect: bool


@dataclass(frozen=True, slots=True)
class UKMalformedFragmentSubstitutionNote:
    """A fragment-substitution carrier that fails its typed JSON shape."""

    reason: str
    raw_preview: str
    item_index: int | None = None


_OMISSION_OPERAND_SEPARATOR_TOKENS = frozenset({",", "and", "the", "word", "words"})


def _is_omission_operand_separator(gap: str) -> bool:
    """True when ``gap`` only joins two quoted omission operands."""
    return all(
        token in _OMISSION_OPERAND_SEPARATOR_TOKENS
        for token in gap.replace(",", " , ").lower().split()
    )


def _quoted_omission_operands(
    text: str, start: int, end: int, *, runs_to_predicate: bool
) -> tuple[tuple[str, ...], int]:
    """Return the leading run of quoted operands in ``text[start:end]`` and its end.

    Operands are joined only by separators.  With ``runs_to_predicate`` the run
    must reach ``end`` (the passive predicate); otherwise the operand set is
    unproved and empty.
    """
    operand_list = text[start:end]
    operands: list[str] = []
    cursor = 0
    for match in re.finditer(r"(?:“(?P<curly>.*?)”|\"(?P<double>.*?)\")", operand_list):
        if not _is_omission_operand_separator(operand_list[cursor : match.start()]):
            break
        operands.append(
            match.group("curly") if match.group("curly") is not None else match.group("double")
        )
        cursor = match.end()
    if runs_to_predicate and not _is_omission_operand_separator(operand_list[cursor:]):
        return (), start
    return tuple(operands), start + cursor


def _multi_quoted_word_repeal_fragments(
    *,
    extracted_text: str | None,
    effect_type: str,
) -> tuple[dict[str, str], ...]:
    """Return one deletion per quoted operand of a quoted-word omission clause.

    Only the quoted operands of the omission clause are deleted: the list
    directly after ``omit``/``repeal``, or the list between ``the words`` and
    ``are/is repealed|omitted``.  A quoted term, anchor, title or citation
    elsewhere in the instruction is context, not an operand.  The result
    replaces the parser's single fragment only when the instruction quotes
    more than that one span, so a lone operand keeps the parser's selector.
    """
    norm_effect_type = (effect_type or "").strip().lower()
    if norm_effect_type not in {"words repealed", "word repealed", "words omitted", "word omitted"}:
        return ()
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return ()
    if re.search(
        r"\bthe\s+words?\s+from\s+[“\"].+?[”\"](?:\s*\([^)]*\))?\s+to\s+[“\"].+?[”\"]",
        text,
        flags=re.I,
    ):
        return ()
    imperative = re.search(r"\b(?:omit|repeal)\s+[“\"]", text, flags=re.I)
    quoted_operands: tuple[str, ...] = ()
    list_start = list_end = 0
    if imperative is not None:
        list_start = imperative.end() - 1
        quoted_operands, list_end = _quoted_omission_operands(
            text, list_start, len(text), runs_to_predicate=False
        )
    else:
        predicate = re.search(r"\b(?:are|is)\s+(?:repealed|omitted)\b", text, flags=re.I)
        if predicate is None:
            return ()
        for head in re.finditer(r"\bthe\s+words?\b", text, flags=re.I):
            if head.end() > predicate.start():
                break
            list_start = head.end()
            quoted_operands, list_end = _quoted_omission_operands(
                text, list_start, predicate.start(), runs_to_predicate=True
            )
            if quoted_operands:
                break
    quoted = tuple(
        " ".join(fragment.split()).strip()
        for fragment in quoted_operands
        if " ".join(fragment.split()).strip()
    )
    if not quoted:
        return ()
    outside_operands = text[:list_start] + text[list_end:]
    if len(quoted) < 2 and "“" not in outside_operands and '"' not in outside_operands:
        return ()
    return tuple(
        {
            "original": fragment,
            "replacement": "",
            "rule_id": UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID,
        }
        for fragment in quoted
    )


def _fragment_substitution(op: LegalOperation) -> list[dict[str, str]] | None:
    """Return typed fragment-substitution data from the lowered witness."""
    witness = _witness_for_op(op)
    text_rewrite_witness = witness.text_rewrite_witness if witness is not None else None
    if text_rewrite_witness is not None and text_rewrite_witness.alternatives:
        fragments: list[dict[str, str]] = []
        for original, replacement in text_rewrite_witness.alternatives:
            if not original:
                continue
            fragment = {"original": original, "replacement": replacement}
            if text_rewrite_witness.occurrence:
                fragment["occurrence"] = str(text_rewrite_witness.occurrence)
            if text_rewrite_witness.end_occurrence:
                fragment["end_occurrence"] = str(text_rewrite_witness.end_occurrence)
            fragments.append(fragment)
        return fragments
    for note in op.provenance_tags:
        if not str(note).startswith(NOTE_FRAGMENT_SUB):
            continue
        try:
            payload = json.loads(str(note)[len(NOTE_FRAGMENT_SUB) :])
        except json.JSONDecodeError:
            return None
        if isinstance(payload, list):
            fragments: list[dict[str, str]] = []
            for item in payload:
                if not isinstance(item, dict) or not str(item.get("original") or ""):
                    continue
                fragment = {
                    "original": str(item.get("original") or ""),
                    "replacement": str(item.get("replacement") or ""),
                }
                if item.get("occurrence"):
                    fragment["occurrence"] = str(item.get("occurrence") or "")
                if item.get("end_occurrence"):
                    fragment["end_occurrence"] = str(item.get("end_occurrence") or "")
                fragments.append(fragment)
            return fragments
    return None


def _malformed_fragment_substitution_note(
    op: LegalOperation,
) -> UKMalformedFragmentSubstitutionNote | None:
    """Return a blocking witness for a present-but-invalid fragment carrier.

    A fragment note is a list of objects because empty replacements are legal
    (word omission). The old decoder silently skipped malformed entries or
    returned ``None`` on invalid JSON, which made a typed recovery lane vanish
    and left the primary text operation free to proceed. Validate the complete
    carrier before replay so that carrier corruption is visible and fail-closed.
    """

    for note in getattr(op, "provenance_tags", ()) or ():
        note_text = str(note)
        if not note_text.startswith(NOTE_FRAGMENT_SUB):
            continue
        raw_payload = note_text[len(NOTE_FRAGMENT_SUB) :]
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError:
            return UKMalformedFragmentSubstitutionNote(
                reason="invalid_json",
                raw_preview=note_text[:400],
            )
        if not isinstance(payload, list) or not payload:
            return UKMalformedFragmentSubstitutionNote(
                reason="non_empty_list_required",
                raw_preview=note_text[:400],
            )
        for index, item in enumerate(payload):
            if not isinstance(item, dict):
                return UKMalformedFragmentSubstitutionNote(
                    reason="item_not_object",
                    raw_preview=note_text[:400],
                    item_index=index,
                )
            item_payload = cast(dict[str, Any], item)
            original = item_payload.get("original")
            replacement = item_payload.get("replacement", "")
            if not isinstance(original, str) or not original.strip():
                return UKMalformedFragmentSubstitutionNote(
                    reason="item_original_missing",
                    raw_preview=note_text[:400],
                    item_index=index,
                )
            if not isinstance(replacement, str):
                return UKMalformedFragmentSubstitutionNote(
                    reason="item_replacement_not_string",
                    raw_preview=note_text[:400],
                    item_index=index,
                )
            for field_name in ("occurrence", "end_occurrence"):
                raw_index = item_payload.get(field_name)
                if raw_index is None:
                    continue
                if isinstance(raw_index, bool):
                    return UKMalformedFragmentSubstitutionNote(
                        reason=f"item_{field_name}_not_integer",
                        raw_preview=note_text[:400],
                        item_index=index,
                    )
                try:
                    parsed_index = int(str(raw_index).strip())
                except (TypeError, ValueError):
                    return UKMalformedFragmentSubstitutionNote(
                        reason=f"item_{field_name}_not_integer",
                        raw_preview=note_text[:400],
                        item_index=index,
                    )
                minimum = -1 if field_name == "occurrence" else 0
                if parsed_index < minimum:
                    return UKMalformedFragmentSubstitutionNote(
                        reason=f"item_{field_name}_negative",
                        raw_preview=note_text[:400],
                        item_index=index,
                    )
        break
    return None


def _text_rewrite_rule_ids_for_op(op: LegalOperation) -> tuple[str, ...]:
    rule_ids: list[str] = []
    witness = _witness_for_op(op)
    text_rewrite_witness = witness.text_rewrite_witness if witness is not None else None
    rewrite_source = text_rewrite_witness.rewrite_source if text_rewrite_witness is not None else ""
    if rewrite_source:
        rule_ids.append(str(rewrite_source))
    for note in op.provenance_tags:
        note_text = str(note)
        if not note_text.startswith(NOTE_TEXT_REWRITE_RULE):
            continue
        rule_id = note_text[len(NOTE_TEXT_REWRITE_RULE) :]
        if rule_id and rule_id not in rule_ids:
            rule_ids.append(rule_id)
    return tuple(rule_ids)


def _fragment_rule_ids(fragment_subs: list[dict[str, Any]] | None) -> tuple[str, ...]:
    if not fragment_subs:
        return ()
    rule_ids: list[str] = []
    for item in fragment_subs:
        if not isinstance(item, dict):
            continue
        rule_id = str(item.get("rule_id") or "")
        if rule_id and rule_id not in rule_ids:
            rule_ids.append(rule_id)
    return tuple(rule_ids)


def _scope_note_for_quoted_substitution(
    *,
    extracted_text: str | None,
    fragment: Mapping[str, Any],
) -> str:
    text_match = " ".join(str(fragment.get("original") or "").split()).strip()
    replacement = " ".join(str(fragment.get("replacement") or "").split()).strip()
    for match in _SCOPE_NOTE_QUOTED_SUBSTITUTION_RX.finditer(extracted_text or ""):
        if (
            " ".join(match.group("original").split()).strip() == text_match
            and " ".join(match.group("replacement").split()).strip() == replacement
        ):
            return " ".join(match.group("scope_note").split()).strip()
    return ""


def append_all_occurrences_text_rewrite_observations(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    fragment_subs: list[dict[str, Any]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    op_text_occurrence: int,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    for rewrite_rule_id in _fragment_rule_ids(fragment_subs):
        if rewrite_rule_id not in UK_ALL_OCCURRENCES_TEXT_REWRITE_RULE_IDS:
            continue
        rewrite_fragments = [
            item
            for item in fragment_subs or []
            if str(item.get("rule_id") or "") == rewrite_rule_id
        ]
        if not rewrite_fragments:
            rewrite_fragments = [
                {
                    "original": op_text_match,
                    "replacement": op_text_replacement,
                    "occurrence": str(op_text_occurrence),
                }
            ]
        for rewrite_fragment in rewrite_fragments:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rewrite_rule_id,
                family="text_rewrite_lowering",
                reason_code="explicit_all_occurrences_text_patch",
                reason=(
                    "UK effect source explicitly applies a word-level "
                    "text rewrite wherever/in each place it occurs; "
                    "lowering preserves that as an all-occurrences "
                    "text patch scoped to the affected target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(rewrite_fragment.get("original") or ""),
                    "replacement": str(rewrite_fragment.get("replacement") or ""),
                    "occurrence": int(str(rewrite_fragment.get("occurrence") or "0") or "0"),
                },
            )


def append_basic_text_rewrite_observations(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    fragment_subs: list[dict[str, Any]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    op_text_occurrence: int,
    op_text_end_occurrence: int,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    rule_ids = _fragment_rule_ids(fragment_subs)
    definition_anchor_tail_rules = {
        UK_DEFINITION_ANCHOR_FINAL_PUNCTUATION_SUBSTITUTION_RULE_ID,
        UK_DEFINITION_ANCHOR_TAIL_INSERT_RULE_ID,
    }
    if any(rule_id in definition_anchor_tail_rules for rule_id in rule_ids):
        for fragment in fragment_subs or []:
            rule_id = str(fragment.get("rule_id") or "")
            if rule_id not in definition_anchor_tail_rules:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="text_rewrite_lowering",
                reason_code="definition_anchor_tail_text_patch",
                reason=(
                    "UK source explicitly couples a definition-ending punctuation "
                    "rewrite with a tail insertion after that definition; lowering "
                    "preserves the definition anchor and emits only the current "
                    "effect-feed lane."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_UNQUOTED_ANCHOR_QUOTED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_unquoted_anchor_quoted_substitution_text_patch",
                reason=(
                    "UK source explicitly substitutes a quoted payload for an "
                    "unquoted textual anchor; lowering preserves the exact anchor "
                    "and replacement as a bounded target-local text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_REFERENCE_TO_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_REFERENCE_TO_SUBSTITUTION_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_REFERENCE_TO_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_reference_to_substitution_text_patch",
                reason=(
                    "UK effect source explicitly substitutes one named reference "
                    "for another; lowering preserves the old and new references "
                    "as a unique-preimage text patch scoped to the affected target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID:
                continue
            selector = str(fragment.get("original") or "")
            parts = selector.split(US, 2)
            excluded_phrase = parts[2] if len(parts) == 3 else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EXCEPT_PHRASE_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_except_phrase_text_patch",
                reason=(
                    "UK effect source explicitly substitutes a quoted expression "
                    "except when it occurs inside a named phrase; lowering preserves "
                    "the exception as part of the text selector."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "excluded_phrase": excluded_phrase,
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID:
                continue
            selector = str(fragment.get("original") or "")
            parts = selector.split(US, 3)
            child_kind = parts[2] if len(parts) == 4 else ""
            child_label = parts[3] if len(parts) == 4 else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EXCEPT_CHILD_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_except_child_text_patch",
                reason=(
                    "UK effect source explicitly substitutes a quoted expression "
                    "except inside a named child provision; lowering preserves "
                    "the excluded child as part of the text selector."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "excluded_child_kind": child_kind,
                    "excluded_child_label": child_label,
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID
            ):
                continue
            selector = str(fragment.get("original") or "")
            parts = selector.split(US, 2)
            referent = parts[2] if len(parts) == 3 else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_referent_qualified_text_patch",
                reason=(
                    "UK effect source explicitly substitutes quoted words only "
                    "where they refer to a named source entity; lowering preserves "
                    "that entity as part of the text selector."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": selector,
                    "replacement": str(fragment.get("replacement") or ""),
                    "referent": referent,
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_NEGATIVE_LEFT_CONTEXT_EXCLUDED_CHILDREN_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_NEGATIVE_LEFT_CONTEXT_EXCLUDED_CHILDREN_SUBSTITUTION_RULE_ID
            ):
                continue
            selector = str(fragment.get("original") or "")
            parts = selector.split(US, 3)
            negative_left_context = parts[2] if len(parts) == 4 else ""
            excluded_child_paths = parts[3] if len(parts) == 4 else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_NEGATIVE_LEFT_CONTEXT_EXCLUDED_CHILDREN_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_negative_left_context_excluded_children_text_patch",
                reason=(
                    "UK effect source explicitly substitutes a quoted expression "
                    "only where a named word does not precede it, and excludes "
                    "named child provisions; lowering preserves both constraints "
                    "as part of the text selector."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": selector,
                    "replacement": str(fragment.get("replacement") or ""),
                    "negative_left_context": negative_left_context,
                    "excluded_child_paths": excluded_child_paths,
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_QUOTED_ANCHOR_EXCEPT_CHILD_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_AFTER_QUOTED_ANCHOR_EXCEPT_CHILD_INSERT_RULE_ID
            ):
                continue
            selector = str(fragment.get("original") or "")
            parts = selector.split(US, 3)
            child_kind = parts[2] if len(parts) == 4 else ""
            child_label = parts[3] if len(parts) == 4 else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_QUOTED_ANCHOR_EXCEPT_CHILD_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_after_anchor_except_child_insert_text_patch",
                reason=(
                    "UK effect source explicitly inserts after a quoted anchor "
                    "in each place except inside a named child provision; lowering "
                    "preserves the excluded child as part of the text selector."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": selector,
                    "replacement": str(fragment.get("replacement") or ""),
                    "excluded_child_kind": child_kind,
                    "excluded_child_label": child_label,
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_METADATA_CARRIED_AFTER_SUBSTITUTE_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_METADATA_CARRIED_AFTER_SUBSTITUTE_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_METADATA_CARRIED_AFTER_SUBSTITUTE_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="effect_metadata_insert_after_anchor_substitute_source",
                reason=(
                    "UK effect metadata classifies the row as inserted words while "
                    "the source phrase says after a quoted anchor substitute quoted "
                    "words; lowering preserves this as an owned after-anchor insert "
                    "rather than silently changing the action family."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_ANCHOR_SUBSTITUTE_TAIL_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_AFTER_ANCHOR_SUBSTITUTE_TAIL_SUBSTITUTION_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_ANCHOR_SUBSTITUTE_TAIL_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="effect_metadata_substitute_after_anchor_source",
                reason=(
                    "UK effect metadata classifies the row as substituted words and "
                    "the source phrase says after a quoted anchor substitute quoted "
                    "words; lowering preserves this as a bounded TEXT_AFTER_*_TO_END "
                    "substitution scoped to the affected target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_METADATA_CARRIED_AT_END_SUBSTITUTE_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_METADATA_CARRIED_AT_END_SUBSTITUTE_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_METADATA_CARRIED_AT_END_SUBSTITUTE_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="effect_metadata_insert_at_end_substitute_source",
                reason=(
                    "UK effect metadata classifies the row as inserted words while "
                    "the source phrase says at the end of the target substitute "
                    "quoted words; lowering preserves this as an owned TEXT_END "
                    "insert rather than silently changing the action family."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": "TEXT_END",
                    "canonical_text_match": "TEXT_END",
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": 0,
                },
            )
    if UK_METADATA_CARRIED_AT_END_ADD_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_METADATA_CARRIED_AT_END_ADD_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_METADATA_CARRIED_AT_END_ADD_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="effect_metadata_insert_at_end_add_source",
                reason=(
                    "UK effect metadata classifies the row as inserted words and "
                    "the source phrase gives an explicit at-end add boundary; "
                    "lowering preserves this as an owned TEXT_END insert scoped "
                    "to the affected target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": "TEXT_END",
                    "canonical_text_match": "TEXT_END",
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": 0,
                },
            )
    if UK_METADATA_CARRIED_RANGE_INSERT_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_METADATA_CARRIED_RANGE_INSERT_SUBSTITUTION_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_METADATA_CARRIED_RANGE_INSERT_SUBSTITUTION_RULE_ID,
                family="action_family_recovery",
                reason_code="effect_metadata_range_insert_substitution_source",
                reason=(
                    "UK effect metadata classifies the row as substituted words "
                    "while the source formula says insert after naming a bounded "
                    "word range; lowering preserves the range replacement as an "
                    "owned metadata/source reconciliation rather than treating "
                    "insert as a generic replacement verb."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_TARGET_SCOPED_EACH_CHILD_AFTER_WORD_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_TARGET_SCOPED_EACH_CHILD_AFTER_WORD_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_TARGET_SCOPED_EACH_CHILD_AFTER_WORD_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_each_child_after_word_insert_scoped_by_feed_target",
                reason=(
                    "UK source text inserts after a quoted word in each listed "
                    "child provision, while the effect feed provides one row per "
                    "child target; lowering applies only to the explicit feed "
                    "target child and does not mutate sibling children."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": 0,
                },
            )
    if UK_SOURCE_PARENT_CARRIED_AFTER_WORD_ORDINAL_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_SOURCE_PARENT_CARRIED_AFTER_WORD_ORDINAL_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_SOURCE_PARENT_CARRIED_AFTER_WORD_ORDINAL_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="source_parent_carried_after_word_ordinal_insert",
                reason=(
                    "UK source child row carries only the ordinal occurrence and "
                    "inserted words; its source parent supplies the quoted anchor. "
                    "Lowering records that parent-carried anchor instead of "
                    "guessing from the target text."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_QUOTED_ANCHOR_SPACE_BEFORE_COMMA_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="after_quoted_anchor_space_before_comma_insert",
                reason=(
                    "UK effect source uses an ordinary quoted-anchor insertion "
                    "with whitespace before the separator comma; lowering treats "
                    "the comma spacing as source punctuation, not legal text."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
            },
        )
    if UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_QUOTED_ANCHOR_CLOSING_QUOTE_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="after_quoted_anchor_closing_quote_insert",
                reason=(
                    "UK effect source uses a closing quotation mark where an "
                    "opening quotation mark should introduce the inserted text; "
                    "lowering treats that as source punctuation pathology while "
                    "preserving the quoted-anchor text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_QUOTED_ANCHOR_DANGLING_INSERT_QUOTE_RULE_ID,
                family="source_text_recovery",
                reason_code="after_quoted_anchor_dangling_insert_quote",
                reason=(
                    "UK effect source carries an after-quoted-anchor insertion "
                    "whose inserted payload starts with a quote but lacks the "
                    "matching closing quote; lowering uses the explicit anchor "
                    "and bounded trailing payload rather than escalating to a "
                    "host replacement."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_REFERENCE_SECTION_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="after_reference_section_insert",
                reason=(
                    "UK effect source inserts text after an explicit reference "
                    "to a named section; lowering consumes the live separator "
                    "comma as the insertion boundary so the source-owned "
                    "inserted comma does not create duplicate punctuation."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_WORDS_IN_BRACKETS_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="after_words_in_brackets_insert",
                reason=(
                    "UK effect source inserts words immediately after the "
                    "target's bracketed words; lowering preserves this as a "
                    "bounded bracket-span insertion rather than guessing a "
                    "quoted preimage."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AT_END_WORDS_IN_PARENTHESES_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="at_end_words_in_parentheses_insert",
                reason=(
                    "UK effect source inserts text at the end of the target's "
                    "parenthesized words; lowering preserves this as a bounded "
                    "inside-parentheses insertion rather than appending after "
                    "the parenthesized span."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AT_END_STEP_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AT_END_STEP_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AT_END_STEP_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="at_end_step_insert",
                reason=(
                    "UK effect source inserts text at the end of a named Step; "
                    "lowering preserves this as a Step-boundary selector rather "
                    "than appending to the whole target provision."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_BEFORE_STEP_INSERT_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_BEFORE_STEP_INSERT_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_BEFORE_STEP_INSERT_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="before_step_insert",
                reason=(
                    "UK effect source inserts text before a named Step; "
                    "lowering preserves this as a Step-boundary selector rather "
                    "than prepending to the whole target provision."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AMOUNT_SPECIFIED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="amount_specified_unique_fee_substitution",
                reason=(
                    "UK effect source substitutes the amount specified in the "
                    "resolved provision; lowering preserves this as a unique "
                    "currency-amount selector rather than replacing every fee "
                    "sum in the target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_ANCHOR_BEFORE_FINAL_WORD_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_after_anchor_before_final_word_substitution",
                reason=(
                    "UK source text substitutes words after a quoted anchor while "
                    "explicitly preserving a final connector word; lowering "
                    "keeps the connector boundary in the selector instead of "
                    "rewriting through the end of the target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_AFTER_ANCHOR_TO_END_UNQUOTED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="after_anchor_to_end_unquoted_substitution_text_patch",
                reason=(
                    "UK source text substitutes the words after a quoted "
                    "anchor with a payload that is carried without enclosing "
                    "quotes; lowering records that source-text recovery and "
                    "preserves the explicit anchor-to-end boundary as a "
                    "bounded text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_PASSIVE_QUOTED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_passive_quoted_substitution_text_patch",
                reason=(
                    "UK effect source explicitly substitutes a quoted expression "
                    "using passive drafting language; lowering preserves it as a "
                    "text patch scoped to the affected target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_BARE_QUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_BARE_QUOTED_SUBSTITUTION_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_BARE_QUOTED_SUBSTITUTION_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_bare_quoted_substitution_text_patch",
                reason=(
                    "UK source text substitutes a quoted preimage without the "
                    "usual leading 'for'; lowering preserves the two quoted "
                    "boundaries as a target-local text patch and does not infer "
                    "a broader target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if (
                str(fragment.get("rule_id") or "")
                != UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID
            ):
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_QUOTED_SUBSTITUTE_DASH_QUOTED_PAYLOAD_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_quoted_substitute_dash_quoted_payload",
                reason=(
                    "UK source text substitutes a quoted preimage using a dash "
                    "separator before a quoted payload; lowering treats the dash "
                    "as instruction punctuation and preserves a target-local "
                    "text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID in rule_ids:
        for fragment in fragment_subs or []:
            if str(fragment.get("rule_id") or "") != UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID:
                continue
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_QUOTED_SUBSTITUTION_SCOPE_NOTE_RULE_ID,
                family="text_rewrite_lowering",
                reason_code="explicit_quoted_substitution_scope_note_text_patch",
                reason=(
                    "UK effect source explicitly substitutes quoted words while "
                    "carrying a parenthetical scope note; lowering records the "
                    "note and preserves the quoted preimage as a target-local "
                    "text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "text_match": str(fragment.get("original") or ""),
                    "replacement": str(fragment.get("replacement") or ""),
                    "scope_note": _scope_note_for_quoted_substitution(
                        extracted_text=extracted_text,
                        fragment=fragment,
                    ),
                    "occurrence": int(str(fragment.get("occurrence") or "0") or "0"),
                },
            )
    if UK_IN_DEFINITION_AFTER_ANCHOR_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_IN_DEFINITION_AFTER_ANCHOR_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_definition_scoped_after_anchor_insert_text_patch",
            reason=(
                "UK source text inserts words after a quoted anchor inside a "
                "named definition; lowering preserves the definition-scoped "
                "selector instead of rewriting every matching anchor in the host target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
                "occurrence": op_text_occurrence,
            },
        )
    if UK_IN_DEFINITION_AFTER_ANCHOR_ADD_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_IN_DEFINITION_AFTER_ANCHOR_ADD_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_definition_scoped_after_anchor_add_text_patch",
            reason=(
                "UK source text uses add as an explicit word-insertion verb after "
                "a quoted anchor inside a named definition; lowering preserves the "
                "definition-scoped selector rather than treating the row as an "
                "unsupported payload fragment."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
                "occurrence": op_text_occurrence,
            },
        )
    if UK_IN_DEFINITION_AFTER_PARAGRAPHS_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_IN_DEFINITION_AFTER_PARAGRAPHS_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_definition_scoped_after_paragraphs_insert_text_patch",
            reason=(
                "UK source text inserts a definition-local tail after the "
                "definition's child paragraphs; lowering preserves the named "
                "definition selector instead of treating the row as a generic "
                "target-level text insertion."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
                "occurrence": op_text_occurrence,
            },
        )
    if UK_IN_DEFINITION_CHILD_BEFORE_ANCHOR_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_IN_DEFINITION_CHILD_BEFORE_ANCHOR_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_definition_child_before_anchor_insert_text_patch",
            reason=(
                "UK source text inserts words before a quoted anchor inside a "
                "named definition child; lowering preserves the definition term "
                "and child label instead of rewriting every matching anchor in "
                "the host target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
                "occurrence": op_text_occurrence,
            },
        )
    if UK_MIXED_BODY_HEADING_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_MIXED_BODY_HEADING_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_mixed_body_heading_substitution_split",
            reason=(
                "UK source applies one quoted substitution to the target body "
                "and its heading facet; lowering records the source-owned split "
                "rather than applying the heading claim as body text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match or "",
                "replacement": op_text_replacement or "",
                "occurrence": op_text_occurrence,
            },
        )
    if UK_CONTEXTUAL_ADJACENT_WORD_OMIT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_CONTEXTUAL_ADJACENT_WORD_OMIT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_contextual_adjacent_word_omission_lowered",
            reason=(
                "UK source text explicitly omits a quoted word following "
                "a named local child; lowering preserves that child anchor "
                "instead of deleting the quoted word from the whole parent."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_TO_END_THERE_IS_SUBSTITUTED_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_TO_END_THERE_IS_SUBSTITUTED_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_to_end_there_is_substituted_text_patch",
            reason=(
                "UK source text uses the drafting form 'there is substituted' "
                "for a word-level range ending at the end of the target; lowering "
                "preserves that as a bounded TEXT_FROM_*_TO_END text patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_TO_END_MISSING_THE_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_TO_END_MISSING_THE_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_to_end_missing_the_text_patch",
            reason=(
                "UK source text uses the drafting form 'to end' for a word-level "
                "range ending at the end of the target; lowering treats this as "
                "the bounded TEXT_FROM_*_TO_END selector rather than inferring a "
                "different target or action family."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_TO_END_BARE_QUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_TO_END_BARE_QUOTED_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_to_end_bare_quoted_text_patch",
            reason=(
                "UK source text uses a bare quoted preimage with 'onwards' "
                "after already identifying the local words context; lowering "
                "preserves that as a bounded TEXT_FROM_*_TO_END text patch on "
                "the effect-feed target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_TO_END_QUOTED_DASH_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_TO_END_QUOTED_DASH_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_to_end_quoted_dash_substitution",
            reason=(
                "UK source text substitutes a quoted replacement after a dash "
                "for a word-level range ending at the end of the target; lowering "
                "preserves that as a bounded TEXT_FROM_*_TO_END text patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AFTER_ANCHOR_TO_END_OMISSION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AFTER_ANCHOR_TO_END_OMISSION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_after_anchor_to_end_omission",
            reason=(
                "UK source text explicitly omits the words after a quoted "
                "anchor; lowering preserves that as a bounded TEXT_AFTER_*_TO_END "
                "deletion scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_SECTION_REFERENCE_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SECTION_REFERENCE_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_section_reference_repeal_text_patch",
            reason=(
                "UK source text explicitly omits a reference to a named "
                "section; lowering preserves that as a bounded text deletion "
                "inside the affected target rather than deleting an entry, "
                "paragraph, or parent container."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_QUOTED_WORDS_ANCHOR_TO_END_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_QUOTED_WORDS_ANCHOR_TO_END_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_quoted_words_anchor_to_end_substitution",
            reason=(
                "UK source text explicitly substitutes the words from a quoted "
                "anchor to the end; lowering preserves that as a bounded "
                "TEXT_FROM_*_TO_END replacement scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_MISSING_SPACE_THERE_IS_SUBSTITUTED_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_MISSING_SPACE_THERE_IS_SUBSTITUTED_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_text_missing_space_before_passive_substitution",
            reason=(
                "UK source text carries a passive substitution with no whitespace "
                "between the closing quote of the preimage and 'there'; lowering "
                "treats this as source text spacing damage while preserving the "
                "quoted preimage and replacement exactly."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_DANGLING_PASSIVE_SUBSTITUTION_QUOTE_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_DANGLING_PASSIVE_SUBSTITUTION_QUOTE_RULE_ID,
            family="source_text_recovery",
            reason_code="source_text_dangling_passive_substitution_quote",
            reason=(
                "UK source text carries a passive substitution whose replacement "
                "starts with a quote but lacks the matching closing quote; lowering "
                "uses the explicit source preimage and the bounded trailing replacement "
                "text instead of treating the whole instruction as a host replacement."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_DANGLING_ACTIVE_SUBSTITUTION_QUOTE_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_DANGLING_ACTIVE_SUBSTITUTION_QUOTE_RULE_ID,
            family="source_text_recovery",
            reason_code="source_text_dangling_active_substitution_quote",
            reason=(
                "UK source text carries an active substitution whose replacement "
                "starts with a quote but lacks the matching closing quote; lowering "
                "uses the explicit source preimage and the bounded trailing replacement "
                "text instead of treating the whole instruction as a host replacement."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_RANGE_INDEPENDENT_END_OCCURRENCE_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_INDEPENDENT_END_OCCURRENCE_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_repeal_end_occurrence",
            reason=(
                "UK source text explicitly repeals a quoted word range and "
                "qualifies the end anchor by ordinal occurrence; lowering "
                "preserves the independent end occurrence instead of broadening "
                "the range."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "end_occurrence": op_text_end_occurrence,
            },
        )
    if UK_CEASE_EFFECT_QUOTED_WORD_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_CEASE_EFFECT_QUOTED_WORD_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_cease_effect_quoted_word_repeal",
            reason=(
                "UK source text says quoted words shall cease to have effect; "
                "lowering treats that source verb as an explicit quoted-word "
                "text repeal scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_CEASE_EFFECT_RANGE_TO_END_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_CEASE_EFFECT_RANGE_TO_END_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_cease_effect_range_to_end_repeal",
            reason=(
                "UK source text says a quoted range ending at the end of the "
                "target shall cease to have effect; lowering preserves that as "
                "a bounded TEXT_FROM_*_TO_END text repeal."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_BEGINNING_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_BEGINNING_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_beginning_carried_parent_context_insert",
            reason=(
                "UK source text inserts words at the beginning of a child "
                "provision while carrying parent context after the child "
                "reference; effects metadata owns the concrete target and "
                "lowering preserves the bounded TEXT_BEGINNING insertion."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_CARRIED_PARENT_CONTEXT_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_at_end_carried_parent_context_insert",
            reason=(
                "UK source text inserts words at the end of a child provision "
                "while carrying parent enactment context after the child "
                "reference; effects metadata owns the concrete target and "
                "lowering preserves the bounded TEXT_FROM__TO_END append."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_COMPOUND_LETTERED_TEXT_PATCH_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_COMPOUND_LETTERED_TEXT_PATCH_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="compound_lettered_text_patch_instruction_split",
            reason=(
                "UK source text carries multiple lettered word-level amendment "
                "instructions in one source paragraph; lowering emits one "
                "bounded text patch per extracted lettered instruction instead "
                "of treating the paragraph as one broad replacement."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "fragment_count": len(fragment_subs or []),
            },
        )
    if UK_METADATA_CARRIED_QUOTED_WORDS_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_QUOTED_WORDS_REPEAL_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_quoted_words_repeal",
            reason=(
                "The official UK effect feed supplies the word-level repeal "
                "action and affected target, while the source row carries the "
                "quoted words and local target context; lowering combines those "
                "source surfaces into a bounded TEXT_REPEAL instead of treating "
                "the row as a standalone amendment instruction."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_METADATA_CARRIED_OMITTING_WORDS_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_OMITTING_WORDS_REPEAL_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_omitting_words_repeal",
            reason=(
                "The official UK effect feed supplies the word-level omission "
                "action and affected target, while the source instruction names "
                "the same target and quoted words; lowering combines those "
                "source surfaces into bounded TEXT_REPEAL operations."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "fragment_count": len(fragment_subs or []),
            },
        )
    if UK_METADATA_CARRIED_SUBSTITUTING_WORDS_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_SUBSTITUTING_WORDS_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_substituting_words",
            reason=(
                "The official UK effect feed supplies the word-level "
                "substitution action and affected target, while the source "
                "instruction names the same target, replacement, and preimage; "
                "lowering combines those source surfaces into a bounded "
                "TEXT_REPLACE operation."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_MIXED_STRUCTURAL_TEXT_REWRITE_TEXT_HALF_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_MIXED_STRUCTURAL_TEXT_REWRITE_TEXT_HALF_REPEAL_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="mixed_structural_text_rewrite_text_half_repeal",
            reason=(
                "UK source combines structural repeal and a target-local text "
                "repeal; lowering compiles only the source-named text half for "
                "the effect-feed target and leaves structural sibling repeal to "
                "separate source/effect authority."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
            },
        )
    if UK_METADATA_CARRIED_AFTER_ORDINAL_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_AFTER_ORDINAL_INSERT_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_after_ordinal_insert",
            reason=(
                "The official UK effect feed supplies the word-level insertion "
                "action while the source row carries the quoted anchor, ordinal "
                "occurrence, and quoted insertion payload; lowering combines "
                "those source surfaces into a bounded TEXT_REPLACE."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_DEFINITION_CHILD_AND_TAIL_SUBSTITUTION_RULE_ID in rule_ids:
        primary = next(
            (
                fragment
                for fragment in fragment_subs or []
                if str(fragment.get("rule_id") or "")
                == UK_DEFINITION_CHILD_AND_TAIL_SUBSTITUTION_RULE_ID
            ),
            {},
        )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_DEFINITION_CHILD_AND_TAIL_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="definition_child_and_tail_substitution_lowered",
            reason=(
                "UK source text explicitly substitutes a named definition child "
                "and the connector at the end of that child; lowering preserves "
                "the claim as a bounded definition-child replacement instead of "
                "rewriting the whole definition or subsection."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
                "tail_connector": str(primary.get("tail_connector") or ""),
            },
        )
    if UK_INTERPRETATION_ENTRIES_RELATING_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_INTERPRETATION_ENTRIES_RELATING_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="interpretation_entries_relating_definition_repeal_lowered",
            reason=(
                "UK source text repeals entries relating to named terms inside "
                "an explicitly marked interpretation provision; lowering "
                "preserves each named term as a bounded definition-entry delete "
                "selector instead of deleting bare words or treating table "
                "entry wording as a host-text patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "definition_entry_selectors": tuple(
                    str(fragment.get("original") or "")
                    for fragment in fragment_subs or []
                    if str(fragment.get("rule_id") or "")
                    == UK_INTERPRETATION_ENTRIES_RELATING_REPEAL_RULE_ID
                ),
            },
        )
    if UK_CHILD_QUALIFIED_RANGE_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_CHILD_QUALIFIED_RANGE_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="child_qualified_range_substitution_lowered",
            reason=(
                "UK source text substitutes a quoted range inside a named child "
                "provision; lowering verifies that the child named by source "
                "matches the effect target before emitting a bounded range text "
                "patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_METADATA_CARRIED_DEFINITION_ENTRY_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_DEFINITION_ENTRY_REPEAL_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_definition_entries_repeal",
            reason=(
                "The official UK effect feed supplies the word-level repeal "
                "action and affected target, while the source row names the "
                "same local target and lists definition terms; lowering emits "
                "bounded definition-entry delete selectors instead of deleting "
                "bare quoted phrases."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "definition_entry_selectors": tuple(
                    str(fragment.get("original") or "")
                    for fragment in fragment_subs or []
                    if str(fragment.get("rule_id") or "")
                    == UK_METADATA_CARRIED_DEFINITION_ENTRY_REPEAL_RULE_ID
                ),
            },
        )
    if UK_METADATA_CARRIED_DEFINITION_QUOTED_WORD_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_METADATA_CARRIED_DEFINITION_QUOTED_WORD_REPEAL_RULE_ID,
            family="effect_feed_elaboration",
            reason_code="metadata_action_source_definition_quoted_word_repeal",
            reason=(
                "The official UK effect feed supplies the word-level repeal "
                "action while the source row scopes the quoted preimage to a "
                "named definition entry; lowering preserves that definition "
                "scope rather than deleting from the whole affected provision."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    if UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID in rule_ids:
        fragments = [
            fragment
            for fragment in fragment_subs or []
            if str(fragment.get("rule_id") or "")
            == UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID
        ]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_ordinal_places_after_anchor_insert",
            reason=(
                "UK source text explicitly inserts quoted words after a quoted "
                "anchor in one or more named ordinal places; lowering preserves "
                "each ordinal as a bounded text patch scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrences": [
                    int(str(fragment.get("occurrence") or "0") or "0")
                    for fragment in fragments
                ],
            },
        )
    if UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID in rule_ids:
        fragments = [
            fragment
            for fragment in fragment_subs or []
            if str(fragment.get("rule_id") or "")
            == UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID
        ]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_ordinal_block_after_anchor_insert",
            reason=(
                "UK source text explicitly inserts unquoted dash payload after "
                "a quoted anchor in one or more named ordinal places; lowering "
                "preserves each ordinal as a bounded text patch scoped to the "
                "affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrences": [
                    int(str(fragment.get("occurrence") or "0") or "0")
                    for fragment in fragments
                ],
            },
        )
    if UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID in rule_ids:
        fragments = [
            fragment
            for fragment in fragment_subs or []
            if str(fragment.get("rule_id") or "")
            == UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID
        ]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_ordinal_occurrences_quoted_substitution",
            reason=(
                "UK source text explicitly substitutes quoted words at one or "
                "more named ordinal occurrences; lowering preserves each "
                "ordinal as a bounded text patch scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrences": [
                    int(str(fragment.get("occurrence") or "0") or "0")
                    for fragment in fragments
                ],
            },
        )
    if UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID in rule_ids:
        fragments = [
            fragment
            for fragment in fragment_subs or []
            if str(fragment.get("rule_id") or "")
            == UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID
        ]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_ordinal_places_quoted_substitution",
            reason=(
                "UK source text explicitly substitutes quoted words in one or "
                "more named ordinal places; lowering preserves each ordinal as "
                "a bounded text patch scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrences": [
                    int(str(fragment.get("occurrence") or "0") or "0")
                    for fragment in fragments
                ],
            },
        )
    if UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID in rule_ids:
        fragments = [
            fragment
            for fragment in fragment_subs or []
            if str(fragment.get("rule_id") or "")
            == UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID
        ]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_both_subsequent_occurrences_quoted_substitution",
            reason=(
                "UK source text substitutes quoted words in both places after "
                "the first occurrence; lowering preserves that relative selector "
                "as bounded second and third occurrence text patches scoped to "
                "the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrences": [
                    int(str(fragment.get("occurrence") or "0") or "0")
                    for fragment in fragments
                ],
            },
        )
    if UK_FROM_BEGINNING_OMISSION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_FROM_BEGINNING_OMISSION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_from_beginning_omission_text_patch",
            reason=(
                "UK source text omits words from the beginning of the affected "
                "target to a quoted endpoint; lowering preserves that as a "
                "bounded from-beginning deletion scoped to the feed target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_BEFORE_CHILD_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_before_child_substitution_text_patch",
            reason=(
                "UK source text substitutes words before a named direct child; "
                "lowering preserves that as a before-child text patch scoped "
                "to the affected target instead of replacing the child or "
                "flattening the parent subtree."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_BEFORE_CHILD_BLOCK_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_BEFORE_CHILD_BLOCK_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_before_child_block_substitution_text_patch",
            reason=(
                "UK source text substitutes words before a named direct child "
                "with a block amendment payload; lowering preserves that as a "
                "before-child text patch scoped to the affected target and "
                "does not admit the direct child payload as a whole-parent "
                "replacement."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_TO_END_ORDINAL_BLOCK_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_TO_END_ORDINAL_BLOCK_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_to_end_ordinal_block_substitution_text_patch",
            reason=(
                "UK source text substitutes a range from a quoted anchor at a "
                "named ordinal occurrence to the end of the affected target; "
                "lowering preserves that as a bounded range-to-end text patch "
                "with the recorded start occurrence."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_quoted_range_substitution_text_patch",
            reason=(
                "UK source text substitutes the words from one quoted anchor "
                "to another quoted anchor; lowering preserves that as a "
                "bounded range text patch scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
                "end_occurrence": op_text_end_occurrence,
            },
        )
    if UK_RANGE_UNQUOTED_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_UNQUOTED_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_unquoted_range_substitution_text_patch",
            reason=(
                "UK source text substitutes a quoted text range with an "
                "unquoted block payload; lowering preserves the quoted range "
                "anchors as a bounded text patch scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_WHERE_ORDINAL_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_WHERE_ORDINAL_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_start_occurrence_substitution_text_patch",
            reason=(
                "UK source text substitutes a quoted text range whose start "
                "anchor is qualified by ordinal occurrence; lowering preserves "
                "that occurrence instead of applying the first textual match."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_INDEPENDENT_END_OCCURRENCE_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_independent_end_occurrence_substitution_text_patch",
            reason=(
                "UK source text substitutes a quoted text range with independent "
                "ordinal qualifiers for the start and end anchors; lowering "
                "preserves both occurrence indexes in the text selector."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
                "end_occurrence": op_text_end_occurrence,
            },
        )
    if UK_RANGE_REPEAL_PRE_PREDICATE_COMMA_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_REPEAL_PRE_PREDICATE_COMMA_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_repeal_pre_predicate_comma",
            reason=(
                "UK source text repeals a quoted word range and carries a "
                "comma before the passive predicate; lowering treats the comma "
                "as source punctuation around the instruction while preserving "
                "the bounded TEXT_FROM_*_TO_* selector."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_RANGE_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_range_repeal_text_patch",
            reason=(
                "UK source text repeals a quoted word range; lowering "
                "preserves the bounded TEXT_FROM_*_TO_* selector scoped to "
                "the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_listed_word_and_range_to_end_repeal",
            reason=(
                "UK source text lists a quoted-word repeal and a range-to-end "
                "repeal under one words-repealed instruction; lowering emits "
                "separate bounded text deletions for each listed limb."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "listed_text_matches": tuple(
                    str(item.get("original") or "")
                    for item in fragment_subs or []
                    if str(item.get("rule_id") or "")
                    == UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID
                ),
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_ANCHOR_TO_END_BLOCK_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_anchor_to_end_block_substitution_text_patch",
            reason=(
                "UK source text substitutes from a quoted anchor to the end "
                "or onwards with an unquoted block payload; lowering preserves "
                "that as a bounded range-to-end text patch scoped to the "
                "affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AFTER_CHILD_TEXT_INSERTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_after_child_text_insertion_patch",
            reason=(
                "UK source text inserts quoted words after a named direct "
                "child of the affected target; lowering preserves the child "
                "anchor as a bounded text patch instead of appending to the "
                "whole target or inserting a structural sibling."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_UNQUOTED_TEXT_INSERTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_at_end_unquoted_text_insertion_patch",
            reason=(
                "UK source text inserts an unquoted payload at the end of the "
                "affected target; lowering preserves that as a bounded TEXT_END "
                "append and treats parenthetical new-line wording or carried "
                "sibling source rows as presentation/source-boundary context, "
                "not inserted legal text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "canonical_text_match": "TEXT_END",
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_DANGLING_INSERT_QUOTE_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_DANGLING_INSERT_QUOTE_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="at_end_dangling_insert_quote_text_patch",
            reason=(
                "UK source text explicitly inserts a quoted payload at the "
                "end of the affected target, but the source fragment lacks a "
                "matching closing quote. Lowering records the source-text "
                "recovery and preserves the explicit at-end boundary as a "
                "bounded TEXT_END append."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "canonical_text_match": "TEXT_END",
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_STRAY_FULL_STOP_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_STRAY_FULL_STOP_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="at_end_stray_full_stop_insert_text_patch",
            reason=(
                "UK source text explicitly inserts a quoted payload at the end "
                "of the affected target, but the source phrase has a stray full "
                "stop between the insertion verb and the quoted payload. "
                "Lowering records the source-punctuation recovery and preserves "
                "the explicit at-end boundary as a bounded TEXT_END append."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "canonical_text_match": "TEXT_END",
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_NOT_AS_PART_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_NOT_AS_PART_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_at_end_not_as_part_text_insertion_patch",
            reason=(
                "UK source text inserts quoted words at the end of the "
                "affected target while specifying that the payload is not part "
                "of an existing paragraph. Lowering preserves the explicit "
                "at-end boundary as a TEXT_END append and records the "
                "placement qualifier instead of creating a structural child."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "canonical_text_match": "TEXT_END",
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_AT_END_QUOTED_DASH_TEXT_INSERTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AT_END_QUOTED_DASH_TEXT_INSERTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_at_end_quoted_dash_text_insertion_patch",
            reason=(
                "UK source text inserts a quoted payload at the end of the "
                "affected target using a dash separator; lowering treats the "
                "dash as instruction punctuation and preserves the quoted "
                "payload as a bounded at-end append."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "canonical_text_match": "TEXT_END",
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_UNQUOTED_DEFINITION_RANGE_TO_END_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_UNQUOTED_DEFINITION_RANGE_TO_END_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_unquoted_definition_range_to_end_text_patch",
            reason=(
                "UK source text scopes a range-to-end substitution to an "
                "unquoted definition term; lowering preserves the definition "
                "term as a bounded TEXT_IN_DEFINITION_* selector rather than "
                "rewriting the whole affected provision."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_IN_DEFINITION_AT_END_TARGET_CONTEXT_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_IN_DEFINITION_AT_END_TARGET_CONTEXT_INSERT_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_definition_at_end_target_context_insert_text_patch",
            reason=(
                "UK source text inserts a quoted payload at the end of a named "
                "definition while also restating the containing target context. "
                "Lowering preserves the definition term as a bounded "
                "TEXT_IN_DEFINITION_* at-end selector and treats the intervening "
                "target context as source scope evidence rather than payload."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "owner_phase": UK_PHASE_CANONICAL_OP_COMPILATION,
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_ORDINAL_WORD_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_ORDINAL_WORD_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_ordinal_word_repeal_text_patch",
            reason=(
                "UK source text repeals an explicitly ordinal occurrence of "
                "a quoted word; lowering preserves the requested occurrence "
                "as a bounded text deletion scoped to the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    if UK_UNQUOTED_TYPE_LABEL_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_UNQUOTED_TYPE_LABEL_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_unquoted_type_label_repeal_text_patch",
            reason=(
                "UK source text omits a single unquoted Type label; lowering "
                "preserves this as a unique-literal text deletion and does not "
                "delete the containing type entry."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )


def append_source_carried_tail_rewrite_observations(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    fragment_subs: list[dict[str, Any]] | None,
    primary: dict[str, Any],
    op_text_match: str | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    rule_ids = _fragment_rule_ids(fragment_subs)
    if UK_SOURCE_CARRIED_CHILD_LIST_TAIL_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_CHILD_LIST_TAIL_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_child_list_tail_repeal_lowered",
            reason=(
                "UK source text explicitly repeals the words following "
                "the child paragraphs inside the affected subsection; lowering "
                "preserves that as a bounded child-list-tail selector instead "
                "of deleting from the whole parent."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_anchor_child_kind": str(primary.get("source_anchor_child_kind") or ""),
            },
        )
    if UK_SOURCE_CARRIED_CHILD_TAIL_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_CHILD_TAIL_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_child_tail_repeal_lowered",
            reason=(
                "UK source text explicitly repeals the words following "
                "a named paragraph inside the affected parent; lowering "
                "preserves that as a bounded child-tail text selector instead "
                "of deleting from the whole parent."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_anchor_child_kind": str(primary.get("source_anchor_child_kind") or ""),
                "source_anchor_child_label": str(primary.get("source_anchor_child_label") or ""),
                "source_subsection_label": str(primary.get("source_subsection_label") or ""),
                "target_supplied_subsection_context": str(
                    primary.get("target_supplied_subsection_context") or ""
                ),
            },
        )
    if UK_SOURCE_CARRIED_DEICTIC_CHILD_TAIL_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_DEICTIC_CHILD_TAIL_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_deictic_child_tail_repeal_lowered",
            reason=(
                "UK source text repeals the words after 'that paragraph'; "
                "lowering resolves the deictic anchor only from the immediate "
                "previous source sibling's explicit paragraph target and then "
                "emits a bounded child-tail selector."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_anchor_child_label": str(primary.get("source_anchor_child_label") or ""),
                "source_deictic_antecedent": str(
                    primary.get("source_deictic_antecedent") or ""
                ),
                "source_deictic_antecedent_text": str(
                    primary.get("source_deictic_antecedent_text") or ""
                ),
                "target_supplied_subsection_context": str(
                    primary.get("target_supplied_subsection_context") or ""
                ),
            },
        )


def append_source_carried_substitution_rewrite_observations(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    fragment_subs: list[dict[str, Any]] | None,
    primary: dict[str, Any],
    op_text_match: str | None,
    op_text_replacement: str | None,
    op_text_occurrence: int,
    op_text_end_occurrence: int,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    rule_ids = _fragment_rule_ids(fragment_subs)
    if UK_SOURCE_CARRIED_CHILD_TAIL_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_CHILD_TAIL_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_child_tail_substitution_lowered",
            reason=(
                "UK source text explicitly substitutes the words after "
                "a named paragraph inside the affected subsection; lowering "
                "preserves that as a bounded child-tail text selector instead "
                "of replacing the whole parent."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "source_anchor_child_label": str(primary.get("source_anchor_child_label") or ""),
                "source_subsection_label": str(primary.get("source_subsection_label") or ""),
            },
        )
    if UK_SOURCE_CARRIED_BETWEEN_PARAGRAPHS_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_BETWEEN_PARAGRAPHS_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_between_paragraphs_substitution_lowered",
            reason=(
                "UK source text substitutes a word between deictically named "
                "paragraphs; lowering resolves the paragraph pair only from "
                "the immediately previous source sibling and emits a child-local "
                "text patch."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "source_between_child_kind": str(primary.get("source_between_child_kind") or ""),
                "source_between_child_labels": str(
                    primary.get("source_between_child_labels") or ""
                ),
                "source_deictic_antecedent": str(
                    primary.get("source_deictic_antecedent") or ""
                ),
            },
        )
    if UK_SOURCE_CARRIED_MULTI_SUBUNIT_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_MULTI_SUBUNIT_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_multi_subunit_repeal_lowered",
            reason=(
                "UK source text explicitly repeals quoted words where "
                "they occur in named child subsections; lowering preserves "
                "those child labels in a synthetic selector rather than "
                "deleting from the whole parent section."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_child_labels": str(primary.get("source_child_labels") or ""),
                "source_section_label": str(primary.get("source_section_label") or ""),
            },
        )
    if UK_SOURCE_CARRIED_MULTI_SUBUNIT_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_MULTI_SUBUNIT_SUBSTITUTION_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_multi_subunit_substitution_lowered",
            reason=(
                "UK source text explicitly substitutes quoted words where "
                "they occur in named child subsections; lowering preserves "
                "the source-named child labels and only rewrites the effect "
                "target child or source-named child set."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "source_child_labels": str(primary.get("source_child_labels") or ""),
                "source_section_label": str(primary.get("source_section_label") or ""),
                "source_target_mode": str(primary.get("source_target_mode") or ""),
            },
        )
    if UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="multi_quoted_word_repeal_split",
            reason=(
                "UK source text repeals multiple separately quoted word "
                "fragments; lowering emits one bounded text delete per "
                "quoted fragment instead of replaying a collapsed selector."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "fragments": tuple(str(item.get("original") or "") for item in fragment_subs or []),
            },
        )
    if UK_AMENDMENT_INSERTED_TEXT_SUBSTITUTION_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AMENDMENT_INSERTED_TEXT_SUBSTITUTION_RULE_ID,
            family="amendment_program_lowering",
            reason_code="source_targets_inserted_text_in_amendment_instruction",
            reason=(
                "UK source text substitutes text inserted by a named amendment "
                "instruction; lowering preserves that as a bounded rewrite of "
                "the target amendment instruction's inserted payload, not as a "
                "base-law text guess."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_paragraph_label": str(primary.get("source_paragraph_label") or ""),
                "source_item_label": str(primary.get("source_item_label") or ""),
            },
        )
    if UK_AMENDMENT_PROGRAM_INSERTED_PARENT_CHILD_INSERT_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_AMENDMENT_PROGRAM_INSERTED_PARENT_CHILD_INSERT_RULE_ID,
            family="amendment_program_lowering",
            reason_code="source_targets_inserted_parent_child_in_amendment_instruction",
            reason=(
                "UK source text inserts a child into text created by an earlier "
                "amendment instruction; lowering preserves that as a bounded "
                "target-local amendment-program text patch rather than applying "
                "it to unrelated live base law."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "source_subparagraph_label": str(
                    primary.get("source_subparagraph_label") or ""
                ),
                "source_item_label": str(primary.get("source_item_label") or ""),
                "inserted_parent_label": str(
                    primary.get("inserted_parent_label") or ""
                ),
                "direction": str(primary.get("direction") or ""),
                "anchor_label": str(primary.get("anchor_label") or ""),
                "inserted_label": str(primary.get("inserted_label") or ""),
            },
        )
    if op_text_end_occurrence:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_RANGE_INDEPENDENT_END_OCCURRENCE_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="explicit_independent_end_occurrence_text_range",
            reason=(
                "UK source text gives separate ordinal occurrences for "
                "the start and end anchors of a word-level range; lowering "
                "preserves both ordinals in a typed text selector rather than "
                "guessing the first end anchor after the start."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
                "end_occurrence": op_text_end_occurrence,
            },
        )
    if UK_SOURCE_CARRIED_FOLLOWING_WORDS_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_FOLLOWING_WORDS_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_following_words_repeal_lowered",
            reason=(
                "UK source parent says the following words are repealed "
                "and the BlockAmendment carries only those words; lowering "
                "preserves the block payload as the exact deletion preimage."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_parent_id": str(primary.get("source_parent_id") or ""),
            },
        )
    if UK_SOURCE_CARRIED_SUBPARAGRAPH_TAIL_REPEAL_RULE_ID in rule_ids:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_CARRIED_SUBPARAGRAPH_TAIL_REPEAL_RULE_ID,
            family="text_rewrite_lowering",
            reason_code="source_carried_subparagraph_tail_repeal_lowered",
            reason=(
                "UK source text explicitly repeals the words following "
                "a named subparagraph inside the affected paragraph; lowering "
                "preserves that as a bounded child-tail text selector instead "
                "of deleting from the whole paragraph."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": op_text_match,
                "source_anchor_child_kind": str(primary.get("source_anchor_child_kind") or ""),
                "source_anchor_child_label": str(primary.get("source_anchor_child_label") or ""),
                "source_parent_kind": str(primary.get("source_parent_kind") or ""),
                "source_parent_label": str(primary.get("source_parent_label") or ""),
            },
        )
def _fragment_target_suffix(fragment: object) -> tuple[str, str] | None:
    if not isinstance(fragment, Mapping):
        return None
    fragment_map = cast(Mapping[str, object], fragment)
    kind = str(fragment_map.get("target_suffix_kind") or "").strip().lower().replace("-", "")
    label = str(fragment_map.get("target_suffix_label") or "").strip()
    if not kind or not label:
        return None
    return kind, label


def _labeled_child_end_range_selector(
    target: LegalAddress,
    fragment: object,
    suffix: tuple[str, str],
) -> str:
    """Return a parent-scoped selector for ranges ending at an explicit child."""
    if target.special is not None or not isinstance(fragment, Mapping):
        return ""
    fragment_map = cast(Mapping[str, object], fragment)
    original = str(fragment_map.get("original") or "")
    if not original.startswith("TEXT_FROM_") or not original.endswith("_TO_END"):
        return ""
    suffix_kind, suffix_label = suffix
    leaf_kind = target.leaf_kind()
    compatible = (
        _addr_container(target) != "schedule"
        and (
            (leaf_kind == "subsection" and suffix_kind == "paragraph")
            or (leaf_kind == "paragraph" and suffix_kind == "subparagraph")
        )
    )
    if not compatible:
        return ""
    start = original[len("TEXT_FROM_") : -len("_TO_END")].strip()
    if not start:
        return ""
    return f"TEXT_FROM_CHILD_END{US}{suffix_kind}{US}{suffix_label}{US}{start}"


def lower_labeled_child_end_range_selector(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    primary: dict[str, Any],
    curr_action: str | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKLabeledChildEndRangeLowering:
    target_suffix = _fragment_target_suffix(primary)
    if target_suffix is None:
        return UKLabeledChildEndRangeLowering(
            primary=primary,
            curr_action=curr_action,
            skip_effect=False,
        )
    target_leaf_kind = target.leaf_kind().strip().lower().replace("-", "")
    target_leaf_label = target.leaf_label().strip().strip("()").lower()
    suffix_label = target_suffix[1].strip().strip("()").lower()
    if target_leaf_kind == target_suffix[0] and target_leaf_label == suffix_label:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_labeled_child_end_range_leaf_text_patch",
            family="text_rewrite_lowering",
            reason_code="source_bounded_text_range_endpoint_matches_target_leaf",
            reason=(
                "UK source text bounds a range to the end of a labelled child "
                "and the affected provision is exactly that child; lowering "
                "keeps the ordinary node-local range-to-end selector instead "
                "of widening to the parent-scoped child-end selector."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "text_match": str(primary.get("original") or ""),
                "target_suffix_kind": target_suffix[0],
                "target_suffix_label": target_suffix[1],
            },
        )
        return UKLabeledChildEndRangeLowering(
            primary=primary,
            curr_action=curr_action,
            skip_effect=False,
        )

    labeled_child_end_selector = _labeled_child_end_range_selector(
        target,
        primary,
        target_suffix,
    )
    if not labeled_child_end_selector:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_labeled_child_end_range_target_rejected",
            family="target_resolution_recovery",
            reason_code="unsupported_labeled_end_range_target_suffix",
            reason=(
                "UK source text bounds a text range to a labelled child target, "
                "but the affected provision target could not safely carry the "
                "parent-scoped child-end selector without widening or changing "
                "the source scope."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "target_suffix_kind": target_suffix[0],
                "target_suffix_label": target_suffix[1],
            },
        )
        return UKLabeledChildEndRangeLowering(
            primary=primary,
            curr_action=None,
            skip_effect=True,
        )

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_labeled_child_end_range_text_patch",
        family="text_rewrite_lowering",
        reason_code="source_bounded_text_range_names_child_endpoint",
        reason=(
            "UK source text bounds a range from a parent text anchor to "
            "the end of a labelled child provision; lowering preserves the "
            "parent target and encodes the explicit child endpoint in the "
            "text selector instead of retargeting to the child."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "text_match": labeled_child_end_selector,
            "source_text_match": str(primary.get("original") or ""),
            "target_suffix_kind": target_suffix[0],
            "target_suffix_label": target_suffix[1],
        },
    )
    return UKLabeledChildEndRangeLowering(
        primary={**primary, "original": labeled_child_end_selector},
        curr_action=curr_action,
        skip_effect=False,
    )


def _separate_definition_repeal_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if rule_id not in {
            "uk_effect_definition_entry_repeal_text_patch",
            UK_INTERPRETATION_ENTRIES_RELATING_REPEAL_RULE_ID,
            UK_METADATA_CARRIED_DEFINITION_ENTRY_REPEAL_RULE_ID,
            "uk_effect_source_definition_entry_repeal",
        } or replacement or not original.startswith("TEXT_DEFINITION_ENTRY_"):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": "",
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_occurrence_text_replace_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        occurrence = str(item.get("occurrence") or "")
        rule_id = str(item.get("rule_id") or "")
        if rule_id not in {
            "uk_effect_first_second_occurrence_substitution_text_patch",
            UK_BOTH_SUBSEQUENT_OCCURRENCES_SUBSTITUTION_RULE_ID,
            UK_AFTER_QUOTED_ANCHOR_ORDINAL_BLOCK_INSERT_RULE_ID,
            UK_AFTER_QUOTED_ANCHOR_ORDINAL_PLACES_INSERT_RULE_ID,
            UK_QUOTED_WORD_ORDINAL_PLACES_SUBSTITUTION_RULE_ID,
            UK_QUOTED_WORD_WHERE_ORDINAL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            UK_VARIED_BY_SUBSTITUTING_TEXT_PATCH_RULE_ID,
        } or not original or not occurrence.isdigit():
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": replacement,
                "occurrence": occurrence,
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_source_range_definition_entry_insert_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id != UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID
            or not original.startswith("TEXT_AFTER_DEFINITION_")
            or not replacement
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": rule_id,
                "source_anchor_definition_term": str(
                    item.get("source_anchor_definition_term") or ""
                ),
                "source_inserted_definition_terms": str(
                    item.get("source_inserted_definition_terms") or ""
                ),
                "source_payload_additional_definition_terms": str(
                    item.get("source_payload_additional_definition_terms") or ""
                ),
            }
        )
    return tuple(fragments)


def _separate_compound_lettered_text_replace_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id != UK_COMPOUND_LETTERED_TEXT_PATCH_RULE_ID
            or not original
            or not replacement
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_all_occurrences_text_replace_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if rule_id not in UK_ALL_OCCURRENCES_TEXT_REWRITE_RULE_IDS or not original:
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_referent_qualified_text_replace_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id != UK_REFERENT_QUALIFIED_SUBSTITUTION_RULE_ID
            or not original.startswith(f"TEXT_REFERENT_QUALIFIED{US}")
            or not replacement
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": replacement,
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_multi_quoted_word_repeal_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id
            not in {
                UK_MULTI_QUOTED_WORD_REPEAL_RULE_ID,
                UK_METADATA_CARRIED_QUOTED_WORDS_REPEAL_RULE_ID,
                UK_METADATA_CARRIED_OMITTING_WORDS_REPEAL_RULE_ID,
            }
            or replacement
            or not original
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": "",
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_listed_word_and_range_to_end_repeal_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id != UK_LISTED_WORD_AND_RANGE_TO_END_REPEAL_RULE_ID
            or replacement
            or not original
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": "",
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)


def _separate_definition_child_repeal_fragments(
    fragment_subs: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], ...]:
    if not fragment_subs or len(fragment_subs) <= 1:
        return ()
    fragments: list[dict[str, str]] = []
    for item in fragment_subs:
        original = str(item.get("original") or "")
        replacement = str(item.get("replacement") or "")
        rule_id = str(item.get("rule_id") or "")
        if (
            rule_id != "uk_effect_definition_child_repeal_text_patch"
            or replacement
            or not original.startswith("TEXT_DEFINITION_CHILD_")
        ):
            return ()
        fragments.append(
            {
                "original": original,
                "replacement": "",
                "rule_id": rule_id,
            }
        )
    return tuple(fragments)
