"""Production-path tests for the exact-subject/exact-state apply admission seam."""

from typing import Literal

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    PHASE_LOCAL_ADMISSION_OBSERVED_FINDING_CODE,
    PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE,
    ApplyProfile,
    AppliedOp,
    MaterializeResult,
    PhaseLocalAdmissionDecision,
    PhaseLocalAdmissionRequest,
    apply_op,
    default_phase_local_admission,
    no_phase_local_admission,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind

def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),),
    )


def _op() -> LegalOperation:
    return LegalOperation(
        op_id="admission/1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="after"),
        source=OperationSource(statute_id="2099/1"),
    )


def _materializer(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
    path = tree_ops.find(before, "section", op.target.leaf_label() or "")
    assert path is not None
    assert op.payload is not None
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, op.payload))


def _positive_authorization(_op: LegalOperation) -> ExecutionAuthorization:
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id="source-witness/1",
        owner_phase="apply",
        strict_disposition="record",
        safe_default="execute_only_after_phase_local_gate",
    )


def _profile(
    *,
    mode: Literal["off", "observe", "block"],
    validator=no_phase_local_admission,
) -> ApplyProfile[IRNode]:
    return ApplyProfile(
        jurisdiction="admission-test",
        materializer=_materializer,
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        authorization_resolver=_positive_authorization,
        phase_local_admission_mode=mode,
        phase_local_admission_validator=validator,
    )


def _findings(applied: AppliedOp[IRNode], kind: str) -> list[Finding]:
    return [
        finding
        for finding in applied.findings
        if isinstance(finding, Finding) and finding.kind == kind
    ]


def test_block_mode_rejects_missing_admission_and_restores_state() -> None:
    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=_profile(mode="block"),
        source_statute="2099/1",
    )

    required = _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)
    assert applied.new_state is before
    assert not applied.applied
    assert len(required) == 1
    assert required[0].blocking
    assert applied.invariant_account.phase_local_admission_status == "not_evaluated"
    assert applied.invariant_account.phase_local_admission_reason_code == (
        "phase_local_validator_returned_no_decision"
    )
    assert "phase_local_admission_required" in (
        applied.invariant_account.invariant_rejection_codes
    )


def test_observe_mode_keeps_missing_admission_explicit_and_non_authoritative() -> None:
    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=_profile(mode="observe"),
        source_statute="2099/1",
    )

    observed = [
        finding
        for finding in applied.observations
        if isinstance(finding, Finding)
        and finding.kind == PHASE_LOCAL_ADMISSION_OBSERVED_FINDING_CODE
    ]
    assert applied.applied
    assert len(observed) == 1
    assert observed[0].blocking is False
    assert not _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)


def test_positive_execution_authorization_alone_does_not_admit() -> None:
    applied = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(mode="block"),
        source_statute="2099/1",
    )
    assert applied.invariant_account.authorization_assessment_status == (
        "positive_assessment"
    )
    assert not applied.applied
    assert _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)


def test_admitted_decision_is_bound_to_exact_operation_and_states() -> None:
    before = _body()
    operation = _op()
    seen: list[PhaseLocalAdmissionRequest[IRNode]] = []

    def validator(
        request: PhaseLocalAdmissionRequest[IRNode],
    ) -> PhaseLocalAdmissionDecision[IRNode]:
        assert request.op is operation
        assert request.before_state is before
        assert request.candidate_state is not before
        seen.append(request)
        return PhaseLocalAdmissionDecision(
            request=request,
            admitted=True,
            rule_id="admission-test/exact-state-v1",
            reason_code="typed_source_and_target_validated",
        )

    applied = apply_op(
        before,
        operation,
        provenance=None,
        profile=_profile(mode="block", validator=validator),
        source_statute="2099/1",
    )
    assert applied.applied
    assert len(seen) == 1
    assert applied.invariant_account.phase_local_admission_status == "admitted"
    assert applied.invariant_account.phase_local_admission_rule_id == (
        "admission-test/exact-state-v1"
    )
    assert not _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)


def test_stale_decision_is_rejected_even_when_marked_admitted() -> None:
    before = _body()
    operation = _op()

    def validator(
        request: PhaseLocalAdmissionRequest[IRNode],
    ) -> PhaseLocalAdmissionDecision[IRNode]:
        stale_request = PhaseLocalAdmissionRequest(
            op=request.op,
            before_state=request.before_state,
            candidate_state=request.before_state,
            authorization_assessment=request.authorization_assessment,
            mutation_boundary_status=request.mutation_boundary_status,
            mutation_boundary_proof=request.mutation_boundary_proof,
        )
        return PhaseLocalAdmissionDecision(
            request=stale_request,
            admitted=True,
            rule_id="admission-test/stale",
            reason_code="should-not-cross-request-boundary",
        )

    applied = apply_op(
        before,
        operation,
        provenance=None,
        profile=_profile(mode="block", validator=validator),
        source_statute="2099/1",
    )
    required = _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)
    assert not applied.applied
    assert len(required) == 1
    assert (
        required[0].detail["reason_code"]
        == "phase_local_decision_not_bound_to_exact_request"
    )


def test_default_validator_admits_only_with_positive_assessment_and_boundary_proof() -> None:
    applied = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=_profile(
            mode="block",
            validator=default_phase_local_admission,
        ),
        source_statute="2099/1",
    )

    assert applied.applied
    assert applied.invariant_account.phase_local_admission_status == "admitted"
    assert applied.invariant_account.phase_local_admission_rule_id == (
        "core.apply.phase_local_admission.exact_subject_state.v1"
    )


def test_default_validator_blocks_unknown_execution_assessment() -> None:
    before = _body()
    profile = ApplyProfile(
        jurisdiction="admission-test",
        materializer=_materializer,
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        phase_local_admission_mode="block",
        phase_local_admission_validator=default_phase_local_admission,
    )
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=profile,
        source_statute="2099/1",
    )

    assert not applied.applied
    assert applied.new_state is before
    assert applied.invariant_account.phase_local_admission_status == "rejected"
    required = _findings(applied, PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE)
    assert required
    assert "execution_authorization_assessment" in required[0].detail["required_proofs"]


def test_unevaluated_candidate_cannot_land_under_block_profile() -> None:
    """A mutating production block profile must refuse an unevaluated admission."""

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=_profile(mode="block", validator=no_phase_local_admission),
        source_statute="2099/1",
    )
    assert not applied.applied
    assert applied.new_state is before
    assert applied.invariant_account.phase_local_admission_status == "not_evaluated"
    assert "phase_local_admission_required" in (
        applied.invariant_account.invariant_rejection_codes
    )


def test_diagnostic_off_profile_cannot_claim_reliance_grade_mutation() -> None:
    """``off`` remains diagnostic-only: writes may land, but admission is not enforced.

    Reliance-grade mutation claims require ``block`` plus an exact-state
    validator. This test pins that ``off`` leaves admission ``not_evaluated``
    even when a write lands, so callers cannot treat the landed write as
    phase-local-admitted.
    """

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=_profile(mode="off", validator=no_phase_local_admission),
        source_statute="2099/1",
    )
    assert applied.applied
    assert applied.invariant_account.phase_local_admission_mode == "off"
    assert applied.invariant_account.phase_local_admission_status == "not_evaluated"
    assert not applied.invariant_account.invariant_rejection_codes

