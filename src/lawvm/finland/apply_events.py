"""Mutation-event helpers for Finland apply.

This module isolates the apply-time observability surface from the execution
helpers so `apply.py` can shrink without changing the public compatibility
surface.  The helpers here are pure formatting/recording utilities: they do
not read live replay state or mutate IR.
"""

from collections.abc import Iterable
from typing import Any

from lawvm.core.mutation_accounting import (
    MUTATION_ACCOUNTING_HARD_CODES,
    MutationAccountingResult as ApplyMutationAccountingResult,
    MutationInvariantReport as ApplyMutationInvariantReport,
    analyze_mutation_invariant_reports as _analyze_mutation_invariant_reports,
    analyze_mutation_invariant_reports as analyze_apply_mutation_invariant_reports,
    build_mutation_invariant_reports as _build_mutation_invariant_reports,
    check_mutation_invariant_reports as check_apply_mutation_invariant_reports,
)
from lawvm.core.mutation_boundary import RenumberedTreePaths, TreePath, TreePaths
from lawvm.core.mutation_events import (
    DeclaredMutationAllowance,
    MutationEvent as ApplyMutationEvent,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.tree_ops import Path
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.ops import AmendmentOp, ResolvedOp
from lawvm.finland.fallback_op_ids import intrinsic_operation_id_v1
from lawvm.core.mutation_events import mutation_event_touched_paths
from lawvm.finland._receipt_path_norm import (
    fi_mutation_boundary_strip_prefix_for_event_paths,
)

# Exact source-owned heading payload carried through a subsection dispatch.  The
# payload parser proves this projection before apply; the allowance exists only
# so the shared per-op mutation-boundary gate can account for that typed sibling
# path without widening every descendant operation to its enclosing section.
FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID = (
    "fi.apply.subsection_heading_payload_projection.v1"
)


def build_apply_mutation_invariant_reports(
    events: Iterable[ApplyMutationEvent],
    *,
    parent_boundary_helpers: frozenset[str] = frozenset(
        {"apply_op", "_apply_legacy_dispatch"}
    ),
    parent_boundary_actions: frozenset[str] = frozenset({"insert", "move"}),
) -> tuple[ApplyMutationInvariantReport, ...]:
    """Build FI reports in the canonical legal-address coordinate frame.

    FI storage may add one unlabeled body ``hcontainer`` wrapper.  It is a
    transport coordinate, not a legal target, so project that exact prefix at
    the shared accounting waist rather than teaching any Swedish lane about
    wrapper-shaped addresses.
    """

    materialized = tuple(events)
    touched_paths = tuple(
        path
        for event in materialized
        for path in mutation_event_touched_paths(event)
    )
    return _build_mutation_invariant_reports(
        materialized,
        parent_boundary_helpers=parent_boundary_helpers,
        parent_boundary_actions=parent_boundary_actions,
        strip_root_prefix=fi_mutation_boundary_strip_prefix_for_event_paths(
            touched_paths
        ),
    )


def analyze_apply_mutation_accounting(
    events: Iterable[ApplyMutationEvent],
    *,
    parent_boundary_helpers: frozenset[str] = frozenset(
        {"apply_op", "_apply_legacy_dispatch"}
    ),
    parent_boundary_actions: frozenset[str] = frozenset({"insert", "move"}),
) -> list[ApplyMutationAccountingResult]:
    """Analyze FI events after the shared wrapper-coordinate projection."""

    return _analyze_mutation_invariant_reports(
        build_apply_mutation_invariant_reports(
            events,
            parent_boundary_helpers=parent_boundary_helpers,
            parent_boundary_actions=parent_boundary_actions,
        )
    )


def check_apply_mutation_accounting(
    events: Iterable[ApplyMutationEvent],
    *,
    parent_boundary_helpers: frozenset[str] = frozenset(
        {"apply_op", "_apply_legacy_dispatch"}
    ),
    parent_boundary_actions: frozenset[str] = frozenset({"insert", "move"}),
) -> list[str]:
    """Return hard FI accounting violations after wrapper projection."""

    return [
        result.as_violation_string()
        for result in analyze_apply_mutation_accounting(
            events,
            parent_boundary_helpers=parent_boundary_helpers,
            parent_boundary_actions=parent_boundary_actions,
        )
        if result.code in MUTATION_ACCOUNTING_HARD_CODES
    ]


def _path_to_tuple(path: Path | None) -> TreePath | None:
    if path is None:
        return None
    return tuple((str(kind), str(label)) for kind, label in path)


def _resolved_target_path_for_event(
    op: AmendmentOp,
    sec_path: Path | None,
) -> TreePath | None:
    if sec_path is None:
        return None
    resolved: TreePath = tuple(sec_path)
    paragraph_label: str | None = None
    item_label: str | None = None
    for segment in op.target_selector.relative_path[1:]:
        if segment.kind == "subsection":
            paragraph_label = segment.label
        elif segment.kind == "item":
            item_label = segment.label
    if paragraph_label is not None:
        resolved = resolved + (("subsection", paragraph_label),)
    if item_label is not None:
        resolved = resolved + (("paragraph", item_label),)
    if op.target_selector.special_raw is not None:
        resolved = resolved + (("special", op.target_selector.special_raw),)
    return _path_to_tuple(resolved)


def _resolved_target_path_for_rop_event(
    rop: ResolvedOp,
    sec_path: Path | None,
) -> TreePath | None:
    """Resolve mutation-event target identity from late-waist fields.

    When the resolver bound a concrete section node (``sec_path``), derive the
    event's declared path from that *resolved* location rather than the op's
    nominal compiled address.  The nominal address can carry a stale/unqualified
    chapter (flat-numbered statutes, renumber, hoist) while the bound node lives
    under a different chapter; preferring ``sec_path`` keeps the declared path
    fully rooted at the node the write actually landed on.  Any subsection/item/
    special suffix the nominal address declares below the section is grafted onto
    the resolved section path so the event path stays fully chapter-qualified.
    """
    if sec_path is not None:
        return _rooted_target_path_from_resolved_section(rop, sec_path)
    return _target_address_path_for_rop_event(rop)


def _rooted_target_path_from_resolved_section(
    rop: ResolvedOp,
    sec_path: Path,
) -> TreePath | None:
    """Graft the nominal address' below-section suffix onto the resolved section path."""
    resolved = _path_to_tuple(sec_path)
    if resolved is None:
        return None
    return resolved + _below_section_suffix_for_rop(rop)


def _below_section_suffix_for_rop(rop: ResolvedOp) -> TreePath:
    """Return the subsection/item/special steps below the section level.

    Sourced from the op's resolved target address so the suffix matches what the
    helper resolved against, but stripped of everything up to and including the
    section step (the section identity comes from the resolved ``sec_path``).
    """
    address = rop.resolved_target_address
    if address is None or not address.path:
        return ()
    path = tuple((str(kind), str(label)) for kind, label in address.path)
    section_indices = [index for index, (kind, _label) in enumerate(path) if kind == "section"]
    if not section_indices:
        return ()
    return path[section_indices[-1] + 1 :]


def landed_section_event_path(
    result_state,
    *,
    section_label: str | None,
    chapter_label: str | None,
    part_label: str | None,
) -> TreePath | None:
    """Resolve a section in the post-apply tree, for mutation-event declaration.

    The nominal compiled address can disagree with the live tree about
    container shape: a "2 luku 69a §" citation carries no part step, and an
    address enriched from the consolidated base can carry a part step the live
    tree does not have (yet). Mutation events must declare the path the write
    actually landed on, so resolve in the result tree, progressively dropping
    scope when the scoped lookup finds nothing (a part/chapter label that does
    not exist in the live tree). A lookup that binds a different same-labeled
    node than the write touched cannot mask anything: the observed-vs-declared
    cross-check still fires on the unexplained observed path.
    """
    if not section_label:
        return None
    scopes: list[tuple[str | None, str | None]] = [(chapter_label, part_label)]
    if part_label:
        scopes.append((chapter_label, None))
    if chapter_label:
        scopes.append((None, None))
    for chapter_scope, part_scope in scopes:
        path = result_state.find_section_path(section_label, chapter_scope, part_scope)
        if path is not None:
            return _path_to_tuple(path)
    return None


def _target_address_path_for_rop_event(
    rop: ResolvedOp,
    path_hint: Path | None = None,
) -> TreePath | None:
    """Resolve mutation-event identity from the effective ResolvedOp target address."""
    address = rop.resolved_target_address
    if address is not None and address.path:
        return _path_to_tuple(address.path)
    return _path_to_tuple(path_hint)


def _emit_apply_mutation_event(
    mutation_events_out: list[ApplyMutationEvent] | None,
    *,
    op: AmendmentOp,
    helper: str,
    outcome: str,
    resolved_target_path: TreePath | None = None,
    parent_path: TreePath | None = None,
    declared_allowances: tuple[DeclaredMutationAllowance, ...] = (),
    consumed_paths: TreePaths = (),
    created_paths: TreePaths = (),
    removed_paths: TreePaths = (),
    replaced_paths: TreePaths = (),
    renumbered_paths: RenumberedTreePaths = (),
    placeholder_created_paths: TreePaths = (),
    placeholder_consumed_paths: TreePaths = (),
    used_fallback_tags: tuple[str, ...] = (),
    failure_reason: str = "",
    reason_code: str = "",
) -> None:
    if mutation_events_out is None:
        return
    mutation_events_out.append(
        ApplyMutationEvent(
            op_id=op.op_id,
            source_statute=op.source_statute,
            action=op.op_type.lower(),
            helper=helper,
            outcome=outcome,
            intrinsic_operation_id=intrinsic_operation_id_v1(
                op.lo,
                source_statute=op.source_statute,
            ),
            operation_parse_witness=(
                op.lo.parse_witness if op.lo is not None else None
            ),
            resolved_target_path=resolved_target_path,
            parent_path=parent_path,
            declared_allowances=declared_allowances,
            consumed_paths=consumed_paths,
            created_paths=created_paths,
            removed_paths=removed_paths,
            replaced_paths=replaced_paths,
            renumbered_paths=renumbered_paths,
            placeholder_created_paths=placeholder_created_paths,
            placeholder_consumed_paths=placeholder_consumed_paths,
            used_fallback_tags=used_fallback_tags,
            failure_reason=failure_reason,
            reason_code=reason_code,
        )
    )


def _emit_apply_mutation_event_for_rop(
    mutation_events_out: list[ApplyMutationEvent] | None,
    *,
    rop: ResolvedOp,
    helper: str,
    outcome: str,
    resolved_target_path: TreePath | None = None,
    parent_path: TreePath | None = None,
    declared_allowances: tuple[DeclaredMutationAllowance, ...] = (),
    consumed_paths: TreePaths = (),
    created_paths: TreePaths = (),
    removed_paths: TreePaths = (),
    replaced_paths: TreePaths = (),
    renumbered_paths: RenumberedTreePaths = (),
    placeholder_created_paths: TreePaths = (),
    placeholder_consumed_paths: TreePaths = (),
    used_fallback_tags: tuple[str, ...] = (),
    failure_reason: str = "",
    reason_code: str = "",
) -> None:
    """Emit a mutation event from late-waist fields without consulting AmendmentOp."""
    if mutation_events_out is None:
        return
    effective_declared_allowances = declared_allowances
    if not effective_declared_allowances and rop.uses_uncovered_body_recovery:
        allowed_paths = tuple(
            path
            for path in (resolved_target_path, parent_path)
            if path
        )
        effective_declared_allowances = (
            DeclaredMutationAllowance(
                kind="recovery",
                paths=allowed_paths,
                rule_id="uncovered_body_recovery",
            ),
        )
    mutation_events_out.append(
        ApplyMutationEvent(
            op_id=rop.op_id or "",
            source_statute=rop.resolved_source_statute,
            action=rop.resolved_action_type.lower(),
            helper=helper,
            outcome=outcome,
            intrinsic_operation_id=intrinsic_operation_id_v1(
                rop.op.lo,
                source_statute=rop.resolved_source_statute,
            ),
            operation_parse_witness=(
                rop.op.lo.parse_witness if rop.op.lo is not None else None
            ),
            resolved_target_path=resolved_target_path,
            parent_path=parent_path,
            declared_allowances=effective_declared_allowances,
            consumed_paths=consumed_paths,
            created_paths=created_paths,
            removed_paths=removed_paths,
            replaced_paths=replaced_paths,
            renumbered_paths=renumbered_paths,
            placeholder_created_paths=placeholder_created_paths,
            placeholder_consumed_paths=placeholder_consumed_paths,
            used_fallback_tags=used_fallback_tags,
            failure_reason=failure_reason,
            reason_code=reason_code,
        )
    )


def _emit_apply_mutation_event_from_legal_operation(
    mutation_events_out: list[ApplyMutationEvent] | None,
    *,
    legal_operation: LegalOperation,
    source_statute: str,
    helper: str,
    outcome: str,
    resolved_target_path: TreePath | None = None,
    parent_path: TreePath | None = None,
    declared_allowances: tuple[DeclaredMutationAllowance, ...] = (),
    consumed_paths: TreePaths = (),
    created_paths: TreePaths = (),
    removed_paths: TreePaths = (),
    replaced_paths: TreePaths = (),
    renumbered_paths: RenumberedTreePaths = (),
    placeholder_created_paths: TreePaths = (),
    placeholder_consumed_paths: TreePaths = (),
    used_fallback_tags: tuple[str, ...] = (),
    failure_reason: str = "",
    reason_code: str = "",
) -> None:
    """Emit a mutation event from a landed LegalOperation, not AmendmentOp.lo."""

    if mutation_events_out is None:
        return
    if type(legal_operation) is not LegalOperation:
        raise TypeError("receipt-derived serving event requires LegalOperation")
    if type(source_statute) is not str:
        raise TypeError("source_statute must be a string")
    mutation_events_out.append(
        ApplyMutationEvent(
            op_id=legal_operation.op_id,
            source_statute=source_statute,
            action=legal_operation.action.value.lower(),
            helper=helper,
            outcome=outcome,
            intrinsic_operation_id=intrinsic_operation_id_v1(
                legal_operation,
                source_statute=source_statute,
            ),
            operation_parse_witness=legal_operation.parse_witness,
            resolved_target_path=resolved_target_path,
            parent_path=parent_path,
            declared_allowances=declared_allowances,
            consumed_paths=consumed_paths,
            created_paths=created_paths,
            removed_paths=removed_paths,
            replaced_paths=replaced_paths,
            renumbered_paths=renumbered_paths,
            placeholder_created_paths=placeholder_created_paths,
            placeholder_consumed_paths=placeholder_consumed_paths,
            used_fallback_tags=used_fallback_tags,
            failure_reason=failure_reason,
            reason_code=reason_code,
        )
    )


def _emit_apply_mutation_event_from_receipt(
    mutation_events_out: list[ApplyMutationEvent] | None,
    *,
    receipt: WriteReceipt,
    outcome: str,
    rop: ResolvedOp | None = None,
    op: AmendmentOp | None = None,
    legal_operation: LegalOperation | None = None,
    source_statute: str = "",
    used_fallback_tags: tuple[str, ...] = (),
) -> None:
    """Derive the op's mutation event from its WriteReceipt.

    Contract §4: ApplyMutationEvent rows are DERIVED from the receipt, not
    assembled independently — one producer, many projections. The declared
    paths therefore reflect the landed footprint the helper recorded at the
    write, and every named recovery/migration rule on the receipt becomes a
    declared allowance covering that footprint.
    """
    identities = (rop is not None, op is not None, legal_operation is not None)
    if sum(identities) != 1:
        raise ValueError(
            "receipt-derived mutation event requires exactly one of rop, op, "
            "or legal_operation identity"
        )
    footprint = receipt.declared_footprint()
    declared_allowances = tuple(
        DeclaredMutationAllowance(kind="recovery_path", paths=footprint, rule_id=rule_id)
        for rule_id in receipt.recovery_rule_ids
    ) + tuple(
        DeclaredMutationAllowance(kind="migration_path", paths=footprint, rule_id=rule_id)
        for rule_id in receipt.migration_rule_ids
    )
    landed = receipt.landed_primary_path
    shared_fields: dict[str, Any] = dict(
        helper=receipt.helper,
        outcome=outcome,
        resolved_target_path=landed,
        parent_path=(landed[:-1] if landed else None),
        declared_allowances=declared_allowances,
        consumed_paths=receipt.consumed_paths,
        created_paths=receipt.created_paths,
        removed_paths=receipt.removed_paths,
        replaced_paths=receipt.replaced_paths,
        renumbered_paths=receipt.renumbered_paths,
        placeholder_created_paths=receipt.placeholder_created_paths,
        placeholder_consumed_paths=receipt.placeholder_consumed_paths,
        used_fallback_tags=used_fallback_tags,
    )
    if legal_operation is not None:
        _emit_apply_mutation_event_from_legal_operation(
            mutation_events_out,
            legal_operation=legal_operation,
            source_statute=source_statute,
            **shared_fields,
        )
        return
    if rop is not None:
        _emit_apply_mutation_event_for_rop(mutation_events_out, rop=rop, **shared_fields)
        return
    if op is None:
        raise AssertionError("invariant violated: op is not None")
    _emit_apply_mutation_event(mutation_events_out, op=op, **shared_fields)


__all__ = [
    "ApplyMutationEvent",
    "ApplyMutationAccountingResult",
    "ApplyMutationInvariantReport",
    "DeclaredMutationAllowance",
    "TreePath",
    "TreePaths",
    "RenumberedTreePaths",
    "build_apply_mutation_invariant_reports",
    "analyze_apply_mutation_invariant_reports",
    "analyze_apply_mutation_accounting",
    "check_apply_mutation_invariant_reports",
    "check_apply_mutation_accounting",
    "_path_to_tuple",
    "_resolved_target_path_for_event",
    "_resolved_target_path_for_rop_event",
    "_rooted_target_path_from_resolved_section",
    "_below_section_suffix_for_rop",
    "_target_address_path_for_rop_event",
    "_emit_apply_mutation_event",
    "_emit_apply_mutation_event_for_rop",
    "_emit_apply_mutation_event_from_receipt",
    "_emit_apply_mutation_event_from_legal_operation",
]
