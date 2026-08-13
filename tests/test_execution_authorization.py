"""Typed metadata invariants for the non-granting authorization carrier."""

from __future__ import annotations

import re
from typing import Any, cast

import pytest

from lawvm.core.execution_authorization import (
    EXECUTION_AUTHORIZATION_BOOLEAN_FLAG_RULE_ID,
    ExecutionAuthorization,
    execution_authorization_evidence_report,
    execution_authorization_from_kernel_result,
    validate_execution_authorization,
)
from lawvm.core.evidence_kernel import AuthorizationResult
from lawvm.core.provenance_graph import ArtifactRef


def _authorization(
    *,
    authorization_status: str = "blocked",
    required_proofs: tuple[str, ...] = ("phase_local_replay_authorization",),
    safe_default: str = "block_until_phase_local_gate",
) -> ExecutionAuthorization:
    return ExecutionAuthorization(
        executable=False,
        effect_execution_authorization=False,
        authorization_status=authorization_status,
        authorization_rule_id="rule-1",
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
    assert authorization.effect_execution_authorization is False
    assert authorization.required_proofs == ("phase_local_replay_authorization",)
    assert authorization.safe_default == "block_until_phase_local_gate"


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
            executable=False,
            effect_execution_authorization=False,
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

    report_data = cast(dict[str, Any], report.to_dict())
    rows = cast(list[dict[str, Any]], report_data["rows"])
    assert rows[0]["detail"] == {}


def test_kernel_factory_rejects_stringly_typed_authority_flags() -> None:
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

    for field_name in (
        "executable",
        "effect_execution_authorization_when_policy_satisfied",
    ):
        kwargs: dict[str, Any] = {
            "executable": True,
            "owner_phase": "semantic_compilation",
            "effect_execution_authorization_when_policy_satisfied": False,
        }
        kwargs[field_name] = cast(Any, "false")
        with pytest.raises(TypeError, match=EXECUTION_AUTHORIZATION_BOOLEAN_FLAG_RULE_ID):
            execution_authorization_from_kernel_result(result, **kwargs)
