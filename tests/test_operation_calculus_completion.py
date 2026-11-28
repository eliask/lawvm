"""Focused CO2--CO7 tests for the passive canonical-operation carriers."""

from dataclasses import replace

import pytest

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    OPERATION_CLOSURE_OBSERVED_FINDING_CODE,
    OPERATION_CLOSURE_REQUIRED_FINDING_CODE,
    OPERATION_FOOTPRINT_REQUIRED_FINDING_CODE,
    ApplyProfile,
    MaterializeResult,
    NoOpRecord,
    apply_op,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.operation_account import (
    AccountResidualCode,
    DeclaredFootprint,
    FootprintComparisonStatus,
    NeutralTransitionAccount,
    ObservedFootprint,
    build_neutral_transition_account,
    compare_footprints,
)
from lawvm.core.operation_calculus import (
    OperationOutcome,
    OperationOutcomeDisposition,
    OperationOutcomeSubtype,
)
from lawvm.core.operation_closure import (
    ClosureIssueCode,
    OperationFamily,
    close_operation,
)
from lawvm.core.operation_dependencies import (
    ClosedOperationDependencyInput,
    ConflictStatus,
    DependencyIssueCode,
    OperationDependencyEvidence,
    OperationOrderRecord,
    build_dependency_graph,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import FacetKind, IRNodeKind

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _source(
    *,
    clause: str,
    effective: str = "2025-01-01",
    statute_id: str = "act/2025",
) -> OperationSource:
    raw = clause.encode("utf-8")
    anchor = compute_source_anchor(
        source_artifact_id=f"{statute_id}.xml",
        raw_bytes=raw,
        clause_text=clause,
    )
    assert anchor is not None
    return OperationSource(
        statute_id=statute_id,
        effective=effective,
        raw_text=clause,
        source_anchor=anchor,
    )


def _replace(
    label: str,
    text: str,
    *,
    clause: str | None = None,
    effective: str = "2025-01-01",
    group_id: str | None = None,
) -> LegalOperation:
    clause_value = clause or f"replace section {label}"
    return LegalOperation(
        op_id=f"replace-{label}-{text}",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", label),)),
        payload=_section(label, text),
        source=_source(clause=clause_value, effective=effective),
        group_id=group_id,
    )


def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(_section("1", "old one"), _section("2", "old two")),
    )


def _replace_target(before: IRNode, operation: LegalOperation) -> MaterializeResult[IRNode]:
    path = tree_ops.find(before, "section", operation.target.leaf_label())
    assert path is not None
    assert operation.payload is not None
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, operation.payload))


def test_family_aware_closure_is_closed_only_with_typed_source_and_payload() -> None:
    result = close_operation(_replace("1", "new one"))

    assert result.is_closed()
    assert result.closed is not None
    assert result.closed.family is OperationFamily.REPLACE_NODE
    assert result.closed.occurrence_id()
    assert result.replay_authorized is False

    missing_payload = LegalOperation(
        op_id="missing-payload",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=_source(clause="replace section 1"),
    )
    blocked = close_operation(missing_payload)
    assert blocked.is_blocked()
    assert blocked.blocked is not None
    assert ClosureIssueCode.PAYLOAD_REQUIRED in {
        residual.code for residual in blocked.blocked.residuals
    }


def test_apply_reuses_closure_owned_identity_carrier() -> None:
    operation = _replace("1", "new one")
    result = apply_op(
        _body(),
        operation,
        provenance=operation.source,
        profile=ApplyProfile(
            jurisdiction="synthetic-closure-identity",
            materializer=_replace_target,
            closure_mode="block",
            boundary_mode="off",
            emit_receipts=False,
        ),
    )

    assert result.operation_closure.closed is not None
    assert result.outcome.operation_identity is result.operation_closure.closed.identity


def test_closure_does_not_treat_bare_text_patch_or_meta_as_executable() -> None:
    bare_text_patch = LegalOperation(
        op_id="bare-text",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        source=_source(clause="patch section 1"),
    )
    blocked_patch = close_operation(bare_text_patch)
    assert blocked_patch.is_blocked()
    assert blocked_patch.blocked is not None
    assert ClosureIssueCode.TEXT_PATCH_REQUIRED in {
        residual.code for residual in blocked_patch.blocked.residuals
    }


def test_concrete_facet_closure_stays_blocked_until_apply_owner_exists() -> None:
    """A typed facet must not masquerade as a whole-node replacement."""

    operation = replace(
        _replace("1", "new heading"),
        target=LegalAddress(
            path=(("section", "1"),),
            special=FacetKind.HEADING,
        ),
        payload=IRNode(kind=IRNodeKind.HEADING, text="new heading"),
    )

    result = close_operation(operation)

    assert result.is_blocked()
    assert result.blocked is not None
    assert ClosureIssueCode.FACET_REPLAY_UNSUPPORTED in {
        residual.code for residual in result.blocked.residuals
    }

    legacy = replace(
        operation,
        action=StructuralAction.HEADING_REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
    )
    legacy_result = close_operation(legacy)
    assert legacy_result.is_blocked()
    assert legacy_result.blocked is not None
    assert ClosureIssueCode.FACET_REPLAY_UNSUPPORTED in {
        residual.code for residual in legacy_result.blocked.residuals
    }


def test_strict_concrete_facet_closure_blocks_before_materializer() -> None:
    operation = replace(
        _replace("1", "new heading"),
        target=LegalAddress(
            path=(("section", "1"),),
            special=FacetKind.HEADING,
        ),
        payload=IRNode(kind=IRNodeKind.HEADING, text="new heading"),
    )
    calls: list[str] = []

    def must_not_run(before: IRNode, _operation: LegalOperation) -> MaterializeResult[IRNode]:
        calls.append("materialized")
        return MaterializeResult(new_state=before)

    result = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic-facet-blocker",
            materializer=must_not_run,
            closure_mode="block",
            boundary_mode="off",
            emit_receipts=True,
        ),
    )

    assert calls == []
    assert result.applied is False
    assert result.operation_closure.is_blocked()
    assert any(
        residual.code == "operation_closure:facet_replay_unsupported"
        for residual in result.outcome.residuals
    )


def test_declared_and_observed_footprint_checks_only_typed_paths() -> None:
    operation = _replace("1", "new one")
    declared = DeclaredFootprint.from_operation(operation)
    target_path: TreePath = (("section", "1"),)
    observed = ObservedFootprint(
        changed_paths=(target_path,),
        source="tree_diff",
    )
    clean = compare_footprints(declared, observed)
    assert clean.status is FootprintComparisonStatus.PROVED
    assert clean.holds()

    escaped = compare_footprints(
        declared,
        ObservedFootprint(
            changed_paths=(target_path, (("section", "2"),)),
            source="tree_diff",
        ),
    )
    assert escaped.status is FootprintComparisonStatus.VIOLATED
    assert escaped.unexplained_paths == ((("section", "2"),),)

    missing_expected = compare_footprints(
        DeclaredFootprint(
            target_paths=(target_path, (("section", "2"),)),
        ),
        observed,
    )
    assert missing_expected.status is FootprintComparisonStatus.VIOLATED
    assert missing_expected.unobserved_paths == ((("section", "2"),),)


def test_neutral_account_composes_live_apply_outcome_and_receipt() -> None:
    operation = _replace("1", "new one")
    applied = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.write_receipt is not None
    declared = DeclaredFootprint.from_operation(operation)
    observed = ObservedFootprint(
        changed_paths=applied.write_receipt.declared_footprint(),
        source="receipt",
    )
    account = build_neutral_transition_account(
        operation=operation,
        identity=applied.operation_identity,
        outcome=applied.outcome,
        declared_footprint=declared,
        observed_footprint=observed,
        receipt=applied.write_receipt,
    )
    assert isinstance(account, NeutralTransitionAccount)
    assert account.qualified()
    assert account.account_root.startswith("sha256:")
    assert account.replay_authorized is False


def test_live_outcome_carrier_rejects_inconsistent_disposition_subtype_matrix() -> None:
    operation = _replace("1", "new one")
    applied = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )

    # Start with the real production outcome and tamper only with its typed
    # subtype.  Reconstructing the carrier must fail at the owner boundary;
    # a forged success must not reach account or CNF consumers.
    with pytest.raises(ValueError, match="disposition/subtype matrix mismatch"):
        replace(
            applied.outcome,
            disposition=OperationOutcomeDisposition.APPLIED,
            subtype=OperationOutcomeSubtype.DECLARED_NOOP,
        )

    assert isinstance(applied.outcome, OperationOutcome)


def test_neutral_account_keeps_receipt_mismatch_and_outcome_totality_visible() -> None:
    operation = _replace("1", "new one")
    landed = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert landed.write_receipt is not None

    def declared_noop(
        before: IRNode, _operation: LegalOperation
    ) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=before,
            applied=False,
            no_op=NoOpRecord(
                rule_id="synthetic.idempotent",
                reason_code="already_equal",
            ),
        )

    noop = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=declared_noop,
            boundary_mode="off",
            emit_receipts=False,
        ),
    )
    account = build_neutral_transition_account(
        operation=operation,
        identity=noop.operation_identity,
        outcome=noop.outcome,
        declared_footprint=DeclaredFootprint.from_operation(operation),
        observed_footprint=ObservedFootprint(changed_paths=(), source="tree_diff"),
        receipt=landed.write_receipt,
    )
    codes = {residual.code for residual in account.residuals}
    assert AccountResidualCode.RECEIPT_AUDIT_MISMATCH in codes
    assert sum(
        residual.code is AccountResidualCode.RECEIPT_AUDIT_MISMATCH
        for residual in account.residuals
    ) == 1
    assert AccountResidualCode.RECEIPT_WITHOUT_APPLIED_OUTCOME in codes
    assert account.receipt_footprint is not None
    assert account.receipt_footprint.changed_paths == landed.write_receipt.declared_footprint()

    clean_noop = build_neutral_transition_account(
        operation=operation,
        identity=noop.operation_identity,
        outcome=noop.outcome,
        declared_footprint=DeclaredFootprint.from_operation(operation),
        observed_footprint=ObservedFootprint(changed_paths=(), source="tree_diff"),
    )
    assert clean_noop.qualified()
    assert clean_noop.footprint_comparison.status is FootprintComparisonStatus.PROVED


def test_neutral_account_rejects_receipt_from_a_different_operation_subject() -> None:
    operation = _replace("1", "new one")
    applied = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.write_receipt is not None

    foreign_receipt = replace(applied.write_receipt, op_id="foreign-operation")
    account = build_neutral_transition_account(
        operation=operation,
        identity=applied.operation_identity,
        outcome=applied.outcome,
        declared_footprint=DeclaredFootprint.from_operation(operation),
        observed_footprint=ObservedFootprint(
            changed_paths=foreign_receipt.declared_footprint(),
            source="receipt",
        ),
        receipt=foreign_receipt,
    )

    assert any(
        residual.code is AccountResidualCode.RECEIPT_BINDING_MISMATCH
        for residual in account.residuals
    )
    assert account.qualified() is False


def test_account_preserves_sibling_escape_and_migration_without_lineage() -> None:
    operation = _replace("1", "new one")
    applied = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            boundary_mode="off",
            emit_receipts=False,
        ),
    )
    declared = DeclaredFootprint(
        target_paths=((("section", "1"),),),
        migration_paths=((("section", "1"),), (("section", "3"),)),
    )
    account = build_neutral_transition_account(
        operation=operation,
        identity=applied.operation_identity,
        outcome=applied.outcome,
        declared_footprint=declared,
        observed_footprint=ObservedFootprint(
            changed_paths=((("section", "1"),), (("section", "2"),)),
            source="tree_diff",
        ),
    )
    codes = {residual.code for residual in account.residuals}
    assert AccountResidualCode.OBSERVED_OUTSIDE_DECLARED in codes
    assert AccountResidualCode.MIGRATION_LINEAGE_UNACCOUNTED in codes


def test_group_membership_is_accounted_without_claiming_atomic_commit() -> None:
    left = _replace("1", "new one", group_id="g")
    right = _replace("2", "new two", group_id="g", clause="replace section 2")
    closed_left = close_operation(left).closed
    closed_right = close_operation(right).closed
    assert closed_left is not None and closed_right is not None
    left_record = OperationOrderRecord.from_closed_operation(
        closed_left,
        ordinal=0,
        footprint=DeclaredFootprint.from_operation(left),
    )
    right_record = OperationOrderRecord.from_closed_operation(
        closed_right,
        ordinal=1,
        footprint=DeclaredFootprint.from_operation(right),
    )
    graph = build_dependency_graph((right_record, left_record))
    assert graph.qualified()
    assert graph.groups[0].qualified_membership()
    assert graph.groups[0].atomic_commit_proved is False
    assert graph.topological_order == (
        left_record.occurrence_id,
        right_record.occurrence_id,
    )


def test_closed_operation_dependency_evidence_reproduces_group_rows() -> None:
    left = _replace("1", "new one", group_id="g")
    right = _replace("2", "new two", group_id="g", clause="replace section 2")
    closed_left = close_operation(left).closed
    closed_right = close_operation(right).closed
    assert closed_left is not None and closed_right is not None
    evidence = OperationDependencyEvidence.from_closed_operations(
        (
            ClosedOperationDependencyInput(
                closed_operation=closed_right,
                ordinal=1,
                footprint=DeclaredFootprint.from_operation(right),
            ),
            ClosedOperationDependencyInput(
                closed_operation=closed_left,
                ordinal=0,
                footprint=DeclaredFootprint.from_operation(left),
            ),
        )
    )

    assert evidence.qualified()
    assert evidence.records == evidence.graph.records
    assert evidence.graph.groups[0].member_ids == (
        closed_left.occurrence_id(),
        closed_right.occurrence_id(),
    )
    assert evidence.graph.conflicts == ()
    assert evidence.atomic_commit_proved() is False
    assert evidence.authorizes_mutation is False
    assert evidence.replay_authorized is False


def test_dependency_evidence_conserves_duplicate_group_occurrence_as_blocker() -> None:
    """Malformed grouped identity stays typed evidence instead of crashing."""

    first = _replace("1", "same", group_id="duplicate-group")
    second = replace(first, op_id="different-legacy-id")
    closed_first = close_operation(first).closed
    closed_second = close_operation(second).closed
    assert closed_first is not None and closed_second is not None
    assert closed_first.occurrence_id() == closed_second.occurrence_id()

    evidence = OperationDependencyEvidence.from_closed_operations(
        (
            ClosedOperationDependencyInput(
                closed_operation=closed_first,
                ordinal=0,
                footprint=DeclaredFootprint.from_operation(first),
            ),
            ClosedOperationDependencyInput(
                closed_operation=closed_second,
                ordinal=1,
                footprint=DeclaredFootprint.from_operation(second),
            ),
        )
    )

    assert not evidence.qualified()
    assert len(evidence.graph.records) == 2
    assert any(
        issue.code is DependencyIssueCode.DUPLICATE_OCCURRENCE
        for issue in evidence.graph.issues
    )
    assert any(
        issue.code is DependencyIssueCode.GROUP_MEMBER_MISMATCH
        for issue in evidence.graph.issues
    )
    assert not any(
        issue.code is DependencyIssueCode.DEPENDENCY_CYCLE
        for issue in evidence.graph.issues
    )
    assert evidence.graph.groups[0].qualified_membership() is False
    assert evidence.replay_authorized is False


def test_same_moment_overlapping_operations_block_without_precedence() -> None:
    left = _replace("1", "new one", clause="replace section 1 with one")
    right = _replace("1", "new two", clause="replace section 1 with two")
    closed_left = close_operation(left).closed
    closed_right = close_operation(right).closed
    assert closed_left is not None and closed_right is not None
    records = (
        OperationOrderRecord.from_closed_operation(
            closed_left,
            footprint=DeclaredFootprint.from_operation(left),
        ),
        OperationOrderRecord.from_closed_operation(
            closed_right,
            footprint=DeclaredFootprint.from_operation(right),
        ),
    )
    graph = build_dependency_graph(records)
    assert not graph.qualified()
    assert any(issue.code is DependencyIssueCode.CONFLICT_OVERLAP for issue in graph.issues)
    assert any(conflict.status is ConflictStatus.OVERLAP for conflict in graph.conflicts)


def test_explicit_predecessor_cycle_is_blocked_and_unknown_citation_is_not_inferred() -> None:
    first = OperationOrderRecord(
        occurrence_id="occ-a",
        effective="2025-01-01",
        predecessor_ids=("occ-b",),
    )
    second = OperationOrderRecord(
        occurrence_id="occ-b",
        effective="2025-01-01",
        predecessor_ids=("occ-a",),
    )
    graph = build_dependency_graph((first, second))
    assert not graph.qualified()
    assert any(issue.code is DependencyIssueCode.DEPENDENCY_CYCLE for issue in graph.issues)


def test_strict_closure_blocks_before_materializer_and_keeps_typed_residual() -> None:
    operation = LegalOperation(
        op_id="missing-payload",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=_source(clause="replace section 1"),
    )
    calls: list[str] = []

    def must_not_run(before: IRNode, _operation: LegalOperation) -> MaterializeResult[IRNode]:
        calls.append("materialized")
        return MaterializeResult(new_state=before)

    result = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=must_not_run,
            closure_mode="block",
            boundary_mode="off",
            emit_receipts=True,
        ),
    )

    assert calls == []
    assert result.new_state is not None
    assert result.applied is False
    assert result.operation_closure.is_blocked()
    assert result.outcome.disposition.value == "rejected"
    assert any(
        isinstance(finding, Finding)
        and finding.kind == OPERATION_CLOSURE_REQUIRED_FINDING_CODE
        for finding in result.findings
    )
    assert result.transition_account.residuals
    assert result.transition_account.qualified() is False


def test_observed_closure_residual_is_live_on_apply_and_account_lanes() -> None:
    operation = _replace(
        "1",
        "new one",
        clause="replace section 1",
    )
    source = operation.source
    assert source is not None
    operation = LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action,
        target=operation.target,
        payload=operation.payload,
        source=OperationSource(
            statute_id=source.statute_id,
            effective=source.effective,
            raw_text=source.raw_text,
        ),
    )
    result = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_replace_target,
            closure_mode="observe",
            boundary_mode="off",
            emit_receipts=True,
        ),
    )

    assert result.applied is True
    assert result.operation_closure.is_blocked()
    assert any(
        finding.kind == OPERATION_CLOSURE_OBSERVED_FINDING_CODE
        for finding in result.observations
    )
    assert any(
        residual.code.startswith("operation_closure:")
        for residual in result.outcome.residuals
    )
    assert result.transition_account.qualified() is False


def test_strict_footprint_guard_blocks_undeclared_sibling_write() -> None:
    operation = _replace("1", "new one")

    def writes_sibling(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        changed = _replace_target(before, op).new_state
        return MaterializeResult(
            new_state=IRNode(
                kind=changed.kind,
                label=changed.label,
                text=changed.text,
                attrs=changed.attrs,
                children=(changed.children[0], _section("2", "illegal sibling write")),
            )
        )

    result = apply_op(
        _body(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=writes_sibling,
            boundary_mode="off",
            footprint_mode="block",
            emit_receipts=True,
        ),
    )

    assert result.applied is False
    assert result.new_state is not None
    assert result.transition_account.outcome.disposition.value == "rejected"
    assert any(
        isinstance(finding, Finding)
        and finding.kind == OPERATION_FOOTPRINT_REQUIRED_FINDING_CODE
        for finding in result.findings
    )
    assert "operation_footprint_not_proved" in result.invariant_account.invariant_rejection_codes
