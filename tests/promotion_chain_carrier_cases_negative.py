"""Negative first-link validation tests for promotion-chain carriers."""

from dataclasses import replace

import pytest

from lawvm.core.promotion_chain_carriers.candidate import CandidateRecord
from lawvm.core.promotion_chain_carriers.dossier import (
    validate_first_link_bindings,
)
from lawvm.core.promotion_chain_carriers.types import (
    PermitMintRejectionCode,
    PromotionResidual,
    ProofCheckStatus,
)
from lawvm.core.filter_result import FilterResult
from tests.promotion_chain_carrier_cases_core import (
    _hash,
    _promotion_fixture,
)


def _rebind_downstream(dossier, *, source_witness_set=None, candidate_set=None, claim=None):
    source_witness_set = source_witness_set or dossier.source_witness_set
    candidate_set = candidate_set or dossier.candidate_set
    claim = claim or dossier.candidate_claim
    assert claim is not None
    assessment = replace(
        dossier.authorization_assessment,
        candidate_claim_id=claim.candidate_claim_id,
    )
    proof = replace(
        dossier.dry_run_transition_proof,
        candidate_claim_id=claim.candidate_claim_id,
        assessment_id=assessment.assessment_id,
    )
    decision = replace(
        dossier.adjudication_decision,
        candidate_claim_id=claim.candidate_claim_id,
        dry_run_proof_id=proof.dry_run_proof_id,
    )
    return replace(
        dossier,
        source_witness_set=source_witness_set,
        candidate_set=candidate_set,
        candidate_claim=claim,
        authorization_assessment=assessment,
        dry_run_transition_proof=proof,
        adjudication_decision=decision,
        source_witness_set_id="",
        candidate_set_id="",
        candidate_claim_id="",
        assessment_id="",
        dry_run_proof_id="",
        adjudication_decision_id="",
    )


def test_valid_first_link_is_passive() -> None:
    *_, dossier = _promotion_fixture()
    validation = validate_first_link_bindings(dossier)
    assert validation.valid()
    assert validation.rejection_code is None
    assert validation.authorizes_mutation is False
    assert validation.grants_execution_permit is False


def test_first_link_rejects_downstream_assessment_claim_splice() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.authorization_assessment is not None
    assert dossier.candidate_claim is not None
    forged_assessment = replace(
        dossier.authorization_assessment,
        candidate_claim_id=_hash("different-selected-claim"),
    )
    forged = replace(
        dossier,
        authorization_assessment=forged_assessment,
        assessment_id="",
    )
    validation = validate_first_link_bindings(forged)
    assert not validation.valid()
    assert validation.rejection_code is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    assert validation.carrier == "authorization_assessment.candidate_claim_id"


def test_first_link_rejects_clean_account_check_without_bound_roots() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.dry_run_transition_proof is not None
    proof = dossier.dry_run_transition_proof
    object.__setattr__(proof, "transition_account_validation_status", ProofCheckStatus.CLEAN)
    object.__setattr__(proof, "dry_run_proof_id", proof.recompute_id())
    assert dossier.adjudication_decision is not None
    decision = replace(
        dossier.adjudication_decision,
        dry_run_proof_id=proof.dry_run_proof_id,
    )
    forged = replace(
        dossier,
        dry_run_transition_proof=proof,
        dry_run_proof_id="",
        adjudication_decision=decision,
        adjudication_decision_id="",
    )
    validation = validate_first_link_bindings(forged)
    assert not validation.valid()
    assert validation.rejection_code is PermitMintRejectionCode.DRY_RUN_CHECK_NOT_CLEAN
    assert validation.carrier == "dry_run_transition_proof.transition_account_validation"


def test_first_link_rejects_dossier_omitting_claim_committed_residual() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="synthetic_open_frontier",
        blocking=True,
        subject_id=dossier.candidate_claim.candidate_claim_id,
    )
    claim = replace(
        dossier.candidate_claim,
        residual_ids=(residual.residual_id,),
    )
    complete = replace(
        _rebind_downstream(dossier, claim=claim),
        residuals=(residual,),
    )
    assert validate_first_link_bindings(complete).valid()

    omitted = replace(complete, residuals=())
    validation = validate_first_link_bindings(omitted)
    assert not validation.valid()
    assert (
        validation.rejection_code
        is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    )
    assert validation.carrier == "residuals"


class _SourceExitNameMeta(type):
    def __getattribute__(cls, name):
        if name == "__name__":
            raise SystemExit("hostile source type name escaped")
        return super().__getattribute__(name)


class _SourceExitName(metaclass=_SourceExitNameMeta):
    pass


def test_candidate_coverage_detail_cannot_be_mutated_by_dict_descriptor() -> None:
    *_, dossier = _promotion_fixture()
    detail = dossier.candidate_set.coverage.detail
    with pytest.raises(TypeError, match="requires a 'dict' object"):
        dict.__setitem__(
            detail,
            "hostile",
            _SourceExitName(),
        )
    assert dossier.candidate_set.coverage.detail is detail
    assert "hostile" not in detail


def test_malformed_source_hashes_block_before_verifier() -> None:
    *_, dossier = _promotion_fixture()
    witness = dossier.source_witness_set.records[0]
    manifestation = replace(witness.manifestation, raw_witness_hash="not-a-hash")
    source_locator = replace(
        witness.source_unit.source_locator,
        quote_hash="not-a-hash",
    )
    source_unit = replace(
        witness.source_unit,
        manifestation_id=manifestation.manifestation_id(),
        source_locator=source_locator,
    )
    # SourceContentId is the earliest owner of raw-byte identity.  Its strict
    # constructor contract rejects the malformed digest while rebuilding the
    # witness, before a source set can exist and before the minter/verifier
    # boundary can be entered.
    with pytest.raises(
        ValueError,
        match="SourceContentId.raw_witness_hash must be a sha256 identifier",
    ):
        replace(
            witness,
            manifestation=manifestation,
            source_unit=source_unit,
        )


def test_duplicate_occurrence_counts_remain_committed_and_transportable() -> None:
    *_, dossier = _promotion_fixture()
    source = dossier.source_witness_set
    source_twice = replace(source, records=source.records * 2)
    source_thrice = replace(source, records=source.records * 3)
    assert source_twice.source_witness_set_id != source_thrice.source_witness_set_id
    assert len(source_twice.to_canonical_dict()["records"]) == 2
    assert len(source_thrice.to_canonical_dict()["records"]) == 3
    assert source_twice.is_complete() is False
    assert source_thrice.is_complete() is False

    candidate = dossier.candidate_set
    candidate_twice = replace(
        candidate,
        candidates=FilterResult(
            accepted_items=candidate.candidates.accepted_items * 2,
        ),
    )
    candidate_thrice = replace(
        candidate,
        candidates=FilterResult(
            accepted_items=candidate.candidates.accepted_items * 3,
        ),
    )
    assert candidate_twice.candidate_set_hash != candidate_thrice.candidate_set_hash
    assert len(candidate_twice.to_canonical_dict()["accepted_candidates"]) == 2
    assert len(candidate_thrice.to_canonical_dict()["accepted_candidates"]) == 3
    assert candidate_twice.is_mintable() is False
    assert candidate_thrice.is_mintable() is False

    residual = PromotionResidual(code="duplicate-input", blocking=True)
    source_residual_twice = replace(source, residuals=(residual,) * 2)
    source_residual_thrice = replace(source, residuals=(residual,) * 3)
    assert source_residual_twice.source_witness_set_id != source_residual_thrice.source_witness_set_id
    assert len(source_residual_twice.to_canonical_dict()["caller_residuals"]) == 2
    assert len(source_residual_thrice.to_canonical_dict()["caller_residuals"]) == 3

    candidate_residual_twice = replace(candidate, residuals=(residual,) * 2)
    candidate_residual_thrice = replace(candidate, residuals=(residual,) * 3)
    assert candidate_residual_twice.candidate_set_hash != candidate_residual_thrice.candidate_set_hash
    assert len(candidate_residual_twice.to_canonical_dict()["caller_residuals"]) == 2
    assert len(candidate_residual_thrice.to_canonical_dict()["caller_residuals"]) == 3


def test_separate_equal_claim_owned_record_satisfies_semantic_membership() -> None:
    *_, dossier = _promotion_fixture()
    accepted = dossier.candidate_set.candidates.accepted_items[0]
    separate = replace(accepted)
    assert separate is not accepted and separate == accepted
    claim = replace(dossier.candidate_claim, candidate=separate)
    changed = _rebind_downstream(dossier, claim=claim)
    assert validate_first_link_bindings(changed).valid()


@pytest.mark.parametrize(
    "field_name", ("target_region_commitment", "operation_materiality_commitment", "candidate_record_leaf_hash")
)
def test_separate_claim_owned_record_caches_are_checked_at_first_link(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    separate = replace(dossier.candidate_set.candidates.accepted_items[0])
    object.__setattr__(separate, field_name, _hash(f"foreign-nested-{field_name}"))
    claim = replace(dossier.candidate_claim, candidate=separate)
    if field_name == "candidate_record_leaf_hash":
        # The record leaf was never part of the historical claim identity.
        assert claim.candidate_claim_id == dossier.candidate_claim.candidate_claim_id
    changed = _rebind_downstream(dossier, claim=claim)
    result = validate_first_link_bindings(changed)
    assert not result.valid()
    assert result.rejection_code is (
        PermitMintRejectionCode.CARRIER_HASH_MISMATCH
        if field_name == "candidate_record_leaf_hash"
        else PermitMintRejectionCode.CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH
    )


@pytest.mark.parametrize("bad_node", ("wrong_record_type", "record_subclass", "wrong_scope_type"))
def test_claim_owned_graph_is_typed_before_delegated_methods(bad_node: str) -> None:
    import copy

    *_, dossier = _promotion_fixture()

    class HostileRecord(CandidateRecord):
        def _identity_body(self):
            raise SystemExit("nested record method must not run")

        def recompute_leaf_hash(self):
            raise SystemExit("nested record method must not run")

    claim = copy.copy(dossier.candidate_claim)
    if bad_node == "wrong_scope_type":
        candidate = copy.copy(claim.candidate)
        object.__setattr__(candidate, "effective_time_scope", object())
    elif bad_node == "record_subclass":
        candidate = object.__new__(HostileRecord)
    else:
        candidate = object()
    object.__setattr__(claim, "candidate", candidate)
    changed = copy.copy(dossier)
    object.__setattr__(changed, "candidate_claim", claim)
    result = validate_first_link_bindings(changed)
    assert not result.valid()
    assert result.carrier.startswith("candidate_claim.candidate")


def test_unique_accepted_materiality_check_is_live_at_first_link_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.core.promotion_chain_carriers.dossier as owner

    *_, dossier = _promotion_fixture()
    foreign = replace(
        dossier.candidate_claim.candidate, payload_materiality_commitment=_hash("foreign-fully-resealed-payload")
    )
    claim = replace(dossier.candidate_claim, candidate=foreign)
    changed = _rebind_downstream(dossier, claim=claim)
    assert (
        validate_first_link_bindings(changed).rejection_code is PermitMintRejectionCode.CANDIDATE_MATERIALITY_MISMATCH
    )
    monkeypatch.setattr(owner, "_validate_selected_candidate_membership", lambda *args: None)
    assert validate_first_link_bindings(changed).valid()


__all__ = [name for name in globals() if name.startswith("test_")]
