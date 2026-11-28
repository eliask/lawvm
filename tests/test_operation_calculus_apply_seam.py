"""Synthetic Wave-1 tests through the live canonical apply seam.

These tests intentionally keep the fixture small: the identity projection and
outcome mapper are observations attached to the existing ``apply_op`` result.
They do not mint replay authority or emulate a second replay kernel.
"""

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    ApplyFailure,
    ApplyProfile,
    MaterializeResult,
    NoOpRecord,
    apply_op,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.operation_calculus import (
    OperationIdentityCrosswalk,
    OperationIdentityResidualCode,
    OperationOutcomeDisposition,
    OperationOutcomeSubtype,
    StateHeadMemo,
    project_operation_identity,
)
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(_section("1", "old one"), _section("2", "old two")),
    )


def _source(
    *,
    statute_id: str = "act/2025",
    artifact_id: str = "act/2025.xml",
    clause: str = "replace section 1",
    effective: str = "2025-01-01",
    with_anchor: bool = True,
) -> OperationSource:
    raw = clause.encode("utf-8")
    anchor = (
        compute_source_anchor(
            source_artifact_id=artifact_id,
            raw_bytes=raw,
            clause_text=clause,
        )
        if with_anchor
        else None
    )
    return OperationSource(
        statute_id=statute_id,
        effective=effective,
        raw_text=clause,
        source_anchor=anchor,
    )


def _op(
    *,
    op_id: str = "expr#1",
    sequence: int = 1,
    source: OperationSource | None = None,
    text: str = "new one",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", text),
        source=source if source is not None else _source(),
    )


def _replace_target(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
    path = tree_ops.find(before, "section", op.target.leaf_label())
    if path is None or op.payload is None:
        return MaterializeResult(new_state=before, applied=False)
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, op.payload))


def _profile(materializer) -> ApplyProfile[IRNode]:
    return ApplyProfile(
        jurisdiction="synthetic",
        materializer=materializer,
        boundary_mode="off",
        emit_receipts=True,
        emit_coverage=False,
    )


def test_identity_uses_intrinsic_fields_not_positional_legacy_ids() -> None:
    first = project_operation_identity(_op(op_id="expr#1", sequence=1))
    later = project_operation_identity(_op(op_id="expr#99", sequence=99))

    # A same-moment operation is not ordered or identified by the old parser
    # counter.  The old values remain available as compatibility evidence only.
    assert first.effect_id == later.effect_id
    assert first.occurrence_id == later.occurrence_id
    assert first.legacy.op_id == "expr#1"
    assert later.legacy.op_id == "expr#99"
    assert first.legacy.sequence == 1
    assert later.legacy.sequence == 99
    assert first.legacy.identity_role == "compatibility_evidence"


def test_identity_emits_explicit_legacy_crosswalk_without_granting_authority() -> None:
    projection = project_operation_identity(_op(op_id="expr#17", sequence=17))

    row = projection.legacy_crosswalk()

    assert type(row) is OperationIdentityCrosswalk
    assert row.old_op_id == "expr#17"
    assert row.old_sequence == 17
    assert row.effect_id == projection.effect_id
    assert row.occurrence_id == projection.occurrence_id
    assert row.residual_codes == ()
    assert row.to_projection()["old_identity_role"] == "compatibility_evidence"
    assert row.replay_authorized is False


def test_identity_crosswalk_retains_unresolved_occurrence_as_a_typed_row() -> None:
    projection = project_operation_identity(_op(source=_source(with_anchor=False)))

    row = projection.legacy_crosswalk()

    assert row.effect_id
    assert row.occurrence_id is None
    assert "occurrence_source_anchor_missing" in row.residual_codes
    assert row.replay_authorized is False


def test_identity_crosswalk_retains_blank_legacy_id_as_a_residual() -> None:
    projection = project_operation_identity(_op(op_id=""))

    row = projection.legacy_crosswalk()

    assert row.old_op_id == ""
    assert row.effect_id
    assert "legacy_operation_id_missing" in row.residual_codes
    assert row.replay_authorized is False


def test_effect_and_occurrence_identity_split_instrument_and_semantic_changes() -> None:
    base = project_operation_identity(_op())
    other_instrument = project_operation_identity(
        _op(source=_source(statute_id="act/2026", artifact_id="act/2026.xml"))
    )
    changed_payload = project_operation_identity(_op(text="different one"))

    # The same semantic effect can occur in two instruments, while source
    # occurrence identity and a changed payload remain distinct.
    assert base.effect_id == other_instrument.effect_id
    assert base.occurrence_id != other_instrument.occurrence_id
    assert base.effect_id != changed_payload.effect_id


def test_missing_source_anchor_is_a_residual_not_a_raw_text_fallback() -> None:
    projection = project_operation_identity(
        _op(source=_source(with_anchor=False))
    )

    assert projection.effect_id
    assert projection.occurrence_id is None
    assert any(
        residual.code is OperationIdentityResidualCode.SOURCE_ANCHOR_MISSING
        for residual in projection.residuals
    )


def test_production_apply_emits_landed_outcome_and_write_receipt() -> None:
    result = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(_replace_target),
    )

    assert result.applied is True
    assert result.write_receipt is not None
    assert result.outcome.disposition is OperationOutcomeDisposition.APPLIED
    assert result.outcome.subtype is OperationOutcomeSubtype.LANDED
    assert result.outcome.receipt_present is True
    assert result.outcome.effect_id == result.operation_identity.effect_id
    assert result.outcome.occurrence_id() == result.operation_identity.occurrence_id
    assert result.outcome.before_state_head
    assert result.outcome.after_state_head
    assert result.outcome.before_state_head != result.outcome.after_state_head
    assert result.outcome.replay_authorized is False


def test_production_apply_shares_call_local_state_head_memo(monkeypatch) -> None:
    """The outcome and independent observation lanes reuse one exact digest."""
    original_lookup = StateHeadMemo.lookup
    lookups: list[bool] = []

    def _record_lookup(self: StateHeadMemo, state: IRNode | IRStatute) -> str | None:
        cached = original_lookup(self, state)
        lookups.append(cached is not None)
        return cached

    monkeypatch.setattr(StateHeadMemo, "lookup", _record_lookup)
    result = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(_replace_target),
    )

    assert result.operation_observation is not None
    assert result.outcome.before_state_head == result.operation_observation.snapshot.before_state_head
    assert result.outcome.after_state_head == result.operation_observation.snapshot.after_state_head
    assert lookups and any(lookups)


def test_production_apply_distinguishes_explicit_noop_from_legacy_no_write() -> None:
    declaration = NoOpRecord(
        rule_id="synthetic.idempotent_replace",
        reason_code="target_already_has_payload",
    )

    def declared_noop(
        before: IRNode, _op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=before,
            applied=False,
            no_op=declaration,
        )

    result = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(declared_noop),
    )
    assert result.applied is False
    assert result.write_receipt is None
    assert result.outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP
    assert result.outcome.subtype is OperationOutcomeSubtype.DECLARED_NOOP
    assert result.outcome.no_op_record is declaration
    assert result.outcome.receipt_present is False
    assert result.outcome.residuals == ()
    assert declaration.replay_authorized is False

    legacy = apply_op(
        _body(),
        _op(op_id="legacy-no-write"),
        provenance=None,
        profile=_profile(lambda before, _op: MaterializeResult(new_state=before, applied=False)),
    )
    assert legacy.outcome.disposition is OperationOutcomeDisposition.REJECTED
    assert legacy.outcome.subtype is OperationOutcomeSubtype.UNCHECKABLE
    assert any(
        residual.code == "legacy_no_write_without_noop_declaration"
        for residual in legacy.outcome.residuals
    )


def test_failed_candidate_write_is_rejected_and_preserves_richer_residuals() -> None:
    def failed_write(
        before: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        changed = _replace_target(before, op).new_state
        return MaterializeResult(
            new_state=changed,
            applied=True,
            failure=ApplyFailure(
                op=op,
                reason_code="synthetic_missing_target",
                message="candidate intentionally fails",
                state=before,
            ),
        )

    result = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(failed_write),
    )
    assert result.applied is False
    assert result.new_state is not None
    assert result.outcome.disposition is OperationOutcomeDisposition.REJECTED
    assert result.outcome.subtype is OperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
    residual_codes = {residual.code for residual in result.outcome.residuals}
    assert "failed_materializer_mutation" in residual_codes
    assert "synthetic_missing_target" in residual_codes


def test_declared_noop_cannot_override_observed_write() -> None:
    def contradictory(
        before: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        changed = _replace_target(before, op).new_state
        return MaterializeResult(
            new_state=changed,
            no_op=NoOpRecord(
                rule_id="synthetic.contradiction",
                reason_code="should_not_authorize_write",
            ),
        )

    result = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(contradictory),
    )
    assert result.applied is False
    assert result.write_receipt is None
    assert result.outcome.disposition is OperationOutcomeDisposition.REJECTED
    assert result.outcome.subtype is OperationOutcomeSubtype.INVARIANT_REJECTED
    assert any(
        residual.code == "declared_noop_contradiction"
        for residual in result.outcome.residuals
    )
