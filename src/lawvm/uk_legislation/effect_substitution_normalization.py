"""Substitution-series normalization for UK effect lowering."""

from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import dataclass, replace as dc_replace
from lxml import etree as ET
from typing import Any

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _addr_leaf_kind, _addr_leaf_label
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.source_payload_elaboration import (
    _source_payload_matches_target_leaf,
    _substituted_series_new_sibling_insert_detail,
    _substituted_series_pre_anchor_sibling_insert_detail,
)
from lawvm.uk_legislation.provision_extractor import (
    _instruction_text_before_amendment_container,
)
from lawvm.uk_legislation.target_anchors import (
    UKInsertionAnchorResult,
    _fallback_target_eid,
    _source_after_insertion_anchor,
)
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.core.quirks_disposition import QuirksDisposition

UK_EFFECT_AFTER_ANCHOR_INSERT_PROMOTED_RULE_ID = (
    "uk_effect_after_anchor_insert_promoted"
)

UK_EFFECT_BLOCK_SUBSTITUTION_TAIL_PROMOTED_RULE_ID = (
    "uk_effect_block_substitution_tail_promoted_to_insert_after"
)

UK_EFFECT_SUBSTITUTED_SERIES_NEW_SIBLING_INSERT_RULE_ID = (
    "uk_effect_substituted_series_new_sibling_insert_lowered"
)

UK_EFFECT_SUBSTITUTED_SERIES_PRE_ANCHOR_SIBLING_INSERT_RULE_ID = (
    "uk_effect_substituted_series_pre_anchor_sibling_insert_lowered"
)

UK_EFFECT_SUBSTITUTED_RANGE_EXTRA_PAYLOAD_SIBLING_INSERT_RULE_ID = (
    "uk_effect_substituted_range_extra_payload_sibling_insert_lowered"
)

UK_SUBSTITUTED_SOURCE_OWNED_INSERT_RULE_IDS = frozenset(
    {
        UK_EFFECT_AFTER_ANCHOR_INSERT_PROMOTED_RULE_ID,
        UK_EFFECT_BLOCK_SUBSTITUTION_TAIL_PROMOTED_RULE_ID,
        UK_EFFECT_SUBSTITUTED_SERIES_NEW_SIBLING_INSERT_RULE_ID,
        UK_EFFECT_SUBSTITUTED_SERIES_PRE_ANCHOR_SIBLING_INSERT_RULE_ID,
        UK_EFFECT_SUBSTITUTED_RANGE_EXTRA_PAYLOAD_SIBLING_INSERT_RULE_ID,
    }
)

# Alphanumeric-suffix label: numeric stem followed by one or more letters.
# Examples: 3A, 1B, 6ZA, 1ZA, 11ZF.
_LETTER_SUFFIX_LABEL_RE = compile_classifier_regex(r"^(\d+)([A-Za-z]+)$", classifier_id="uk_legislation.effect_substitution_normalization.letter_suffix_label_re", enable_prefilter=True)


def _letter_suffix_anchor_label(label: str) -> str | None:
    """Return the numeric-stem anchor label for a letter-suffix UK provision label.

    For label '3A' returns '3'; for '6ZA' returns '6'; for '11ZF' returns '11'.
    Returns None for plain numeric labels, pure-alpha labels, or any label that
    does not match the <digits><letters> pattern.

    This is the canonical signal that a provision is a new insert between existing
    numbered siblings, not a replacement of an existing one.
    """
    clean = _clean_num(label or "")
    m = _LETTER_SUFFIX_LABEL_RE.match(clean)
    if m is None:
        return None
    return m.group(1)


def _letter_suffix_anchor_address(target: LegalAddress) -> LegalAddress | None:
    """Return the anchor address (preceding sibling's numeric stem) for a letter-suffix target.

    For target section:19/subsection:3a, returns section:19/subsection:3.
    For target section:1a, returns a single-element address section:1.
    Returns None if the leaf label is not a letter-suffix label.
    """
    if not target.path:
        return None
    leaf_kind, leaf_label = target.path[-1]
    anchor_label = _letter_suffix_anchor_label(leaf_label)
    if not anchor_label:
        return None
    return dc_replace(
        target,
        path=(*target.path[:-1], (leaf_kind, anchor_label)),
        special=None,
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < len(target.path) - 1
        ),
    )


def _explicit_after_anchor_insert_witness(
    *,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    target: LegalAddress,
) -> UKInsertionAnchorResult | None:
    """Return the typed source anchor only for an explicit ``after … insert`` clause.

    A letter-suffix label is not, by itself, authority to change a ``REPLACE``
    action into an ``INSERT``.  In particular, ``For subsection (1A)
    substitute—`` is a substitution instruction even when the payload happens
    to look like a complete new leaf.  The source anchor recognizer already
    distinguishes its scoped ``after … insert`` production from a bare
    ``after …`` mention; use that typed witness here rather than re-deciding
    the action from the target label or payload shape.
    """
    source_text = ""
    if extracted_el is not None:
        source_text = _instruction_text_before_amendment_container(extracted_el)
    if not source_text:
        source_text = str(extracted_text or "")
    anchor = _source_after_insertion_anchor(source_text, target)
    if anchor.source != "extracted_source_insert_scoped_after_clause" or not anchor.eid:
        return None
    return anchor


def _block_substitution_tail_insert_detail(
    *,
    original_target_refs: list[str],
    target_index: int,
    target: LegalAddress,
    content_ir: dict[str, Any] | None,
    source_payload_actual_el: ET._Element | None,
) -> dict[str, Any] | None:
    """Return promotion detail when this op is a block-substitution letter-suffix tail.

    Pattern B: an effect whose affected_provisions is a range like
    's. 25(4)-(4B)' decomposes into ops _0/_1/_2 targeting the numeric stem and its
    letter-suffix variants.  Op _0 is a legitimate Replace on the existing numeric
    stem (e.g. subsection:4).  Ops _1..._n target letter-suffix variants (4a, 4b)
    that do not yet exist; emitting them as Replace forces replay-time recovery
    (uk_replay_replace_materialized_as_insert_for_missing_leaf).  The correct
    lowering is InsertAfter(anchor=<previous target in group>).

    Guards:
    1. source_payload_actual_el is non-None (real XML, not synthesised)
    2. target_index > 0 and group has >= 2 members
    3. _source_payload_matches_target_leaf holds for this tail op
    4. Current leaf label is a letter-suffix (digits + letters, e.g. 4a)
    5. Group stem (index 0) has the plain numeric stem (e.g. 4) as its leaf label
    6. Parent paths are consistent across the group
    """
    if source_payload_actual_el is None:
        return None
    if target_index <= 0 or len(original_target_refs) < 2:
        return None
    if not _source_payload_matches_target_leaf(content_ir, target):
        return None
    # Current leaf must have a letter-suffix label (digits followed by letters).
    leaf_label = _clean_num(_addr_leaf_label(target) or "")
    stem = _letter_suffix_anchor_label(leaf_label)
    if stem is None:
        return None
    # Group's index-0 target must have the plain numeric stem as its leaf label.
    try:
        stem_target = _parse_affected_target(original_target_refs[0])
    except ValueError:
        return None
    stem_leaf_label = _clean_num(_addr_leaf_label(stem_target) or "")
    if stem_leaf_label != stem:
        return None
    # Parent path of stem target must match current target's parent path.
    if tuple(stem_target.path[:-1]) != tuple(target.path[:-1]):
        return None
    # Previous target in group is the anchor for InsertAfter.
    try:
        prev_target = _parse_affected_target(original_target_refs[target_index - 1])
    except ValueError:
        return None
    if tuple(prev_target.path[:-1]) != tuple(target.path[:-1]):
        return None
    anchor_eid = _fallback_target_eid(prev_target)
    leaf_kind = _addr_leaf_kind(target) or ""
    payload_label = str(content_ir.get("label") or "") if content_ir else ""
    payload_kind = str(content_ir.get("kind") or "") if content_ir else ""
    return {
        "stem_ref": original_target_refs[0],
        "stem_leaf_label": stem_leaf_label,
        "target_ref": original_target_refs[target_index],
        "target": legal_address_identity_token(target),
        "target_index": str(target_index),
        "prev_ref": original_target_refs[target_index - 1],
        "leaf_kind": leaf_kind,
        "leaf_label": leaf_label,
        "payload_kind": payload_kind,
        "payload_label": payload_label,
        "anchor_eid": anchor_eid,
        "strict_disposition": "apply",
        "quirks_disposition": QuirksDisposition.APPLY,
    }


@dataclass(frozen=True)
class UKSubstitutedPayloadInsertNormalization:
    curr_action: str
    anchor_preceding_eid: str | None = None
    anchor_preceding_eid_source: str = "effect_comments_after_clause"
    witness_rule_id: str | None = None


def lower_substituted_payload_insert_normalization(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    original_target_refs: list[str],
    target_index: int,
    target_ref: str,
    target: LegalAddress,
    content_ir: dict[str, Any] | None,
    source_replaced_sibling_count: int | None,
    source_payload_actual_el: ET._Element | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKSubstitutedPayloadInsertNormalization:
    substituted_series_insert_detail = _substituted_series_new_sibling_insert_detail(
        effect_type=effect.effect_type,
        original_target_refs=original_target_refs,
        target_index=target_index,
        target_ref=target_ref,
        target=target,
        content_ir=content_ir,
    )
    if substituted_series_insert_detail is not None:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_EFFECT_SUBSTITUTED_SERIES_NEW_SIBLING_INSERT_RULE_ID,
            family="lowering_normalization",
            reason_code="substituted_for_single_old_target_with_new_sibling_payload",
            reason=(
                "UK substituted-for row names one replaced target but the "
                "source-backed replacement series contains an additional "
                "sibling payload; lowering preserves the first target as "
                "replace and lowers later source-owned siblings as inserts"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail=substituted_series_insert_detail,
        )
        return UKSubstitutedPayloadInsertNormalization(
            curr_action="insert",
            witness_rule_id=UK_EFFECT_SUBSTITUTED_SERIES_NEW_SIBLING_INSERT_RULE_ID,
        )

    substituted_series_pre_anchor_insert_detail = _substituted_series_pre_anchor_sibling_insert_detail(
        effect_type=effect.effect_type,
        original_target_refs=original_target_refs,
        target_index=target_index,
        target_ref=target_ref,
        target=target,
        content_ir=content_ir,
    )
    if substituted_series_pre_anchor_insert_detail is not None:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_EFFECT_SUBSTITUTED_SERIES_PRE_ANCHOR_SIBLING_INSERT_RULE_ID,
            family="lowering_normalization",
            reason_code="substituted_for_single_old_target_with_pre_anchor_sibling_payload",
            reason=(
                "UK substituted-for row names one replaced target but the "
                "source-backed replacement series contains an additional "
                "sibling payload before that anchor; lowering preserves the "
                "named anchor as replace and lowers earlier source-owned "
                "siblings as inserts."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail=substituted_series_pre_anchor_insert_detail,
        )
        return UKSubstitutedPayloadInsertNormalization(
            curr_action="insert",
            witness_rule_id=UK_EFFECT_SUBSTITUTED_SERIES_PRE_ANCHOR_SIBLING_INSERT_RULE_ID,
        )

    if (
        source_replaced_sibling_count is not None
        and target_index >= source_replaced_sibling_count
        and _source_payload_matches_target_leaf(content_ir, target)
    ):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_EFFECT_SUBSTITUTED_RANGE_EXTRA_PAYLOAD_SIBLING_INSERT_RULE_ID,
            family="lowering_normalization",
            reason_code="source_substitution_payload_contains_extra_sibling",
            reason=(
                "UK source substitutes a bounded sibling range but the "
                "BlockAmendment contains additional source-owned sibling "
                "payloads beyond the replaced range; lowering keeps the "
                "range members as replacements and lowers the extra "
                "siblings as inserts."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "replaced_sibling_count": source_replaced_sibling_count,
                "source_payload_kind": str(content_ir.get("kind") or "") if content_ir else "",
                "source_payload_label": str(content_ir.get("label") or "") if content_ir else "",
            },
        )
        return UKSubstitutedPayloadInsertNormalization(
            curr_action="insert",
            witness_rule_id=UK_EFFECT_SUBSTITUTED_RANGE_EXTRA_PAYLOAD_SIBLING_INSERT_RULE_ID,
        )

    # --- Pattern B: block-substitution group letter-suffix tail promotion ---
    # When an effect decomposes into a multi-target group (e.g. s.25(4)-(4B) →
    # ops _0/_1/_2) the tail ops target letter-suffix labels (4a, 4b) that don't
    # yet exist.  Detect by: (a) group membership (target_index > 0, group[0] is
    # the plain numeric stem), (b) current leaf is a letter-suffix of that stem,
    # (c) payload matches target leaf.  Anchor: the immediately preceding target
    # in the group, enabling correct InsertAfter chaining (4a after 4, 4b after 4a).
    if curr_action == "replace":
        block_sub_tail_detail = _block_substitution_tail_insert_detail(
            original_target_refs=original_target_refs,
            target_index=target_index,
            target=target,
            content_ir=content_ir,
            source_payload_actual_el=source_payload_actual_el,
        )
        if block_sub_tail_detail is not None:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EFFECT_BLOCK_SUBSTITUTION_TAIL_PROMOTED_RULE_ID,
                family="targeted_after_anchor_insert",
                reason_code="block_substitution_letter_suffix_tail_promoted_to_insert",
                reason=(
                    "UK block-substitution group decomposes into a numeric-stem "
                    "Replace op and one or more letter-suffix tail ops (e.g. 4a, 4b "
                    "after 4).  The tail targets do not yet exist in the materialized "
                    "state; lowering promotes each tail from Replace to InsertAfter "
                    "with the preceding sibling in the group as anchor, replacing "
                    "replay-time uk_replay_replace_materialized_as_insert_for_missing_leaf "
                    "recovery with deterministic lowering."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail=block_sub_tail_detail,
            )
            anchor_eid = str(block_sub_tail_detail["anchor_eid"])
            return UKSubstitutedPayloadInsertNormalization(
                curr_action="insert",
                anchor_preceding_eid=anchor_eid,
                anchor_preceding_eid_source=UK_EFFECT_BLOCK_SUBSTITUTION_TAIL_PROMOTED_RULE_ID,
                witness_rule_id=UK_EFFECT_BLOCK_SUBSTITUTION_TAIL_PROMOTED_RULE_ID,
            )

    # --- Explicit after-anchor insert promotion ---
    # A letter-suffix target and a matching structural payload are useful
    # corroborating evidence, but they do not authorize changing the source
    # action family. Only the source-language ``after … insert`` production
    # may promote REPLACE to INSERT. A literal ``For subsection (1A)
    # substitute—`` remains a typed REPLACE and is allowed to reach replay's
    # normal missing-target failure/manual frontier.
    if (
        curr_action == "replace"
        and source_payload_actual_el is not None
        and _source_payload_matches_target_leaf(content_ir, target)
    ):
        source_anchor = _explicit_after_anchor_insert_witness(
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            target=target,
        )
        anchor_addr = _letter_suffix_anchor_address(target)
        expected_anchor_eid = (
            _fallback_target_eid(anchor_addr) if anchor_addr is not None else None
        )
        if (
            source_anchor is not None
            and anchor_addr is not None
            and source_anchor.eid == expected_anchor_eid
        ):
            anchor_eid = source_anchor.eid
            leaf_kind = _addr_leaf_kind(target) or ""
            leaf_label = _addr_leaf_label(target) or ""
            payload_label = str(content_ir.get("label") or "") if content_ir else ""
            payload_kind = str(content_ir.get("kind") or "") if content_ir else ""
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EFFECT_AFTER_ANCHOR_INSERT_PROMOTED_RULE_ID,
                family="targeted_after_anchor_insert",
                reason_code="replace_for_letter_suffix_new_leaf_promoted_to_insert",
                reason=(
                    "UK effect targets a provision with a letter-suffix label "
                    "(e.g. 3A, 1B, 6ZA) whose payload matches the target leaf "
                    "exactly; such labels are definitionally new provisions "
                    "inserted between existing numbered siblings. Lowering "
                    "promotes from Replace to Insert with the numeric-stem "
                    "sibling as anchor instead of relying on replay-time "
                    "uk_replay_replace_materialized_as_insert_for_missing_leaf "
                    "recovery."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "leaf_kind": leaf_kind,
                    "leaf_label": leaf_label,
                    "payload_kind": payload_kind,
                    "payload_label": payload_label,
                    "anchor_address": legal_address_identity_token(anchor_addr),
                    "anchor_eid": anchor_eid,
                    "anchor_source": source_anchor.source,
                    "strict_disposition": "apply",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return UKSubstitutedPayloadInsertNormalization(
                curr_action="insert",
                anchor_preceding_eid=anchor_eid,
                anchor_preceding_eid_source=UK_EFFECT_AFTER_ANCHOR_INSERT_PROMOTED_RULE_ID,
                witness_rule_id=UK_EFFECT_AFTER_ANCHOR_INSERT_PROMOTED_RULE_ID,
            )

    return UKSubstitutedPayloadInsertNormalization(curr_action=curr_action)
