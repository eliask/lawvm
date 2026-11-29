"""Cross-heading target preprocessing for UK effect lowering."""

from dataclasses import dataclass, replace
import re
from lxml import etree as ET
from typing import Any

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, TextPatchSpec, TextSelector
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import FacetKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.heading_facets import (
    _CROSSHEADING_AND_STRUCTURAL_REPEAL_RULE,
    _CROSSHEADING_AND_STRUCTURAL_REPLACEMENT_SPLIT_RULE,
    _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE,
    _CROSSHEADING_TARGET_REPLACEMENT_RULE,
    _CROSSHEADING_SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_RULE,
    _CROSSHEADING_SOURCE_PARENT_GOVERNING_WORDS_SUBSTITUTION_RULE,
    _CROSSHEADING_SOURCE_PARENT_REFERENCE_SUBSTITUTION_RULE,
    _CROSSHEADING_SOURCE_PARENT_TAIL_SUBSTITUTION_RULE,
    _crossheading_and_structural_repeal_selector,
    _crossheading_before_anchor_replacement_text,
    _crossheading_before_anchor_text_patch_fragment,
    _crossheading_metadata_target_deictic_text_patch_fragment,
    _crossheading_target_replacement_text,
    _heading_facet_after_anchor_insert_fragment,
    _heading_facet_append_fragment,
    _heading_facet_full_replacement_fragment,
    _heading_facet_source_parent_full_replacement_fragment,
    _crossheading_inline_insert_fragment,
    UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE,
    _is_crossheading_ref,
    _is_heading_only_ref,
)
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_rejection
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.source_payload_elaboration import (
    _crossheading_and_structural_replacement_heading_text,
)
from lawvm.uk_legislation.source_context import (
    _source_ancestor_chain,
    _source_parent_map,
    _unique_source_ancestor_chain_by_tag_text,
)
from lawvm.uk_legislation.source_fragment_context import (
    _source_lead_text_before_subordinate_rows,
    _source_tail_text_after_subordinate_rows,
)
from lawvm.uk_legislation.witness_builders import (
    _uk_target_expansion_witness,
    _uk_temporal_group_id,
    _uk_text_rewrite_spec,
)
from lawvm.uk_legislation.witness_sidecars import _uk_lowered_op_provenance_tags
from lawvm.uk_legislation.xml_helpers import _direct_structural_num, _tag, _text_content
from lawvm.uk_legislation.witnesses import (
    UKEffectWitness,
    UKLoweredOperationWitness,
    UKProvisionExtractionWitness,
)

@dataclass(frozen=True)
class UKCrossheadingContext:
    replacement_text: str | None
    replacement_rule_id: str | None
    replacement_observation_rule_id: str | None
    replacement_reason_code: str | None
    replacement_reason: str | None
    text_patch_fragment: dict[str, str] | None
    compound_heading_text: str | None
    group_repeal_selector: dict[str, Any] | None

# The parent list is the semantic owner of the quoted substitution; a CLML
# child row may carry only ``the italic heading before section N``.  Keep the
# outer curly quote as the delimiter so an internal curly apostrophe remains
# part of the typed replacement.  The bounded body and phrase-family
# alternatives prevent a broad ancestor from becoming an implicit source of
# authority.
_CROSSHEADING_SOURCE_PARENT_FOLLOWING_SUBSTITUTION_RE = re.compile(
    r"\bIn\s+(?:the\s+following\s+(?:provisions|enactments)|"
    r"each\s+of\s+the\s+following\s+(?:places|provisions))\b"
    r".{0,1200}?\bfor\s+(?:(?:the\s+)?words?\s+)?"
    r"“(?P<original>[^”]{1,500})”\s+"
    r"(?:there\s+(?:is|are|shall\s+be)\s+substituted|substitute)\s+"
    r"“(?P<replacement>[^”]{1,500})”",
    flags=re.I | re.S,
)


def build_crossheading_context(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
) -> UKCrossheadingContext:
    is_crossheading = _is_crossheading_ref(t_str)
    before_anchor_replacement_text = (
        _crossheading_before_anchor_replacement_text(extracted_text)
        if action == "replace" and is_crossheading
        else None
    )
    target_replacement_text = (
        _crossheading_target_replacement_text(extracted_text)
        if action == "replace" and is_crossheading and before_anchor_replacement_text is None
        else None
    )
    replacement_text = before_anchor_replacement_text or target_replacement_text
    if before_anchor_replacement_text is not None:
        replacement_rule_id = _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE
        replacement_observation_rule_id = "uk_effect_crossheading_before_anchor_replacement_lowered"
        replacement_reason_code = "explicit_crossheading_before_anchor_replacement"
        replacement_reason = (
            "UK cross-heading replacement lowered as a typed heading "
            "facet text patch anchored by the named following provision"
        )
    elif target_replacement_text is not None:
        replacement_rule_id = _CROSSHEADING_TARGET_REPLACEMENT_RULE
        replacement_observation_rule_id = "uk_effect_crossheading_target_replacement_lowered"
        replacement_reason_code = "explicit_crossheading_target_replacement"
        replacement_reason = (
            "UK effect metadata targets a cross-heading and the source "
            "contains a full heading substitution; lowering preserves the "
            "target as a typed heading facet text patch."
        )
    else:
        replacement_rule_id = None
        replacement_observation_rule_id = None
        replacement_reason_code = None
        replacement_reason = None
    text_patch_fragment = (
        _crossheading_before_anchor_text_patch_fragment(extracted_text)
        if action == "replace" and is_crossheading
        else None
    )
    if text_patch_fragment is None and action == "insert" and is_crossheading:
        text_patch_fragment = _crossheading_inline_insert_fragment(extracted_text)
    if text_patch_fragment is None and action == "replace" and is_crossheading:
        text_patch_fragment = _crossheading_metadata_target_deictic_text_patch_fragment(
            extracted_text,
            target,
        )
    if text_patch_fragment is None and action == "replace" and is_crossheading:
        text_patch_fragment = _crossheading_source_parent_following_substitution_text_patch_fragment(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
    if text_patch_fragment is None and action == "replace" and is_crossheading:
        text_patch_fragment = _crossheading_source_parent_reference_text_patch_fragment(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
    if text_patch_fragment is None and action == "replace" and is_crossheading:
        text_patch_fragment = _crossheading_source_parent_governing_words_text_patch_fragment(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
    if text_patch_fragment is None and action == "replace" and is_crossheading:
        text_patch_fragment = _crossheading_source_parent_tail_text_patch_fragment(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
            target=target,
        )
    return UKCrossheadingContext(
        replacement_text=replacement_text,
        replacement_rule_id=replacement_rule_id,
        replacement_observation_rule_id=replacement_observation_rule_id,
        replacement_reason_code=replacement_reason_code,
        replacement_reason=replacement_reason,
        text_patch_fragment=text_patch_fragment,
        compound_heading_text=(
            _crossheading_and_structural_replacement_heading_text(
                affected_ref=t_str,
                extracted_el=extracted_el,
                target=target,
            )
            if action == "replace" and is_crossheading
            else None
        ),
        group_repeal_selector=(
            _crossheading_and_structural_repeal_selector(
                affected_ref=t_str,
                effect_type=effect.effect_type,
                extracted_text=extracted_text,
                target=target,
            )
            if action in {"replace", "repeal"} and is_crossheading
            else None
        ),
    )


def _crossheading_child_text_names_following_paragraph(text: str) -> bool:
    return bool(
        re.search(
            r"\b(?:cross-heading|cross heading|heading)\s+"
            r"(?:before|preceding)\s+(?:paragraph|section|article)\s+"
            r"[0-9A-Za-z]+\b",
            " ".join((text or "").split()),
            flags=re.I,
        )
    )


def _crossheading_source_parent_reference_text_patch_fragment(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve listed cross-heading rows from a parent reference substitution."""
    child_text = " ".join((extracted_text or "").split())
    if not re.search(
        r"\b(?:cross-heading|cross heading|heading)\s+before\s+section\s+[0-9A-Za-z]+\b",
        child_text,
        flags=re.I,
    ):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor in ancestors:
        parent_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not parent_text:
            continue
        match = re.search(
            r"\bfor\s+a\s+reference\s+to\s+the\s+(?P<original>.+?)\s+"
            r"substitute\s+a\s+reference\s+to\s+the\s+(?P<replacement>.+?)\s*[—–-]\s*$",
            parent_text,
            flags=re.I,
        )
        if match is None:
            continue
        original = " ".join(match.group("original").split()).strip()
        replacement = " ".join(match.group("replacement").split()).strip()
        if not original or not replacement:
            return None
        source_parent_id = str(
            ancestor.get("id")
            or next((candidate.get("id") for candidate in ancestors if candidate.get("id")), "")
        )
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": source_parent_id,
            "rule_id": _CROSSHEADING_SOURCE_PARENT_REFERENCE_SUBSTITUTION_RULE,
        }
    return None


def _crossheading_source_parent_following_substitution_text_patch_fragment(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve a heading child from a parent following-places substitution."""
    child_text = " ".join((extracted_text or "").split())
    if not _crossheading_child_text_names_following_paragraph(child_text):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor in ancestors:
        parent_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not parent_text:
            continue
        if "following" not in parent_text.lower() or "substitut" not in parent_text.lower():
            continue
        match = _CROSSHEADING_SOURCE_PARENT_FOLLOWING_SUBSTITUTION_RE.search(parent_text)
        if match is None:
            continue
        original = " ".join(match.group("original").split()).strip()
        replacement = " ".join(match.group("replacement").split()).strip()
        if not original or not replacement:
            return None
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": str(ancestor.get("id") or ""),
            "rule_id": _CROSSHEADING_SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_RULE,
            "source_context": "source_parent_following_provisions_substitution",
        }
    return None


# A governing-words paragraph list is a closed list of whole paragraph labels
# and ``N to M`` ranges joined by commas and "and" ("2, 3 and 7 to 9").  Any
# other material ("5 and 6 of Schedule 3", "4(a)") means the list does not name
# whole paragraphs of this schedule, so no label is a member.
_GOVERNING_WORDS_PARAGRAPH_LIST_SEPARATOR_RE = compile_classifier_regex(
    r" ?, (?:and )?| and ",
    classifier_id="uk_legislation.effect_crossheading_prelude.governing_words_paragraph_list_separator_re",
    enable_prefilter=False,
)
_GOVERNING_WORDS_PARAGRAPH_LABEL_RE = compile_classifier_regex(
    r"[0-9]{1,4}[A-Z]{0,3}",
    flags=re.I,
    classifier_id="uk_legislation.effect_crossheading_prelude.governing_words_paragraph_label_re",
    enable_prefilter=False,
)
_GOVERNING_WORDS_PARAGRAPH_RANGE_RE = compile_classifier_regex(
    r"(?P<start>[0-9]{1,4}) to (?P<end>[0-9]{1,4})",
    classifier_id="uk_legislation.effect_crossheading_prelude.governing_words_paragraph_range_re",
    enable_prefilter=False,
)


def _paragraph_list_mentions_label(refs: str, label: str) -> bool:
    """Return whether ``label`` is a member of a closed paragraph list.

    Membership is exact: a listed label, or a number inside a numeric
    ``N to M`` range.  A list that is not wholly labels and ranges, or that
    holds a range this reader cannot expand, names no member.
    """
    label_norm = " ".join((label or "").split()).strip().casefold()
    refs_norm = " ".join((refs or "").split()).strip()
    if not label_norm or not refs_norm:
        return False
    member = False
    for piece in _GOVERNING_WORDS_PARAGRAPH_LIST_SEPARATOR_RE.split(refs_norm):
        if _GOVERNING_WORDS_PARAGRAPH_LABEL_RE.fullmatch(piece) is not None:
            member = member or piece.casefold() == label_norm
            continue
        numeric_range = _GOVERNING_WORDS_PARAGRAPH_RANGE_RE.fullmatch(piece)
        if numeric_range is None:
            return False
        start = int(numeric_range.group("start"))
        end = int(numeric_range.group("end"))
        if start > end:
            return False
        if label_norm.isdigit() and start <= int(label_norm) <= end:
            member = True
    return member


def _governing_words_substitution_fragment(text: str, paragraph_label: str) -> dict[str, str] | None:
    source_norm = " ".join((text or "").split())
    match = re.search(
        r"\bIn\s+the\s+enactments\s+mentioned\s+in\s+paragraphs?\s+"
        r"(?P<refs>.+?)\s+below,\s+for\s+(?:the\s+)?words?\s+"
        r"[“\"](?P<original>.*?)[”\"]\s+"
        r"wherever\s+they\s+occur,\s+there\s+shall\s+be\s+substituted\s+"
        r"(?:the\s+)?words?\s+[“\"](?P<replacement>.*?)[”\"]",
        source_norm,
        flags=re.I,
    )
    if match is None:
        return None
    if not _paragraph_list_mentions_label(match.group("refs"), paragraph_label):
        return None
    original = " ".join(match.group("original").split()).strip()
    replacement = " ".join(match.group("replacement").split()).strip()
    if not original or not replacement:
        return None
    return {
        "original": original,
        "replacement": replacement,
        "rule_id": _CROSSHEADING_SOURCE_PARENT_GOVERNING_WORDS_SUBSTITUTION_RULE,
        "source_context": "source_parent_governing_words_substitution",
        "source_governed_paragraph_label": paragraph_label,
    }


def _crossheading_source_parent_governing_words_text_patch_fragment(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve listed cross-heading rows governed by an earlier list instruction."""
    if not _crossheading_child_text_names_following_paragraph(extracted_text or ""):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    paragraph = next((ancestor for ancestor in ancestors if _tag(ancestor) == "P1"), None)
    if source_root is None or paragraph is None:
        return None
    paragraph_label = " ".join(_direct_structural_num(paragraph).split()).strip()
    if not paragraph_label:
        return None
    parent = _source_parent_map(source_root).get(paragraph)
    if parent is None:
        return None
    for sibling in parent:
        if sibling is paragraph:
            break
        if _tag(sibling) != "P1":
            continue
        fragment = _governing_words_substitution_fragment(
            _text_content(sibling),
            paragraph_label,
        )
        if fragment is None:
            continue
        fragment["source_parent_id"] = str(sibling.get("id") or "")
        return fragment
    return None


def _crossheading_source_parent_tail_text_patch_fragment(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Resolve listed cross-heading child rows governed by a parent tail substitution."""
    target_label = str(target.path[-1][1] if target.path else "").strip()
    if not target_label:
        return None
    child_text = " ".join((extracted_text or "").split())
    match = re.search(
        r"\bfor\s+[“\"'‘](?P<original>.+?)[”\"'’]\s*,?\s*"
        r"(?:in\s+each\s+place\s+)?(?:it\s+)?occurs\b",
        child_text,
        flags=re.I,
    )
    if match is None:
        return None
    original = " ".join(match.group("original").split()).strip()
    if not original:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor in ancestors:
        lead_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not re.search(
            rf"\b(?:italic\s+)?(?:heading|cross-heading|cross heading)\s+before\s+"
            rf"paragraph\s+{re.escape(target_label)}\b",
            lead_text,
            flags=re.I,
        ):
            continue
        tail_text = _source_tail_text_after_subordinate_rows(ancestor)
        tail_match = re.search(
            r"\bsubstitute\s+[“\"'‘](?P<replacement>.+?)[”\"'’]\s*\.?$",
            tail_text,
            flags=re.I,
        )
        if tail_match is None:
            continue
        replacement = " ".join(tail_match.group("replacement").split()).strip()
        if not replacement:
            return None
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": str(ancestor.get("id") or ""),
            "rule_id": _CROSSHEADING_SOURCE_PARENT_TAIL_SUBSTITUTION_RULE,
            "source_context": "source_parent_tail_substitution",
        }
    return None


def reject_unsupported_crossheading_replace(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    context: UKCrossheadingContext,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    if not (
        action == "replace"
        and _is_crossheading_ref(t_str)
        and context.replacement_text is None
        and context.text_patch_fragment is None
        and context.compound_heading_text is None
        and context.group_repeal_selector is None
    ):
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_crossheading_replace_rejected",
        family="unsupported_target_facet",
        reason_code="crossheading_replace_unsupported",
        reason=(
            "UK cross-heading replacement target lacks an explicit "
            "heading-before-anchor replacement shape"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={"target_ref": t_str},
    )
    return True


def reject_crossheading_source_without_crossheading_target(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    """Block generic text lowering for source text that names a cross-heading facet."""
    if action not in {"replace", "insert"} or _is_crossheading_ref(t_str) or _is_heading_only_ref(t_str):
        return False
    text = " ".join((extracted_text or "").split())
    source_names_crossheading = (
        _crossheading_inline_insert_fragment(text) is not None
        if action == "insert"
        else bool(
            re.search(
                r"\b(?:in\s+the\s+)?(?:cross-heading|cross heading|heading)\s+before\s+"
                r"(?:that\s+)?(?:paragraph|section|article)\b",
                text,
                flags=re.I,
            )
        )
    )
    if not source_names_crossheading:
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_crossheading_source_target_mismatch_rejected",
        family="unsupported_target_facet",
        reason_code="crossheading_source_requires_crossheading_target",
        reason=(
            "UK source text names a cross-heading facet, but effect metadata "
            "does not target a cross-heading; lowering must not apply the "
            "quoted substitution to the host provision body."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={"target_ref": t_str},
    )
    return True


def refine_crossheading_or_heading_facet_target(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    heading_facet_target: bool,
    crossheading_replacement_text: str | None,
    crossheading_replacement_observation_rule_id: str | None,
    crossheading_replacement_reason_code: str | None,
    crossheading_replacement_reason: str | None,
    crossheading_text_patch_fragment: dict[str, str] | None,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    """Attach typed heading facet ownership and emit lowering observations."""
    refined_target = target
    if crossheading_replacement_text is not None:
        refined_target = replace(refined_target, special=FacetKind.HEADING)
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=(
                crossheading_replacement_observation_rule_id
                or "uk_effect_crossheading_before_anchor_replacement_lowered"
            ),
            family="target_facet_lowering",
            reason_code=(
                crossheading_replacement_reason_code
                or "explicit_crossheading_before_anchor_replacement"
            ),
            reason=(
                crossheading_replacement_reason
                or (
                    "UK cross-heading replacement lowered as a typed heading "
                    "facet text patch anchored by the named following provision"
                )
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(refined_target),
                "replacement_text_preview": crossheading_replacement_text[:200],
            },
        )
    if crossheading_text_patch_fragment is not None:
        refined_target = replace(refined_target, special=FacetKind.HEADING)
        fragment_rule_id = str(crossheading_text_patch_fragment.get("rule_id") or "")
        source_parent_rule = fragment_rule_id in {
            _CROSSHEADING_SOURCE_PARENT_FOLLOWING_PROVISIONS_SUBSTITUTION_RULE,
            _CROSSHEADING_SOURCE_PARENT_GOVERNING_WORDS_SUBSTITUTION_RULE,
            _CROSSHEADING_SOURCE_PARENT_REFERENCE_SUBSTITUTION_RULE,
            _CROSSHEADING_SOURCE_PARENT_TAIL_SUBSTITUTION_RULE,
        }
        inline_insert = (
            fragment_rule_id == UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE
        )
        observation_rule_id = (
            fragment_rule_id
            if source_parent_rule or inline_insert
            else "uk_effect_crossheading_before_anchor_text_patch_lowered"
        )
        reason_code = (
            "crossheading_text_patch_resolved_from_source_parent"
            if source_parent_rule
            else "explicit_crossheading_inline_insert_text_patch"
            if inline_insert
            else "explicit_crossheading_before_anchor_text_patch"
        )
        reason = (
            "UK source child row identifies a cross-heading target while its parent "
            "list instruction carries the substitution; lowering combines "
            "those source-local facts instead of mutating the host provision body."
            if source_parent_rule
            else (
                "UK existing cross-heading text insertion lowered as a typed "
                "heading-facet text patch; replay mutates only the heading "
                "carrier."
                if inline_insert
                else "UK cross-heading replacement lowered as a typed heading "
                "facet text patch anchored by the named following provision"
            )
        )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=observation_rule_id,
            family="target_facet_lowering",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(refined_target),
                "source_parent_id": str(crossheading_text_patch_fragment.get("source_parent_id") or ""),
                "source_context": str(crossheading_text_patch_fragment.get("source_context") or ""),
                "source_governed_paragraph_label": str(
                    crossheading_text_patch_fragment.get("source_governed_paragraph_label")
                    or ""
                ),
                "match_text": str(crossheading_text_patch_fragment["original"]),
                "replacement_text_preview": str(
                    crossheading_text_patch_fragment["replacement"]
                )[:200],
            },
        )
    if not heading_facet_target:
        return refined_target

    refined_target = replace(refined_target, special=FacetKind.HEADING)
    heading_append_fragment = _heading_facet_append_fragment(extracted_text)
    heading_after_anchor_insert_fragment = _heading_facet_after_anchor_insert_fragment(
        extracted_text
    )
    heading_full_replacement_fragment = _heading_facet_full_replacement_fragment(
        extracted_text
    )
    heading_effect_type = " ".join(str(effect.effect_type or "").lower().split())
    allow_source_parent_full_replacement = heading_effect_type not in {
        "word substituted",
        "words substituted",
        "word omitted",
        "words omitted",
        "word inserted",
        "words inserted",
    }
    heading_source_parent_full_replacement_fragment = (
        _heading_facet_source_parent_full_replacement_fragment(
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if allow_source_parent_full_replacement
        else None
    )
    if heading_append_fragment is not None:
        heading_observation_rule = "uk_effect_heading_facet_append_lowered"
        heading_reason_code = "explicit_heading_facet_append"
        heading_reason = (
            "UK heading/title/sidenote target lowered as a typed facet "
            "append; replay must mutate only the heading carrier."
        )
    elif heading_after_anchor_insert_fragment is not None:
        heading_observation_rule = "uk_effect_heading_facet_after_anchor_insert_lowered"
        heading_reason_code = "explicit_heading_facet_after_anchor_insert"
        heading_reason = (
            "UK heading/title/sidenote target lowered as a facet text "
            "insertion after an explicit heading anchor; replay must "
            "mutate only the heading carrier."
        )
    elif heading_full_replacement_fragment is not None:
        heading_observation_rule = "uk_effect_heading_facet_full_replacement_lowered"
        heading_reason_code = "explicit_heading_facet_full_replacement"
        heading_reason = (
            "UK heading/title/sidenote target lowered as a full facet "
            "replacement; replay must mutate only the heading carrier."
        )
    elif heading_source_parent_full_replacement_fragment is not None:
        heading_observation_rule = (
            "uk_effect_heading_facet_source_parent_full_replacement_lowered"
        )
        heading_reason_code = "heading_replacement_resolved_from_source_parent"
        heading_reason = (
            "UK source payload carries only inserted body provisions, while "
            "its parent instruction carries the heading/title replacement; "
            "lowering mutates only the heading carrier."
        )
    else:
        heading_observation_rule = "uk_effect_heading_facet_word_patch_lowered"
        heading_reason_code = "explicit_heading_facet_word_patch"
        heading_reason = (
            "UK heading/title/sidenote target lowered as a facet "
            "text patch; replay must mutate only the heading carrier."
        )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=heading_observation_rule,
        family="target_facet_lowering",
        reason_code=heading_reason_code,
        reason=heading_reason,
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "target": legal_address_identity_token(refined_target),
        },
    )
    return refined_target


def append_crossheading_group_repeal_observation(
    *,
    effect: UKEffectRecord,
    crossheading_group_repeal_selector: dict[str, Any],
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_CROSSHEADING_AND_STRUCTURAL_REPEAL_RULE,
        family="target_facet_lowering",
        reason_code="explicit_crossheading_and_structural_repeal",
        reason=(
            "UK source explicitly repeals the named provision and the "
            "heading above it; lowering keeps the provision target and "
            "carries a replay selector that may remove the heading "
            "wrapper only if that wrapper owns exactly the target."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail=dict(crossheading_group_repeal_selector),
    )


def build_crossheading_compound_heading_op(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    replacement_text: str,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalOperation:
    heading_target = replace(target, special=FacetKind.HEADING)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_CROSSHEADING_AND_STRUCTURAL_REPLACEMENT_SPLIT_RULE,
        family="target_facet_lowering",
        reason_code="explicit_crossheading_and_structural_replacement_split",
        reason=(
            "UK source replaces a provision and its cross-heading from a "
            "single titled payload; lowering emits a separate heading "
            "facet patch and leaves the structural payload on the named "
            "provision target."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "structural_target": legal_address_identity_token(target),
            "heading_target": legal_address_identity_token(heading_target),
            "replacement_text_preview": replacement_text[:200],
        },
    )
    fragment_subs_for_heading = [
        {
            "original": "TEXT_ALL",
            "replacement": replacement_text,
            "rule_id": _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE,
        }
    ]
    heading_text_patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="TEXT_ALL", occurrence=0),
        replacement=replacement_text,
    )
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        t_str,
        [t_str],
        original_targets_str=original_targets_str,
    )
    text_rewrite_witness = _uk_text_rewrite_spec(
        fragment_subs=fragment_subs_for_heading,
        text_patch=heading_text_patch,
        op_text_match="TEXT_ALL",
        op_text_replacement=replacement_text,
        op_text_occurrence=0,
    )
    lowered_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_crossheading",
        sequence=sequence,
        action=StructuralAction.TEXT_PATCH,
        target=heading_target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=target_expansion_witness,
        text_rewrite_witness=text_rewrite_witness,
        insertion_anchor_witness=None,
    )
    return LegalOperation(
        op_id=lowered_witness.op_id,
        sequence=lowered_witness.sequence,
        action=lowered_witness.action,
        target=lowered_witness.target,
        payload=None,
        source=lowered_witness.source,
        group_id=_uk_temporal_group_id(effect),
        provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
        text_patch=heading_text_patch,
        witness_rule_id=_CROSSHEADING_AND_STRUCTURAL_REPLACEMENT_SPLIT_RULE,
    )
