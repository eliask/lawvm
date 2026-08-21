"""LP-1 falsifiers for payload/replay/verification detail FrozenDict defaults."""

from typing import Any, cast

import pytest

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.payload_elaboration import (
    PayloadCompletenessWitness,
    PayloadElaborationResult,
    SlotBinding,
    SlotBindingReport,
)
from lawvm.core.phase_replay_gate import PhaseLocalReplayGate
from lawvm.core.replay_contracts import ReplayAmendmentStep, ReplaySummary
from lawvm.core.resolver_binding import RUNG_SCOPED_FIND, ResolverBinding
from lawvm.core.verification_contracts import (
    CoverageAttribution,
    CurrentTextVerificationMatrix,
    DivergenceRecord,
    VerifyIssue,
    VerifySummary,
)


def _current_text_matrix(**kwargs: Any) -> CurrentTextVerificationMatrix:
    base = {
        "current_body_text_contains_target_phrase": "yes",
        "current_status_page_check": "yes",
        "source_explicitly_omits_or_repeals_same_text": "yes",
        "commencement_in_force": "yes",
        "same_territorial_extent": "yes",
        "no_later_reinsertion_revival_or_replacement_found": "yes",
        "target_phrase_in_operative_text_not_commentary": "yes",
    }
    base.update(kwargs)
    return CurrentTextVerificationMatrix(**cast(Any, base))


def _mutation_proof(**kwargs: Any) -> MutationBoundaryProof:
    base = {
        "proof_id": "proof-1",
        "jurisdiction": "fi",
        "materialization_surface": "test",
        "operation_id": "op-1",
        "owner_phase": "replay_apply",
        "rule_id": "mutation_boundary_path_set_proved",
        "boundary_proof_status": "proved",
        "safe_default": "preserve_report_as_passive_boundary_evidence_not_replay_authorization",
        "forbidden_shortcuts": ("ignore_unexplained_changed_paths",),
    }
    base.update(kwargs)
    return MutationBoundaryProof(**cast(Any, base))


def _phase_gate(**kwargs: Any) -> PhaseLocalReplayGate:
    base = {
        "gate_id": "gate-1",
        "jurisdiction": "fi",
        "claim_id": "claim-1",
        "claim_kind": "test.claim",
        "frontier_ref": "frontier-1",
        "owner_phase": "typed_elaboration",
        "authorization_rule_id": "test_phase_gate_v1",
        "required_proofs": ("mutation_boundary_proof",),
        "satisfied_proofs": ("mutation_boundary_proof",),
    }
    base.update(kwargs)
    return PhaseLocalReplayGate(**cast(Any, base))


def _authorization(**kwargs: Any) -> ExecutionAuthorization:
    base = {
        "executable": False,
        "effect_execution_authorization": False,
        "authorization_status": "blocked",
        "authorization_rule_id": "rule-1",
        "owner_phase": "apply",
        "strict_disposition": "block",
        "required_proofs": ("phase_local_replay_authorization",),
        "safe_default": "block_until_phase_local_gate",
    }
    base.update(kwargs)
    return ExecutionAuthorization(**cast(Any, base))


def _resolver(**kwargs: Any) -> ResolverBinding:
    base = {
        "binding_id": "rb:test",
        "op_label": "[test] REPLACE 1 §",
        "target_text": "section:1",
        "target_path": (("section", "1"),),
        "binding_status": "resolved",
        "policy_id": "test.policy.v1",
        "rung_id": RUNG_SCOPED_FIND,
    }
    base.update(kwargs)
    return ResolverBinding(**cast(Any, base))


def test_payload_replay_verification_map_defaults_are_frozen_dicts() -> None:
    carriers = (
        PayloadCompletenessWitness(kind="complete"),
        SlotBinding(
            binding_id="b1",
            source_slot_id="s1",
            target_slot_id="t1",
            binding_status="bound",
        ),
        SlotBindingReport(
            subject_id="subj",
            jurisdiction="fi",
            owner_phase="payload_elaboration",
            binding_status="complete",
            completeness_kind="complete",
        ),
        PayloadElaborationResult(
            result_id="r1",
            jurisdiction="fi",
            owner_phase="payload_elaboration",
            elaboration_status="elaborated",
            payload_surface_kind="IRNode",
            completeness_kind="complete",
        ),
        ReplayAmendmentStep(source_id="source"),
        ReplaySummary(jurisdiction="fi", base_id="2010/1", as_of="2026-01-01"),
        _current_text_matrix(),
        VerifyIssue(code="x", message="y"),
        DivergenceRecord(address="section:1", kind="MISMATCH"),
        CoverageAttribution(),
        VerifySummary(jurisdiction="fi", base_id="2010/1"),
        _mutation_proof(),
        _phase_gate(),
        _authorization(),
        _resolver(),
    )
    for carrier in carriers:
        assert type(carrier.detail) is FrozenDict
        assert carrier.detail == FrozenDict()


def test_payload_replay_verification_maps_survive_caller_dict_mutation() -> None:
    """Detail maps must not alias caller-owned mutable dicts (LP-1 falsifier)."""

    def _check(build) -> None:
        caller_detail: dict[str, object] = {"k": "v", "nested": {"n": 1}}
        carrier = build(caller_detail)
        expected = dict(carrier.detail)
        caller_detail["k"] = "mutated"
        caller_detail["injected"] = True
        cast(dict[str, object], caller_detail["nested"])["n"] = 99
        assert dict(carrier.detail) == expected
        assert isinstance(carrier.detail, FrozenDict)

    _check(lambda d: PayloadCompletenessWitness(kind="complete", detail=d))
    _check(
        lambda d: SlotBinding(
            binding_id="b1",
            source_slot_id="s1",
            target_slot_id="t1",
            binding_status="bound",
            detail=d,
        )
    )
    _check(
        lambda d: SlotBindingReport(
            subject_id="subj",
            jurisdiction="fi",
            owner_phase="payload_elaboration",
            binding_status="complete",
            completeness_kind="complete",
            detail=d,
        )
    )
    _check(
        lambda d: PayloadElaborationResult(
            result_id="r1",
            jurisdiction="fi",
            owner_phase="payload_elaboration",
            elaboration_status="elaborated",
            payload_surface_kind="IRNode",
            completeness_kind="complete",
            detail=d,
        )
    )
    _check(lambda d: ReplayAmendmentStep(source_id="source", detail=d))
    _check(
        lambda d: ReplaySummary(
            jurisdiction="fi",
            base_id="2010/1",
            as_of="2026-01-01",
            detail=d,
        )
    )
    _check(lambda d: _current_text_matrix(detail=d))
    _check(lambda d: VerifyIssue(code="x", message="y", detail=d))
    _check(lambda d: DivergenceRecord(address="section:1", kind="MISMATCH", detail=d))
    _check(lambda d: CoverageAttribution(detail=d))
    _check(lambda d: VerifySummary(jurisdiction="fi", base_id="2010/1", detail=d))
    _check(lambda d: _mutation_proof(detail=d))
    _check(lambda d: _phase_gate(detail=d))
    _check(lambda d: _authorization(detail=d))

    caller_detail = {"k": "v"}
    resolver = _resolver(detail=caller_detail)
    expected = dict(resolver.detail)
    caller_detail["k"] = "mutated"
    caller_detail["injected"] = "x"
    assert dict(resolver.detail) == expected
    assert isinstance(resolver.detail, FrozenDict)


def test_payload_replay_verification_map_direct_assignment_is_blocked() -> None:
    carriers = (
        PayloadCompletenessWitness(kind="complete", detail={"k": "v"}),
        ReplayAmendmentStep(source_id="source", detail={"k": "v"}),
        VerifyIssue(code="x", message="y", detail={"k": "v"}),
        _mutation_proof(detail={"k": "v"}),
        _phase_gate(detail={"k": "v"}),
        _authorization(detail={"k": "v"}),
        _resolver(detail={"k": "v"}),
    )
    for carrier in carriers:
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            cast(Any, carrier.detail)["k"] = "mutated"
