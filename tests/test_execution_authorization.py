"""Typed metadata invariants for the non-granting assessment carrier."""

import re
from typing import Any, cast

import pytest

from lawvm.core.apply_seam import (
    PhaseLocalAdmissionRequest,
    default_phase_local_admission,
)
from lawvm.core.execution_authorization import (
    EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID,
    AssessmentVerdict,
    ExecutionAuthorization,
    execution_authorization_evidence_report,
    execution_authorization_from_kernel_result,
    validate_execution_authorization,
)
from lawvm.core.evidence_kernel import AuthorizationResult
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.semantic_types import StructuralAction


def _authorization(
    *,
    assessment_verdict: AssessmentVerdict = AssessmentVerdict.UNSATISFIED,
    authorization_status: str = "blocked",
    authorization_rule_id: str = "rule-1",
    required_proofs: tuple[str, ...] = ("phase_local_replay_authorization",),
    safe_default: str = "block_until_phase_local_gate",
) -> ExecutionAuthorization:
    return ExecutionAuthorization(
        assessment_verdict=assessment_verdict,
        authorization_status=authorization_status,
        authorization_rule_id=authorization_rule_id,
        owner_phase="apply",
        strict_disposition="block",
        required_proofs=required_proofs,
        safe_default=safe_default,
    )


def test_authorization_rejects_untyped_status_and_safe_default() -> None:
    with pytest.raises(TypeError, match="authorization_status.*string"):
        _authorization(authorization_status=cast(Any, 42))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _authorization(safe_default=cast(Any, 1))


def test_authorization_rejects_untyped_proof_sequences_and_items() -> None:
    with pytest.raises(TypeError, match="required_proofs.*tuple"):
        _authorization(required_proofs=cast(Any, "proof"))
    with pytest.raises(TypeError, match=r"required_proofs\[0\] must be a string"):
        _authorization(required_proofs=cast(Any, (1,)))


def test_authorization_keeps_valid_non_granting_metadata_typed() -> None:
    authorization = _authorization()
    assert authorization.assessment_verdict is AssessmentVerdict.UNSATISFIED
    assert authorization.assessment_satisfied() is False
    assert authorization.required_proofs == ("phase_local_replay_authorization",)
    assert authorization.safe_default == "block_until_phase_local_gate"
    wire = authorization.to_dict()
    assert "executable" not in wire
    assert "effect_execution_authorization" not in wire


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic"),
    (
        ("validator_status", 1, "validator_status must be a string"),
        ("safe_default", 1, "safe_default is required"),
        ("required_proofs", [1], "required_proofs[0] must be a string"),
        ("forbidden_shortcuts", [object()], "forbidden_shortcuts[0] must be a string"),
    ),
)
def test_authorization_mapping_boundary_rejects_untyped_optional_fields(
    field_name: str,
    field_value: Any,
    diagnostic: str,
) -> None:
    row = cast(dict[str, Any], _authorization().to_dict())
    row[field_name] = field_value

    issues = validate_execution_authorization(row)
    assert any(diagnostic in issue for issue in issues)
    with pytest.raises(ValueError, match=re.escape(diagnostic)):
        execution_authorization_evidence_report(row, jurisdiction="fi")


def test_authorization_mapping_boundary_rejects_permission_shaped_booleans() -> None:
    row = cast(dict[str, Any], _authorization().to_dict())
    row["executable"] = True
    row["effect_execution_authorization"] = True
    issues = validate_execution_authorization(row)
    assert any("permission-shaped" in issue for issue in issues)
    assert any(
        EXECUTION_AUTHORIZATION_ASSESSMENT_VERDICT_RULE_ID in issue for issue in issues
    )


def test_authorization_mapping_boundary_rejects_present_null_detail() -> None:
    row = cast(dict[str, Any], _authorization().to_dict())
    row["detail"] = None

    with pytest.raises(
        ValueError,
        match=r"execution_authorization\.typed_detail_mapping",
    ):
        execution_authorization_evidence_report(row, jurisdiction="fi")


def test_authorization_rejects_non_string_detail_keys() -> None:
    with pytest.raises(
        TypeError,
        match=r"execution_authorization\.typed_detail_mapping",
    ):
        ExecutionAuthorization(
            assessment_verdict=AssessmentVerdict.UNSATISFIED,
            authorization_status="blocked",
            authorization_rule_id="rule-1",
            owner_phase="apply",
            strict_disposition="block",
            required_proofs=("phase_local_replay_authorization",),
            safe_default="block_until_phase_local_gate",
            detail=cast(Any, {1: "malformed witness"}),
        )

    row = cast(dict[str, Any], _authorization().to_dict())
    row["detail"] = cast(Any, {1: "malformed witness"})
    assert any(
        "execution_authorization.typed_detail_mapping" in issue
        for issue in validate_execution_authorization(row)
    )
    with pytest.raises(
        ValueError,
        match=r"execution_authorization\.typed_detail_mapping",
    ):
        execution_authorization_evidence_report(row, jurisdiction="fi")


def test_authorization_mapping_boundary_keeps_missing_detail_empty() -> None:
    row = cast(dict[str, Any], _authorization().to_dict())
    row.pop("detail")

    report = execution_authorization_evidence_report(row, jurisdiction="fi")

    report_data = report.to_dict()
    rows = cast(list[dict[str, Any]], report_data["rows"])
    assert rows[0]["detail"] == {}
    assert "executable" not in rows[0]
    assert "effect_execution_authorization" not in rows[0]
    assert report_data["summary"]["claim_flags"]["replay_claims"] is False


def test_kernel_factory_defaults_to_unsatisfied_even_when_policy_passes() -> None:
    result = AuthorizationResult(
        subject=ArtifactRef(
            artifact_type="assertion",
            artifact_id="assertion-typed-flags",
            content_hash="a" * 64,
        ),
        policy_id="fi.demo.policy",
        profile_name="fi_strict",
        authorized=True,
        satisfied_clauses=("exists:span_verified",),
        unsatisfied_clauses=(),
        forbidden_present=(),
        evidence_bundle_hash="b" * 64,
    )

    authorization = execution_authorization_from_kernel_result(
        result,
        owner_phase="semantic_compilation",
    )
    assert authorization.assessment_verdict is AssessmentVerdict.UNSATISFIED
    assert authorization.authorization_status == (
        "evidence_policy_satisfied_admission_required"
    )
    # Permission-shaped factory kwargs are gone; callers pass assessment_verdict.
    satisfied = execution_authorization_from_kernel_result(
        result,
        owner_phase="semantic_compilation",
        assessment_verdict=AssessmentVerdict.SATISFIED,
    )
    assert satisfied.assessment_satisfied() is True
    assert "executable" not in satisfied.to_dict()


def test_positive_assessment_fields_are_not_portable_permission_booleans() -> None:
    """Practical falsifier: op-A assessment positivity is not a bearer permit.

    Full CAS/commit-owner binding across ops and state generations is Wave C.
    Same-wave: a satisfied assessment must not expose ``executable`` /
    ``effect_execution_authorization`` fields that could be copied as
    permission for op B.
    """
    assessment_a = _authorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id="rule-op-a",
        required_proofs=(),
        safe_default="execute_only_after_phase_local_gate",
    )
    wire_a = assessment_a.to_dict()
    assert assessment_a.assessment_satisfied() is True
    assert "executable" not in wire_a
    assert "effect_execution_authorization" not in wire_a

    # A second op cannot mint permission by copying assessment_a's wire:
    # there are no permission-shaped booleans to copy.
    forged_for_op_b = dict(wire_a)
    forged_for_op_b["authorization_rule_id"] = "rule-op-b"
    issues = validate_execution_authorization(
        {**forged_for_op_b, "executable": True, "effect_execution_authorization": True}
    )
    assert any("permission-shaped" in issue for issue in issues)

    # In-process object reuse across requests remains a Wave-C CAS residual;
    # the request still binds the exact op identity separately.
    request_for_b = PhaseLocalAdmissionRequest(
        op=LegalOperation(
            op_id="op-b",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        ),
        before_state=object(),
        candidate_state=object(),
        authorization_assessment=assessment_a,
        mutation_boundary_status="proved",
        mutation_boundary_proof=None,
    )
    decision = default_phase_local_admission(request_for_b)
    assert decision is not None
    assert decision.request.op.op_id == "op-b"
    assert "mutation_boundary_proof" in decision.required_proofs
    assert decision.admitted is False
