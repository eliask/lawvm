"""Typed Finland replay-time source-pathology helpers."""

from lawvm.core.compile_result import SourcePathology
from lawvm.core.frozen_values import require_frozen_diagnostic_mapping
from lawvm.core.ir import LegalAddress
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.quirks_disposition import QuirksDisposition

FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT_CODE = (
    "FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT"
)
FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID = (
    "fi.renumber_destination_payload_absent_source.v1"
)
SECTIONLESS_BODY_ROOT_PAYLOAD_RULE_ID = "fi.sectionless_body_root_payload.v1"
SECTIONLESS_BODY_ROOT_PAYLOAD_ATTR = "lawvm_sectionless_body_root_payload"


def _target_label(target_section: str, target_chapter: str = "") -> str:
    return f"{target_chapter} luku {target_section} §".strip() if target_chapter else f"{target_section} §"


def build_snapshot_child_origin_unresolved_pathology(
    *,
    source_statute: str,
    target_path: tuple[tuple[str, str], ...],
    snapshot_op_id: str,
    snapshot_source_statute: str,
    snapshot_effective: str,
    child_kind: str,
    child_label: str,
    child_discriminator: str,
    reason_code: str,
    consumer_rule_id: str,
    consumer_op_ids: tuple[str, ...],
    candidate_count: int = 1,
    prior_owner_op_id: str,
    prior_owner_source_statute: str,
    prior_owner_expires: str,
) -> SourcePathology:
    """Record that snapshot-child origin is unknown at a destructive consumer."""

    target_label = "/".join(f"{kind}:{label}" for kind, label in target_path)
    return SourcePathology.from_scope(
        code="FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED",
        message=(
            "Replay preserved a snapshot child because no typed lineage proof "
            "authorizes treating it as carried from an exact prior owner."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=target_label,
        detail={
            "rule_id": "fi.snapshot_child_origin_unresolved.v1",
            "target_path": [list(step) for step in target_path],
            "snapshot_op_id": snapshot_op_id,
            "snapshot_source_statute": snapshot_source_statute,
            "snapshot_effective": snapshot_effective,
            "child_kind": child_kind,
            "child_label": child_label,
            "child_discriminator": child_discriminator,
            "reason_code": reason_code,
            "consumer_rule_id": consumer_rule_id,
            "consumer_op_ids": list(consumer_op_ids),
            "candidate_count": candidate_count,
            "prior_owner_op_id": prior_owner_op_id,
            "prior_owner_source_statute": prior_owner_source_statute,
            "prior_owner_expires": prior_owner_expires,
            "strict_disposition": "block",
        },
    )


def build_timeline_export_authority_unresolved_pathology(
    *,
    source_statute: str,
    target_path: tuple[tuple[str, str], ...],
    op_id: str,
    reason_code: str,
    source_clause: str = "",
    target_address: LegalAddress | None = None,
    destination_address: LegalAddress | None = None,
) -> SourcePathology:
    """Record that no validated timeline export can represent one typed op."""

    target_unit_kind = next(
        (
            kind
            for kind, _label in reversed(target_path)
            if kind in {"section", "chapter", "part"}
        ),
        "section",
    )
    return SourcePathology.from_scope(
        code="FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
        message=(
            "Replay withheld a derived timeline row because the typed operation "
            "did not prove an exact export target, payload, or source."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label="/".join(f"{kind}:{label}" for kind, label in target_path),
        detail={
            "rule_id": "fi.timeline_export_authority_unresolved.v1",
            "target_path": [list(step) for step in target_path],
            "target_address": _timeline_address_detail(target_address),
            "destination_address": _timeline_address_detail(
                destination_address
            ),
            "op_id": op_id,
            "reason_code": reason_code,
            "source_clause": source_clause[:400],
            "strict_disposition": "block",
        },
    )


def _timeline_address_detail(
    address: LegalAddress | None,
) -> dict[str, object] | None:
    """Project every identity-bearing address component for review."""

    if address is None:
        return None
    return {
        "rendered": str(address),
        "path": [list(step) for step in address.path],
        "special": (
            address.special.value if address.special is not None else None
        ),
        "root": address.root,
        "ordinals": [list(ordinal) for ordinal in address.ordinals],
    }


def build_item_shift_migration_unresolved_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_subsection: str,
    target_item: str,
    missing_source_items: tuple[str, ...],
    source_clause: str,
) -> SourcePathology:
    """Record that an exact parsed FI item migration cannot apply atomically."""

    return SourcePathology.from_scope(
        code="FI_ITEM_SHIFT_MIGRATION_UNRESOLVED",
        message=(
            "Replay withheld an item repeal-and-renumber effect because one or "
            "more parser-proved source item addresses were not uniquely live."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=(
            f"{target_section} § {target_subsection} mom {target_item} kohta"
        ),
        detail={
            "rule_id": "fi.item_shift_migration_unresolved.v1",
            "target_section": target_section,
            "target_subsection": target_subsection,
            "target_item": target_item,
            "missing_source_items": list(missing_source_items),
            "source_clause": source_clause[:400],
            "strict_disposition": "block",
        },
    )


def build_renumber_destination_payload_source_absent_pathology(
    *,
    source_statute: str,
    op_id: str,
    source_path: tuple[tuple[str, str], ...],
    destination_path: tuple[tuple[str, str], ...],
    payload_slot_label: str,
    source_clause: str = "",
) -> SourcePathology:
    """Own a payload-backed renumber whose declared live source is absent."""

    return SourcePathology.from_scope(
        # Literal is deliberate: the production-producer ratchet statically
        # inventories exact pathology constructors, not imported aliases.
        code="FI_RENUMBER_DESTINATION_PAYLOAD_SOURCE_ABSENT",
        message=(
            "The source-proved renumber destination has an exact amendment "
            "payload binding, but the declared source subsection is absent from "
            "the live replay tree. Quirks replay may materialize the bound "
            "destination payload; strict replay withholds that recovery while "
            "preserving the declared migration as lineage evidence."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label="/".join(
            f"{kind}:{label}" for kind, label in destination_path
        ),
        detail={
            "rule_id": FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
            "rule_family": "historical_tolerance",
            "op_id": op_id,
            "source_path": [list(step) for step in source_path],
            "destination_path": [list(step) for step in destination_path],
            "payload_binding_kind": "ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT",
            "payload_slot_label": payload_slot_label,
            "lineage_status": "declared_source_absent_from_live_tree",
            "source_clause": source_clause[:400],
            "strict_disposition": "block",
        },
    )


def build_partial_whole_section_payload_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    live_paragraph_count: int = 0,
    amend_paragraph_count: int = 0,
    live_text_chars: int = 0,
    amend_text_chars: int = 0,
    diagnostic_reason: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for suspicious partial section payloads."""
    return SourcePathology.from_scope(
        code="PARTIAL_WHOLE_SECTION_PAYLOAD",
        message=(
            "Whole-section replace target is paired with only a partial payload body; "
            "the source should be treated as suspicious rather than silently literal."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "live_paragraph_count": live_paragraph_count,
            "amend_paragraph_count": amend_paragraph_count,
            "live_text_chars": live_text_chars,
            "amend_text_chars": amend_text_chars,
            "diagnostic_reason": diagnostic_reason,
        },
    )


def build_malformed_broad_replace_body_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    live_paragraph_count: int = 0,
    amend_paragraph_count: int = 0,
    live_text_chars: int = 0,
    amend_text_chars: int = 0,
    diagnostic_reason: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for partial broad replace bodies."""
    return SourcePathology.from_scope(
        code="MALFORMED_BROAD_REPLACE_BODY",
        message=(
            "Broad replace target is paired with a suspiciously partial source body; "
            "literal replay would risk destructive shape loss."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "live_paragraph_count": live_paragraph_count,
            "amend_paragraph_count": amend_paragraph_count,
            "live_text_chars": live_text_chars,
            "amend_text_chars": amend_text_chars,
            "diagnostic_reason": diagnostic_reason,
        },
    )


def build_body_section_label_mismatch_payload_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    observed_section: str,
    target_chapter: str = "",
    source_unit_id: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for one-section payload label drift."""
    return SourcePathology.from_scope(
        code="BODY_SECTION_LABEL_MISMATCH_PAYLOAD",
        message=(
            "The operative formula explicitly targeted one section, but the only "
            "source-body section payload carried a conflicting label; the payload "
            "was bound to the explicit formula target and the label drift was "
            "recorded as source pathology."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "observed_section": observed_section,
            "source_unit_id": source_unit_id,
            "diagnostic_reason": "single_body_section_label_mismatch",
        },
    )


def build_empty_operative_body_pathology(
    *,
    source_statute: str,
    source_title: str = "",
    has_sec1_fallback_text: bool = False,
    operative_tags_detected: list[str] | None = None,
) -> SourcePathology:
    """Build a typed source-pathology record for bodyless operative amendments."""
    return SourcePathology(
        code="EMPTY_OPERATIVE_BODY",
        message=(
            "Amendment source lacks operative body text/structure, so replay cannot "
            "extract legal effects literally from the published XML."
        ),
        source_statute=source_statute,
        target_label=source_title.strip() or source_statute,
        detail=require_frozen_diagnostic_mapping(
            {
                "has_sec1_fallback_text": has_sec1_fallback_text,
                "operative_tags_detected": tuple(operative_tags_detected or ()),
            },
            path="SourcePathology.detail",
        ),
    )


def build_sectionless_body_root_payload_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_chapter: str = "",
    target_part: str = "",
) -> SourcePathology:
    """Build evidence for a whole-section payload without a section XML node."""
    return SourcePathology.from_scope(
        code="SECTIONLESS_BODY_ROOT_PAYLOAD",
        message=(
            "The source body carries one operative statute-text wrapper without "
            "a section node; its payload was bound only to the explicit sole "
            "whole-section operation."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(target_section, target_chapter),
        detail={
            "rule_id": SECTIONLESS_BODY_ROOT_PAYLOAD_RULE_ID,
            "target_section": target_section,
            "target_chapter": target_chapter,
            "target_part": target_part,
            "source_shape": "single_statute_text_wrapper_without_structural_units",
            "strict_disposition": "block",
        },
    )


def build_section_replace_bootstrap_parent_missing_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    target_part: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for rejected scoped section bootstrap."""
    return SourcePathology.from_scope(
        code="SECTION_REPLACE_BOOTSTRAP_PARENT_MISSING",
        message=(
            "Whole-section replace could not bootstrap a missing target because the "
            "explicit scoped parent container was absent; replay refused to insert at an unproven parent."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_part": target_part,
            "target_chapter": target_chapter,
            "target_section": target_section,
            "recovery_kind": RecoveryKind.SECTION_REPLACE_BOOTSTRAP_PARENT_MISSING,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def build_same_effective_container_repeal_shadowed_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    prior_source_statute: str,
    effective: str,
) -> SourcePathology:
    """Build a typed record for a same-date repeal shadowed by a replacement.

    This covers repeal/rebirth pairs where one act repeals an old container and
    another same-effective-date act inserts or replaces the same container slot.
    Literal replay must not let the repeal delete the newly inserted subtree.
    """
    return SourcePathology.from_scope(
        code="SAME_EFFECTIVE_CONTAINER_REPEAL_SHADOWED",
        message=(
            "Whole-container repeal was skipped because replay history already "
            "contains a same-effective-date replacement/insert for the same "
            "container path from another source."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={
            "prior_source_statute": prior_source_statute,
            "effective": effective,
            "recovery_kind": RecoveryKind.SAME_EFFECTIVE_CONTAINER_REPEAL_SHADOWED,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


__all__ = [
    "build_container_replace_target_absent_pathology",
    "build_container_op_target_absent_pathology",
    "build_container_otsikko_payload_absent_pathology",
    "build_section_insert_scoped_parent_unresolved_pathology",
    "build_section_parent_binding_refused_pathology",
    "build_unhandled_structure_op_pathology",
    "build_container_membership_mismatch_pathology",
    "build_recodification_source_chain_gap_pathology",
    "build_recodification_omission_only_section_shell_pathology",
    "build_destructive_shape_loss_risk_pathology",
    "build_empty_operative_body_pathology",
    "build_sectionless_body_root_payload_pathology",
    "build_item_target_structure_absent_pathology",
    "build_item_target_slot_occupied_pathology",
    "build_item_target_anchor_absent_pathology",
    "build_item_target_positional_rebind_pathology",
    "build_subsection_target_rebound_pathology",
    "build_subsection_target_absent_pathology",
    "build_temporary_section_rebase_pathology",
    "build_partial_whole_section_payload_pathology",
    "build_sparse_item_body_missing_pathology",
    "build_malformed_broad_replace_body_pathology",
    "build_section_replace_bootstrap_parent_missing_pathology",
    "build_same_effective_container_repeal_shadowed_pathology",
]


def build_container_membership_mismatch_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    pruned_sections: list[str],
) -> SourcePathology:
    """Build a typed source-pathology record for malformed container membership."""
    return SourcePathology.from_scope(
        code="CONTAINER_MEMBERSHIP_MISMATCH",
        message=(
            "Container payload bundled standalone sections that do not belong to the "
            "live container membership and had to be pruned."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={"pruned_sections": list(pruned_sections)},
    )


def build_recodification_source_chain_gap_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    diagnostic_reason: str,
) -> SourcePathology:
    """Build a typed source-pathology record for recodification source-chain gaps."""
    return SourcePathology.from_scope(
        code="RECODIFICATION_SOURCE_CHAIN_GAP",
        message=(
            "Recodification relabel target could not be resolved against the executable "
            "pre-wave source chain without guessing."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={"diagnostic_reason": diagnostic_reason},
    )


def build_recodification_omission_only_section_shell_pathology(
    *,
    source_statute: str,
    source_target_norm: str,
    destination_target_norm: str,
    target_chapter: str = "",
    target_part: str = "",
) -> SourcePathology:
    """Build a source-pathology record for renumber-only omission shells.

    Large recodification waves can publish destination-number sections as
    heading-plus-omission shells without operative body text. Replay may renumber
    the live section, but must not invent oracle text from uncovered recovery.
    """
    return SourcePathology.from_scope(
        code="RECODIFICATION_OMISSION_ONLY_SECTION_SHELL",
        message=(
            "Recodification destination section is an omission-only shell in source; "
            "operative body text is absent from the amendment XML."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(destination_target_norm, target_chapter),
        detail={
            "source_target_norm": source_target_norm,
            "destination_target_norm": destination_target_norm,
            "target_chapter": target_chapter,
            "target_part": target_part,
            "source_surface": "sparse_omission_shell",
            "recovery_kind": RecoveryKind.RECODIFICATION_OMISSION_ONLY_SECTION_SHELL,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def build_sparse_item_body_missing_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str,
    target_item: str,
) -> SourcePathology:
    """Build a typed source-pathology record for sparse omission payload item loss."""
    return SourcePathology.from_scope(
        code="SPARSE_ITEM_BODY_MISSING",
        message=(
            "Sparse omission payload did not reproduce the targeted item body, so the "
            "item-level replace could not be applied literally."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom {target_item} kohta",
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "target_item": target_item,
        },
    )


def build_item_target_structure_absent_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str,
    target_item: str,
    live_has_paragraphs: bool,
    amend_has_paragraphs: bool,
    target_special: str = "",
    diagnostic_reason: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for opaque item-target material.

    Also covers special-target (otsikko/johd) repeals whose target structure is
    already absent from the live unit: the authored op is a structurally no-op
    decline, so it must be witnessed on the source-pathology ledger rather than
    returned as silent state. ``target_special`` + ``diagnostic_reason`` carry the
    op identity and the decline reason so each declined site stays distinguishable
    on the public trust surface. (LAWVM_PIPELINE_CONTRACT §1.1 no-silent-drop.)
    """
    special_label = (
        f"{target_section} § {target_paragraph} mom {target_special}".strip()
        if target_special
        else f"{target_section} § {target_paragraph} mom {target_item} kohta"
    )
    return SourcePathology.from_scope(
        code="ITEM_TARGET_STRUCTURE_ABSENT",
        message=(
            "Item-level target could not be applied literally because neither the "
            "live subsection nor the amendment payload exposed targetable item "
            "structure for that target."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=special_label,
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "target_item": target_item,
            "live_has_paragraphs": live_has_paragraphs,
            "amend_has_paragraphs": amend_has_paragraphs,
            "target_special": target_special,
            "diagnostic_reason": diagnostic_reason,
        },
    )


def build_item_target_slot_occupied_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str,
    target_item: str,
    occupied_item_label: str,
    live_has_paragraphs: bool,
    amend_has_paragraphs: bool,
    resolution_rule_id: str | None = None,
    occupied_target_address_path: tuple[tuple[str, str], ...] = (),
) -> SourcePathology:
    """Build a typed source-pathology record for an occupied item slot collision."""
    detail: dict[str, object] = {
        "target_section": target_section,
        "target_paragraph": target_paragraph,
        "target_item": target_item,
        "occupied_item_label": occupied_item_label,
        "live_has_paragraphs": live_has_paragraphs,
        "amend_has_paragraphs": amend_has_paragraphs,
    }
    if resolution_rule_id is not None:
        detail["resolution_rule_id"] = resolution_rule_id
    if occupied_target_address_path:
        detail["occupied_target_address_path"] = occupied_target_address_path
    return SourcePathology.from_scope(
        code="ITEM_TARGET_SLOT_OCCUPIED",
        message=(
            "Item-level insert could not be applied literally because the targeted "
            "slot was already occupied by a live item label."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom {target_item} kohta",
        detail=detail,
    )


def build_item_target_anchor_absent_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str,
    target_item: str,
    live_label: str = "",
    live_has_paragraphs: bool = False,
    amend_has_paragraphs: bool = False,
) -> SourcePathology:
    """Build a typed source-pathology record for a missing numeric anchor."""
    return SourcePathology.from_scope(
        code="ITEM_TARGET_ANCHOR_ABSENT",
        message=(
            "Item-level replace could not be applied literally because the "
            "expected numeric anchor was absent from the live subsection."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom {target_item} kohta",
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "target_item": target_item,
            "live_label": live_label,
            "live_has_paragraphs": live_has_paragraphs,
            "amend_has_paragraphs": amend_has_paragraphs,
        },
    )


def build_item_target_positional_rebind_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str,
    source_item_label: str,
    assigned_item_label: str,
    ordinal: int,
    live_item_count: int = 0,
) -> SourcePathology:
    """Build a typed record for a letter→digit kohta rebind by ordinal position.

    Some amendments author a kohta target with a *letter* scheme (``a``/``e``)
    while the live consolidation numbers the same items with *digits*. Replay
    resolves the letter to its ordinal digit slot when the live list is uniformly
    digit-labelled. That is a positional-identity assignment (no intrinsic label
    match), so it must be witnessed on a public surface rather than left to a
    console ``logger.debug``. (LAWVM_PIPELINE_CONTRACT §1 no-silent-guess, §8
    no-positional-identity.)
    """
    return SourcePathology.from_scope(
        code="ITEM_TARGET_POSITIONAL_REBIND",
        message=(
            "Item-level target was rebound from a letter scheme to a live digit "
            "slot by ordinal position because no intrinsic label match existed; "
            "identity was assigned positionally rather than by label."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom {source_item_label} kohta",
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "source_item_label": source_item_label,
            "assigned_item_label": assigned_item_label,
            "ordinal": ordinal,
            "live_item_count": live_item_count,
            "identity_basis": "ordinal_position",
        },
    )


def build_subsection_target_absent_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str | int,
    live_label: str = "",
    has_higher_live_numeric_label: bool = False,
    live_has_paragraphs: bool = False,
    amend_has_paragraphs: bool = False,
) -> SourcePathology:
    """Build a typed source-pathology record for an unmatched subsection target."""
    return SourcePathology.from_scope(
        code="SUBSECTION_TARGET_ABSENT",
        message=(
            "Subsection-level target could not be applied literally because the "
            "requested moment was absent from the live structure."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom",
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "live_label": live_label,
            "has_higher_live_numeric_label": has_higher_live_numeric_label,
            "live_has_paragraphs": live_has_paragraphs,
            "amend_has_paragraphs": amend_has_paragraphs,
        },
    )


def build_subsection_target_rebound_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_paragraph: str | int,
    rebound_kind: RecoveryKind,
    stale_fragment_idx: int = -1,
    live_has_paragraphs: bool = False,
    amend_has_paragraphs: bool = False,
) -> SourcePathology:
    """Build a typed source-pathology record for a subsection target rebound."""
    return SourcePathology.from_scope(
        code="SUBSECTION_TARGET_REBOUND",
        message="Subsection-level target was rebound to a live slot during replay structure recovery.",
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} § {target_paragraph} mom",
        detail={
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "rebound_kind": rebound_kind,
            "stale_fragment_idx": stale_fragment_idx,
            "live_has_paragraphs": live_has_paragraphs,
            "amend_has_paragraphs": amend_has_paragraphs,
        },
    )


def build_temporary_section_rebase_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_chapter: str = "",
    rebase_context: str,
    rebase_kind: str,
    latest_snapshot_expires: str = "",
) -> SourcePathology:
    """Build a typed source-pathology record for temporary section base rebasing."""
    return SourcePathology.from_scope(
        code="TEMPORARY_SECTION_REBASE",
        message=(
            "Section merge base was rebound away from an expired temporary snapshot "
            "during replay."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "rebase_context": rebase_context,
            "rebase_kind": rebase_kind,
            "latest_snapshot_expires": latest_snapshot_expires,
        },
    )


def build_container_replace_target_absent_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    target_paragraph: str | int = "",
    target_item: str = "",
    target_special: str = "",
    has_payload: bool = False,
) -> SourcePathology:
    """Build a typed source-pathology record for missing container replace targets."""
    return SourcePathology.from_scope(
        code="CONTAINER_REPLACE_TARGET_ABSENT",
        message=(
            "Container REPLACE could not be applied literally because the targeted "
            "live chapter/part was absent."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "target_item": target_item,
            "target_special": target_special,
            "has_payload": has_payload,
        },
    )


def build_container_op_target_absent_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    op_type: str,
    target_chapter: str = "",
    target_paragraph: str | int = "",
    target_item: str = "",
    target_special: str = "",
) -> SourcePathology:
    """Build a typed record for a non-INSERT/REPLACE container op whose target is absent.

    A container (chapter/part) REPEAL/RENUMBER (any op that is neither INSERT nor
    REPLACE) named an explicit live target that could not be resolved in the live
    state. The authored op therefore applies nothing. Rather than vanish as a
    silent ``return state`` no-op (which leaves the dropped op unaccounted-for on
    every production surface), the absent-target condition is witnessed: a repeal
    or renumber of a container that is not present is a dropped edit, not a
    satisfied no-op. (LAWVM_PIPELINE_CONTRACT §1.1 no silent drop.) This is the
    REPEAL/RENUMBER sibling of ``CONTAINER_REPLACE_TARGET_ABSENT``.
    """
    return SourcePathology.from_scope(
        code="CONTAINER_OP_TARGET_ABSENT",
        message=(
            "Container operation could not be applied because the targeted live "
            "chapter/part was absent."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "target_paragraph": target_paragraph,
            "target_item": target_item,
            "target_special": target_special,
            "op_type": op_type,
        },
    )


def build_container_otsikko_payload_absent_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    op_type: str = "",
    payload_child_kinds: list[str] | None = None,
) -> SourcePathology:
    """Build a typed record for a container heading op carrying no usable heading.

    A container (chapter/part) ``otsikko`` REPLACE/other op resolved its target
    but the amendment payload exposed no ``heading`` (nor ``crossHeading``) node to
    install, so the authored heading edit applies nothing. Rather than vanish as a
    silent ``return state`` NO_APPLY_PASS, the missing-payload-heading condition is
    witnessed: a heading REPLACE with no heading in the body is a dropped/under-
    determined edit, not a satisfied no-op. (LAWVM_PIPELINE_CONTRACT §1.1 no
    silent drop.)
    """
    return SourcePathology.from_scope(
        code="CONTAINER_OTSIKKO_PAYLOAD_ABSENT",
        message=(
            "Container heading operation resolved its live target but the amendment "
            "payload exposed no heading node to install, so the authored heading "
            "edit applied nothing."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "op_type": op_type,
            "payload_child_kinds": list(payload_child_kinds or []),
        },
    )


def build_section_insert_scoped_parent_unresolved_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    target_part: str = "",
    candidate_count: int,
) -> SourcePathology:
    """Distinguish absent scoped parents from ambiguous physical occurrences."""
    if candidate_count == 1 or candidate_count < 0:
        raise ValueError("unresolved scoped parent must have zero or multiple candidates")
    absent = candidate_count == 0
    return SourcePathology.from_scope(
        code=("SECTION_INSERT_SCOPED_PARENT_ABSENT" if absent
              else "SECTION_INSERT_SCOPED_PARENT_AMBIGUOUS"),
        message=(
            "Scoped section INSERT could not be applied because its explicit scoped "
            "parent container was absent and no proven scaffold could be seeded; "
            "replay refused to insert at an unproven parent."
            if absent else
            "Scoped section INSERT could not be applied because multiple physical "
            "parent containers match its complete scope; replay refused to choose one."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_part": target_part, "target_chapter": target_chapter,
            "target_section": target_section, "candidate_count": candidate_count,
        },
    )


def build_section_parent_binding_refused_pathology(
    *,
    source_statute: str,
    target_section: str,
    required_parent_path: tuple[tuple[str, str], ...],
    candidate_count: int,
) -> SourcePathology:
    """Record the actual unresolved parent query, including a scaffold prefix."""
    if candidate_count < 0 or candidate_count == 1:
        raise ValueError("refused parent binding needs zero or multiple candidates")
    return SourcePathology.from_scope(
        code="SECTION_PARENT_BINDING_REFUSED",
        message=(
            "The section operation requires a uniquely bound physical parent; "
            f"the required parent query has {candidate_count} candidates. "
            "No section write was installed."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=f"{target_section} §",
        detail={
            "target_section": target_section,
            "required_parent_path": [list(step) for step in required_parent_path],
            "candidate_count": candidate_count,
        },
    )


def build_unhandled_structure_op_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    target_chapter: str = "",
    op_type: str = "",
    target_special: str = "",
    helper: str = "",
) -> SourcePathology:
    """Build a typed record for a structure op that matched no apply arm.

    A resolved structural op reached the terminal fall-through of an apply helper
    without any arm executing it (an unhandled op-type / target-shape combination).
    Rather than vanish as a silent ``return state``, the unhandled op is witnessed
    so the unbounded fall-through cannot drop an authored op unaccounted-for.
    (LAWVM_PIPELINE_CONTRACT §1.1 no silent drop, §1.2 no silent guess.)
    """
    return SourcePathology.from_scope(
        code="UNHANDLED_STRUCTURE_OP",
        message=(
            "Structural operation matched no apply arm and reached the helper "
            "fall-through; the authored op applied nothing."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "op_type": op_type,
            "target_special": target_special,
            "helper": helper,
        },
    )


def build_destructive_shape_loss_risk_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    recovery_kind: RecoveryKind,
    live_sibling_count: int = 0,
    payload_sibling_count: int = 0,
    mutation_executed: bool = True,
    omitted_sibling_labels: tuple[str, ...] = (),
) -> SourcePathology:
    """Build a typed source-pathology record for apply-time sparse merge recovery."""
    detail: dict[str, object] = {
        "recovery_kind": recovery_kind,
        "live_sibling_count": live_sibling_count,
        "payload_sibling_count": payload_sibling_count,
        "mutation_executed": mutation_executed,
    }
    if omitted_sibling_labels:
        detail["omitted_sibling_labels"] = omitted_sibling_labels
    return SourcePathology.from_scope(
        code="DESTRUCTIVE_SHAPE_LOSS_RISK",
        message=(
            (
                "Literal replay would discard untouched live sibling structure; "
                "replay used a sparse merge recovery instead."
            )
            if mutation_executed
            else (
                "Replay preserved live sibling structure because the source shape "
                "only proposed an unproved destructive recovery."
            )
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail=detail,
    )


def build_unscoped_root_duplicate_consumed_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    scoped_target_path: str,
    consumed_path: str,
) -> SourcePathology:
    """Build a typed record for consuming a stale unscoped section duplicate."""
    return SourcePathology.from_scope(
        code="UNSCOPED_ROOT_DUPLICATE_CONSUMED",
        message=(
            "A later explicitly scoped section replacement consumed a stale direct "
            "wrapper-level section with the same label."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={
            "recovery_kind": RecoveryKind.SECTION_REPLACE_CONSUME_UNSCOPED_ROOT_DUPLICATE,
            "scoped_target_path": scoped_target_path,
            "consumed_path": consumed_path,
        },
    )


def build_sparse_merge_invariant_skip_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    recovery_kind: RecoveryKind,
    live_sibling_count: int = 0,
    payload_sibling_count: int = 0,
) -> SourcePathology:
    """Build a typed record for sparse merge attempts skipped on invariant failure."""
    return SourcePathology.from_scope(
        code="DESTRUCTIVE_SHAPE_LOSS_RISK",
        message=(
            "Sparse merge recovery was rejected by an invariant check; replay preserved "
            "the live structure instead of applying an unsafe merge."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={
            "recovery_kind": recovery_kind,
            "live_sibling_count": live_sibling_count,
            "payload_sibling_count": payload_sibling_count,
        },
    )


def build_unique_payload_insert_under_live_duplicates_pathology(
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_label: str,
    recovery_kind: RecoveryKind,
    live_sibling_count: int = 0,
    payload_sibling_count: int = 0,
) -> SourcePathology:
    """Build a typed record for a unique insert into a duplicate-bearing live container."""
    return SourcePathology.from_scope(
        code="DESTRUCTIVE_SHAPE_LOSS_RISK",
        message=(
            "Live container has duplicate labels, but the amendment payload owns a "
            "unique new child; replay preserved live duplicates and admitted the unique payload."
        ),
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_label=target_label,
        detail={
            "recovery_kind": recovery_kind,
            "live_sibling_count": live_sibling_count,
            "payload_sibling_count": payload_sibling_count,
        },
    )


def build_subsection_shell_replace_kept_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_chapter: str = "",
    source_clause: str,
) -> SourcePathology:
    """Witness the keep decision for a whole-section shell over a plain subsection.

    ``_drop_suspicious_partial_subsection_shell_replaces`` drops subsection-targeted
    replaces that carry a stale whole-section wrapper, EXCEPT when the source text
    explicitly targets the plain ``N momentti`` subsection (then the shell is
    legitimate and the ops are kept). That keep branch previously emitted no
    witness, so the source-plane keep decision was unrecorded. This records it,
    embedding the source clause that justified the keep.
    """
    return SourcePathology.from_scope(
        code="SUBSECTION_SHELL_REPLACE_KEPT",
        message=(
            "Whole-section shell over a subsection-targeted replace was KEPT (not "
            "dropped) because the source explicitly targets the plain subsection: "
            f"{source_clause!r}"
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "source_clause": source_clause,
            "diagnostic_reason": "explicit_plain_subsection_replace_source_kept_shell",
        },
    )


def build_unresolved_descendant_scope_cue_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_chapter: str = "",
    unparsed_cue: str,
) -> SourcePathology:
    """Build a typed residual for an unresolved source descendant-scope cue.

    The amendment source named an ``N §:n ... moment/kohta/alakohta`` descendant-
    scope formula, but for no section matching the snapshot target. The apply path
    used to swallow this as a silent ``False``; this self-evidencing residual
    embeds the offending clause text so the unhandled cue is observable instead.
    """
    return SourcePathology.from_scope(
        code="UNRESOLVED_DESCENDANT_SCOPE_CUE",
        message=(
            "Source formula names a section-genitive descendant-scope cue "
            "(N §:n ... moment/kohta/alakohta) that did not resolve to the snapshot "
            f"target section: {unparsed_cue!r}"
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "unparsed_cue": unparsed_cue,
            "diagnostic_reason": "source_descendant_scope_cue_unresolved",
        },
    )


def build_descendant_scope_authority_unavailable_pathology(
    *,
    source_statute: str,
    target_section: str,
    target_chapter: str = "",
    diagnostic_reason: str,
    source_clause: str = "",
) -> SourcePathology:
    """Witness why no typed descendant-scope conclusion can authorize replay.

    Unlike ``UNRESOLVED_DESCENDANT_SCOPE_CUE``, this record does not assert that
    the source contains any particular cue. It owns absent, missing, malformed,
    or source-stale lowering evidence while replay takes the conservative
    preserve-fold branch.
    """

    clause = source_clause[:400]
    return SourcePathology.from_scope(
        code="DESCENDANT_SCOPE_AUTHORITY_UNAVAILABLE",
        message=(
            "No source-bound typed descendant-scope conclusion is available for "
            "the whole-section snapshot; replay preserved the live fold."
        ),
        source_statute=source_statute,
        target_unit_kind="section",
        target_label=_target_label(target_section, target_chapter),
        detail={
            "target_chapter": target_chapter,
            "target_section": target_section,
            "diagnostic_reason": diagnostic_reason,
            "source_clause": clause,
        },
    )
