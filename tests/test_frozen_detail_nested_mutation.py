"""LP-1 runtime nested-mutation falsifiers for frozen detail maps.

Production-path probes: construct via dataclass default or production helper,
mutate caller-retained nested dict/list, assert the carrier still exposes
FrozenDict and the mutation does not stick.
"""

from dataclasses import fields
from typing import Any, cast

import pytest

from lawvm.core.candidate_set_coverage import (
    CANDIDATE_SET_PARTIAL,
    CandidateSetCoverage,
)
from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.frontier_work_item import FrontierWorkItem
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.ownership_closure import OwnershipClosureCoverage
from lawvm.core.proof_obligations import PROOF_OBLIGATION_BLOCKED, ProofObligationCoverage
from lawvm.core.regex_recognition_coverage import (
    REGEX_RECOGNITION_FULLY_CLASSIFIED,
    RegexRecognitionCoverage,
)
from lawvm.core.temporal import (
    TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION,
    TriggerCoverage,
)
from lawvm.core.verification_contracts import VerifyIssue


def _assert_nested_map_frozen_after_caller_mutation(
    frozen_map: object,
    *,
    top_key: str,
    nested_key: str,
    nested_value_key: str,
    expected_values: tuple[str, ...],
) -> None:
    assert isinstance(frozen_map, FrozenDict)
    frozen_detail = cast(Any, frozen_map)
    assert frozen_detail[top_key][nested_value_key] == expected_values
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        frozen_detail[top_key] = {"replaced": True}
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        frozen_detail[top_key][nested_value_key] = ("mutated",)


def test_trigger_coverage_detail_survives_caller_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "coverage",
        "nested": {"sources": ["source://a"]},
    }
    coverage = TriggerCoverage(
        certificate_id="cert-nested-freeze",
        certificate_status=TRIGGER_COVERAGE_COMPLETE_NO_RESOLUTION,
        as_of="2026-01-01",
        checked_sources=("source://a",),
        detail=cast(Any, caller_owned),
    )
    expected = coverage.detail
    caller_owned["witness"] = "mutated"
    caller_owned["extra"] = "injected"
    cast(Any, cast(dict[str, object], caller_owned["nested"])["sources"]).append("mutated")
    assert coverage.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        coverage.detail,
        top_key="nested",
        nested_key="sources",
        nested_value_key="sources",
        expected_values=("source://a",),
    )


def test_mutation_boundary_proof_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "witness": "boundary",
        "nested": {"paths": ["section:1"]},
    }
    proof = MutationBoundaryProof(
        proof_id="proof-nested-freeze",
        jurisdiction="fi",
        materialization_surface="test",
        operation_id="op-1",
        owner_phase="replay_apply",
        rule_id="mutation_boundary_path_set_proved",
        boundary_proof_status="proved",
        safe_default="preserve_report_as_passive_boundary_evidence_not_replay_authorization",
        forbidden_shortcuts=("ignore_unexplained_changed_paths",),
        detail=cast(Any, caller_detail),
    )
    expected = proof.detail
    caller_detail["witness"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["paths"]).append("section:2")
    assert proof.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        proof.detail,
        top_key="nested",
        nested_key="paths",
        nested_value_key="paths",
        expected_values=("section:1",),
    )


def test_candidate_set_coverage_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "witness": "enumeration",
        "nested": {"gaps": ["slot-a"]},
    }
    coverage = CandidateSetCoverage(
        scope_id="scope-nested",
        candidate_set_kind="interpretation",
        phase="elaborate",
        rule_id="candidate-set-nested-freeze",
        reason="synthetic nested-mutation witness",
        completeness_status=CANDIDATE_SET_PARTIAL,
        candidate_count=0,
        detail=cast(Any, caller_detail),
    )
    expected = coverage.detail
    caller_detail["witness"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["gaps"]).append("slot-b")
    assert coverage.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        coverage.detail,
        top_key="nested",
        nested_key="gaps",
        nested_value_key="gaps",
        expected_values=("slot-a",),
    )


def test_ownership_closure_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "closure_dimensions": ("source",),
        "nested": {"reports": ["report-source"]},
    }
    certificate = OwnershipClosureCoverage(
        certificate_id="closure-nested-freeze",
        corpus_slice_id="fi-demo-slice",
        source_bundle_hash="sha256:source",
        profile_id="strict",
        interpretation_policy_id="fi-policy",
        graph_snapshot_hash="sha256:graph",
        phase_report_ids={"source": "report-source"},
        closed=False,
        detail=cast(Any, caller_detail),
    )
    expected = certificate.detail
    caller_detail["closure_dimensions"] = ("mutated",)
    cast(Any, cast(dict[str, object], caller_detail["nested"])["reports"]).append("mutated")
    assert certificate.detail == expected
    assert certificate.detail["closure_dimensions"] == ("source",)
    _assert_nested_map_frozen_after_caller_mutation(
        certificate.detail,
        top_key="nested",
        nested_key="reports",
        nested_value_key="reports",
        expected_values=("report-source",),
    )


def test_execution_authorization_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "kernel_status": "blocked",
        "nested": {"proofs": ["phase_local_replay_authorization"]},
    }
    authorization = ExecutionAuthorization(
        executable=False,
        effect_execution_authorization=False,
        authorization_status="blocked",
        authorization_rule_id="rule-nested-freeze",
        owner_phase="apply",
        strict_disposition="block",
        required_proofs=("phase_local_replay_authorization",),
        safe_default="block_until_phase_local_gate",
        detail=cast(Any, caller_detail),
    )
    expected = authorization.detail
    caller_detail["kernel_status"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["proofs"]).append("injected")
    assert authorization.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        authorization.detail,
        top_key="nested",
        nested_key="proofs",
        nested_value_key="proofs",
        expected_values=("phase_local_replay_authorization",),
    )


def test_verify_issue_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "code": "MISMATCH",
        "nested": {"addresses": ["section:1"]},
    }
    issue = VerifyIssue(code="MISMATCH", message="oracle diverged", detail=cast(Any, caller_detail))
    expected = issue.detail
    caller_detail["code"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["addresses"]).append("section:2")
    assert issue.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        issue.detail,
        top_key="nested",
        nested_key="addresses",
        nested_value_key="addresses",
        expected_values=("section:1",),
    )


def test_regex_recognition_coverage_maps_survive_caller_nested_mutation() -> None:
    caller_slots: dict[str, object] = {
        "label": "insert",
        "nested": {"tokens": ["subsection"]},
    }
    caller_detail: dict[str, object] = {
        "witness": "span",
        "nested": {"status": "classified"},
    }
    coverage = RegexRecognitionCoverage(
        coverage_id="fi:regex:nested-freeze",
        jurisdiction="fi",
        recognizer_id="fi_insert_subsection_fallback",
        owner_phase="surface_syntax_frontend",
        source_artifact_id="2020/1",
        source_text_hash="hash",
        matched_span=(0, 20),
        coverage_status=REGEX_RECOGNITION_FULLY_CLASSIFIED,
        required_proofs=("recognizer_span_witness",),
        semantic_slots=cast(Any, caller_slots),
        detail=cast(Any, caller_detail),
    )
    expected_slots = dict(coverage.semantic_slots)
    expected_detail = dict(coverage.detail)
    cast(Any, cast(dict[str, object], caller_slots["nested"])["tokens"]).append("mutated")
    caller_detail["witness"] = "mutated"
    cast(dict[str, object], caller_detail["nested"])["status"] = "mutated"
    assert dict(coverage.semantic_slots) == expected_slots
    assert dict(coverage.detail) == expected_detail
    assert coverage.semantic_slots["nested"]["tokens"] == ("subsection",)
    assert coverage.detail["nested"]["status"] == "classified"


def test_proof_obligation_coverage_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "witness": "boundary",
        "nested": {"blockers": ["mutation_boundary_proof"]},
    }
    coverage = ProofObligationCoverage(
        scope_id="scope-nested",
        phase="typed_elaboration",
        rule_id="proof_obligation_nested_freeze",
        reason="synthetic nested-mutation witness",
        proof_status=PROOF_OBLIGATION_BLOCKED,
        missing_proofs=("mutation_boundary_proof",),
        detail=cast(Any, caller_detail),
    )
    expected = coverage.detail
    caller_detail["witness"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["blockers"]).append("injected")
    assert coverage.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        coverage.detail,
        top_key="nested",
        nested_key="blockers",
        nested_value_key="blockers",
        expected_values=("mutation_boundary_proof",),
    )


def test_frontier_work_item_detail_survives_caller_nested_mutation() -> None:
    caller_detail: dict[str, object] = {
        "reason": "manual",
        "nested": {"targets": ["section:2"]},
    }
    item = FrontierWorkItem(
        work_item_id="fi-frontier-nested-freeze",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:2",
        owner_phase="typed_elaboration",
        frontier_family="fi_manual_frontier",
        frontier_status="manual_claim_needed",
        required_claim_kind="fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        safe_default="block_until_validated_claim_authorizes_replay",
        detail=cast(Any, caller_detail),
        required_proofs=("mutation_boundary_proof",),
        forbidden_shortcuts=("manual_claim_as_replay_authorization",),
        authorization_status="blocked_manual_claim_required",
    )
    expected = item.detail
    caller_detail["reason"] = "mutated"
    cast(Any, cast(dict[str, object], caller_detail["nested"])["targets"]).append("section:9")
    assert item.detail == expected
    _assert_nested_map_frozen_after_caller_mutation(
        item.detail,
        top_key="nested",
        nested_key="targets",
        nested_value_key="targets",
        expected_values=("section:2",),
    )


def test_execution_authorization_detail_default_factory_guard_liveness() -> None:
    """Fail if detail reverts from default_factory=FrozenDict to plain dict."""
    detail_field = next(field for field in fields(ExecutionAuthorization) if field.name == "detail")
    assert detail_field.default_factory is FrozenDict

    authorization = ExecutionAuthorization(
        executable=False,
        effect_execution_authorization=False,
        authorization_status="blocked",
        authorization_rule_id="rule-default-factory",
        owner_phase="apply",
        strict_disposition="block",
        required_proofs=("phase_local_replay_authorization",),
        safe_default="block_until_phase_local_gate",
    )
    assert type(authorization.detail) is FrozenDict
    assert authorization.detail == FrozenDict()
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, authorization.detail)["injected"] = True


def test_occurrence_identity_body_predecessor_survives_caller_nested_mutation() -> None:
    from lawvm.core.operation_calculus import OccurrenceIdentityBody

    caller_owned: dict[str, object] = {
        "source_statute_id": "2008/886",
        "rule_id": "tv.dep",
        "nested": {"targets": ["section:1"]},
        "source_span": [0, 4],
    }
    body = OccurrenceIdentityBody(
        effect_id="effect-1",
        source_unit_id="2008/886",
        source_artifact_id="art-1",
        source_span=(0, 4),
        source_quote_hash="sha256:dead",
        effective="2009-01-01",
        atomic_group_id="",
        predecessor=cast(Any, caller_owned),
    )
    expected = body.predecessor
    caller_owned["source_statute_id"] = "mutated"
    cast(Any, cast(dict[str, object], caller_owned["nested"])["targets"]).append("section:2")
    assert body.predecessor == expected
    assert body.predecessor is not None
    _assert_nested_map_frozen_after_caller_mutation(
        body.predecessor,
        top_key="nested",
        nested_key="targets",
        nested_value_key="targets",
        expected_values=("section:1",),
    )
    assert body.to_projection()["predecessor"] == expected


def test_claim_schema_json_schema_dict_survives_caller_nested_mutation() -> None:
    from lawvm.core.manual_claims.proposal_backend import ClaimSchema

    caller_owned: dict[str, object] = {
        "name": "inline_statute_resolution",
        "nested": {"required": ["resolved_statute_id"]},
    }
    schema = ClaimSchema(
        claim_kind="inline_statute_resolution",
        required_value_fields=("resolved_statute_id",),
        json_schema_dict=cast(Any, caller_owned),
        natural_language_description="synthetic nested-mutation witness",
    )
    expected = schema.json_schema_dict
    caller_owned["name"] = "mutated"
    cast(Any, cast(dict[str, object], caller_owned["nested"])["required"]).append("injected")
    assert schema.json_schema_dict == expected
    assert schema.json_schema_dict is not None
    _assert_nested_map_frozen_after_caller_mutation(
        schema.json_schema_dict,
        top_key="nested",
        nested_key="required",
        nested_value_key="required",
        expected_values=("resolved_statute_id",),
    )


def test_claim_schema_none_json_schema_dict_stays_none() -> None:
    from lawvm.core.manual_claims.proposal_backend import ClaimSchema

    schema = ClaimSchema(
        claim_kind="inline_statute_resolution",
        required_value_fields=("resolved_statute_id",),
        json_schema_dict=None,
        natural_language_description="none stays none",
    )
    assert schema.json_schema_dict is None
