"""Target-list preprocessing for UK effect lowering."""

from dataclasses import dataclass, replace
import re
from lxml import etree as ET
from typing import Any

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.semantic_types import FacetKind
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
    TARGET_RECOVERED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.uk_legislation.addressing import (
    _addr_container,
    _addr_field,
    _addr_leaf_kind,
    _addr_leaf_label,
)
from lawvm.uk_legislation.canonicalize import canonicalize_uk_address
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.heading_facets import (
    _expand_heading_facet_section_range_ref,
    _crossheading_inline_insert_fragment,
    _is_crossheading_only_ref,
    _is_heading_facet_word_patch_supported,
    _is_heading_only_ref,
    _source_explicit_heading_facet_word_patch_supported,
    _is_direct_section_paragraph_ref,
    _is_schedule_part_abbreviation_ref,
    _is_schedule_note_ref,
    _mixed_heading_structural_insert_ref,
)
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.source_context import _first_amendment_container
from lawvm.uk_legislation.source_payload_helpers import (
    UK_NONADDRESSABLE_SCHEDULE_PART_INSERT_TARGET_RULE_ID as _UK_NONADDRESSABLE_SCHEDULE_PART_INSERT_TARGET_RULE_ID,
    _flat_p1para_schedule_paragraph_insert_payload,
)
from lawvm.uk_legislation.schedule_list_selectors import _uk_numbered_schedule_entry_repeal_target
from lawvm.uk_legislation.source_text_reclassifications import (
    _external_act_target_from_source_text,
    _partial_whole_act_repeal_exceptions,
)
from lawvm.uk_legislation.source_payload_elaboration import _expand_sibling_targets_from_extracted
from lawvm.uk_legislation.substitution_metadata import (
    UKSourceLabelChangingSubstitution,
    _expand_child_at_end_insert_targets_from_text,
    _expand_child_beginning_insert_targets_from_text,
    _expand_sibling_targets_from_text,
    _source_text_schedule_paragraph_target_override,
)
from lawvm.uk_legislation.target_anchors import _fallback_target_eid
from lawvm.uk_legislation.target_parser import (
    _parse_affected_target,
    _parse_schedule_group_note_target,
    _schedule_part_context_removed_target,
)
from lawvm.uk_legislation.whole_act_text_patch import (
    UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
    explicit_unqualified_whole_act_repeal,
    explicit_whole_act_repeal_sentence,
    simple_whole_act_all_occurrences_substitution,
)
from lawvm.uk_legislation.xml_helpers import _tag
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.uk_legislation.strict_profile import active_uk_strict_profile

_UK_ENACTED_SCHEDULE_TABLE_ROW_PART_TARGET_RULE_ID = (
    "uk_effect_enacted_schedule_table_row_part_target_refined"
)
_UK_SOURCE_TEXT_SCHEDULE_PARAGRAPH_TARGET_OVERRIDE_RULE_ID = (
    "uk_effect_source_text_schedule_paragraph_target_overrides_metadata"
)
_UK_NUMBERED_SCHEDULE_ENTRY_REPEAL_TARGET_REFINED_RULE_ID = (
    "uk_effect_numbered_schedule_entry_repeal_target_refined"
)
_UK_EFFECT_SOURCE_CHILD_AT_END_INSERT_TARGET_RULE_ID = (
    "uk_effect_source_child_at_end_insert_target_expanded"
)


@dataclass(frozen=True)
class UKTargetPrelude:
    targets_str: list[str]
    # Canonical target carriers produced at the same waist as ``targets_str``.
    # Later lowering may use the strings as bounded source/display witnesses,
    # but must not re-derive compartment or duplicate-occurrence identity from
    # them after this typed target waist has been crossed.
    typed_targets: tuple[LegalAddress, ...]
    mixed_heading_source_ref_by_target: dict[str, str]


@dataclass(frozen=True)
class UKPerTargetContext:
    heading_facet_target: bool
    target: LegalAddress
    payload_match_target: LegalAddress
    label_changing_substitution: UKSourceLabelChangingSubstitution | None
    target_replacement_leaf_override: str | None
    target_replacement_leaf_kind: str | None


def append_heading_facet_range_expansion_observation(
    *,
    effect: UKEffectRecord,
    raw_affected_provisions: str,
    targets_str: list[str],
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    heading_facet_range_targets = _expand_heading_facet_section_range_ref(
        raw_affected_provisions
    )
    if not heading_facet_range_targets or targets_str != heading_facet_range_targets:
        return
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_heading_facet_range_expanded",
        family="target_shape_normalization",
        reason_code="explicit_section_heading_facet_range_expanded",
        reason=(
            "UK effect metadata names an explicit range of section titles/headings; "
            "lowering expands that range into one typed heading facet target per section."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "original_target_ref": raw_affected_provisions,
            "expanded_targets": list(heading_facet_range_targets),
        },
    )


def append_added_type_source_structuralized_observation(
    *,
    effect: UKEffectRecord,
    effect_type: str,
    action: str,
    targets_str: list[str],
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    if effect_type != "added" or action != "insert" or extracted_el is None:
        return
    amendment_container = _first_amendment_container(extracted_el)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_added_type_source_structuralized",
        family="effect_feed_normalization",
        reason_code="nonstructural_added_type_has_source_structural_insert",
        reason=(
            "UK effect feed classified the row as 'added', but the exact "
            "affecting source provision resolves and contains a source-owned "
            "insert payload for the affected target; lowering admits the row "
            "as a structural insert without treating all 'added' rows as "
            "structural by metadata alone."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_refs": list(targets_str),
            "source_container": _tag(amendment_container)
            if amendment_container is not None
            else _tag(extracted_el),
        },
    )


def expand_single_target_prelude(
    *,
    effect: UKEffectRecord,
    action: str,
    targets_str: list[str],
    original_targets_str: list[str],
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTargetPrelude:
    targets = list(targets_str)
    mixed_heading_source_ref_by_target: dict[str, str] = {}
    if len(targets) != 1:
        typed_targets: tuple[LegalAddress, ...] = ()
        try:
            typed_targets = tuple(
                canonicalize_uk_address(_parse_affected_target(target_ref))
                for target_ref in targets
            )
        except ValueError:
            typed_targets = ()
        return UKTargetPrelude(
            targets_str=targets,
            typed_targets=typed_targets,
            mixed_heading_source_ref_by_target=mixed_heading_source_ref_by_target,
        )

    mixed_heading_structural_ref = _mixed_heading_structural_insert_ref(
        targets[0],
        action=action,
    )
    expansion_source_el = extracted_el
    expansion_ref = targets[0]
    if mixed_heading_structural_ref:
        expansion_ref = mixed_heading_structural_ref
        amendment_container = _first_amendment_container(extracted_el)
        expansion_source_el = amendment_container if amendment_container is not None else extracted_el
    else:
        amendment_container = _first_amendment_container(extracted_el)
        if amendment_container is not None:
            expansion_source_el = amendment_container

    child_end_insert_targets = _expand_child_at_end_insert_targets_from_text(
        expansion_ref,
        extracted_text,
    )
    child_beginning_insert_targets = _expand_child_beginning_insert_targets_from_text(
        expansion_ref,
        extracted_text,
    )
    expanded_targets = child_end_insert_targets or child_beginning_insert_targets
    if not expanded_targets:
        expanded_targets = _expand_sibling_targets_from_extracted(expansion_ref, expansion_source_el)
    if not expanded_targets:
        expanded_targets = _expand_sibling_targets_from_text(expansion_ref, extracted_text)
    if expanded_targets:
        targets = expanded_targets
        if mixed_heading_structural_ref:
            mixed_heading_source_ref_by_target = {
                target_ref: original_targets_str[0] for target_ref in expanded_targets
            }
        elif child_end_insert_targets:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EFFECT_SOURCE_CHILD_AT_END_INSERT_TARGET_RULE_ID,
                family="target_shape_normalization",
                reason_code="source_child_at_end_insert_target_expanded",
                reason=(
                    "UK effect metadata names the containing provision while "
                    "the source text explicitly inserts words at the end of "
                    "one named child provision; lowering expands the target "
                    "to that source-owned child instead of appending to the "
                    "parent text."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "original_target_ref": original_targets_str[0],
                    "expanded_targets": list(expanded_targets),
                },
            )
        elif child_beginning_insert_targets:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_effect_source_child_beginning_insert_targets_expanded",
                family="target_shape_normalization",
                reason_code="source_child_beginning_insert_targets_expanded",
                reason=(
                    "UK effect metadata names the parent provision while the "
                    "source text explicitly inserts words at the beginning of "
                    "multiple named child provisions; lowering expands the "
                    "target list to those child labels instead of applying a "
                    "parent TEXT_BEGINNING patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "original_target_ref": original_targets_str[0],
                    "expanded_targets": list(expanded_targets),
                },
            )
        else:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_effect_source_payload_sibling_range_expanded",
                family="target_shape_normalization",
                reason_code="source_payload_children_expand_compressed_sibling_range",
                reason=(
                    "UK effect metadata compressed a sibling target range, "
                    "while the extracted BlockAmendment contains one direct "
                    "payload child for each sibling; lowering expands the "
                    "targets to those source-owned children."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "original_target_ref": original_targets_str[0],
                    "expanded_targets": list(expanded_targets),
                    "source_container": _tag(expansion_source_el) if expansion_source_el is not None else "",
                },
            )
    elif mixed_heading_structural_ref and (
        len(re.findall(r"\([0-9A-Z]+\)", mixed_heading_structural_ref, re.I)) == 1
        or (
            "(" not in mixed_heading_structural_ref
            and re.search(
                r"\b(?:s\.?|section|para\.?|paragraph)\s+\d+[A-Z]?\b",
                mixed_heading_structural_ref,
                re.I,
            )
        )
    ):
        targets = [mixed_heading_structural_ref]
        mixed_heading_source_ref_by_target = {
            mixed_heading_structural_ref: original_targets_str[0],
        }

    if mixed_heading_structural_ref and mixed_heading_source_ref_by_target:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_mixed_heading_structural_insert_target_normalized",
            family="target_shape_normalization",
            reason_code="mixed_heading_structural_insert_target_split",
            reason=(
                "UK effect target combines inserted structural provisions "
                "with a heading facet; lowering removes the heading suffix "
                "only for source-owned structural insert targets and keeps "
                "the heading facet unresolved."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "original_target_ref": original_targets_str[0],
                "structural_targets": list(targets),
                "heading_facet_status": "unresolved",
            },
        )

    typed_targets: tuple[LegalAddress, ...] = ()
    try:
        typed_targets = tuple(
            canonicalize_uk_address(_parse_affected_target(target_ref))
            for target_ref in targets
        )
    except ValueError:
        # The canonical target parser owns malformed-reference diagnostics in
        # the per-target lowering lane.  Do not create a partial positional
        # carrier list that could pair one valid address with the wrong source
        # reference; callers that require this carrier must fail closed.
        typed_targets = ()

    return UKTargetPrelude(
        targets_str=targets,
        typed_targets=typed_targets,
        mixed_heading_source_ref_by_target=mixed_heading_source_ref_by_target,
    )


def reject_unsupported_target_facet(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target_candidate_count: int,
    structured_crossheading_op_built: bool,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    _uk_strict_profile = active_uk_strict_profile()
    if action == "insert" and _is_crossheading_only_ref(t_str):
        # The effect target names a cross-heading facet (e.g. "s. 221
        # cross-heading", "insert the heading before that section"). The only
        # sound structural lowering is the standalone crossheading payload
        # extracted from a source Pblock (handled by build_crossheading_insert_ops
        # before this per-target loop runs). When that structured op was built,
        # the cross-heading is already owned and this per-target iteration must
        # not also coerce the heading instruction into a body provision insert.
        # When it was NOT built (the source carries only inline heading text with
        # no Pblock carrier), the source does not license a structural op: keep
        # it as typed residue instead of inserting an instruction-text paragraph
        # at a mis-resolved body location, which corrupts the tree.
        if structured_crossheading_op_built:
            return True
        if _crossheading_inline_insert_fragment(extracted_text) is not None:
            # The source explicitly names an existing heading and supplies a
            # bounded beginning/end text selector.  It is a typed heading-facet
            # patch, not a structural cross-heading wrapper insert; the later
            # crossheading context/refinement owns the target facet.
            return False
        if (
            _uk_strict_profile is not None
            and _uk_strict_profile.allows_uk_crossheading_insert
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_strict_profile_lifted_crossheading_insert",
                family="unsupported_target_facet",
                reason_code="strict_profile_authorized_crossheading_insert",
                reason=(
                    "Strict profile loaded with allows_uk_crossheading_insert="
                    "True; the cross-heading insert without a standalone Pblock "
                    "payload is explicitly authorized — the instruction-text "
                    "paragraph WILL be coerced at a potentially mis-resolved body "
                    "location. Tree-corruption risk accepted."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "strict_profile_name": _uk_strict_profile.core_profile.name,
                    "target_ref": t_str,
                    "lifted_rejection_rule_id": "uk_effect_crossheading_insert_rejected",
                    "strict_disposition": "proceed",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return False
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_crossheading_insert_rejected",
            family="unsupported_target_facet",
            reason_code="crossheading_insert_no_structured_payload",
            reason=(
                "UK effect inserts a cross-heading facet but the source carries "
                "no standalone cross-heading payload (Pblock with a Title); "
                "lowering cannot coerce the heading instruction into a body "
                "provision insert without corrupting structure"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"target_ref": t_str, "target_candidate_count": target_candidate_count},
        )
        return True

    if _is_schedule_note_ref(t_str):
        modeled_target = _parse_schedule_group_note_target(t_str)
        detail: dict[str, Any] = {
            "target_ref": t_str,
            "target_candidate_count": target_candidate_count,
            "schedule_note_target_model_status": (
                "modeled_group_note_non_executable"
                if modeled_target is not None
                else "unmodeled_note_surface"
            ),
        }
        if modeled_target is not None:
            detail["modeled_target"] = legal_address_identity_token(modeled_target)
        if (
            _uk_strict_profile is not None
            and _uk_strict_profile.allows_uk_schedule_note_target
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_strict_profile_lifted_schedule_note_target",
                family="unsupported_target_facet",
                reason_code="strict_profile_authorized_schedule_note_target",
                reason=(
                    "Strict profile loaded with allows_uk_schedule_note_target="
                    "True; the schedule-note target is explicitly allowed to "
                    "proceed — lowering will attempt to coerce the note into "
                    "paragraph/subparagraph structure."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "strict_profile_name": _uk_strict_profile.core_profile.name,
                    **detail,
                    "lifted_rejection_rule_id": "uk_effect_schedule_note_target_rejected",
                    "strict_disposition": "proceed",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return False
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_schedule_note_target_rejected",
            family="unsupported_target_facet",
            reason_code="schedule_note_target_unsupported",
            reason=(
                "UK effect target names a schedule note; lowering must "
                "not coerce that note into paragraph/subparagraph structure."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail=detail,
        )
        return True

    if _is_heading_only_ref(t_str) and not _is_heading_facet_word_patch_supported(
        effect.effect_type,
        extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    ):
        if (
            _uk_strict_profile is not None
            and _uk_strict_profile.allows_uk_heading_only_facet
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_strict_profile_lifted_heading_only_facet",
                family="unsupported_target_facet",
                reason_code="strict_profile_authorized_heading_only_facet",
                reason=(
                    "Strict profile loaded with allows_uk_heading_only_facet="
                    "True; the heading-only facet is explicitly allowed to "
                    "proceed — lowering will attempt to mutate the host "
                    "provision body unsafely."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "strict_profile_name": _uk_strict_profile.core_profile.name,
                    "target_ref": t_str,
                    "lifted_rejection_rule_id": "uk_effect_heading_only_ref_rejected",
                    "strict_disposition": "proceed",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return False
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_heading_only_ref_rejected",
            family="unsupported_target_facet",
            reason_code="heading_only_ref_unsupported",
            reason=(
                "UK effect target names only a heading or sidenote facet; "
                "lowering cannot safely mutate the host provision body"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"target_ref": t_str, "target_candidate_count": target_candidate_count},
        )
        return True

    return False


def reject_schedule_entry_missing_source(
    *,
    effect: UKEffectRecord,
    effect_type: str,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    if not (
        extracted_el is None
        and effect_type in {"entry inserted", "entry repealed", "entry omitted"}
    ):
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_schedule_entry_missing_source_rejected",
        family="source_schedule_list_entry_elaboration",
        reason_code="entry_effect_requires_source_text",
        reason=(
            "UK schedule-entry effect row requires affecting source text; "
            "metadata alone does not identify the entry payload or entry "
            "anchor safely enough for replay."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "target": legal_address_identity_token(target),
            "action": action,
        },
    )
    return True


def reject_structural_pseudo_definition_target(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    """Reject metadata pseudo-definition paths until a definition-entry compiler owns them."""
    if action not in {"insert", "replace"}:
        return False
    if not any(str(label).strip().lower() in {"defn", "defns"} for _kind, label in target.path):
        return False
    _uk_sp = active_uk_strict_profile()
    if (
        _uk_sp is not None
        and _uk_sp.allows_uk_definition_pseudo_target
    ):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_strict_profile_lifted_definition_pseudo_target",
            family="definition_entry_elaboration",
            reason_code="strict_profile_authorized_definition_pseudo_target",
            reason=(
                "Strict profile loaded with "
                "allows_uk_definition_pseudo_target=True; the pseudo-"
                "definition target is explicitly allowed to proceed — the "
                "metadata-path definition entry will be replayed without "
                "a definition-entry compiler."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "strict_profile_name": _uk_sp.core_profile.name,
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "action": action,
                "lifted_rejection_rule_id": (
                    "uk_effect_structural_pseudo_definition_target_rejected"
                ),
                "strict_disposition": "proceed",
                "quirks_disposition": QuirksDisposition.APPLY,
            },
        )
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_structural_pseudo_definition_target_rejected",
        family="definition_entry_elaboration",
        reason_code="metadata_definition_pseudo_target_requires_definition_entry_compiler",
        reason=(
            "UK effect metadata encodes a definition entry as a pseudo structural "
            "target path. Lowering must not replay that pseudo path as ordinary "
            "item/subparagraph structure; a definition-entry compiler must prove "
            "the entry carrier, insertion/replacement semantics, and placement."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "target": legal_address_identity_token(target),
            "action": action,
        },
    )
    return True


def reject_external_or_partial_whole_act_scope(
    *,
    effect: UKEffectRecord,
    action: str,
    effect_type: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    effect_type_norm = " ".join(str(effect_type or "").lower().split())
    external_act_target = (
        _external_act_target_from_source_text(extracted_text)
        if str(target.special or "") == "whole_act"
        else ""
    )
    if external_act_target:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_external_act_target_rejected",
            family="target_resolution_recovery",
            reason_code="external_act_target_in_source_text",
            reason=(
                "UK effect metadata points at the current Act, but the "
                "affecting source text names a different Act as the target"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "source_named_target": external_act_target,
            },
        )
        return True

    if (
        str(target.special or "") == "whole_act"
        and effect_type_norm == "repealed"
        and effect.affecting_is_devolved
        and effect.affected_has_uk_wide_extent_class
    ):
        # A devolved legislature/executive cannot repeal the whole UK extent of a
        # UK-wide enactment; a "repealed" effect it authors against the *whole* of
        # such an Act can only repeal it *as it extends to* the devolved territory.
        # Lowering a UK-wide whole-Act REPEAL from that authority silently deletes
        # the surviving (e.g. England-&-Wales) text the current consolidation
        # retains (over-application, §2.1). Any genuinely complete repeal is
        # carried by a separate UK-wide effect row, so blocking this devolved row
        # never loses a truly-spent Act.
        #
        # STRICT-PROFILE GATE (Tier C PR2, site 2):
        # When the active strict-profile explicitly allows
        # ``allows_uk_devolved_extent_repeal=True``, the default-blocking
        # shape is CONDITIONALLY LIFTED — the strict-profile explicitly
        # authorizes the devolved whole-Act repeal to proceed as a UK-wide
        # deletion. This is the MOST DANGEROUS strict-profile lift in the
        # suite because it directly risks §0-forbidden over-repeal
        # (destroying surviving England-and-Wales text). The lift IS
        # AUDITED: a non-blocking observation records the authorization so
        # the §0 evidence ledger remains readable.
        uk_strict_profile = active_uk_strict_profile()
        if (
            uk_strict_profile is not None
            and uk_strict_profile.allows_uk_devolved_extent_repeal
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_strict_profile_lifted_devolved_extent_repeal",
                family="unsupported_target_scope",
                reason_code="strict_profile_authorized_devolved_whole_act_repeal",
                reason=(
                    "§0 WARNING: Strict profile loaded with "
                    "allows_uk_devolved_extent_repeal=True; the devolved "
                    "whole-Act repeal is explicitly authorized to proceed as "
                    "a UK-wide deletion — this RISKS OVER-REPEAL (destroying "
                    "surviving England-and-Wales text). The authorization is "
                    "audited so the §0 evidence ledger records WHO authorized "
                    "the destructive deletion + why."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "strict_profile_name": uk_strict_profile.core_profile.name,
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "effect_type": effect_type,
                    "action": action,
                    "affecting_act_id": effect.affecting_act_id,
                    "affecting_class": effect.affecting_class,
                    "affected_class": effect.affected_class,
                    "lifted_rejection_rule_id": (
                        "uk_effect_devolved_whole_act_repeal_extent_limited_rejected"
                    ),
                    "strict_disposition": "proceed",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return False  # Lift the block — let the repeal proceed.
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_devolved_whole_act_repeal_extent_limited_rejected",
            family="unsupported_target_scope",
            reason_code="devolved_source_whole_act_repeal_extent_limited",
            reason=(
                "UK effect repeals the whole of a UK-wide Act under the authority "
                "of a devolved instrument; that repeal is confined to the devolved "
                "extent and cannot be lowered as a UK-wide whole-Act repeal"
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "effect_type": effect_type,
                "action": action,
                "affecting_act_id": effect.affecting_act_id,
                "affecting_class": effect.affecting_class,
                "affected_class": effect.affected_class,
            },
        )
        return True

    if str(target.special or "") == "whole_act" and effect_type_norm.startswith("word"):
        if simple_whole_act_all_occurrences_substitution(extracted_text):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
                family="whole_act_text_patch_elaboration",
                reason_code="simple_whole_act_all_occurrences_substitution",
                reason=(
                    "UK source text and effect metadata claim a whole-Act "
                    "all-occurrences word substitution with no listed-enactment "
                    "scope or exclusions; lowering admits a typed whole-Act "
                    "text patch."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "effect_type": effect_type,
                    "action": action,
                    "strict_disposition": "block",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            return False
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_whole_act_word_level_text_patch_rejected",
            family="unsupported_target_scope",
            reason_code="whole_act_word_level_text_patch_unsupported",
            reason=(
                "UK effect metadata points at the whole Act for a word-level "
                "text patch; lowering must not send a document-wide text "
                "rewrite to ordinary replay without an explicit whole-act text "
                "patch compiler."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "effect_type": effect_type,
                "action": action,
            },
        )
        return True

    if str(target.special or "") == "whole_act" and not effect_type_norm:
        if not explicit_whole_act_repeal_sentence(extracted_text):
            _uk_sp = active_uk_strict_profile()
            if (
                _uk_sp is not None
                and _uk_sp.allows_uk_empty_effect_type_whole_act
            ):
                _append_uk_effect_lowering_observation(
                    lowering_rejections_out,
                    rule_id="uk_strict_profile_lifted_empty_effect_type_whole_act",
                    family="unsupported_target_scope",
                    reason_code="strict_profile_authorized_empty_type_whole_act",
                    reason=(
                        "Strict profile loaded with "
                        "allows_uk_empty_effect_type_whole_act=True; the "
                        "empty-type whole-Act action is explicitly authorized "
                        "to proceed — risking an inferred destructive op from "
                        "incidental source text."
                    ),
                    effect=effect,
                    extracted_el=extracted_el,
                    extracted_text=extracted_text,
                    detail={
                        "strict_profile_name": _uk_sp.core_profile.name,
                        "target_ref": t_str,
                        "target": legal_address_identity_token(target),
                        "lifted_rejection_rule_id": (
                            "uk_effect_empty_type_whole_act_action_rejected"
                        ),
                        "strict_disposition": "proceed",
                        "quirks_disposition": QuirksDisposition.APPLY,
                    },
                )
                return False
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id="uk_effect_empty_type_whole_act_action_rejected",
                family="unsupported_target_scope",
                reason_code="empty_effect_type_whole_act_action_unsafe",
                reason=(
                    "UK effect metadata points at the whole Act but has no "
                    "effect type, and the source instruction is not exactly "
                    "\"The whole Act is repealed.\"; lowering must not infer a "
                    "destructive whole-Act action from a saving, negation, "
                    "relative clause or other qualified source text."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "inferred_action": action,
                },
            )
            return True

    if str(target.special or "") != "whole_act":
        return False
    if effect_type_norm != "repealed in part":
        return _reject_whole_act_action_outside_repeal(
            effect=effect,
            action=action,
            t_str=t_str,
            target=target,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
    # The feed says only part of the Act is repealed, and every lowering of a
    # whole-Act target acts on the whole Act, so this never lowers; the parsed
    # exceptions, when the source names them, travel with the finding.
    whole_act_partial_repeal_exceptions = _partial_whole_act_repeal_exceptions(extracted_text)
    _uk_sp = active_uk_strict_profile()
    if (
        _uk_sp is not None
        and _uk_sp.allows_uk_partial_whole_act_repeal
    ):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_strict_profile_lifted_partial_whole_act_repeal",
            family="unsupported_target_scope",
            reason_code="strict_profile_authorized_partial_whole_act_repeal",
            reason=(
                "Strict profile loaded with "
                "allows_uk_partial_whole_act_repeal=True; the partial "
                "whole-Act repeal with broad negative scope is explicitly "
                "authorized to proceed — the exception provisions will be "
                "carried in the audit payload."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "strict_profile_name": _uk_sp.core_profile.name,
                "target_ref": t_str,
                "exception_provisions": whole_act_partial_repeal_exceptions,
                "lifted_rejection_rule_id": (
                    "uk_effect_partial_whole_act_repeal_rejected"
                ),
                "strict_disposition": "proceed",
                "quirks_disposition": QuirksDisposition.APPLY,
            },
        )
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_partial_whole_act_repeal_rejected",
        family="unsupported_target_scope",
        reason_code="partial_whole_act_repeal_unsupported",
        reason=(
            "UK effect repeals the Act only in part; a whole-Act lowering "
            "would repeal or replace the provisions the source keeps"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "exception_provisions": whole_act_partial_repeal_exceptions,
        },
    )
    return True


def _reject_whole_act_action_outside_repeal(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    """A whole-Act target lowers only to a repeal of the whole Act.

    A replacement or insertion aimed at the whole Act would put one source
    provision in place of, or into, the entire Act. A repeal is admitted only
    when an exact source sentence names the whole Act or the affected title.
    """
    if action != "repeal":
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_whole_act_action_family_rejected",
            family="unsupported_target_scope",
            reason_code="whole_act_target_non_repeal_action",
            reason=(
                "UK effect metadata points at the whole Act with an action "
                "other than repeal; lowering would replace or extend the "
                "entire Act with one source provision."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "action": action,
            },
        )
        return True
    is_prose_instruction = extracted_el is not None and not extracted_el.xpath(
        './/*[local-name()="table" or local-name()="Tabular"]'
    )
    if is_prose_instruction and explicit_unqualified_whole_act_repeal(
        extracted_text, effect.affected_title
    ):
        admission_basis = (
            "explicit_whole_act_sentence"
            if explicit_whole_act_repeal_sentence(extracted_text)
            else "exact_affected_title_sentence"
        )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_whole_act_repeal_explicit_source_scope_admitted",
            family="whole_act_repeal_scope",
            reason_code="source_explicitly_repeals_the_named_whole_act",
            reason=(
                "UK source is one unqualified sentence naming the whole Act or "
                "the effect's affected title; the whole-Act repeal is admitted "
                "on that explicit source scope."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "affected_title": effect.affected_title,
                "admission_basis": admission_basis,
                "strict_disposition": "proceed",
                "quirks_disposition": QuirksDisposition.APPLY,
            },
        )
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_whole_act_repeal_scope_not_explicit_rejected",
        family="unsupported_target_scope",
        reason_code="whole_act_repeal_lacks_explicit_unqualified_source_scope",
        reason=(
            "UK effect metadata points at the whole Act, but its source is not "
            "an exact unqualified sentence naming the whole Act or the "
            "affected title; a whole-Act repeal is not authorized."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "target": legal_address_identity_token(target),
            "affected_title": effect.affected_title,
        },
    )
    return True


def resolve_effect_target_context(
    *,
    effect: UKEffectRecord,
    action: str,
    is_word_level: bool,
    t_str: str,
    target_index: int,
    label_changing_substitutions: tuple[UKSourceLabelChangingSubstitution, ...],
    replacement_leaf_override: str | None,
    replacement_leaf_kind: str | None,
    source_parent_substitution_range_payload: dict[str, Any] | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKPerTargetContext:
    heading_facet_target = _is_heading_only_ref(t_str)
    parsed_target = _parse_affected_target(t_str)
    target = parsed_target if _is_direct_section_paragraph_ref(t_str) else canonicalize_uk_address(parsed_target)
    if (
        not heading_facet_target
        and not re.search(r"\bcross[-\s]?heading\b", t_str, flags=re.I)
        and _source_explicit_heading_facet_word_patch_supported(
            effect.effect_type,
            extracted_text,
            extracted_el=extracted_el,
            source_root=None,
        )
    ):
        heading_facet_target = True
        target = replace(target, special=FacetKind.HEADING)
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_heading_facet_target_refined",
            family="target_shape_normalization",
            reason_code="source_explicit_heading_facet_target",
            reason=(
                "UK source text explicitly targets a heading/title/sidenote "
                "facet while the effect feed names only the host provision; "
                "lowering refines the target to the typed facet instead of "
                "mutating host body text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
            },
        )
    if any(kind == "subsection" and label == "proviso" for kind, label in target.path):
        new_path = []
        for kind, label in target.path:
            if kind == "subsection" and label == "proviso":
                new_path.append(("subsection", "1"))
            else:
                new_path.append((kind, label))
        target = replace(target, path=tuple(new_path))
    target = refine_enacted_schedule_table_row_part_target(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    label_changing_substitution = next(
        (
            substitution
            for substitution in label_changing_substitutions
            if tuple(target.path) == tuple(substitution.source_target.path)
        ),
        None,
    )
    target_replacement_leaf_override = replacement_leaf_override
    target_replacement_leaf_kind = replacement_leaf_kind
    if label_changing_substitution is not None:
        target_replacement_leaf_override = _addr_leaf_label(label_changing_substitution.replacement_target)
        target_replacement_leaf_kind = _addr_leaf_kind(label_changing_substitution.replacement_target)
    target = refine_source_text_schedule_paragraph_target(
        effect=effect,
        action=action,
        is_word_level=is_word_level,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    target = refine_flat_p1para_schedule_insert_target(
        effect=effect,
        action=action,
        t_str=t_str,
        target=target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )
    payload_match_target = target
    if label_changing_substitution is not None:
        payload_match_target = label_changing_substitution.replacement_target
    elif source_parent_substitution_range_payload is not None and target_index == 0:
        payload_match_target = replace(
            target,
            path=(
                *target.path[:-1],
                ("item", str(source_parent_substitution_range_payload["payload_label"])),
            ),
            # The payload selector changes the leaf kind/label.  Ancestor
            # duplicate-label witnesses remain valid; a witness attached to
            # the metadata leaf does not transfer to a different item slot.
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < len(target.path) - 1
            ),
            special=None,
        )
    return UKPerTargetContext(
        heading_facet_target=heading_facet_target,
        target=target,
        payload_match_target=payload_match_target,
        label_changing_substitution=label_changing_substitution,
        target_replacement_leaf_override=target_replacement_leaf_override,
        target_replacement_leaf_kind=target_replacement_leaf_kind,
    )


def _uk_effect_enacted_schedule_table_row_part_target_resolution_coverage(
    *,
    t_str: str,
    target: LegalAddress,
    refined_target: LegalAddress,
    source_part_label: str,
    extracted_el: ET._Element | None,
) -> TargetResolutionCoverage:
    """Build enacted schedule table-row Part recovery coverage as typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TargetResolutionCoverage(
        rule_id=_UK_ENACTED_SCHEDULE_TABLE_ROW_PART_TARGET_RULE_ID,
        phase="lowering",
        reason=(
            "UK enacted affecting source exposes the added schedule "
            "paragraph under a unique schedule Part."
        ),
        resolution_status=TARGET_RECOVERED,
        source_target=legal_address_identity_token(target),
        selected_target=legal_address_identity_token(refined_target),
        candidate_count=1,
        candidates=(
            TargetResolutionCandidate(
                target=legal_address_identity_token(refined_target),
                reason="enacted_schedule_table_row_part_context",
                detail={
                    "target_ref": t_str,
                    "source_part_label": source_part_label,
                },
            ),
        ),
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
        detail={
            "source_rule_id": (
                str(extracted_el.get("source_rule_id") or "")
                if extracted_el is not None
                else ""
            ),
            "source_row_text": (
                str(extracted_el.get("source_row_text") or "")
                if extracted_el is not None
                else ""
            ),
        },
    )


def _uk_effect_source_text_schedule_paragraph_target_resolution_coverage(
    *,
    t_str: str,
    target: LegalAddress,
    refined_target: LegalAddress,
) -> TargetResolutionCoverage:
    """Build source-text schedule paragraph override coverage as typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TargetResolutionCoverage(
        rule_id=_UK_SOURCE_TEXT_SCHEDULE_PARAGRAPH_TARGET_OVERRIDE_RULE_ID,
        phase="lowering",
        reason=(
            "UK source text explicitly names the affected schedule "
            "paragraph and overrides the effect metadata target."
        ),
        resolution_status=TARGET_RECOVERED,
        source_target=t_str,
        selected_target=legal_address_identity_token(refined_target),
        candidate_count=1,
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
        detail={
            "metadata_target": legal_address_identity_token(target),
            "jurisdiction_status": "explicit_source_schedule_paragraph_overrides_metadata",
        },
    )


def _uk_effect_nonaddressable_schedule_part_insert_target_resolution_coverage(
    *,
    t_str: str,
    target: LegalAddress,
    refined_target: LegalAddress,
    removed_part_label: str,
) -> TargetResolutionCoverage:
    """Build flat P1 schedule insert Part-context recovery coverage as typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TargetResolutionCoverage(
        rule_id=_UK_NONADDRESSABLE_SCHEDULE_PART_INSERT_TARGET_RULE_ID,
        phase="lowering",
        reason=(
            "UK source names a schedule Part as insertion context while "
            "the source-owned payload is a direct labelled schedule paragraph."
        ),
        resolution_status=TARGET_RECOVERED,
        source_target=legal_address_identity_token(target),
        selected_target=legal_address_identity_token(refined_target),
        candidate_count=1,
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
        detail={
            "target_ref": t_str,
            "removed_part_label": removed_part_label,
            "jurisdiction_status": (
                "flat_insert_payload_uses_nonaddressable_schedule_part_context"
            ),
        },
    )


def refine_enacted_schedule_table_row_part_target(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    source_schedule_table_row_part_label = (
        str(extracted_el.get("source_part_label") or "")
        if extracted_el is not None
        and str(extracted_el.get("source_rule_id") or "")
        == "uk_affecting_act_enacted_schedule_table_row_source_extracted"
        else ""
    )
    if not (
        action == "insert"
        and source_schedule_table_row_part_label
        and _addr_container(target) == "schedule"
        and _addr_field(target, "part") is None
        and _addr_leaf_kind(target) == "paragraph"
    ):
        return target

    schedule_label = _addr_field(target, "schedule") or ""
    paragraph_label = _addr_leaf_label(target) or ""
    refined_target = canonicalize_uk_address(
        LegalAddress(
            path=(
                ("schedule", schedule_label),
                ("part", source_schedule_table_row_part_label),
                ("paragraph", paragraph_label),
            ),
            ordinals=tuple(
                (index if index == 0 else index + 1, ordinal)
                for index, ordinal in target.ordinals
                if index < len(target.path)
            ),
            root=target.root,
        )
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_ENACTED_SCHEDULE_TABLE_ROW_PART_TARGET_RULE_ID,
        family="target_resolution_recovery",
        reason_code="source_enacted_schedule_table_row_part_context",
        reason=(
            "UK enacted affecting source exposed the added schedule "
            "paragraph as a unique row under a schedule Part; lowering "
            "refines the metadata paragraph target to that source-owned "
            "Part instead of inserting under the schedule root."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "metadata_target": legal_address_identity_token(target),
            "refined_target": legal_address_identity_token(refined_target),
            "source_part_label": source_schedule_table_row_part_label,
            "source_rule_id": str(extracted_el.get("source_rule_id") or "") if extracted_el is not None else "",
            "source_row_text": str(extracted_el.get("source_row_text") or "") if extracted_el is not None else "",
            "target_resolution": _uk_effect_enacted_schedule_table_row_part_target_resolution_coverage(
                t_str=t_str,
                target=target,
                refined_target=refined_target,
                source_part_label=source_schedule_table_row_part_label,
                extracted_el=extracted_el,
            ).to_diagnostic_detail(),
        },
    )
    return refined_target


def refine_source_text_schedule_paragraph_target(
    *,
    effect: UKEffectRecord,
    action: str,
    is_word_level: bool,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    source_text_target_override = (
        _source_text_schedule_paragraph_target_override(
            extracted_text=extracted_text,
            target=target,
        )
        if is_word_level and action == "replace"
        else None
    )
    if source_text_target_override is None:
        return target

    refined_target = canonicalize_uk_address(source_text_target_override)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_SOURCE_TEXT_SCHEDULE_PARAGRAPH_TARGET_OVERRIDE_RULE_ID,
        family="target_resolution_recovery",
        reason_code="explicit_source_schedule_paragraph_overrides_metadata",
        reason=(
            "UK source text explicitly names a different paragraph in "
            "the same schedule than the effect metadata; lowering uses "
            "the source-named target and records the metadata target as "
            "overridden evidence."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "metadata_target": legal_address_identity_token(target),
            "source_target": legal_address_identity_token(refined_target),
            "target_resolution": _uk_effect_source_text_schedule_paragraph_target_resolution_coverage(
                t_str=t_str,
                target=target,
                refined_target=refined_target,
            ).to_diagnostic_detail(),
        },
    )
    return refined_target


def refine_flat_p1para_schedule_insert_target(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    if action != "insert":
        return target
    flat_p1para_probe = _flat_p1para_schedule_paragraph_insert_payload(
        extracted_el,
        target,
        fallback_target_eid=_fallback_target_eid,
    )
    if flat_p1para_probe is None or _addr_field(target, "part") is None:
        return target
    stripped_target = _schedule_part_context_removed_target(target)
    if stripped_target is None:
        return target

    refined_target = canonicalize_uk_address(stripped_target)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_NONADDRESSABLE_SCHEDULE_PART_INSERT_TARGET_RULE_ID,
        family="target_resolution_recovery",
        reason_code="flat_insert_payload_uses_nonaddressable_schedule_part_context",
        reason=(
            "UK source names a schedule Part as insertion context, "
            "but the source-owned BlockAmendment payload is a direct "
            "labelled schedule paragraph with no Part wrapper; lowering "
            "records the Part as context and targets the replay-addressable "
            "schedule paragraph."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "metadata_target": legal_address_identity_token(target),
            "normalized_target": legal_address_identity_token(refined_target),
            "removed_part_label": _addr_field(target, "part") or "",
            "target_resolution": _uk_effect_nonaddressable_schedule_part_insert_target_resolution_coverage(
                t_str=t_str,
                target=target,
                refined_target=refined_target,
                removed_part_label=_addr_field(target, "part") or "",
            ).to_diagnostic_detail(),
        },
    )
    return refined_target


def append_target_shape_observations(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    if _is_direct_section_paragraph_ref(t_str):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_direct_section_paragraph_target_normalized",
            family="target_shape_normalization",
            reason_code="explicit_section_paragraph_ref",
            reason=(
                "UK affected-provision reference uses section-number plus "
                "an alphabetic bracket, which denotes a direct section "
                "paragraph rather than an alphabetic subsection."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
            },
        )
    if _is_schedule_part_abbreviation_ref(t_str) and any(kind == "part" for kind, _label in target.path):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_schedule_part_abbreviation_target_normalized",
            family="target_shape_normalization",
            reason_code="explicit_schedule_part_abbreviation_ref",
            reason=(
                "UK affected-provision reference uses a schedule Part abbreviation; "
                "lowering preserves it as an explicit schedule part target rather "
                "than treating the abbreviation as a paragraph label."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
            },
        )


def refine_numbered_schedule_entry_repeal_target(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    if action != "repeal":
        return target
    refined_target = _uk_numbered_schedule_entry_repeal_target(
        target=target,
        extracted_text=extracted_text,
    )
    if refined_target is None:
        return target

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_NUMBERED_SCHEDULE_ENTRY_REPEAL_TARGET_REFINED_RULE_ID,
        family="source_schedule_list_entry_elaboration",
        reason_code="explicit_numbered_entry_child",
        reason=(
            "UK source text claims omission/repeal of a numbered "
            "entry under a schedule partition; lowering refines "
            "the partition carrier target to the explicit numbered "
            "paragraph instead of deleting the carrier."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "refined_target": legal_address_identity_token(refined_target),
        },
    )
    return refined_target
