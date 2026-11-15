import functools
import re
from lawvm.core.regex_safety import compile_classifier_regex
from lxml import etree as ET
from typing import Any

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _addr_leaf_kind, _addr_leaf_label
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.nlp_parser import parse_fragment_substitution
from lawvm.uk_legislation.nlp_parser import (
    UK_AFTER_QUOTED_ANCHOR_EACH_OTHER_PLACE_INSERT_RULE_ID,
    UK_SIBLING_FIRST_THEN_EACH_OTHER_PLACE_SUBSTITUTION_RULE_ID,
    US,
)
from lawvm.uk_legislation.ordinals import _uk_ordinal_to_int
from lawvm.uk_legislation.provision_extractor import _instruction_text_before_amendment_container
from lawvm.uk_legislation.source_context import (
    _source_ancestor_chain,
    _unique_source_ancestor_chain_by_tag_text,
)
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import (
    _direct_structural_num,
    _RootScopedCache,
    _tag,
    _text_content,
)

# Literal spaces replace \s+ inside optional groups;
# BRANCH (|...) replaces (?:...)?-wrapping-\s+; .{0,1000} bounds block.
_AFTER_WORDS_INSERTED_BY_SIBLING_RE = compile_classifier_regex(
    r"\bafter\s+the\s+words\s+inserted\s+by\s+(?:sub-?paragraph|paragraph)\s+\((?P<label>[0-9A-Za-z]+)\) "
    r"insert(?: [“\”’’](?P<quoted>[^”\”’’]{0,500})[“\”’’]| ?[—-] ?(?P<block>.{0,1000})(| [.,;])$)",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.after_words_inserted_by_sibling_re",
          enable_prefilter=True,
)

_GROUPED_ANCHOR_OCCURRENCE_CHILD_RE = re.compile(
    r"^\s*(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+(?:in\s+)?(?:the\s+)?"
    r"(?P<ordinal>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
    r"(?:time\s+it\s+(?:appears|occurs)|places?(?:\s+(?:where\s+)?it\s+(?:appears|occurs))?)"
    r",?\s+substitute\s+[“\"'‘](?P<replacement>.*?)[”\"'’]\s*[.;]?(?:\s+and)?\s*$",
    flags=re.I,
)

# (|the words? ) BRANCH replaces (?:the\s+words?\s+)?.
_GROUPED_ANCHOR_OCCURRENCE_PARENT_RE = compile_classifier_regex(
    r"(?:^|\b)for (|the words? )[“\”’’](?P<original>[^”\”’’]{0,300})[“\”’’] ?[—-] ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.grouped_anchor_occurrence_parent_re",
          enable_prefilter=True,
)

# BRANCH (| in both/each places?) replaces
# (?:,?\s+in\s+...)?; trailing ,?(?:and)? with literal spaces.
_GROUPED_AFTER_INSERT_CHILD_RE = re.compile(
    r"^\s*(?:[0-9A-Za-z]+|[ivxlcdm]+) "
    r"[“\”’’](?P<anchor>[^”\”’’]{0,300})[“\”’’]"
    r"(?P<all_occurrences>|(,| ) in (?:both|each) places?)"
    r" ?,? *(?:and)? *$",
    flags=re.I,
)

# (| (the )?words?) BRANCH replaces (?:\s+(?:the\s+)?words?)?;
# \s*→’ ?’ at boundaries; anchor bounded.
_GROUPED_AFTER_INSERT_PARENT_TAIL_RE = compile_classifier_regex(
    r"\binsert(| (?:the )?words?) [“\”’’](?P<inserted>[^”\”’’]{0,500})[“\”’’] ?\.? ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.grouped_after_insert_parent_tail_re",
          enable_prefilter=True,
)

_SOURCE_PARENT_EACH_PROVISION_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bIn\s+each\s+provision\s+specified\b.+?\bfor\s+"
    r"[“\"'‘](?P<original_a>.*?)[”\"'’]\s+or,\s+as\s+the\s+case\s+may\s+be,\s+"
    r"[“\"'‘](?P<original_b>.*?)[”\"'’]\s+there\s+is\s+substituted\s+"
    r"[“\"'‘](?P<replacement>.*?)[”\"'’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_each_provision_substitution_re",
          enable_prefilter=True,
)
_SOURCE_PARENT_EACH_PROVISION_MARKERS = (
    "In each provision",
    "in each provision",
    "IN EACH PROVISION",
)
_SOURCE_PARENT_SUBSTITUTION_MARKERS = ("substitut", "Substitut", "SUBSTITUT")
_SOURCE_PARENT_EACH_PROVISION_INSTRUCTION_TAGS = frozenset(
    {
        "Pblock",
        "P1group",
        "P1",
        "P1para",
        "P2",
        "P2para",
        "P3",
        "P3para",
        "P4",
        "P4para",
        "P5",
        "P5para",
    }
)


def _source_parent_each_provision_substitution_candidate(text: str) -> bool:
    return any(marker in text for marker in _SOURCE_PARENT_EACH_PROVISION_MARKERS) and any(
        marker in text for marker in _SOURCE_PARENT_SUBSTITUTION_MARKERS
    )


# BRANCH (|the words? ) replaces (?:(?:the\s+)?words?\s+)?;
# literal spaces replace \s+ inside sub-groups.  The first branch is the
# established ``In the following provisions/enactments`` production; the
# second is the equivalent CLML drafting production ``In each of the
# following places/provisions``.  Both are one parent-owned target-list
# grammar and therefore share the same typed lowering rule.
_SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bIn\s+(?:the\s+following\s+(?:provisions|enactments)|"
    r"each\s+of\s+the\s+following\s+(?:places|provisions))\b.+?\bfor "
    r"(|the words? )[“\”’’](?P<original>[^”\”’’]{0,500})[“\”’’] "
    r"(?:there (?:is|are|shall be) substituted|substitute) "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{0,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_following_provisions_substitution_re",
          enable_prefilter=True,
)
# Same fix strategy as PROVISIONS_SUBSTITUTION above.
_SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_REVERSED_RE = compile_classifier_regex(
    r"\bIn\s+the\s+following\s+(?:provisions|enactments)\b.+?\bsubstitute "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{0,500})[“\”’’] "
    r"for (|the words? )[“\”’’](?P<original>[^”\”’’]{0,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_following_provisions_substitution_reversed_re",
          enable_prefilter=True,
)
_SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RE = re.compile(
    r"^\s*(?:\d+(?:\([^)]{1,40}\))*|[A-Za-z])?\s*"
    r"In\s+each\s+of\s+the\s+following\s+provisions\b",
    flags=re.I,
)
_SOURCE_PARENT_LOCAL_AMENDMENT_INSTRUCTION_RE = compile_classifier_regex(
    r"\b(?:after|before|for|in|at\s+the\s+end|omit(?:ted)?|repeal(?:ed)?)\b"
    r".{0,1200}?\b(?:insert(?:ed)?|substitut(?:e|ed)|omit(?:ted)?|repeal(?:ed)?)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_local_amendment_instruction_re",
          enable_prefilter=True,
)
# BRANCH (|the words? ) replaces nested optional groups.
_SOURCE_PARENT_TAIL_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor (|the words? )[“\”’’](?P<original>[^”\”’’]{0,500})[“\”’’] "
    r"(?:substitute|there (?:is|are|shall be) substituted) "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{0,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_tail_substitution_re",
          enable_prefilter=True,
)
# Optional prefix label — (|LABEL ) BRANCH avoids \s*?;
# bounded anchor.
_SOURCE_PARENT_PREFIX_SUBSTITUTE_RE = compile_classifier_regex(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+) )"
    r"(?:Substitute|For) [“\”’’](?P<replacement>[^”\”’’]{0,500})[“\”’’] ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_prefix_substitute_re",
          enable_prefilter=True,
)
# BRANCH forms replace (?:X\s+)?; literal spaces throughout.
# at-end paren qualifier: (| \([^)]{1,80}\)) BRANCH.
# "of that/the section" optional: (| of that section| of the section).
_SOURCE_PARENT_AT_END_TEXT_INSERT_RE = compile_classifier_regex(
    r"(?:\bat the end"
    r"(| of (|that |the )(?:paragraph|sub-?paragraph|subsection|section)"
    r"(| \([^)]{1,80}\))(| \([^)]{1,80}\))(| of that section| of the section)),? "
    r"(?:(|there (?:is|are|shall be) )insert(?:ed)?(| the following definition)|"
    r"(|there (?:is|are) )added)|\binsert(?:ed)? at the end) ?[—–-]? ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_at_end_text_insert_re",
          enable_prefilter=True,
)
# Optional prefix `[A-Z]..., ` — BRANCH (|X ) avoids
# (?:...\s*)? nested quantifier; literal space for comma separator.
_SOURCE_CHILD_TARGET_ONLY_RE = compile_classifier_regex(
    r"^\s*(?:[0-9A-Za-z]+|[ivxlcdm]+) "
    r"(?:(|[A-Z][A-Za-z0-9.]*, )(?:sections?|subsections?|paragraphs?|sub-paragraphs?|Schedules?|Parts?)\b|[A-Z][^.;]*?\bAct\s+\d{4}\b)",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_child_target_only_re",
          enable_prefilter=True,
)
# (|the words? ) BRANCH; bounded anchor.
_SOURCE_CHILD_FOR_QUOTED_IN_TARGET_RE = compile_classifier_regex(
    r"^\s*(?:[0-9A-Za-z]+|[ivxlcdm]+) for "
    r"(|the words? )[“\”’’](?P<original>[^”\”’’]{0,500})[“\”’’] in ",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_child_for_quoted_in_target_re",
          enable_prefilter=True,
)

UK_SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RULE_ID = (
    "uk_effect_source_parent_each_provision_after_anchor_insert_text_patch"
)


@functools.lru_cache(maxsize=8192)
def _source_parent_opens_target_list(lead_text: str) -> bool:
    normalized = " ".join((lead_text or "").split()).strip()
    if not normalized.endswith(("—", "-")):
        return False
    lowered = normalized.lower()
    return lowered.startswith(("in ", "for ")) or " in " in lowered or " for " in lowered

# BRANCH forms replace (?:X\s+)?; literal spaces;
# anchor and inserted bounded; occurrence qualifier simplified with BRANCH.
_EACH_OTHER_PLACE_AFTER_INSERT_RE = compile_classifier_regex(
    r"\bafter (|the words? )[“\”’’](?P<anchor>[^”\”’’]{0,300})[“\”’’],? "
    r"in each other place(| (?:where )?(|it|they|those words?) *"
    r"(?:occurs?|occurring|appears?|appear)),? "
    r"(?:there (?:is|are|shall be) inserted|insert) "
    r"(|the words? )[“\”’’](?P<inserted>[^”\”’’]{0,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.each_other_place_after_insert_re",
          enable_prefilter=True,
)

# Same fix strategy as EACH_OTHER_PLACE_AFTER_INSERT above.
_EACH_OTHER_PLACE_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor (|the words? )[“\”’’](?P<original>[^”\”’’]{0,300})[“\”’’],? "
    r"in each other place(| (?:where )?(|it|they|those words?) *"
    r"(?:occurs?|occurring|appears?|appear)),? "
    r"(?:substitute|there (?:is|are|shall be) substituted) "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{0,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.each_other_place_substitution_re",
          enable_prefilter=True,
)
_SUBSEQUENT_OCCURRENCE_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor (|the words? )[“\”’’](?P<original>[^”\”’’]{1,300})[“\”’’],? "
    r"(|in each place )(?:where|that) (?:it|they|those words?) subsequently "
    r"(?:occurs?|occur|appears?|appear),? "
    r"(?:substitute|there (?:is|are|shall be) substituted) "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{1,500})[“\”’’]",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.subsequent_occurrence_substitution_re",
          enable_prefilter=True,
)
_SECOND_PLACE_DEICTIC_SUBSTITUTION_RE = re.compile(
    r"\bfor those words,? in the "
    r"(?P<ordinal>second|2nd) place(?: where (?:they|those words?) "
    r"(?:occur|occurs|appear|appears))?,? "
    r"(?:substitute|there (?:is|are|shall be) substituted) "
    r"(|the words? )[“\”’’](?P<replacement>[^”\”’’]{1,500})[“\”’’]",
    flags=re.I,
)

_SOURCE_SUBORDINATE_ROW_TAGS = frozenset({"P1", "P2", "P3", "P4", "P5", "P6"})
_UK_SIBLING_FIRST_THEN_SUBSEQUENT_OCCURRENCE_SUBSTITUTION_RULE_ID = (
    "uk_effect_sibling_first_then_subsequent_occurrence_substitution_text_patch"
)
_UK_SIBLING_FIRST_THEN_SECOND_PLACE_DEICTIC_SUBSTITUTION_RULE_ID = (
    "uk_effect_sibling_first_then_second_place_deictic_substitution_text_patch"
)
_SOURCE_PARENT_AT_END_TEXT_INSERT_RULE_ID = "uk_effect_source_parent_at_end_text_insertion_patch"
_SOURCE_PARENT_AT_END_QUOTED_LIST_TEXT_INSERT_RULE_ID = (
    "uk_effect_source_parent_at_end_quoted_list_text_insertion_patch"
)
_SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_parent_word_range_substitution_text_patch"
)
_SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_parent_after_anchor_to_end_substitution_text_patch"
)
# A small, source-owned carrier for the common historical shape in which an
# amendment says ``in subsection (N) of section S, for the words from X to the
# end ... substituted the words—`` while the enacted XML flattens subsection
# (N) into section text.  This is deliberately narrower than the generic
# parent-context helpers below: the target must name an exact section and
# subsection, and the payload must be a flat labelled child list.  Replay uses
# the result only as an evidence marker; it never re-parses the prose there.
UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID = (
    "uk_effect_source_parent_flattened_child_range_replacement"
)
# (|the ) avoids nested (?:the\s+)?; BRANCH for optional
# “there ... be”; bounded start/end anchors.
_SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor (|the )words? from [“\”’’](?P<start>[^”\”’’]{0,300})[“\”’’] "
    r"to [“\”’’](?P<end>[^”\”’’]{0,300})[“\”’’] "
    r"(|there (?:is|are|shall be) )substitut(?:ed|e) "
    r"(|(?:the )?words?) ?[—–-]? ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_word_range_substitution_re",
          enable_prefilter=True,
)
_SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor (|the )words? (?:after|following) "
    r"[“\"'‘](?P<anchor>[^“”\"'‘’]{0,300})[”\"'’] "
    r"(?:there (?:is|are|shall be) substituted|substitute(?:d)?)"
    r"(| (?:the )?words?) ?[—–-]? ?$",
    flags=re.I,
          classifier_id="uk_legislation.source_fragment_context.source_parent_after_anchor_to_end_substitution_re",
          enable_prefilter=True,
)
# Bounded grammar for the exact ``from quoted anchor to the end`` parent
# instruction.  The end marker is intentionally constrained to the source
# form that carries a labelled payload (the trailing em dash/hyphen); this
# avoids turning an arbitrary whole-node replacement into a host rewrite.
_SOURCE_PARENT_FROM_QUOTED_TO_END_STRUCTURAL_RE = re.compile(
    r"\bIn\s+subsection\s+\((?P<subsection>[0-9A-Za-z]+)\)\s+of\s+section\s+"
    r"(?P<section>[0-9A-Za-z]+)\b.{0,500}?\bfor\s+(?:the\s+)?words?\s+from\s+"
    r"[“\"'‘](?P<start>[^”\"'’]{1,300})[”\"'’]\s+to\s+the\s+end\s+"
    r"(?:there\s+shall\s+be|there\s+is|there\s+are|shall\s+be|is|are)\s+"
    r"substitut(?:ed|e)\s+(?:the\s+)?words?\s*[—–-]?\s*$",
    flags=re.I,
)
# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_SOURCE_LEAD_TEXT_CACHE: _RootScopedCache = _RootScopedCache()
_SOURCE_TAIL_TEXT_CACHE: _RootScopedCache = _RootScopedCache()
_SOURCE_PARENT_EACH_PROVISION_CACHE: _RootScopedCache = _RootScopedCache()
_SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE: _RootScopedCache = _RootScopedCache()
_SOURCE_CHILD_SUBSTITUTION_RE = compile_classifier_regex(r"\bsubstitut(?:e|ed)\b", flags=re.I, classifier_id="uk_legislation.source_fragment_context.source_child_substitution_re", enable_prefilter=True)


def evict_source_fragment_context_caches(root: ET._Element | None) -> None:
    if root is None:
        return
    _SOURCE_LEAD_TEXT_CACHE.evict_root(root)
    _SOURCE_TAIL_TEXT_CACHE.evict_root(root)
    _SOURCE_PARENT_EACH_PROVISION_CACHE.evict_root(root)
    _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE.evict_root(root)


def append_source_fragment_context_observations(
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
    for sibling_context_fragment in fragment_subs or []:
        if (
            str(sibling_context_fragment.get("rule_id") or "")
            != "uk_effect_after_words_inserted_by_sibling_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_after_words_inserted_by_sibling_text_patch",
            family="source_context_elaboration",
            reason_code="text_insert_anchor_resolved_from_named_source_sibling",
            reason=(
                "UK source inserts words after the words inserted by a named "
                "sibling sub-paragraph; lowering resolves that anchor from the "
                "cited sibling source instruction instead of guessing from live text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_sibling_label": str(sibling_context_fragment.get("source_sibling_label") or ""),
                "source_sibling_rule_id": str(sibling_context_fragment.get("source_sibling_rule_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for grouped_context_fragment in fragment_subs or []:
        if (
            str(grouped_context_fragment.get("rule_id") or "")
            != "uk_effect_grouped_anchor_occurrence_substitution_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_grouped_anchor_occurrence_substitution_text_patch",
            family="source_context_elaboration",
            reason_code="text_substitution_anchor_resolved_from_group_parent",
            reason=(
                "UK source child gives only the ordinal occurrence to replace, "
                "while its parent instruction explicitly carries the quoted "
                "anchor. Lowering combines those source-local facts instead of "
                "guessing the anchor from live text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(grouped_context_fragment.get("source_parent_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
            },
        )
    grouped_after_insert_rule_ids = {
        "uk_effect_source_parent_grouped_after_anchor_insert_text_patch",
        "uk_effect_source_parent_grouped_after_anchor_all_occurrences_insert_text_patch",
    }
    for grouped_after_insert_fragment in fragment_subs or []:
        grouped_after_insert_rule_id = str(grouped_after_insert_fragment.get("rule_id") or "")
        if grouped_after_insert_rule_id not in grouped_after_insert_rule_ids:
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=grouped_after_insert_rule_id,
            family="source_context_elaboration",
            reason_code="text_insert_payload_resolved_from_group_parent",
            reason=(
                "UK source child row gives a quoted anchor while its grouped "
                "parent instruction carries the insertion payload. Lowering "
                "combines those source-local facts instead of guessing from "
                "live text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(grouped_after_insert_fragment.get("source_parent_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "all_occurrences": bool(grouped_after_insert_fragment.get("all_occurrences")),
            },
        )
    for parent_substitution_fragment in fragment_subs or []:
        if (
            str(parent_substitution_fragment.get("rule_id") or "")
            != "uk_effect_source_parent_each_provision_substitution_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_parent_each_provision_substitution_text_patch",
            family="source_context_elaboration",
            reason_code="text_substitution_resolved_from_each_provision_parent",
            reason=(
                "UK source child row identifies a target provision while its "
                "parent list instruction carries the quoted substitution; "
                "lowering combines those source-local facts instead of treating "
                "the child row as an unsupported fragment."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(parent_substitution_fragment.get("source_parent_id") or ""),
                "text_match": str(parent_substitution_fragment.get("original") or ""),
                "replacement": op_text_replacement,
            },
        )
    for parent_prefix_substitution_fragment in fragment_subs or []:
        if (
            str(parent_prefix_substitution_fragment.get("rule_id") or "")
            != "uk_effect_source_parent_prefix_substitute_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_parent_prefix_substitute_text_patch",
            family="source_context_elaboration",
            reason_code="text_substitution_replacement_resolved_from_source_parent_prefix",
            reason=(
                "UK source child row carries the quoted preimage and target "
                "context while its parent prefix carries the replacement. "
                "Lowering combines those source-local facts instead of "
                "treating the child as a standalone incomplete instruction."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(parent_prefix_substitution_fragment.get("source_parent_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for parent_each_provision_after_anchor_fragment in fragment_subs or []:
        if (
            str(parent_each_provision_after_anchor_fragment.get("rule_id") or "")
            != UK_SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RULE_ID
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RULE_ID,
            family="source_context_elaboration",
            reason_code="text_insert_resolved_from_each_provision_parent",
            reason=(
                "UK source child row identifies a target provision while its "
                "nearest parent carries the quoted after-anchor insertion; "
                "lowering combines those source-local facts and refuses broader "
                "ancestor text as a replacement witness."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(
                    parent_each_provision_after_anchor_fragment.get("source_parent_id") or ""
                ),
                "source_parent_instruction": str(
                    parent_each_provision_after_anchor_fragment.get("source_parent_instruction") or ""
                ),
                "text_match": str(
                    parent_each_provision_after_anchor_fragment.get("original") or ""
                ),
                "replacement": str(
                    parent_each_provision_after_anchor_fragment.get("replacement") or ""
                ),
            },
        )
    for following_provisions_fragment in fragment_subs or []:
        if (
            str(following_provisions_fragment.get("rule_id") or "")
            != "uk_effect_source_parent_following_provisions_substitution_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_parent_following_provisions_substitution_text_patch",
            family="source_context_elaboration",
            reason_code="text_substitution_resolved_from_following_provisions_parent",
            reason=(
                "UK source child row enumerates a target provision while its "
                "parent instruction carries the quoted substitution for the "
                "following provisions. Lowering combines those source-local "
                "facts and leaves target selection to effects metadata."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(following_provisions_fragment.get("source_parent_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for tail_substitution_fragment in fragment_subs or []:
        if (
            str(tail_substitution_fragment.get("rule_id") or "")
            != "uk_effect_source_parent_tail_substitution_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_parent_tail_substitution_text_patch",
            family="source_context_elaboration",
            reason_code="text_substitution_resolved_from_source_parent_tail",
            reason=(
                "UK source child row enumerates a target provision while its "
                "parent opens a target list and carries the quoted substitution "
                "after the child rows. Lowering combines those source-local "
                "facts and leaves target selection to effects metadata."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(tail_substitution_fragment.get("source_parent_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for heading_source_parent_fragment in fragment_subs or []:
        if (
            str(heading_source_parent_fragment.get("rule_id") or "")
            != "uk_effect_heading_facet_source_parent_full_replacement_text_patch"
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_heading_facet_source_parent_full_replacement_text_patch",
            family="source_context_elaboration",
            reason_code="heading_replacement_resolved_from_source_parent",
            reason=(
                "UK source payload carries only the inserted body provisions, "
                "while its parent instruction carries the heading/title "
                "replacement. Lowering combines those source-local facts for "
                "the heading facet target instead of mutating the host body."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(
                    heading_source_parent_fragment.get("source_parent_id") or ""
                ),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for source_parent_word_range_fragment in fragment_subs or []:
        if (
            str(source_parent_word_range_fragment.get("rule_id") or "")
            != _SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RULE_ID
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=_SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RULE_ID,
            family="source_context_elaboration",
            reason_code="word_range_substitution_resolved_from_source_parent",
            reason=(
                "UK source payload carries only the replacement words while "
                "its local parent instruction explicitly names the word range "
                "to be substituted. Lowering combines those source-local facts "
                "into a typed range text patch instead of treating the payload "
                "as a standalone broad text rewrite."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(
                    source_parent_word_range_fragment.get("source_parent_id") or ""
                ),
                "source_parent_instruction": str(
                    source_parent_word_range_fragment.get("source_parent_instruction") or ""
                ),
                "payload_shape": str(source_parent_word_range_fragment.get("payload_shape") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for source_parent_after_anchor_fragment in fragment_subs or []:
        if (
            str(source_parent_after_anchor_fragment.get("rule_id") or "")
            != _SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RULE_ID
        ):
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=_SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RULE_ID,
            family="source_context_elaboration",
            reason_code="after_anchor_to_end_substitution_resolved_from_source_parent",
            reason=(
                "UK source payload carries only the replacement text while "
                "its local parent instruction explicitly substitutes the words "
                "after a quoted anchor. Lowering combines those source-local "
                "facts into a typed after-anchor text patch after proving the "
                "parent instruction names the same target leaf."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(
                    source_parent_after_anchor_fragment.get("source_parent_id") or ""
                ),
                "source_parent_instruction": str(
                    source_parent_after_anchor_fragment.get("source_parent_instruction") or ""
                ),
                "payload_shape": str(source_parent_after_anchor_fragment.get("payload_shape") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )
    for each_other_fragment in fragment_subs or []:
        each_other_rule_id = str(each_other_fragment.get("rule_id") or "")
        if each_other_rule_id not in {
            UK_AFTER_QUOTED_ANCHOR_EACH_OTHER_PLACE_INSERT_RULE_ID,
            UK_SIBLING_FIRST_THEN_EACH_OTHER_PLACE_SUBSTITUTION_RULE_ID,
            _UK_SIBLING_FIRST_THEN_SUBSEQUENT_OCCURRENCE_SUBSTITUTION_RULE_ID,
            _UK_SIBLING_FIRST_THEN_SECOND_PLACE_DEICTIC_SUBSTITUTION_RULE_ID,
        }:
            continue
        if (
            each_other_rule_id
            == _UK_SIBLING_FIRST_THEN_SECOND_PLACE_DEICTIC_SUBSTITUTION_RULE_ID
        ):
            reason_code = "relative_second_place_deictic_resolved_from_first_occurrence_sibling"
            reason = (
                "UK source uses a deictic 'those words in the second place' selector; "
                "lowering proceeds only because the nearest preceding source sibling "
                "explicitly claims the first occurrence and supplies the antecedent words."
            )
        else:
            reason_code = "relative_each_other_place_resolved_from_first_occurrence_sibling"
            reason = (
                "UK source uses a relative 'each other place' occurrence selector; "
                "lowering proceeds only because a preceding source sibling explicitly "
                "claims the first occurrence of the same quoted anchor."
            )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=each_other_rule_id,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_sibling_label": str(each_other_fragment.get("source_sibling_label") or ""),
                "source_sibling_rule_id": str(each_other_fragment.get("source_sibling_rule_id") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "selector_mode": str(each_other_fragment.get("selector_mode") or ""),
            },
        )
    source_parent_at_end_reasons = {
        _SOURCE_PARENT_AT_END_TEXT_INSERT_RULE_ID: (
            "text_insert_end_resolved_from_source_parent",
            (
                "UK source payload carries only inserted text while its local "
                "parent instruction explicitly says the text is inserted at "
                "the end. Lowering combines those source-local facts into a "
                "typed end-append text patch instead of treating the payload "
                "as a standalone broad text rewrite."
            ),
        ),
        _SOURCE_PARENT_AT_END_QUOTED_LIST_TEXT_INSERT_RULE_ID: (
            "quoted_list_text_insert_end_resolved_from_source_parent",
            (
                "UK source payload carries an inserted quoted list item as XML "
                "row markup, while the effect feed classifies the change as a "
                "word-level insertion and the local parent instruction says it "
                "is inserted at the end. Lowering flattens only this quoted "
                "payload shape into a typed end-append text patch."
            ),
        ),
    }
    for source_parent_at_end_fragment in fragment_subs or []:
        source_parent_rule_id = str(source_parent_at_end_fragment.get("rule_id") or "")
        source_parent_reason = source_parent_at_end_reasons.get(source_parent_rule_id)
        if source_parent_reason is None:
            continue
        reason_code, reason = source_parent_reason
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=source_parent_rule_id,
            family="source_context_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(source_parent_at_end_fragment.get("source_parent_id") or ""),
                "source_parent_instruction": str(
                    source_parent_at_end_fragment.get("source_parent_instruction") or ""
                ),
                "payload_shape": str(source_parent_at_end_fragment.get("payload_shape") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
            },
        )


def _fragment_substitution_after_words_inserted_by_sibling(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve "after the words inserted by sub-paragraph (a)" from a source sibling."""
    text = " ".join((extracted_text or "").split())
    match = _AFTER_WORDS_INSERTED_BY_SIBLING_RE.search(text)
    if not match:
        return None
    sibling_label = _clean_num(match.group("label"))
    inserted_raw = match.group("quoted") if match.group("quoted") is not None else match.group("block")
    inserted = " ".join((inserted_raw or "").split()).strip()
    if not sibling_label or not inserted:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    parent = ancestors[0]
    for child in parent:
        if child is extracted_el or (extracted_el is not None and child.get("id") == extracted_el.get("id")):
            continue
        if _clean_num(_direct_structural_num(child)) != sibling_label:
            continue
        sibling_fragments = parse_fragment_substitution(_text_content(child))
        if len(sibling_fragments) != 1:
            return None
        sibling_fragment = sibling_fragments[0]
        anchor = " ".join(str(sibling_fragment.get("replacement") or "").split()).strip()
        if not anchor:
            return None
        joiner = "" if anchor.endswith((" ", "\t", "\n", "\r")) or inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        return {
            "original": anchor,
            "replacement": f"{anchor}{joiner}{inserted}",
            "source_sibling_label": sibling_label,
            "source_sibling_rule_id": str(sibling_fragment.get("rule_id") or "fragment_substitution"),
            "rule_id": "uk_effect_after_words_inserted_by_sibling_text_patch",
        }
    return None


def _source_lead_text_before_subordinate_rows(el: ET._Element) -> str:
    cached = _SOURCE_LEAD_TEXT_CACHE.get(el)
    if cached is not None:
        return cached
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        if _tag(child) in _SOURCE_SUBORDINATE_ROW_TAGS:
            break
        parts.append(_text_content(child))
        if child.tail:
            parts.append(child.tail)
    text = " ".join(" ".join(parts).split())
    _SOURCE_LEAD_TEXT_CACHE[el] = text
    return text


def _source_parent_each_provision_substitution_payload(
    ancestor: ET._Element,
) -> tuple[tuple[str, ...], str] | None:
    if _tag(ancestor) not in _SOURCE_PARENT_EACH_PROVISION_INSTRUCTION_TAGS:
        return None
    cached = _SOURCE_PARENT_EACH_PROVISION_CACHE.get(ancestor)
    if cached is not None or ancestor in _SOURCE_PARENT_EACH_PROVISION_CACHE:
        return cached
    candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
    if not _source_parent_each_provision_substitution_candidate(candidate_text):
        _SOURCE_PARENT_EACH_PROVISION_CACHE[ancestor] = None
        return None
    match = _SOURCE_PARENT_EACH_PROVISION_SUBSTITUTION_RE.search(candidate_text)
    if match is None:
        _SOURCE_PARENT_EACH_PROVISION_CACHE[ancestor] = None
        return None
    originals = tuple(
        original
        for original in (
            " ".join(match.group("original_a").split()).strip(),
            " ".join(match.group("original_b").split()).strip(),
        )
        if original
    )
    replacement = " ".join(match.group("replacement").split()).strip()
    if len(originals) < 2 or not replacement:
        _SOURCE_PARENT_EACH_PROVISION_CACHE[ancestor] = None
        return None
    payload = (originals, replacement)
    _SOURCE_PARENT_EACH_PROVISION_CACHE[ancestor] = payload
    return payload


def _source_parent_has_local_amendment_instruction(candidate_text: str) -> bool:
    """Guard ancestor recovery at the nearest source-owned instruction.

    A broad schedule/part container can contain an unrelated earlier
    substitution whose wording happens to match a detached child row.  Once
    the nearest parent carries any explicit amendment verb, that parent owns
    the child context; a non-matching broader ancestor must not supply a
    replacement by textual coincidence.
    """
    normalized = " ".join((candidate_text or "").split()).strip()
    return bool(normalized and _SOURCE_PARENT_LOCAL_AMENDMENT_INSTRUCTION_RE.search(normalized))


def _fragment_substitution_source_parent_each_provision_after_anchor_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve child rows governed by ``In each ... after X insert Y``.

    The child row names only the affected provision; the nearest parent owns
    the quoted anchor and inserted text.  The source parser already owns this
    grammar, so the carrier reuses its typed fragment and adds the parent
    witness without scanning live legal text.
    """
    child_text = " ".join((extracted_text or "").split())
    if not child_text or re.search(
        r"\b(?:for|substitut(?:e|ed)|insert(?:ed)?|omit(?:ted)?|repeal(?:ed)?)\b",
        child_text,
        flags=re.I,
    ):
        return None
    if _SOURCE_CHILD_TARGET_ONLY_RE.match(child_text) is None:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = " ".join(
            _source_lead_text_before_subordinate_rows(ancestor).split()
        ).strip()
        if not candidate_text:
            continue
        if _SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RE.match(candidate_text):
            fragments = parse_fragment_substitution(candidate_text)
            matching = [
                fragment
                for fragment in fragments
                if str(fragment.get("rule_id") or "")
                == "uk_effect_after_quoted_anchor_insert_text_patch"
            ]
            if len(matching) != 1:
                return None
            fragment = matching[0]
            original = " ".join(str(fragment.get("original") or "").split()).strip()
            replacement = " ".join(str(fragment.get("replacement") or "").split()).strip()
            if not original or not replacement:
                return None
            source_parent_id = str(
                ancestor.get("id")
                or next(
                    (
                        candidate.get("id")
                        for candidate in ancestors[ancestor_index + 1 :]
                        if candidate.get("id")
                    ),
                    "",
                )
            )
            return {
                "original": original,
                "replacement": replacement,
                "source_parent_id": source_parent_id,
                "source_parent_instruction": candidate_text,
                "rule_id": UK_SOURCE_PARENT_EACH_PROVISION_AFTER_ANCHOR_INSERT_RULE_ID,
            }
        if _source_parent_has_local_amendment_instruction(candidate_text):
            return None
    return None


def _source_tail_text_after_subordinate_rows(el: ET._Element) -> str:
    cached = _SOURCE_TAIL_TEXT_CACHE.get(el)
    if cached is not None:
        return cached
    parts: list[str] = []
    seen_subordinate = False
    for child in el:
        if _tag(child) in _SOURCE_SUBORDINATE_ROW_TAGS:
            seen_subordinate = True
            if child.tail:
                parts.append(child.tail)
            continue
        if seen_subordinate:
            parts.append(_text_content(child))
            if child.tail:
                parts.append(child.tail)
    text = " ".join(" ".join(parts).split())
    _SOURCE_TAIL_TEXT_CACHE[el] = text
    return text


def _source_has_subordinate_row_scope(el: ET._Element) -> bool:
    """Return true when an ancestor can contain unrelated sibling amendment rows."""
    if _tag(el) in {"Legislation", "Body", "Pblock"}:
        return True
    for child in el:
        child_tag = _tag(child)
        if child_tag in _SOURCE_SUBORDINATE_ROW_TAGS:
            return True
        if child_tag.endswith("para"):
            if any(_tag(grandchild) in _SOURCE_SUBORDINATE_ROW_TAGS for grandchild in child):
                return True
    return False


def _source_local_instruction_text_for_carried_payload(ancestor: ET._Element) -> str:
    """Collect only source-local instruction text for a carried BlockAmendment.

    Broad containers such as Pblock/P1/P1para may contain earlier sibling rows
    with unrelated definition instructions. Those rows cannot supply the anchor
    for the current payload.
    """
    cached = _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE.get(ancestor)
    if cached is not None:
        return cached
    lead_text = _source_lead_text_before_subordinate_rows(ancestor)
    if lead_text:
        _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE[ancestor] = lead_text
        return lead_text
    if _source_has_subordinate_row_scope(ancestor):
        _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE[ancestor] = ""
        return ""
    text = _instruction_text_before_amendment_container(ancestor)
    _SOURCE_LOCAL_INSTRUCTION_TEXT_CACHE[ancestor] = text
    return text


def _is_flat_source_list_item_quote(row: ET._Element) -> bool:
    if _tag(row) not in _SOURCE_SUBORDINATE_ROW_TAGS:
        return False
    if not any(_tag(child) == "Pnumber" and _text_content(child).strip() for child in row):
        return False
    para_children = [child for child in row if _tag(child).endswith("para")]
    if len(para_children) != 1:
        return False
    for descendant in para_children[0].iter():
        if descendant is para_children[0]:
            continue
        descendant_tag = _tag(descendant)
        if descendant_tag in _SOURCE_SUBORDINATE_ROW_TAGS or descendant_tag in {
            "BlockAmendment",
            "InlineAmendment",
            "Table",
            "Tabular",
        }:
            return False
    return bool(_text_content(para_children[0]).strip())


def _source_payload_has_disallowed_text_flattening_descendant(el: ET._Element) -> bool:
    for descendant in el.iter():
        if descendant is el:
            continue
        descendant_tag = _tag(descendant)
        if descendant_tag in {
            "BlockAmendment",
            "InlineAmendment",
            "Table",
            "Tabular",
            "Section",
            "Subsection",
            "Paragraph",
            "Part",
            "Chapter",
            "Schedule",
        }:
            return True
    return False


def _source_parent_at_end_text_insert_payload_shape(extracted_el: ET._Element) -> str:
    """Classify source payload shapes that can safely become word-level appends."""
    direct_children = list(extracted_el)
    subordinate_rows = [
        child for child in direct_children if _tag(child) in _SOURCE_SUBORDINATE_ROW_TAGS
    ]
    if not subordinate_rows:
        if _source_payload_has_disallowed_text_flattening_descendant(extracted_el):
            return ""
        return "plain_text"
    if len(subordinate_rows) != 1:
        return ""
    if any(_tag(child) not in {"Text", _tag(subordinate_rows[0])} for child in direct_children):
        return ""
    direct_text = " ".join(
        _text_content(child).strip() for child in direct_children if _tag(child) == "Text"
    ).strip()
    if not re.match(r"^(?:[,;:]|\band\b|\bor\b)", direct_text, flags=re.I):
        return ""
    if not _is_flat_source_list_item_quote(subordinate_rows[0]):
        return ""
    return "quoted_list_item_flattened_text"


def _source_parent_word_range_payload_shape(extracted_el: ET._Element) -> str:
    """Classify replacement payloads safe to flatten for word-range substitution."""
    direct_children = list(extracted_el)
    subordinate_rows = [
        child for child in direct_children if _tag(child) in _SOURCE_SUBORDINATE_ROW_TAGS
    ]
    if not subordinate_rows:
        if _source_payload_has_disallowed_text_flattening_descendant(extracted_el):
            return ""
        return "plain_text"
    if any(_tag(child) not in {"Text"} | _SOURCE_SUBORDINATE_ROW_TAGS for child in direct_children):
        return ""
    if any(not _is_flat_source_list_item_quote(row) for row in subordinate_rows):
        return ""
    return "flat_numbered_rows_text"


def _target_label(target: LegalAddress, kind: str) -> str:
    for path_kind, label in target.path:
        if str(path_kind or "").lower() == kind:
            return _clean_num(str(label or ""))
    return ""


def _source_parent_after_anchor_target_matches(instruction_text: str, target: LegalAddress) -> bool:
    leaf_kind = _addr_leaf_kind(target)
    leaf_label = _clean_num(_addr_leaf_label(target) or "")
    if not leaf_kind or not leaf_label:
        return False
    compact_instruction = "".join(instruction_text.lower().split())
    if leaf_kind == "subsection":
        return f"insubsection({leaf_label.lower()})" in compact_instruction
    if leaf_kind == "paragraph":
        subsection_label = _target_label(target, "subsection")
        if not subsection_label:
            return False
        return f"insubsection({subsection_label.lower()})({leaf_label.lower()})" in compact_instruction
    return False


def _fragment_substitution_source_parent_after_anchor_to_end_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Resolve payload-only text governed by a local after-anchor parent substitution."""
    payload_text = " ".join((extracted_text or "").split()).strip()
    if not payload_text or extracted_el is None or _tag(extracted_el) not in {
        "BlockAmendment",
        "InlineAmendment",
    }:
        return None
    payload_shape = _source_parent_word_range_payload_shape(extracted_el)
    if not payload_shape:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction_text = _instruction_text_before_amendment_container(ancestor)
        if not instruction_text:
            instruction_text = _source_local_instruction_text_for_carried_payload(ancestor)
        instruction_text = " ".join(instruction_text.split()).strip()
        match = _SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RE.search(instruction_text)
        if match is None:
            continue
        if not _source_parent_after_anchor_target_matches(instruction_text, target):
            continue
        anchor = " ".join(match.group("anchor").split()).strip()
        if not anchor:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return {
            "original": f"TEXT_AFTER_{anchor}_TO_END",
            "replacement": payload_text,
            "source_parent_id": source_parent_id,
            "source_parent_instruction": instruction_text,
            "payload_shape": payload_shape,
            "rule_id": _SOURCE_PARENT_AFTER_ANCHOR_TO_END_SUBSTITUTION_RULE_ID,
        }
    return None


def _fragment_substitution_grouped_anchor_occurrence(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve child rows like "the first time it appears" from a carried parent anchor."""
    child_match = _GROUPED_ANCHOR_OCCURRENCE_CHILD_RE.match(" ".join((extracted_text or "").split()))
    if not child_match:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            candidate_text = _instruction_text_before_amendment_container(ancestor)
        parent_match = _GROUPED_ANCHOR_OCCURRENCE_PARENT_RE.search(candidate_text.strip())
        if not parent_match:
            continue
        original = parent_match.group("original").strip()
        replacement = child_match.group("replacement").strip()
        if not original or not replacement:
            return None
        occurrence = _uk_ordinal_to_int(child_match.group("ordinal"))
        if occurrence is None:
            return None
        return {
            "original": original,
            "replacement": replacement,
            "occurrence": str(occurrence),
            "source_parent_id": str(
                ancestor.get("id")
                or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
            ),
            "rule_id": "uk_effect_grouped_anchor_occurrence_substitution_text_patch",
        }
    return None


def _previous_source_sibling_first_occurrence_rule(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    anchor: str,
) -> dict[str, str] | None:
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    if not ancestors or extracted_el is None:
        return None
    parent = ancestors[0]
    normalized_anchor = " ".join(anchor.split()).strip()
    for child in parent:
        if child is extracted_el or child.get("id") == extracted_el.get("id"):
            break
        sibling_label = _clean_num(_direct_structural_num(child))
        for sibling_fragment in parse_fragment_substitution(_text_content(child)):
            if " ".join(str(sibling_fragment.get("original") or "").split()).strip() != normalized_anchor:
                continue
            if str(sibling_fragment.get("occurrence") or "") != "1":
                continue
            return {
                "source_sibling_label": sibling_label,
                "source_sibling_rule_id": str(sibling_fragment.get("rule_id") or "fragment_substitution"),
                "source_sibling_replacement": " ".join(
                    str(sibling_fragment.get("replacement") or "").split()
                ).strip(),
            }
    return None


def _previous_source_sibling_anchor_containing_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    anchor: str,
) -> dict[str, str] | None:
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    if not ancestors or extracted_el is None:
        return None
    parent = ancestors[0]
    normalized_anchor = " ".join(anchor.split()).strip()
    if not normalized_anchor:
        return None
    anchor_in_phrase = f" {normalized_anchor.casefold()} "
    for child in parent:
        if child is extracted_el or child.get("id") == extracted_el.get("id"):
            break
        sibling_label = _clean_num(_direct_structural_num(child))
        for sibling_fragment in parse_fragment_substitution(_text_content(child)):
            sibling_original = " ".join(
                str(sibling_fragment.get("original") or "").split()
            ).strip()
            sibling_phrase = f" {sibling_original.casefold()} "
            if anchor_in_phrase not in sibling_phrase:
                continue
            sibling_replacement = " ".join(
                str(sibling_fragment.get("replacement") or "").split()
            ).strip()
            if not sibling_replacement:
                continue
            return {
                "source_sibling_label": sibling_label,
                "source_sibling_rule_id": str(
                    sibling_fragment.get("rule_id") or "fragment_substitution"
                ),
                "source_sibling_replacement": sibling_replacement,
                "source_sibling_original": sibling_original,
            }
    return None


def _previous_source_sibling_single_first_occurrence_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> dict[str, str] | None:
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    if not ancestors or extracted_el is None:
        return None
    previous_structural_child: ET._Element | None = None
    parent = ancestors[0]
    for child in parent:
        if child is extracted_el or child.get("id") == extracted_el.get("id"):
            break
        if _tag(child) in _SOURCE_SUBORDINATE_ROW_TAGS:
            previous_structural_child = child
    if previous_structural_child is None:
        return None
    first_occurrence_fragments = [
        sibling_fragment
        for sibling_fragment in parse_fragment_substitution(_text_content(previous_structural_child))
        if str(sibling_fragment.get("occurrence") or "") == "1"
        and " ".join(str(sibling_fragment.get("original") or "").split()).strip()
        and " ".join(str(sibling_fragment.get("replacement") or "").split()).strip()
    ]
    if len(first_occurrence_fragments) != 1:
        return None
    sibling_fragment = first_occurrence_fragments[0]
    return {
        "source_sibling_label": _clean_num(_direct_structural_num(previous_structural_child)),
        "source_sibling_rule_id": str(sibling_fragment.get("rule_id") or "fragment_substitution"),
        "source_sibling_replacement": " ".join(
            str(sibling_fragment.get("replacement") or "").split()
        ).strip(),
        "source_sibling_original": " ".join(
            str(sibling_fragment.get("original") or "").split()
        ).strip(),
    }


def _fragment_substitution_each_other_place_from_sibling(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve relative `each other place` only when a sibling owns the first occurrence."""
    text = " ".join((extracted_text or "").split())
    insert_match = _EACH_OTHER_PLACE_AFTER_INSERT_RE.search(text)
    if insert_match is not None:
        anchor = " ".join(insert_match.group("anchor").split()).strip()
        inserted = " ".join(insert_match.group("inserted").split()).strip()
        sibling = _previous_source_sibling_first_occurrence_rule(
            extracted_el=extracted_el,
            source_root=source_root,
            anchor=anchor,
        )
        if not anchor or not inserted or sibling is None:
            return None
        return {
            "original": f"TEXT_AFTER_EACH_OTHER_OCCURRENCE{US}{anchor}",
            "replacement": inserted,
            "selector_mode": "after_each_other_occurrence_except_first",
            **sibling,
            "rule_id": UK_AFTER_QUOTED_ANCHOR_EACH_OTHER_PLACE_INSERT_RULE_ID,
        }

    substitution_match = _EACH_OTHER_PLACE_SUBSTITUTION_RE.search(text)
    if substitution_match is not None:
        original = " ".join(substitution_match.group("original").split()).strip()
        replacement = " ".join(substitution_match.group("replacement").split()).strip()
        sibling = _previous_source_sibling_first_occurrence_rule(
            extracted_el=extracted_el,
            source_root=source_root,
            anchor=original,
        )
        if not original or not replacement or sibling is None:
            return None
        return {
            "original": (
                f"TEXT_EACH_OTHER_OCCURRENCE_AFTER_FIRST_SIBLING"
                f"{US}{str(sibling.get('source_sibling_replacement') or '')}{US}{original}"
            ),
            "replacement": replacement,
            "selector_mode": "all_remaining_after_first_occurrence_sibling",
            **sibling,
            "rule_id": UK_SIBLING_FIRST_THEN_EACH_OTHER_PLACE_SUBSTITUTION_RULE_ID,
        }

    second_place_deictic_match = _SECOND_PLACE_DEICTIC_SUBSTITUTION_RE.search(text)
    if second_place_deictic_match is not None:
        replacement = " ".join(second_place_deictic_match.group("replacement").split()).strip()
        sibling = _previous_source_sibling_single_first_occurrence_substitution(
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if not replacement or sibling is None:
            return None
        original = str(sibling.get("source_sibling_original") or "")
        if not original:
            return None
        return {
            "original": (
                f"TEXT_EACH_OTHER_OCCURRENCE_AFTER_FIRST_SIBLING"
                f"{US}{str(sibling.get('source_sibling_replacement') or '')}{US}{original}"
            ),
            "replacement": replacement,
            "selector_mode": "second_place_deictic_after_first_occurrence_sibling",
            **sibling,
            "rule_id": _UK_SIBLING_FIRST_THEN_SECOND_PLACE_DEICTIC_SUBSTITUTION_RULE_ID,
        }

    if "subsequently" not in text.lower():
        return None
    subsequent_match = _SUBSEQUENT_OCCURRENCE_SUBSTITUTION_RE.search(text)
    if subsequent_match is not None:
        original = " ".join(subsequent_match.group("original").split()).strip()
        replacement = " ".join(subsequent_match.group("replacement").split()).strip()
        sibling = _previous_source_sibling_anchor_containing_substitution(
            extracted_el=extracted_el,
            source_root=source_root,
            anchor=original,
        )
        if not original or not replacement or sibling is None:
            return None
        return {
            "original": (
                f"TEXT_EACH_OTHER_OCCURRENCE_AFTER_FIRST_SIBLING"
                f"{US}{str(sibling.get('source_sibling_replacement') or '')}{US}{original}"
            ),
            "replacement": replacement,
            "selector_mode": "subsequent_occurrence_after_sibling_containing_substitution",
            **sibling,
            "rule_id": _UK_SIBLING_FIRST_THEN_SUBSEQUENT_OCCURRENCE_SUBSTITUTION_RULE_ID,
        }

    return None


def _fragment_substitution_grouped_after_insert_from_parent(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve grouped `after-- child rows insert "X"` source fragments."""
    child_match = _GROUPED_AFTER_INSERT_CHILD_RE.match(" ".join((extracted_text or "").split()))
    if not child_match:
        return None
    anchor = child_match.group("anchor").strip()
    if not anchor:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor).strip()
        if not re.search(r"\bafter\s*[—-]\s*$", candidate_text, flags=re.I):
            continue
        tail_text = _source_tail_text_after_subordinate_rows(ancestor)
        tail_match = _GROUPED_AFTER_INSERT_PARENT_TAIL_RE.search(tail_text)
        if not tail_match:
            continue
        inserted = tail_match.group("inserted").strip()
        if not inserted:
            return None
        joiner = "" if anchor.endswith((" ", "\t", "\n", "\r")) or inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
        all_occurrences = bool(child_match.group("all_occurrences"))
        return {
            "original": anchor,
            "replacement": f"{anchor}{joiner}{inserted}",
            "all_occurrences": "true" if all_occurrences else "",
            "source_parent_id": str(
                ancestor.get("id")
                or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
            ),
            "rule_id": (
                "uk_effect_source_parent_grouped_after_anchor_all_occurrences_insert_text_patch"
                if all_occurrences
                else "uk_effect_source_parent_grouped_after_anchor_insert_text_patch"
            ),
        }
    return None


def _fragment_substitutions_source_parent_each_provision_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> tuple[dict[str, str], ...]:
    """Resolve child target rows governed by a parent `In each provision ...` substitution."""
    child_text = " ".join((extracted_text or "").split())
    if not child_text or _SOURCE_CHILD_SUBSTITUTION_RE.search(child_text):
        return ()
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        payload = _source_parent_each_provision_substitution_payload(ancestor)
        if payload is None:
            continue
        originals, replacement = payload
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return tuple(
            {
                "original": original,
                "replacement": replacement,
                "source_parent_id": source_parent_id,
                "rule_id": "uk_effect_source_parent_each_provision_substitution_text_patch",
            }
            for original in originals
        )
    return ()


def _fragment_substitution_source_parent_following_provisions_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve child target rows governed by a parent `In the following provisions` substitution."""
    child_text = " ".join((extracted_text or "").split())
    if not child_text or re.search(
        r"\b(?:for|substitut(?:e|ed)|insert(?:ed)?|omit(?:ted)?|repeal(?:ed)?)\b",
        child_text,
        flags=re.I,
    ):
        return None
    if _SOURCE_CHILD_TARGET_ONLY_RE.match(child_text) is None:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        match = _SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_RE.search(candidate_text)
        if match is None:
            match = _SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_REVERSED_RE.search(
                candidate_text
            )
        if match is None:
            if _source_parent_has_local_amendment_instruction(candidate_text):
                return None
            continue
        original = " ".join(match.group("original").split()).strip()
        replacement = " ".join(match.group("replacement").split()).strip()
        if not original or not replacement:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": source_parent_id,
            "rule_id": "uk_effect_source_parent_following_provisions_substitution_text_patch",
        }
    return None


def _fragment_substitution_source_parent_tail_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve target-list child rows governed by a substitution in the parent tail."""
    child_text = " ".join((extracted_text or "").split())
    if not child_text or re.search(
        r"\b(?:for|substitut(?:e|ed)|insert(?:ed)?|omit(?:ted)?|repeal(?:ed)?)\b",
        child_text,
        flags=re.I,
    ):
        return None
    if _SOURCE_CHILD_TARGET_ONLY_RE.match(child_text) is None:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        lead_text = _source_lead_text_before_subordinate_rows(ancestor).strip()
        if not _source_parent_opens_target_list(lead_text):
            continue
        tail_text = _source_tail_text_after_subordinate_rows(ancestor)
        match = _SOURCE_PARENT_TAIL_SUBSTITUTION_RE.search(tail_text)
        if match is None:
            continue
        original = " ".join(match.group("original").split()).strip()
        replacement = " ".join(match.group("replacement").split()).strip()
        if not original or not replacement:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": source_parent_id,
            "rule_id": "uk_effect_source_parent_tail_substitution_text_patch",
        }
    return None


def _fragment_substitution_source_parent_prefix_substitute(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve child rows governed by a parent `Substitute "X"` prefix."""
    child_text = " ".join((extracted_text or "").split())
    child_match = _SOURCE_CHILD_FOR_QUOTED_IN_TARGET_RE.match(child_text)
    if child_match is None or re.search(r"\bsubstitut(?:e|ed)\b", child_text, flags=re.I):
        return None
    original = " ".join(child_match.group("original").split()).strip()
    if not original:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor).strip()
        parent_match = _SOURCE_PARENT_PREFIX_SUBSTITUTE_RE.match(candidate_text)
        if parent_match is None:
            continue
        replacement = " ".join(parent_match.group("replacement").split()).strip()
        if not replacement:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": source_parent_id,
            "rule_id": "uk_effect_source_parent_prefix_substitute_text_patch",
        }
    return None


def _fragment_substitution_source_parent_word_range_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve payload-only replacements governed by a local word-range parent."""
    payload_text = " ".join((extracted_text or "").split()).strip()
    if not payload_text or extracted_el is None or _tag(extracted_el) not in {
        "BlockAmendment",
        "InlineAmendment",
    }:
        return None
    payload_shape = _source_parent_word_range_payload_shape(extracted_el)
    if not payload_shape:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction_text = _instruction_text_before_amendment_container(ancestor)
        if not instruction_text:
            instruction_text = _source_local_instruction_text_for_carried_payload(ancestor)
        instruction_text = " ".join(instruction_text.split()).strip()
        match = _SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RE.search(instruction_text)
        if match is None:
            continue
        start = " ".join(match.group("start").split()).strip()
        end = " ".join(match.group("end").split()).strip()
        if not start or not end:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        return {
            "original": f"TEXT_FROM_{start}_TO_{end}",
            "replacement": payload_text,
            "source_parent_id": source_parent_id,
            "source_parent_instruction": instruction_text,
            "payload_shape": payload_shape,
            "rule_id": _SOURCE_PARENT_WORD_RANGE_SUBSTITUTION_RULE_ID,
        }
    return None


def source_parent_flattened_child_range_replacement(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Return a typed marker for a flattened subsection child-range replace.

    The affecting source is authoritative for this shape: it names the exact
    ``section``/``subsection`` carrier, quotes the old range start, and carries
    a labelled child payload.  The helper does *not* choose a live node or
    mutate text.  Its result is attached to the lowered payload so replay can
    admit the one narrowly-defined recovery only when the corresponding host
    section is present and still has the quoted preimage.
    """
    if extracted_el is None or _tag(extracted_el) not in {
        "BlockAmendment",
        "InlineAmendment",
    }:
        return None
    if not _source_parent_word_range_payload_shape(extracted_el):
        return None
    path = tuple(getattr(target, "path", ()) or ())
    if len(path) < 3:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction_text = _instruction_text_before_amendment_container(ancestor)
        if not instruction_text:
            instruction_text = _source_local_instruction_text_for_carried_payload(ancestor)
        instruction_text = " ".join(instruction_text.split()).strip()
        match = _SOURCE_PARENT_FROM_QUOTED_TO_END_STRUCTURAL_RE.search(instruction_text)
        if match is None:
            continue
        section_label = _clean_num(match.group("section"))
        subsection_label = _clean_num(match.group("subsection"))
        if not section_label or not subsection_label:
            continue
        target_prefix = tuple(
            (str(kind or "").lower(), _clean_num(str(label or "")))
            for kind, label in path[:2]
        )
        if target_prefix != (
            ("section", section_label),
            ("subsection", subsection_label),
        ):
            continue
        start = " ".join(match.group("start").split()).strip()
        if not start:
            continue
        source_parent_id = str(
            ancestor.get("id")
            or next(
                (
                    candidate.get("id")
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id")
                ),
                "",
            )
        )
        return {
            "rule_id": UK_SOURCE_PARENT_FLATTENED_CHILD_RANGE_REPLACEMENT_RULE_ID,
            "source_parent_id": source_parent_id,
            "source_parent_instruction": instruction_text,
            "source_parent_section_label": section_label,
            "source_parent_subsection_label": subsection_label,
            "source_parent_range_start": start,
            "source_parent_range_end": "END",
            "payload_shape": _source_parent_word_range_payload_shape(extracted_el),
        }
    return None


def _fragment_substitution_source_parent_at_end_text_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve payload-only text governed by a local `at the end insert` parent."""
    payload_text = " ".join((extracted_text or "").split()).strip()
    if not payload_text or extracted_el is None or _tag(extracted_el) not in {
        "BlockAmendment",
        "InlineAmendment",
    }:
        return None
    payload_shape = _source_parent_at_end_text_insert_payload_shape(extracted_el)
    if not payload_shape:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        instruction_text = _instruction_text_before_amendment_container(ancestor)
        if not instruction_text:
            instruction_text = _source_local_instruction_text_for_carried_payload(ancestor)
        instruction_text = " ".join(instruction_text.split()).strip()
        if re.search(r"\b(?:table|column|columns?|entry|entries)\b", instruction_text, flags=re.I):
            continue
        if not instruction_text or not _SOURCE_PARENT_AT_END_TEXT_INSERT_RE.search(instruction_text):
            continue
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")), "")
        )
        rule_id = (
            _SOURCE_PARENT_AT_END_QUOTED_LIST_TEXT_INSERT_RULE_ID
            if payload_shape == "quoted_list_item_flattened_text"
            else _SOURCE_PARENT_AT_END_TEXT_INSERT_RULE_ID
        )
        return {
            "original": "TEXT_FROM__TO_END",
            "replacement": payload_text,
            "source_parent_id": source_parent_id,
            "source_parent_instruction": instruction_text,
            "payload_shape": payload_shape,
            "rule_id": rule_id,
        }
    return None
