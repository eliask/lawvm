"""Stage 1 payload-surface extraction for Finland compile groups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, cast

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.payload_surface import GroupSurface, build_group_surface as _build_group_surface_factory
from lawvm.core.phase_result import Finding, PhaseBuilder, PhaseResult
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.helpers import _is_omission_ir, _norm_num_token
from lawvm.finland.op_provenance import Recovered, RecoverySurface
from lawvm.finland.ops import AmendmentOp, OpType, ReplayProfile
from lawvm.finland.payload_normalize import payload_slot_contains_typed_item
from lawvm.finland.payload_realization_binding import PayloadRealizationBindingStatus
from lawvm.finland.sparse_tail_claims import (
    SPARSE_OMISSION_TAIL_CLAIM_RULE,
    SparseOmissionTailClaim,
    sparse_tail_claim_for_target,
)
from lawvm.finland.source_model import (
    FI_PRECEDING_CROSS_HEADING_PAYLOAD_RULE_ID,
    FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID,
    AmendmentSourceModel,
    ExpressionPayloadStructureProjection,
)
from lawvm.finland.source_normalize import (
    SourceNormalizationProfile,
    normalize_source_ir,
    source_normalization_fact_finding_kind,
)
from lawvm.finland.source_pathology import (
    build_body_section_label_mismatch_payload_pathology,
    build_recodification_omission_only_section_shell_pathology,
    build_sectionless_body_root_payload_pathology,
)

_PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT = (
    "ELAB.PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT"
)
_LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID = (
    "fi_live_chapter_owner_part_scope_for_section_insert"
)
_SOURCE_PAYLOAD_WRAPPER_SCOPE_REBOUND = (
    "ELAB.SOURCE_PAYLOAD_WRAPPER_SCOPE_REBOUND"
)
_TYPED_DESCENDANT_PAYLOAD_PROJECTION = (
    "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
)
_PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES = (
    "ELAB.PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES"
)
_PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION = (
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
)
_FLAT_DOTTED_BODY_PAYLOAD_SURFACE = "ELAB.FLAT_DOTTED_BODY_PAYLOAD_SURFACE"


@dataclass(frozen=True, slots=True)
class _GroupSurfaceTargetView:
    """Typed target fields used by compile-group surface projections."""

    target_unit_kind: str
    target_part: str | None
    target_chapter: str | None
    target_section: str
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None


def _group_surface_target_view(op: AmendmentOp) -> _GroupSurfaceTargetView:
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_paragraph_label = next(
        (
            segment.label
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    return _GroupSurfaceTargetView(
        target_unit_kind=selector.major_kind,
        target_part=next(
            (segment.label for segment in selector.scope.path if segment.kind == "part"),
            None,
        ),
        target_chapter=next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "chapter"
            ),
            None,
        ),
        target_section=focus.label,
        target_paragraph=(
            int(target_paragraph_label)
            if target_paragraph_label is not None
            else None
        ),
        target_item=next(
            (segment.label for segment in selector.relative_path if segment.kind == "item"),
            None,
        ),
        target_subitem=next(
            (
                segment.label
                for segment in selector.relative_path
                if segment.kind == "subitem"
            ),
            None,
        ),
        target_special=selector.special_raw,
    )


def _flat_dotted_group_target_addresses(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
) -> tuple[LegalAddress, ...]:
    """Project only explicit descendant op targets for flat-body lookup."""

    addresses: list[LegalAddress] = []
    for op in group_ops:
        target = _group_surface_target_view(op)
        if (
            target.target_unit_kind != "section"
            or target.target_paragraph is None
            or not target.target_item
            or target.target_special
            or op.op_type not in {OpType.REPLACE, OpType.INSERT}
        ):
            continue
        path: list[tuple[str, str]] = []
        if target_part:
            path.append(("part", _norm_num_token(target_part)))
        if target_chapter:
            path.append(("chapter", str(target_chapter)))
        path.extend(
            (
                ("section", _norm_num_token(target_norm)),
                ("subsection", str(target.target_paragraph)),
                ("item", str(target.target_item)),
            )
        )
        if target.target_subitem:
            path.append(("subitem", str(target.target_subitem)))
        address = LegalAddress(path=tuple(path))
        if address not in addresses:
            addresses.append(address)
    return tuple(addresses)


def _paired_payload_requires_explicit_subsection_boundaries(
    *,
    source_model: AmendmentSourceModel,
    payload: IRNode | None,
    group_ops: list[AmendmentOp],
) -> bool:
    """Prove when a paired payload's labelled slots must remain separate.

    A parallel-language body can serialize two explicit subsection slots with
    local labels (``1``, ``2``) while the Finnish ClauseAST targets a later
    live moment (for example ``5 mom``).  The generic numeric-list transport
    normalizer would otherwise fold the second slot into the first before the
    typed item/intro bindings consume it.  Preserve the boundaries only when
    the paired source is explicit and every item target has one unique typed
    item witness in the payload; a missing or repeated witness stays on the
    ordinary conservative path.
    """
    if (
        source_model.payload_tree is None
        or source_model.payload_language is None
        or source_model.payload_language.value == "fi"
        or payload is None
        or payload.kind is not IRNodeKind.SECTION
    ):
        return False

    source_slots = tuple(
        child for child in payload.children if child.kind is IRNodeKind.SUBSECTION
    )
    if len(source_slots) < 2:
        return False

    item_ops = tuple(
        (op, _group_surface_target_view(op))
        for op in group_ops
        if (
            _group_surface_target_view(op).target_paragraph is not None
            and _group_surface_target_view(op).target_item
            and not _group_surface_target_view(op).target_special
            and op.op_type in {OpType.REPLACE, OpType.INSERT}
        )
    )
    if not item_ops:
        return False

    for op, target in item_ops:
        matches = tuple(
            slot
            for slot in source_slots
            if payload_slot_contains_typed_item(
                slot, str(target.target_item or "")
            )
        )
        if len(matches) != 1:
            return False

    slot_labels = {
        _norm_num_token(str(slot.label or ""))
        for slot in source_slots
        if _norm_num_token(str(slot.label or ""))
    }
    target_paragraphs = {
        str(target.target_paragraph)
        for _op, target in item_ops
        if target.target_paragraph is not None
    }
    # The rule is needed only when the legal target numbering is not the
    # local payload numbering.  Same-numbered dense lists remain eligible for
    # the incumbent transport normalizer.
    return any(
        _norm_num_token(target) not in slot_labels
        for target in target_paragraphs
    )


def _single_plain_subsection_target(
    group_ops: list[AmendmentOp],
) -> str | None:
    """Return one explicit plain-subsection target, or keep the shape unresolved."""

    targets = tuple(
        str(target.target_paragraph or "")
        for op in group_ops
        for target in (_group_surface_target_view(op),)
        if (
            op.op_type in {OpType.REPLACE, OpType.INSERT}
            and target.target_paragraph is not None
            and not target.target_item
            and not target.target_special
        )
    )
    if len(targets) != 1 or not targets[0].strip():
        return None
    return targets[0]


def _project_typed_descendant_item_payload(
    payload: IRNode | None,
    *,
    group_ops: list[AmendmentOp],
    amendment_group_ops: tuple[AmendmentOp, ...],
    source_statute: str,
    target_unit_kind: str,
    target_norm: str,
    target_chapter: Optional[str],
) -> tuple[IRNode | None, Finding | None]:
    """Project one descendant-only group onto its owned source slots.

    Finlex may publish one section payload containing several sparse
    subsections even when the Finnish leading clause emits separate item
    operations for different moments.  The parsed item labels are the typed
    source witness for slot ownership.  Select only slots containing the
    group's explicitly targeted items before generic source normalization can
    fold adjacent transport wrappers together.

    This is intentionally a source-surface projection, not a replay fallback:
    a missing or multiply matching item remains unprojected and visible as a
    finding.  Non-structural section siblings also block projection because
    their ownership cannot be proved by this rule.
    """
    if payload is None or payload.kind is not IRNodeKind.SECTION:
        return payload, None
    if target_unit_kind != "section":
        return payload, None

    item_ops = [
        (op, _group_surface_target_view(op))
        for op in group_ops
        if (
            _group_surface_target_view(op).target_paragraph is not None
            and _group_surface_target_view(op).target_item
            and not _group_surface_target_view(op).target_special
            and op.op_type in {OpType.REPLACE, OpType.INSERT}
        )
    ]
    # A broad/intro operation owns its source container and must continue
    # through the ordinary sparse-slot elaborator.
    if not item_ops or any(
        op.op_type in {OpType.REPLACE, OpType.INSERT}
        and (target := _group_surface_target_view(op)).target_paragraph is not None
        and not target.target_item
        and not target.target_special
        for op in group_ops
    ):
        return payload, None
    # A coordinated group with several item operations may span independent
    # source moments.  Its slot ownership must stay with the ordinary
    # elaborator; projecting one slot from that group would hide the other
    # operation's source witness.  The narrow projection rule owns one typed
    # descendant operation at a time.
    if len(item_ops) != 1:
        return payload, None

    source_slots = tuple(
        (index, child)
        for index, child in enumerate(payload.children)
        if child.kind is IRNodeKind.SUBSECTION
    )
    if len(source_slots) < 2:
        return payload, None

    matching: dict[str, tuple[tuple[int, IRNode], ...]] = {}
    for op, target in item_ops:
        item_key = str(target.target_item or "")
        matching[item_key] = tuple(
            (index, slot)
            for index, slot in source_slots
            if payload_slot_contains_typed_item(slot, item_key)
        )
    if any(not slots for slots in matching.values()) or any(
        len(slots) != 1 for slots in matching.values()
    ):
        return payload, Finding(
            kind=_TYPED_DESCENDANT_PAYLOAD_PROJECTION,
            role="observation",
            stage="_build_group_surface",
            detail={
                "rule_id": _TYPED_DESCENDANT_PAYLOAD_PROJECTION,
                "disposition": "unprojected_unresolved",
                "target_unit_kind": target_unit_kind,
                "target_norm": target_norm,
                "target_chapter": target_chapter or "",
                "op_ids": tuple(str(op.op_id or "") for op, _target in item_ops),
                "target_items": tuple(sorted(matching)),
                "candidate_slot_labels": {
                    item: tuple(str(slot.label or "") for _index, slot in slots)
                    for item, slots in matching.items()
                },
                "strict_disposition": "record_and_require_adjudication",
            },
            source_statute=source_statute,
            blocking=False,
        )

    selected_indices = frozenset(
        index
        for slots in matching.values()
        for index, _slot in slots
    )
    non_structural_children = tuple(
        child
        for child in payload.children
        if child.kind not in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.SUBSECTION, IRNodeKind.OMISSION}
    )
    if non_structural_children:
        return payload, Finding(
            kind=_TYPED_DESCENDANT_PAYLOAD_PROJECTION,
            role="observation",
            stage="_build_group_surface",
            detail={
                "rule_id": _TYPED_DESCENDANT_PAYLOAD_PROJECTION,
                "disposition": "unprojected_unresolved",
                "target_unit_kind": target_unit_kind,
                "target_norm": target_norm,
                "target_chapter": target_chapter or "",
                "op_ids": tuple(str(op.op_id or "") for op, _target in item_ops),
                "unsupported_section_children": tuple(child.kind.value for child in non_structural_children),
                "strict_disposition": "record_and_require_adjudication",
            },
            source_statute=source_statute,
            blocking=False,
        )

    selected_slots = tuple(
        slot
        for index, slot in source_slots
        if index in selected_indices
    )
    excluded_slots = tuple(
        slot
        for index, slot in source_slots
        if index not in selected_indices
    )
    selected_ids = {id(slot) for slot in selected_slots}
    projected_children = tuple(
        child
        for child in payload.children
        if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}
        or (child.kind is IRNodeKind.SUBSECTION and id(child) in selected_ids)
    )
    projected = IRNode(
        kind=payload.kind,
        label=payload.label,
        text=payload.text,
        attrs={
            **dict(payload.attrs),
            "lawvm_payload_surface_projection": _TYPED_DESCENDANT_PAYLOAD_PROJECTION,
        },
        children=projected_children,
    )

    excluded_claims = []
    for slot in excluded_slots:
        slot_items = tuple(
            str(child.label or "")
            for child in slot.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label
        )
        sibling_op_ids = tuple(
            str(op.op_id or "")
            for op in amendment_group_ops
            if (
                _group_surface_target_view(op).target_section == target_norm
                and _group_surface_target_view(op).target_item
                and str(_group_surface_target_view(op).target_item) in slot_items
            )
        )
        excluded_claims.append(
            {
                "payload_slot_label": str(slot.label or ""),
                "item_labels": slot_items,
                "other_group_op_ids": sibling_op_ids,
                "disposition": "claimed_by_other_typed_op" if sibling_op_ids else "unclaimed_source_context",
            }
        )
    # Even when every source slot is selected, preserve the typed boundaries:
    # adjacent local labels can otherwise trigger the generic continuation
    # normalizer and merge legally distinct target moments.
    if not excluded_slots and len(selected_indices) < 2:
        return payload, None

    finding = Finding(
        kind=_TYPED_DESCENDANT_PAYLOAD_PROJECTION,
        role="observation",
        stage="_build_group_surface",
        detail={
            "rule_id": _TYPED_DESCENDANT_PAYLOAD_PROJECTION,
            "disposition": "projected_exact_typed_item_slots",
            "target_unit_kind": target_unit_kind,
            "target_norm": target_norm,
            "target_chapter": target_chapter or "",
            "op_ids": tuple(str(op.op_id or "") for op, _target in item_ops),
            "target_items": tuple(sorted(matching)),
            "selected_payload_slot_labels": tuple(str(slot.label or "") for slot in selected_slots),
            "excluded_payload_slots": tuple(excluded_claims),
            "strict_disposition": "record_exact_typed_scope",
        },
        source_statute=source_statute,
        blocking=False,
    )
    return projected, finding


def _group_claims_preceding_cross_heading(
    group_ops: list[AmendmentOp],
) -> bool:
    """Return whether a typed operation owns the preceding cross-heading."""

    return any(
        _group_surface_target_view(op).target_special == "otsikko_edella"
        for op in group_ops
    )


def _withhold_unclaimed_preceding_cross_heading(
    cross_ir: IRNode | None,
    *,
    group_ops: list[AmendmentOp],
    recovered_cross_heading: bool = False,
    source_statute: str,
    target_unit_kind: str,
    target_norm: str,
    target_chapter: Optional[str],
    target_part: Optional[str],
) -> tuple[IRNode | None, Finding | None]:
    """Classify an unclaimed source sibling as context, never op payload.

    Source lookup intentionally returns the ``crossHeading`` immediately before
    a section so a typed ``otsikko_edella`` operation can claim it.  Mere source
    adjacency does not authorize an ordinary section INSERT/REPLACE to add that
    sibling.  Keep the source unit accounted for as a finding and withhold it
    from lowering unless the canonical operation family owns it.
    """

    if (
        cross_ir is None
        or recovered_cross_heading
        or _group_claims_preceding_cross_heading(group_ops)
    ):
        return cross_ir, None
    op_ids = tuple(
        str(op.op_id or "")
        for op in group_ops
        if str(op.op_id or "")
    )
    return None, Finding(
        kind=_PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT,
        role="observation",
        stage="_build_group_surface",
        detail={
            "kind": _PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT,
            "rule_id": _PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT,
            "message": (
                "A source-adjacent preceding cross-heading remained carried "
                "context because no typed otsikko_edella operation claimed it."
            ),
            "target_unit_kind": target_unit_kind,
            "target_norm": target_norm,
            "target_chapter": target_chapter or "",
            "target_part": target_part or "",
            "op_ids": op_ids,
            "source_snippet": irnode_to_text(cross_ir)[:400],
            "strict_disposition": "record",
        },
        source_statute=source_statute,
        blocking=False,
    )


def _renumber_destination_section_label(group_ops: list[AmendmentOp]) -> Optional[str]:
    labels = {
        dest_path["section"]
        for op in group_ops
        if op.op_type == OpType.RENUMBER
        and op.lo is not None
        and op.lo.destination is not None
        and (dest_path := dict(op.lo.destination.path)).get("section")
    }
    if len(labels) != 1:
        return None
    return next(iter(labels))


def _is_sparse_source_shell(node: IRNode | None) -> bool:
    if node is None or node.kind is not IRNodeKind.SECTION:
        return False
    has_omission = any(_is_omission_ir(child) for child in node.children)
    has_substantive_child = any(
        child.kind
        not in {
            IRNodeKind.NUM,
            IRNodeKind.HEADING,
            IRNodeKind.OMISSION,
        }
        and bool(irnode_to_text(child).strip())
        for child in node.children
    )
    return has_omission and not has_substantive_child


def collect_recodification_omission_only_section_shell_pathologies(
    *,
    group_ops: list[AmendmentOp],
    target_unit_kind: str,
    target_norm: str,
    target_chapter: Optional[str],
    target_part: Optional[str],
    source_model: AmendmentSourceModel,
) -> tuple[SourcePathology, ...]:
    """Record source limits for renumber-only destination omission shells."""
    if target_unit_kind != "section":
        return ()
    source_statute = next(
        (str(op.source_statute or "") for op in group_ops if op.source_statute),
        "",
    )
    if not source_statute:
        return ()

    destination_section = _renumber_destination_section_label(group_ops)
    if destination_section is None:
        return ()
    has_same_group_relabel = any(op.op_type == OpType.RENUMBER for op in group_ops)
    if not has_same_group_relabel:
        return ()
    has_destination_payload_op = any(
        op.op_type != OpType.RENUMBER
        and (target := _group_surface_target_view(op)).target_unit_kind == "section"
        and _norm_num_token(target.target_section or "") == _norm_num_token(destination_section)
        for op in group_ops
    )
    if has_destination_payload_op:
        return ()

    destination_payload = source_model.lookup_payload_ir(
        target_unit_kind,
        destination_section,
        None,
        None,
    )
    if not _is_sparse_source_shell(destination_payload.payload_ir):
        return ()

    return (
        build_recodification_omission_only_section_shell_pathology(
            source_statute=source_statute,
            source_target_norm=target_norm,
            destination_target_norm=destination_section,
            target_chapter=target_chapter or "",
            target_part=target_part or "",
        ),
    )


def _is_explicit_whole_section_replace_group(group_ops: list[AmendmentOp]) -> bool:
    if len(group_ops) != 1:
        return False
    op = group_ops[0]
    target = _group_surface_target_view(op)
    return (
        op.op_type == OpType.REPLACE
        and target.target_unit_kind == "section"
        and target.target_paragraph is None
        and not target.target_item
        and not target.target_special
        and (
            not isinstance(op.provenance, Recovered)
            or op.provenance.surface is RecoverySurface.SCOPE
        )
        and not op.target_guessing_provenance_tags
        and bool(op.witness_rule_id)
    )


def _is_single_whole_section_payload_op(group_ops: list[AmendmentOp]) -> bool:
    """Return true only for one explicit whole-section payload operation."""
    if len(group_ops) != 1:
        return False
    op = group_ops[0]
    target = _group_surface_target_view(op)
    return (
        op.op_type in {OpType.REPLACE, OpType.INSERT}
        and target.target_unit_kind == "section"
        and target.target_paragraph is None
        and not target.target_item
        and not target.target_special
    )


def _is_named_row_sectionless_payload_group(group_ops: list[AmendmentOp]) -> bool:
    """Return true for the canonical row-repeal/row-replace pair.

    The pair is the only lowering shape admitted from a sectionless body root:
    both actions name the same explicit section, neither carries a descendant
    facet, and each carries at least one canonical named-row target.  A broad
    section operation is intentionally not admitted once the mixed recognizer
    has split it.
    """
    if len(group_ops) != 2:
        return False
    op_types = {op.op_type for op in group_ops}
    if op_types != {OpType.REPEAL, OpType.REPLACE}:
        return False
    sections = {
        _norm_num_token(_group_surface_target_view(op).target_section or "")
        for op in group_ops
    }
    return (
        len(sections) == 1
        and "" not in sections
        and all(
            _group_surface_target_view(op).target_unit_kind == "section"
            and _group_surface_target_view(op).target_paragraph is None
            and not _group_surface_target_view(op).target_item
            and not _group_surface_target_view(op).target_special
            and bool(op.named_row_targets)
            for op in group_ops
        )
    )


def _is_sectionless_body_payload_group(
    group_ops: list[AmendmentOp],
    amendment_group_ops: tuple[AmendmentOp, ...] = (),
) -> bool:
    """Admit a sectionless wrapper only for the whole amendment shape.

    The payload is one body-level wrapper with no structural section nodes.  A
    per-target compile group must not project that same wrapper into every
    target when the amendment names several sections (an omission-only body is
    especially dangerous: each projected replacement would clear live state).
    ``amendment_group_ops`` is the typed amendment-wide operation set; callers
    that do not have it retain the local, synthetic-test behavior.
    """
    if amendment_group_ops and len(amendment_group_ops) != len(group_ops):
        return False
    return _is_single_whole_section_payload_op(group_ops) or _is_named_row_sectionless_payload_group(
        group_ops
    )


def _single_conflicting_section_payload(
    *,
    source_model: AmendmentSourceModel,
    amendment_group_ops: tuple[AmendmentOp, ...],
    target_norm: str,
    target_chapter: Optional[str],
    target_part: Optional[str],
) -> tuple[str, str, IRNode, IRNode | None] | None:
    target_label = _norm_num_token(target_norm)
    units = tuple(
        unit
        for unit in source_model.observed_body_inventory()
        if unit.kind == "section"
    )
    if len(units) != 1:
        return None
    unit = units[0]
    observed_label = _norm_num_token(unit.label)
    if not observed_label or observed_label == target_label:
        return None
    if any(
        _norm_num_token(target.target_section or "") == observed_label
        for op in amendment_group_ops
        for target in (_group_surface_target_view(op),)
        if target.target_section
    ):
        return None
    unit_chapter = _norm_num_token(unit.chapter_label) if unit.chapter_label else None
    unit_part = _norm_num_token(unit.part_label) if unit.part_label else None
    if target_chapter and unit_chapter and unit_chapter != target_chapter:
        return None
    if target_part and unit_part and unit_part != target_part:
        return None

    observed_payload = source_model.lookup_payload_ir(
        "section",
        observed_label,
        unit_chapter,
        unit_part,
    )
    if observed_payload.lookup_status != "unique" or observed_payload.payload_ir is None:
        return None
    if not irnode_to_text(observed_payload.payload_ir).strip():
        return None
    return observed_label, unit.unit_id, observed_payload.payload_ir, observed_payload.cross_heading_ir


def _relabel_section_payload_root(payload: IRNode, target_norm: str) -> IRNode:
    """Return payload with its root section label aligned to the explicit target."""
    if payload.kind is not IRNodeKind.SECTION:
        return payload
    target_label = _norm_num_token(target_norm)
    children: list[IRNode] = []
    for child in payload.children:
        if child.kind is IRNodeKind.NUM:
            children.append(
                IRNode(
                    kind=child.kind,
                    label=target_label,
                    text=f"{target_label} §",
                    attrs=child.attrs,
                    children=child.children,
                )
            )
            continue
        children.append(child)
    return IRNode(
        kind=payload.kind,
        label=target_label,
        text=payload.text,
        attrs=payload.attrs,
        children=tuple(children),
    )


def _is_pure_section_renumber_group(group_ops: list[AmendmentOp]) -> bool:
    return bool(group_ops) and all(
        op.op_type == OpType.RENUMBER
        and _group_surface_target_view(op).target_unit_kind == "section"
        for op in group_ops
    )


@dataclass(frozen=True, slots=True)
class BuildGroupSurfaceRequest:
    """Typed inputs for compile-group payload surface extraction."""

    group_ops: list[AmendmentOp]
    target_unit_kind: str
    target_norm: str
    target_chapter: Optional[str]
    target_part: Optional[str]
    source_model: AmendmentSourceModel
    # ``None`` is the observation-only surface seam used by isolated source
    # projection callers.  The production compile-group owner passes the
    # typed replay profile explicitly so a proved paired projection can be
    # promoted to a profile-local strict obligation without rescanning source.
    replay_profile: ReplayProfile | None = None
    sparse_omission_tail_claims: tuple[SparseOmissionTailClaim, ...] = ()
    amendment_group_ops: tuple[AmendmentOp, ...] = ()


def build_group_surface(request: BuildGroupSurfaceRequest) -> PhaseResult[GroupSurface]:
    """Stage 1: extract amendment-body payload. Pure of live state.

    Returns a PhaseResult where:
    - ``output``       — ``GroupSurface`` (muutos_ir + cross_ir + source info)
    - ``observations`` — malformed payload shape (missing muutos_ir despite
                         non-trivial ops)
    - ``obligations``  — none produced at this stage
    """
    group_ops = request.group_ops
    target_unit_kind = request.target_unit_kind
    target_norm = request.target_norm
    target_chapter = request.target_chapter
    target_part = request.target_part

    source_statute = next(
        (str(op.source_statute or "") for op in group_ops if op.source_statute),
        "",
    )
    surface_findings: list[Finding] = []

    source_payload = request.source_model.lookup_payload_ir(
        target_unit_kind,
        target_norm,
        target_chapter,
        target_part,
    )
    preceding_cross_heading_recovered = False
    if (
        source_payload.payload_binding is not None
        and source_payload.payload_binding.binding_status
        is PayloadRealizationBindingStatus.PROVED
        and FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID
        in source_payload.payload_binding.proof_refs
    ):
        surface_findings.append(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="_build_group_surface",
                detail={
                    "code": FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID,
                    "rule_id": FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID,
                    "target_unit_kind": target_unit_kind,
                    "target_norm": target_norm,
                    "target_chapter": target_chapter or "",
                    "target_part": target_part or "",
                    "payload_source_address": str(
                        source_payload.payload_binding.payload_source_address
                    ),
                    "message": (
                        "A uniquely bound root-level payload leaf was selected "
                        "for the explicit Finnish structural scope."
                    ),
                    "strict_disposition": "record_exact_typed_scope_reconciliation",
                },
                source_statute=source_statute,
                blocking=False,
            )
        )
    if (
        source_payload.payload_ir is None
        and target_unit_kind == "section"
        and any(
            _group_surface_target_view(op).target_special in {"otsikko", "otsikko_edella"}
            for op in group_ops
        )
    ):
        preceding_heading_payload = (
            request.source_model.lookup_preceding_cross_heading_payload(
                target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
            )
        )
        if (
            preceding_heading_payload.lookup_status == "unique"
            and preceding_heading_payload.cross_heading_ir is not None
            and preceding_heading_payload.payload_binding is not None
            and preceding_heading_payload.payload_binding.binding_status
            is PayloadRealizationBindingStatus.PROVED
        ):
            source_payload = preceding_heading_payload
            preceding_cross_heading_recovered = True
            surface_findings.append(
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="_build_group_surface",
                    detail={
                        "code": FI_PRECEDING_CROSS_HEADING_PAYLOAD_RULE_ID,
                        "rule_id": FI_PRECEDING_CROSS_HEADING_PAYLOAD_RULE_ID,
                        "message": (
                            "A uniquely paired preceding cross-heading supplied "
                            "the explicit heading-facet payload."
                        ),
                        "target_unit_kind": target_unit_kind,
                        "target_norm": target_norm,
                        "target_chapter": target_chapter or "",
                        "target_part": target_part or "",
                        "payload_basis": preceding_heading_payload.payload_basis,
                        "payload_binding": preceding_heading_payload.payload_binding.as_detail(),
                        "strict_disposition": "record_exact_typed_cross_heading",
                    },
                    source_statute=source_statute,
                    blocking=False,
                )
            )
    if (
        source_payload.payload_ir is None
        and target_unit_kind == "section"
        and any(
            op.op_type == OpType.INSERT
            and op.witness_rule_id == _LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID
            for op in group_ops
        )
    ):
        # Legal target scope and source payload scope are distinct typed
        # coordinates here: the live chapter owns the target part, while the
        # amendment XML still carries the payload under its editorial wrapper.
        # Re-select only the exact wrapper (part, chapter, section) proven by
        # the source model; never broaden to a same-labelled sibling.
        wrapper_scope = request.source_model.body_section_wrapper_scope(
            target_norm,
            target_chapter=target_chapter,
        )
        wrapper_part = wrapper_scope[0] if wrapper_scope is not None else None
        if wrapper_part is not None and wrapper_part != target_part:
            wrapper_payload = request.source_model.lookup_payload_ir(
                target_unit_kind,
                target_norm,
                target_chapter,
                wrapper_part,
            )
            if wrapper_payload.lookup_status == "unique" and wrapper_payload.payload_ir is not None:
                source_payload = wrapper_payload
                surface_findings.append(
                    Finding(
                        kind="ELAB.SOURCE_PATHOLOGY",
                        role="observation",
                        stage="_build_group_surface",
                        detail={
                            "code": _SOURCE_PAYLOAD_WRAPPER_SCOPE_REBOUND,
                            "rule_id": _SOURCE_PAYLOAD_WRAPPER_SCOPE_REBOUND,
                            "target_unit_kind": target_unit_kind,
                            "target_norm": target_norm,
                            "target_chapter": target_chapter or "",
                            "target_part": target_part or "",
                            "payload_wrapper_part": wrapper_part,
                            "message": (
                                "Source payload was selected from its exact "
                                "editorial wrapper after legal target scope "
                                "was bound to the unique live chapter owner."
                            ),
                            "strict_disposition": "record",
                        },
                        source_statute=source_statute,
                        blocking=False,
                    )
                )
    flat_dotted_addresses = _flat_dotted_group_target_addresses(
        group_ops,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    if (
        source_payload.payload_ir is None
        and target_unit_kind == "section"
        and flat_dotted_addresses
        and len(flat_dotted_addresses)
        == sum(
            1
            for op in group_ops
            if (
                _group_surface_target_view(op).target_unit_kind == "section"
                and _group_surface_target_view(op).target_paragraph is not None
                and _group_surface_target_view(op).target_item
                and not _group_surface_target_view(op).target_special
                and op.op_type in {OpType.REPLACE, OpType.INSERT}
            )
        )
    ):
        flat_payload = request.source_model.lookup_flat_dotted_body_payload_ir(
            target_norm,
            flat_dotted_addresses,
        )
        if flat_payload.payload_ir is not None:
            source_payload = flat_payload
            surface_findings.append(
                Finding(
                    kind=_FLAT_DOTTED_BODY_PAYLOAD_SURFACE,
                    role="observation",
                    stage="_build_group_surface",
                    detail={
                        "rule_id": "fi.finlex.flat_dotted_body_payload.v1",
                        "target_unit_kind": target_unit_kind,
                        "target_norm": target_norm,
                        "target_chapter": target_chapter or "",
                        "target_part": target_part or "",
                        "target_addresses": [
                            str(address) for address in flat_dotted_addresses
                        ],
                        "payload_basis": flat_payload.payload_basis,
                        "strict_disposition": "record_exact_typed_descendants",
                    },
                    source_statute=source_statute,
                    blocking=False,
                )
            )
    if (
        source_payload.payload_ir is None
        and target_unit_kind == "section"
        and _is_sectionless_body_payload_group(
            group_ops,
            request.amendment_group_ops,
        )
    ):
        sectionless_payload = request.source_model.lookup_sectionless_body_payload_ir(
            target_norm
        )
        if sectionless_payload.payload_ir is not None:
            source_payload = sectionless_payload
            surface_findings.append(
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="_build_group_surface",
                    detail=build_sectionless_body_root_payload_pathology(
                        source_statute=source_statute,
                        target_section=target_norm,
                        target_chapter=target_chapter or "",
                        target_part=target_part or "",
                    ).as_detail(),
                    source_statute=source_statute,
                    blocking=False,
                )
            )
    muutos_ir = source_payload.payload_ir
    cross_ir = source_payload.cross_heading_ir
    if target_unit_kind == "section" and _is_pure_section_renumber_group(group_ops):
        destination_section = _renumber_destination_section_label(group_ops)
        if destination_section and _norm_num_token(destination_section) != target_norm:
            destination_payload = request.source_model.lookup_payload_ir(
                target_unit_kind,
                destination_section,
                None,
                None,
            )
            destination_ir = destination_payload.payload_ir
            if destination_ir is not None and not _is_sparse_source_shell(destination_ir):
                muutos_ir, cross_ir = destination_ir, destination_payload.cross_heading_ir
                surface_findings.append(
                    Finding(
                        kind="ELAB.RENUMBER_DESTINATION_PAYLOAD_SURFACE",
                        role="observation",
                        stage="_build_group_surface",
                        detail={
                            "kind": "ELAB.RENUMBER_DESTINATION_PAYLOAD_SURFACE",
                            "message": (
                                "Pure renumber payload surface selected from the destination "
                                "section rather than the source label."
                            ),
                            "target_unit_kind": target_unit_kind,
                            "source_target_norm": target_norm,
                            "destination_target_norm": destination_section,
                            "target_chapter": target_chapter or "",
                            "target_part": target_part or "",
                        },
                        source_statute=source_statute,
                        blocking=False,
                    )
                )
            elif muutos_ir is not None:
                muutos_ir = None
                cross_ir = None
                surface_findings.append(
                    Finding(
                        kind="ELAB.RENUMBER_SOURCE_LABEL_PAYLOAD_NOT_CLAIMED",
                        role="observation",
                        stage="_build_group_surface",
                        detail={
                            "kind": "ELAB.RENUMBER_SOURCE_LABEL_PAYLOAD_NOT_CLAIMED",
                            "message": (
                                "Pure renumber left same-label source-body payload unclaimed "
                                "because a relabel operation can only claim destination-label text."
                            ),
                            "target_unit_kind": target_unit_kind,
                            "source_target_norm": target_norm,
                            "destination_target_norm": destination_section,
                            "target_chapter": target_chapter or "",
                            "target_part": target_part or "",
                        },
                        source_statute=source_statute,
                        blocking=False,
                    )
                )
    if (
        muutos_ir is None
        and target_unit_kind == "section"
        and _is_explicit_whole_section_replace_group(group_ops)
    ):
        conflicting_payload = _single_conflicting_section_payload(
            source_model=request.source_model,
            amendment_group_ops=request.amendment_group_ops,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if conflicting_payload is not None:
            observed_label, source_unit_id, muutos_ir, cross_ir = conflicting_payload
            muutos_ir = _relabel_section_payload_root(muutos_ir, target_norm)
            pathology = build_body_section_label_mismatch_payload_pathology(
                source_statute=source_statute,
                target_unit_kind=cast(TargetUnitKind, target_unit_kind),
                target_section=target_norm,
                target_chapter=target_chapter or "",
                observed_section=observed_label,
                source_unit_id=source_unit_id,
            )
            surface_findings.append(
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="_build_group_surface",
                    detail=pathology.as_detail(),
                    source_statute=source_statute,
                    blocking=False,
                )
            )
    sparse_tail_claim = sparse_tail_claim_for_target(
        request.sparse_omission_tail_claims,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    if muutos_ir is None and target_unit_kind == "section" and sparse_tail_claim is not None:
        muutos_ir = sparse_tail_claim.payload_section_ir()
        cross_ir = None
        surface_findings.append(
            Finding(
                kind=SPARSE_OMISSION_TAIL_CLAIM_RULE,
                role="observation",
                stage="_build_group_surface",
                detail={
                    "message": (
                        "Explicit descendant target uses the unique post-omission "
                        "subsection payload carried by another claimed source section."
                    ),
                    **sparse_tail_claim.detail(),
                },
                source_statute=source_statute,
                blocking=False,
            )
        )
    if target_unit_kind == "section":
        destination_section = _renumber_destination_section_label(group_ops)
        has_same_group_relabel = any(op.op_type == OpType.RENUMBER for op in group_ops)
        has_followup_payload_op = any(
            op.op_type != OpType.RENUMBER
            and (target := _group_surface_target_view(op)).target_unit_kind == "section"
            and not (
                has_same_group_relabel
                and op.op_type == OpType.REPLACE
                and _norm_num_token(target.target_section or "") == target_norm
                and target.target_paragraph is None
                and not target.target_item
                and not target.target_special
                and target.target_chapter == target_chapter
                and target.target_part == target_part
            )
            for op in group_ops
        )
        source_shell = _is_sparse_source_shell(muutos_ir)
        source_surface = "missing" if muutos_ir is None else "sparse_omission_shell"
        if destination_section is not None and has_followup_payload_op and (muutos_ir is None or source_shell):
            destination_payload = request.source_model.lookup_payload_ir(
                target_unit_kind,
                destination_section,
                None,
                None,
            )
            destination_ir = destination_payload.payload_ir
            destination_cross_ir = destination_payload.cross_heading_ir
            if destination_ir is not None and not _is_sparse_source_shell(destination_ir):
                muutos_ir, cross_ir = destination_ir, destination_cross_ir
                surface_findings.append(
                    Finding(
                        kind="ELAB.RECODIFICATION_DESTINATION_PAYLOAD_SURFACE",
                        role="observation",
                        stage="_build_group_surface",
                        detail={
                            "kind": "ELAB.RECODIFICATION_DESTINATION_PAYLOAD_SURFACE",
                            "message": (
                                "Same-group recodification payload surface selected from the destination "
                                "section because the source-number body is absent or an omission shell."
                            ),
                            "target_unit_kind": target_unit_kind,
                            "source_target_norm": target_norm,
                            "destination_target_norm": destination_section,
                            "target_chapter": target_chapter or "",
                            "target_part": target_part or "",
                            "source_surface": source_surface,
                        },
                        source_statute=source_statute,
                        blocking=False,
                    )
                )
    paired_payload_normalization_facts = ()
    paired_payload_profile = (
        request.source_model.payload_tree is not None
        and request.source_model.payload_language is not None
        and request.source_model.payload_language.value != "fi"
    )
    if muutos_ir is not None and source_statute and paired_payload_profile:
        # Parse source-language flat marker runs before projection.  The
        # expression profile keeps source slots separate; FI operation
        # structure remains the only owner of legal hierarchy and target scope.
        muutos_ir, paired_payload_normalization_facts = normalize_source_ir(
            muutos_ir,
            source_statute,
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=True,
            profile=SourceNormalizationProfile.EXPRESSION_PAYLOAD,
        )
        for normalization_fact in paired_payload_normalization_facts:
            finding_kind = source_normalization_fact_finding_kind(
                normalization_fact.kind_value
            )
            if finding_kind is None:
                continue
            surface_findings.append(
                Finding(
                    kind=finding_kind,
                    role="observation",
                    stage="_build_group_surface",
                    detail={
                        "rule_id": normalization_fact.kind_value,
                        "basis": str(normalization_fact.basis),
                        "before": normalization_fact.before,
                        "after": normalization_fact.after,
                        "explanation": normalization_fact.explanation,
                        "path": normalization_fact.path,
                        "strict_disposition": "record_source_normalization",
                    },
                    source_statute=source_statute,
                    blocking=False,
                )
            )

    projection_target_subsection = _single_plain_subsection_target(group_ops)
    if any(op.op_type in {OpType.REPLACE, OpType.INSERT} for op in group_ops):
        # A paired body projection is a replacement/insert payload seam.  A
        # repeal, renumber, or metadata-only group may still have a Swedish
        # source alias in the shared body inventory, but that text is not a
        # replacement payload and must not trigger a structure residual.
        structure_projection = request.source_model.project_expression_payload_operation_structure(
            target_unit_kind,
            target_norm,
            target_chapter,
            target_part,
            projection_target_subsection or "",
            muutos_ir,
        )
    else:
        structure_projection = ExpressionPayloadStructureProjection(
            projection_status="not_applicable"
        )
    if structure_projection.projection_status != "not_applicable":
        surface_findings.append(
            Finding(
                kind=_PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION,
                role="observation",
                stage="_build_group_surface",
                detail=structure_projection.as_detail(),
                source_statute=source_statute,
                blocking=False,
            )
        )
    if structure_projection.proved:
        muutos_ir = structure_projection.payload_ir

    muutos_ir, descendant_projection_finding = _project_typed_descendant_item_payload(
        muutos_ir,
        group_ops=group_ops,
        amendment_group_ops=request.amendment_group_ops,
        source_statute=source_statute,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
    )
    if descendant_projection_finding is not None:
        surface_findings.append(descendant_projection_finding)
    paired_boundary_preservation = (
        _paired_payload_requires_explicit_subsection_boundaries(
            source_model=request.source_model,
            payload=muutos_ir,
            group_ops=group_ops,
        )
    )
    if paired_boundary_preservation:
        surface_findings.append(
            Finding(
                kind=_PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES,
                role="observation",
                stage="_build_group_surface",
                detail={
                    "rule_id": _PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES,
                    "disposition": "preserved_explicit_source_slots",
                    "payload_language": request.source_model.payload_language.value
                    if request.source_model.payload_language is not None
                    else "",
                    "target_unit_kind": target_unit_kind,
                    "target_norm": target_norm,
                    "target_chapter": target_chapter or "",
                    "op_ids": tuple(str(op.op_id or "") for op in group_ops),
                    "payload_slot_labels": tuple(
                        str(child.label or "")
                        for child in muutos_ir.children
                        if child.kind is IRNodeKind.SUBSECTION
                    )
                    if muutos_ir is not None
                    else (),
                    "strict_disposition": "record_exact_typed_scope",
                },
                source_statute=source_statute,
                blocking=False,
            )
        )
    preserve_explicit_subsection_boundaries = (
        descendant_projection_finding is not None
        and descendant_projection_finding.detail.get("disposition")
        == "projected_exact_typed_item_slots"
    ) or paired_boundary_preservation or structure_projection.proved
    if muutos_ir is not None and source_statute:
        muutos_ir, _ = normalize_source_ir(
            muutos_ir,
            source_statute,
            allow_dotted_paragraph_subsection_promotion=False,
            preserve_explicit_subsection_boundaries=preserve_explicit_subsection_boundaries,
            profile=(
                SourceNormalizationProfile.EXPRESSION_PAYLOAD
                if paired_payload_profile
                else SourceNormalizationProfile.NATIVE_FINLEX
            ),
        )
    cross_ir, cross_heading_context_finding = (
        _withhold_unclaimed_preceding_cross_heading(
            cross_ir,
            group_ops=group_ops,
            recovered_cross_heading=preceding_cross_heading_recovered,
            source_statute=source_statute,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
    )
    if cross_heading_context_finding is not None:
        surface_findings.append(cross_heading_context_finding)
    group_surface = _build_group_surface_factory(
        body_ir=muutos_ir,
        cross_heading_ir=cross_ir,
        source_statute=source_statute,
        target_unit_kind=cast(TargetUnitKind, target_unit_kind),
        target_norm=target_norm,
        target_chapter=target_chapter,
    )

    b = PhaseBuilder()
    if surface_findings:
        b.add_findings(tuple(surface_findings))
    if group_surface.body_ir is None and any(op.op_type not in (OpType.REPEAL, "ADD_HEADING") for op in group_ops):
        b.add_findings((
            Finding(
                kind="ELAB.MISSING_PAYLOAD_SURFACE",
                role="observation",
                stage="_build_group_surface",
                detail={
                    "target_unit_kind": target_unit_kind,
                    "target_norm": target_norm,
                    "target_chapter": target_chapter or "",
                    "op_count": len(group_ops),
                },
                source_statute=source_statute,
                blocking=False,
            ),
        ))
    return b.finish(group_surface)


_BuildGroupSurfaceRequest = BuildGroupSurfaceRequest
_build_group_surface = build_group_surface
