"""Negative permit-minting tests for promotion-chain carriers."""

from dataclasses import fields, replace
from enum import StrEnum

import pytest

from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import (
    CandidateRecord,
    CandidateSet,
)
from lawvm.core.promotion_chain_carriers.dossier import (
    PromotionDossier,
    validate_first_link_bindings,
)
from lawvm.core.promotion_chain_carriers.evidence import (
    AdjudicationDecision,
    AuthorizationAssessment,
    DryRunTransitionProof,
)
from lawvm.core.promotion_chain_carriers.mint import mint_execution_permit
from lawvm.core.promotion_chain_carriers.permit import PermitMintResult
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessSet
from lawvm.core.promotion_chain_carriers.types import (
    AdjudicationStatus,
    DependencyStatus,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    PermitMintStatus,
    PromotionResidual,
    ProofCheckStatus,
)
from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.source import Availability, LogicalKind, SourceRole
from tests.promotion_chain_carrier_cases_core import (
    _FIRST_LINK_FINGERPRINT,
    _hash,
    _candidate_record,
    _promotion_fixture,
    _witness_record,
)

def _replace_first_link(
    dossier,
    *,
    source_witness_set=None,
    candidate_set=None,
    claim=None,
):
    return replace(
        dossier,
        source_witness_set=(dossier.source_witness_set if source_witness_set is None else source_witness_set),
        candidate_set=dossier.candidate_set if candidate_set is None else candidate_set,
        candidate_claim=dossier.candidate_claim if claim is None else claim,
        source_witness_set_id="" if source_witness_set is not None else dossier.source_witness_set_id,
        candidate_set_id="" if candidate_set is not None else dossier.candidate_set_id,
        candidate_claim_id="" if claim is not None else dossier.candidate_claim_id,
    )


def _mint_rejection(dossier) -> PermitMintRejectionCode:
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    return result.rejection.code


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


@pytest.mark.parametrize(
    ("mutation", "carrier"),
    (
        ("locator", "manifestation.locator"),
        ("source_locator", "source_unit.source_locator"),
        ("attempts", "lane_selection.attempts"),
        ("record_residuals", ".residuals"),
    ),
)
def test_malformed_nested_source_graph_rejects_without_raising(
    mutation: str,
    carrier: str,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    witness = dossier.source_witness_set.records[0]
    if mutation == "locator":
        object.__setattr__(witness.manifestation, "locator", 7)
    elif mutation == "source_locator":
        object.__setattr__(witness.source_unit, "source_locator", 7)
    elif mutation == "attempts":
        object.__setattr__(witness.lane_selection, "attempts", 7)
    else:
        object.__setattr__(witness, "residuals", 7)
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH
    assert carrier in result.rejection.carrier


def test_fully_rebound_invalid_source_locator_scheme_is_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    source_set = dossier.source_witness_set
    witness = source_set.records[0]
    object.__setattr__(witness.manifestation.locator, "scheme", 7)
    object.__setattr__(
        witness.source_unit,
        "manifestation_id",
        witness.manifestation.manifestation_id,
    )
    object.__setattr__(witness, "record_leaf_hash", witness.recompute_leaf_hash())
    object.__setattr__(
        source_set,
        "source_witness_record_set_root",
        source_set._record_set_root(),
    )
    object.__setattr__(source_set, "source_witness_set_id", source_set.recompute_id())
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=source_set.source_witness_set_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_fully_rebound_duplicate_candidate_paths_are_not_normalized_by_hashing() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    record = candidate_set.candidates.accepted_items[0]
    duplicate_paths = ("section:1", "section:1")
    object.__setattr__(record, "expected_migration_paths", duplicate_paths)
    object.__setattr__(
        record,
        "operation_materiality_commitment",
        record.recompute_operation_materiality_commitment(),
    )
    object.__setattr__(record, "candidate_record_leaf_hash", record.recompute_leaf_hash())
    object.__setattr__(candidate_set, "candidate_set_hash", candidate_set.recompute_hash())
    claim = dossier.candidate_claim
    object.__setattr__(claim.candidate, "expected_migration_paths", duplicate_paths)
    object.__setattr__(claim, "candidate_set_hash", candidate_set.candidate_set_hash)
    object.__setattr__(
        claim.candidate, "operation_materiality_commitment", claim.recompute_operation_materiality_commitment()
    )
    object.__setattr__(claim, "candidate_claim_id", claim.recompute_id())
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_rebound_duplicate_dossier_finding_is_not_collapsed_by_conservation() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.finding_ids
    finding_id = dossier.finding_ids[0]
    object.__setattr__(dossier, "finding_ids", (finding_id, finding_id))
    object.__setattr__(dossier, "promotion_dossier_root", dossier.recompute_root())
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


@pytest.mark.parametrize("field_name", ("checker_id", "code_id", "jurisdiction"))
def test_rebound_non_string_dossier_scalar_is_rejected(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(dossier, field_name, 7)
    object.__setattr__(dossier, "promotion_dossier_root", dossier.recompute_root())
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_hostile_claim_scalar_cannot_raise_through_constructor_rebuild() -> None:
    class RaisingString:
        def __str__(self) -> str:
            raise RuntimeError("hostile string conversion")

    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    object.__setattr__(dossier.candidate_claim.candidate, "action_family", RaisingString())
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


@pytest.mark.parametrize(
    "field_name",
    ("target_region_commitment", "candidate_record_leaf_hash"),
)
def test_candidate_cached_projection_commitment_is_live_checked(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    record = dossier.candidate_set.candidates.accepted_items[0]
    object.__setattr__(record, field_name, _hash(f"forged-{field_name}"))
    expected = (
        PermitMintRejectionCode.CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH
        if field_name == "target_region_commitment"
        else PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    )
    assert _mint_rejection(dossier) is expected


@pytest.mark.parametrize(
    "field_name",
    ("record_leaf_hash", "source_witness_record_set_root"),
)
def test_source_cached_projection_commitment_is_live_checked(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    target = dossier.source_witness_set.records[0] if field_name == "record_leaf_hash" else dossier.source_witness_set
    object.__setattr__(target, field_name, _hash(f"forged-{field_name}"))
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_HASH_MISMATCH


def test_noncanonical_dossier_finding_order_is_rejected() -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier,
        "finding_ids",
        ("z-finding", "finding:nonblocking:1"),
    )
    object.__setattr__(dossier, "promotion_dossier_root", dossier.recompute_root())
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_comparison_only_source_role_cannot_support_candidate_claim() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    source_set = dossier.source_witness_set
    witness = source_set.records[0]
    unit = replace(
        witness.source_unit,
        source_role=SourceRole.CURRENT_CONSOLIDATION_ORACLE,
    )
    changed_witness = replace(witness, source_unit=unit)
    changed_source = replace(source_set, records=(changed_witness,))
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=changed_source.source_witness_set_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=changed_source,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.SOURCE_WITNESS_SET_INCOMPLETE


def test_claim_residual_disposition_requires_independent_verification() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="fi_candidate_population_completeness_unproved",
        blocking=False,
        open=False,
        subject_id="section:1",
    )
    claim = replace(dossier.candidate_claim, residual_ids=(residual.residual_id,))
    changed = _rebind_downstream(dossier, claim=claim)
    changed = replace(changed, residuals=(residual,))
    assert _mint_rejection(changed) is (PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION)


@pytest.mark.parametrize("owner", ("source_witness_set", "candidate_set"))
def test_malformed_cached_residual_snapshot_is_typed_rejection(owner: str) -> None:
    *_, dossier = _promotion_fixture()
    carrier = getattr(dossier, owner)
    assert carrier is not None
    object.__setattr__(carrier, "all_residuals", 7)
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH
    assert f"{owner}.all_residuals" in result.rejection.carrier


@pytest.mark.parametrize(
    ("carrier_name", "field_name"),
    (
        ("authorization_assessment", "assessment_id"),
        ("dry_run_transition_proof", "predicted_receipt_set_root"),
        ("dry_run_transition_proof", "dry_run_proof_id"),
        ("adjudication_decision", "adjudication_decision_id"),
    ),
)
def test_downstream_cached_commitment_is_not_repaired_silently(
    carrier_name: str,
    field_name: str,
) -> None:
    *_, dossier = _promotion_fixture()
    carrier = getattr(dossier, carrier_name)
    assert carrier is not None
    object.__setattr__(carrier, field_name, _hash(f"forged-{field_name}"))
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert field_name in result.rejection.carrier


def test_recursive_source_metadata_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    metadata: dict[str, object] = {}
    metadata["self"] = metadata
    object.__setattr__(
        dossier.source_witness_set.records[0].source_unit,
        "semantic_metadata",
        metadata,
    )
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_deep_source_metadata_does_not_exhaust_python_recursion() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    root: list[object] = []
    cursor = root
    for _ in range(1500):
        child: list[object] = []
        cursor.append(child)
        cursor = child
    object.__setattr__(
        dossier.source_witness_set.records[0].source_unit,
        "semantic_metadata",
        {"deep": root},
    )
    # The shape itself is valid. Later source-unit reconstruction may reject the
    # substrate's recursive canonicalizer, but the named boundary must type that
    # outcome rather than leak RecursionError.
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_fully_rebound_non_normalized_effective_scope_is_rejected() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    record = candidate_set.candidates.accepted_items[0]
    claim = dossier.candidate_claim
    object.__setattr__(record.effective_time_scope, "valid_from", " 2026-01-01 ")
    object.__setattr__(claim.effective_time_scope, "valid_from", " 2026-01-01 ")
    object.__setattr__(
        record,
        "operation_materiality_commitment",
        record.recompute_operation_materiality_commitment(),
    )
    object.__setattr__(record, "candidate_record_leaf_hash", record.recompute_leaf_hash())
    object.__setattr__(candidate_set, "candidate_set_hash", candidate_set.recompute_hash())
    object.__setattr__(claim, "candidate_set_hash", candidate_set.candidate_set_hash)
    object.__setattr__(
        claim.candidate, "operation_materiality_commitment", claim.recompute_operation_materiality_commitment()
    )
    object.__setattr__(claim, "candidate_claim_id", claim.recompute_id())
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_fully_rebound_foreign_jurisdiction_source_graph_is_rejected() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    witness = dossier.source_witness_set.records[0]
    source_record = replace(witness.source_record, jurisdiction="se")
    manifestation = replace(
        witness.manifestation,
        source_record_id=source_record.source_record_id,
    )
    source_locator = replace(witness.source_unit.source_locator, jurisdiction="se")
    source_unit = replace(
        witness.source_unit,
        manifestation_id=manifestation.manifestation_id,
        source_record_id=source_record.source_record_id,
        work_id="se:act:301/2004",
        source_locator=source_locator,
    )
    changed_witness = replace(
        witness,
        source_record=source_record,
        manifestation=manifestation,
        source_unit=source_unit,
    )
    source_set = replace(
        dossier.source_witness_set,
        records=(changed_witness,),
    )
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=source_set.source_witness_set_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH


def test_cached_aggregate_residual_body_is_live_checked() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="closed-source-note",
        blocking=False,
        open=False,
        subject_id="source:1",
    )
    source_set = replace(dossier.source_witness_set, residuals=(residual,))
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=source_set.source_witness_set_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    forged = PromotionResidual(
        code="different-source-note",
        blocking=False,
        open=False,
        subject_id="source:1",
    )
    object.__setattr__(forged, "residual_id", residual.residual_id)
    object.__setattr__(source_set, "all_residuals", (forged,))
    assert _mint_rejection(changed) is PermitMintRejectionCode.RESIDUAL_INTEGRITY_MISMATCH


@pytest.mark.parametrize("owner", ("source_witness_set", "candidate_set"))
def test_closed_first_link_caller_residual_requires_verified_disposition(
    owner: str,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="unregistered-first-link-note",
        blocking=False,
        open=False,
        subject_id="scope:1",
    )
    if owner == "source_witness_set":
        source_set = replace(dossier.source_witness_set, residuals=(residual,))
        claim = replace(
            dossier.candidate_claim,
            source_witness_set_id=source_set.source_witness_set_id,
        )
        changed = _rebind_downstream(
            dossier,
            source_witness_set=source_set,
            claim=claim,
        )
    else:
        candidate_set = replace(dossier.candidate_set, residuals=(residual,))
        claim = replace(
            dossier.candidate_claim,
            candidate_set_hash=candidate_set.candidate_set_hash,
        )
        changed = _rebind_downstream(
            dossier,
            candidate_set=candidate_set,
            claim=claim,
        )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION)


@pytest.mark.parametrize(
    ("owner", "field_name", "enum_value"),
    (
        ("source_record", "logical_kind", LogicalKind.ACT_XML),
        (
            "manifestation",
            "availability",
            Availability.AVAILABLE_IN_LAWVM_CAS,
        ),
    ),
)
def test_registered_source_enum_forms_are_accepted(
    owner: str,
    field_name: str,
    enum_value: object,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    witness = dossier.source_witness_set.records[0]
    object.__setattr__(getattr(witness, owner), field_name, enum_value)
    # Enum and string forms have the same canonical wire value; neither form is
    # an authority distinction, and the otherwise-clean graph reaches the
    # independent-verifier boundary.
    assert _mint_rejection(dossier) is PermitMintRejectionCode.VERIFIER_ABSENT


def test_malformed_exact_source_enum_member_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    malformed = str.__new__(LogicalKind, "act_xml")
    object.__setattr__(
        dossier.source_witness_set.records[0].source_record,
        "logical_kind",
        malformed,
    )
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_missing_postconstruction_source_slot_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    object.__delattr__(
        dossier.source_witness_set.records[0].source_record,
        "jurisdiction",
    )
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


@pytest.mark.parametrize(
    "field_name",
    (
        "source_witness_set",
        "candidate_set",
        "candidate_claim",
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
    ),
)
def test_missing_carrier_returns_typed_rejection(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    incomplete = replace(dossier, **{field_name: None})
    result = mint_execution_permit(
        incomplete,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.status is PermitMintStatus.REJECTED
    assert result.permit is None
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.MISSING_CARRIER
    assert field_name in result.rejection.carrier


def test_carrier_hash_mismatch_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    mismatched = replace(dossier, candidate_claim_id=_hash("wrong-claim-ref"))
    result = mint_execution_permit(
        mismatched,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == "candidate_claim"


def test_tampered_carrier_content_id_returns_typed_rejection() -> None:
    _, claim, _, _, _, dossier = _promotion_fixture()
    object.__setattr__(claim, "candidate_claim_id", _hash("tampered-claim-id"))
    result = mint_execution_permit(
        dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == "candidate_claim"


@pytest.mark.parametrize(
    "id_field,carrier_name",
    (
        ("source_witness_set_id", "source_witness_set"),
        ("candidate_set_id", "candidate_set"),
    ),
)
def test_first_link_wrong_dossier_ref_returns_typed_rejection(id_field: str, carrier_name: str) -> None:
    # first-link identity contract: a well-formed but wrong stored id for either first-link carrier must
    # be caught by the mint identity recompute (dossier_id != live recompute).
    *_, dossier = _promotion_fixture()
    mismatched = replace(dossier, **{id_field: _hash("wrong-first-link-ref")})
    result = mint_execution_permit(mismatched, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == carrier_name


@pytest.mark.parametrize(
    "carrier_attr,id_attr,carrier_name",
    (
        ("source_witness_set", "source_witness_set_id", "source_witness_set"),
        ("candidate_set", "candidate_set_hash", "candidate_set"),
    ),
)
def test_first_link_tampered_content_id_returns_typed_rejection(
    carrier_attr: str, id_attr: str, carrier_name: str
) -> None:
    # first-link identity contract: tampering a first-link carrier's own stored id (post-construction) must
    # be caught by the mint identity recompute (carried_id != live recompute).
    *_, dossier = _promotion_fixture()
    carrier = getattr(dossier, carrier_attr)
    object.__setattr__(carrier, id_attr, _hash("tampered-first-link-id"))
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == carrier_name


def test_first_link_preserved_reference_swap_returns_typed_rejection() -> None:
    # first-link identity contract (the exact laundering scenario): swap the source_witness_set for a
    # different-but-well-formed one while preserving the old dossier reference id.
    # The mint identity recompute must reject (old dossier_id != alternate recompute).
    *_, dossier = _promotion_fixture()
    alternate = SourceWitnessSet(
        records=(_witness_record(text="alternate witness §9"),),
        source_policy_fingerprint=_FIRST_LINK_FINGERPRINT,
    )
    assert alternate.source_witness_set_id != dossier.source_witness_set_id
    swapped = replace(dossier, source_witness_set=alternate)
    # replace() preserves the old source_witness_set_id ref (declared, non-empty).
    assert swapped.source_witness_set_id == dossier.source_witness_set_id
    result = mint_execution_permit(swapped, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_HASH_MISMATCH
    assert result.rejection.carrier == "source_witness_set"


def test_valid_first_link_is_passive_and_minter_continues_to_verifier_boundary() -> None:
    *_, dossier = _promotion_fixture()
    validation = validate_first_link_bindings(dossier)
    assert validation.valid
    assert validation.rejection_code is None
    assert validation.authorizes_mutation is False
    assert validation.grants_execution_permit is False
    assert _mint_rejection(dossier) is PermitMintRejectionCode.VERIFIER_ABSENT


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
    assert not validation.valid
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
    assert not validation.valid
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
    assert validate_first_link_bindings(complete).valid

    omitted = replace(complete, residuals=())
    validation = validate_first_link_bindings(omitted)
    assert not validation.valid
    assert (
        validation.rejection_code
        is PermitMintRejectionCode.CARRIER_BINDING_MISMATCH
    )
    assert validation.carrier == "residuals"


def test_incomplete_source_set_has_distinct_production_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    incomplete = SourceWitnessSet(
        records=(),
        source_policy_fingerprint=_FIRST_LINK_FINGERPRINT,
    )
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=incomplete.source_witness_set_id,
    )
    changed = _replace_first_link(
        dossier,
        source_witness_set=incomplete,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.SOURCE_WITNESS_SET_INCOMPLETE


def test_claim_source_set_cross_binding_has_distinct_production_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=_hash("foreign-source-set"),
    )
    changed = _replace_first_link(dossier, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CLAIM_SOURCE_SET_MISMATCH


def test_claim_candidate_set_cross_binding_has_distinct_production_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_claim is not None
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=_hash("foreign-candidate-set"),
    )
    changed = _replace_first_link(dossier, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CLAIM_CANDIDATE_SET_MISMATCH


@pytest.mark.parametrize(
    ("selected_ids", "expected_code"),
    (
        ((), PermitMintRejectionCode.SELECTED_CANDIDATE_ABSENT),
        (
            ("candidate:fi:1", "candidate:fi:1"),
            PermitMintRejectionCode.SELECTED_CANDIDATE_DUPLICATE,
        ),
    ),
)
def test_claim_selection_cardinality_has_distinct_production_rejection(
    selected_ids: tuple[str, ...],
    expected_code: PermitMintRejectionCode,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    coverage = replace(
        dossier.candidate_set.coverage,
        selected_candidate_ids=selected_ids,
    )
    candidate_set = replace(dossier.candidate_set, coverage=coverage)
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _replace_first_link(dossier, candidate_set=candidate_set, claim=claim)
    assert _mint_rejection(changed) is expected_code


def test_two_distinct_selected_candidates_fail_as_non_singleton() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    coverage = replace(
        dossier.candidate_set.coverage,
        candidate_count=2,
        candidate_ids=("candidate:fi:1", "candidate:fi:2"),
        selected_candidate_ids=("candidate:fi:1", "candidate:fi:2"),
    )
    candidate_set = replace(
        dossier.candidate_set,
        candidates=FilterResult(
            accepted_items=(
                _candidate_record(),
                _candidate_record("candidate:fi:2"),
            )
        ),
        coverage=coverage,
    )
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.SELECTION_NOT_SINGLETON


def test_selected_candidate_absent_from_accepted_lane_has_distinct_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = replace(
        dossier.candidate_set,
        candidates=FilterResult(accepted_items=(_candidate_record("candidate:fi:other"),)),
    )
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _replace_first_link(dossier, candidate_set=candidate_set, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CANDIDATE_RECORD_ABSENT


def test_selected_candidate_duplicate_in_accepted_lane_has_distinct_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    coverage = replace(dossier.candidate_set.coverage, candidate_count=2)
    candidate_set = replace(
        dossier.candidate_set,
        candidates=FilterResult(accepted_items=(_candidate_record(), _candidate_record())),
        coverage=coverage,
    )
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _replace_first_link(dossier, candidate_set=candidate_set, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CANDIDATE_RECORD_DUPLICATE


def test_selected_candidate_materiality_change_has_distinct_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    changed_record = replace(
        _candidate_record(),
        payload_materiality_commitment=_hash("different-payload"),
    )
    candidate_set = replace(
        dossier.candidate_set,
        candidates=FilterResult(accepted_items=(changed_record,)),
    )
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _replace_first_link(dossier, candidate_set=candidate_set, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CANDIDATE_MATERIALITY_MISMATCH


def test_locally_blocked_candidate_set_has_distinct_production_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    blocker = PromotionResidual(code="candidate-set-test-blocker", blocking=True)
    candidate_set = replace(dossier.candidate_set, residuals=(blocker,))
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=candidate_set.candidate_set_hash,
    )
    changed = _replace_first_link(dossier, candidate_set=candidate_set, claim=claim)
    assert _mint_rejection(changed) is PermitMintRejectionCode.CANDIDATE_SET_NOT_MINTABLE


def test_live_source_residuals_defeat_refreshed_hash_laundering() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    source_set = dossier.source_witness_set
    attempt = source_set.records[0].lane_selection.attempts[0]
    object.__setattr__(attempt, "lane_attempt_status", "selected_parse_failed")
    refreshed_source_id = source_set.recompute_id()
    object.__setattr__(source_set, "source_witness_set_id", refreshed_source_id)
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=refreshed_source_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.SOURCE_WITNESS_SET_SNAPSHOT_MISMATCH


def test_live_candidate_residuals_defeat_refreshed_hash_laundering() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    object.__setattr__(
        candidate_set.coverage,
        "candidate_ids",
        ("candidate:foreign",),
    )
    refreshed_set_hash = candidate_set.recompute_hash()
    object.__setattr__(candidate_set, "candidate_set_hash", refreshed_set_hash)
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=refreshed_set_hash,
    )
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.CANDIDATE_SET_SNAPSHOT_MISMATCH


@pytest.mark.parametrize(
    ("field_name", "changed_value"),
    (
        ("action_family", "repeal"),
        ("target_address", (("section", "9"),)),
        ("target_region", ("section:9",)),
        (
            "effective_time_scope",
            EffectiveTimeScope(valid_from="2027-01-01"),
        ),
        ("payload_materiality_commitment", _hash("mutated-payload")),
        ("extent_commitment", _hash("mutated-extent")),
        ("branch_id", "counterfactual"),
        ("jurisdiction", "se"),
        ("expected_migration_paths", ("section:9",)),
        ("expected_recovery_paths", ("section:9",)),
        ("expected_editorial_projection_paths", ("section:9",)),
    ),
)
def test_live_materiality_defeats_refreshed_hash_laundering(
    field_name: str,
    changed_value: object,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    record = candidate_set.candidates.accepted_items[0]
    object.__setattr__(record, field_name, changed_value)
    refreshed_set_hash = candidate_set.recompute_hash()
    object.__setattr__(candidate_set, "candidate_set_hash", refreshed_set_hash)
    claim = replace(
        dossier.candidate_claim,
        candidate_set_hash=refreshed_set_hash,
    )
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH)


@pytest.mark.parametrize("carrier_kind", ("source", "candidate_set", "claim"))
def test_first_link_carrier_subclasses_fail_before_overridable_methods(
    carrier_kind: str,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None

    class ForgedSourceSet(SourceWitnessSet):
        @property
        def is_complete(self) -> bool:
            return True

    class ForgedCandidateSet(CandidateSet):
        @property
        def is_mintable(self) -> bool:
            return True

    class ForgedClaim(CandidateClaim):
        def recompute_id(self) -> str:
            return self.candidate_claim_id

    if carrier_kind == "source":
        forged = ForgedSourceSet(
            records=(),
            source_policy_fingerprint=_FIRST_LINK_FINGERPRINT,
        )
        claim = replace(
            dossier.candidate_claim,
            source_witness_set_id=forged.source_witness_set_id,
        )
        changed = _rebind_downstream(
            dossier,
            source_witness_set=forged,
            claim=claim,
        )
    elif carrier_kind == "candidate_set":
        forged = ForgedCandidateSet(
            construction_family=dossier.candidate_set.construction_family,
            scope_id=dossier.candidate_set.scope_id,
            candidates=dossier.candidate_set.candidates,
            coverage=dossier.candidate_set.coverage,
            generator_fingerprint=dossier.candidate_set.generator_fingerprint,
        )
        claim = replace(
            dossier.candidate_claim,
            candidate_set_hash=forged.candidate_set_hash,
        )
        changed = _rebind_downstream(
            dossier,
            candidate_set=forged,
            claim=claim,
        )
    else:
        forged = ForgedClaim(
            **{
                field.name: getattr(dossier.candidate_claim, field.name)
                for field in fields(CandidateClaim)
                if field.init
            }
        )
        changed = _rebind_downstream(dossier, claim=forged)
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_promotion_dossier_subclass_has_typed_runtime_rejection() -> None:
    *_, dossier = _promotion_fixture()

    class ForgedDossier(PromotionDossier):
        def recompute_root(self) -> str:
            return self.promotion_dossier_root

    forged = ForgedDossier(
        **{field.name: getattr(dossier, field.name) for field in fields(PromotionDossier) if field.init}
    )
    assert _mint_rejection(forged) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_nested_candidate_record_subclass_cannot_forge_materiality() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    original = dossier.candidate_set.candidates.accepted_items[0]

    class ForgedRecord(CandidateRecord):
        def _materiality_body(self):
            return original._materiality_body()

    forged = ForgedRecord(
        **{field.name: getattr(original, field.name) for field in fields(CandidateRecord) if field.init}
    )
    object.__setattr__(forged, "action_family", "repeal")
    candidate_set = replace(
        dossier.candidate_set,
        candidates=FilterResult(accepted_items=(forged,)),
    )
    changed = _rebind_downstream(dossier, candidate_set=candidate_set)
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


@pytest.mark.parametrize(
    "carrier_name",
    (
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
    ),
)
def test_downstream_carrier_subclass_cannot_forge_recomputation(
    carrier_name: str,
) -> None:
    *_, dossier = _promotion_fixture()
    original = getattr(dossier, carrier_name)
    if carrier_name == "authorization_assessment":

        class ForgedAssessment(AuthorizationAssessment):
            pass

        carrier_type = AuthorizationAssessment
        forged = ForgedAssessment(
            **{field.name: getattr(original, field.name) for field in fields(carrier_type) if field.init}
        )
    elif carrier_name == "dry_run_transition_proof":

        class ForgedProof(DryRunTransitionProof):
            pass

        carrier_type = DryRunTransitionProof
        forged = ForgedProof(
            **{field.name: getattr(original, field.name) for field in fields(carrier_type) if field.init}
        )
    else:

        class ForgedDecision(AdjudicationDecision):
            pass

        carrier_type = AdjudicationDecision
        forged = ForgedDecision(
            **{field.name: getattr(original, field.name) for field in fields(carrier_type) if field.init}
        )
    changed = replace(dossier, **{carrier_name: forged})
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


@pytest.mark.parametrize("carrier_kind", ("source", "candidate_set"))
@pytest.mark.parametrize(
    ("field_name", "changed_value"),
    (
        ("blocking", False),
        ("open", False),
        ("code", "mutated-residual-code"),
        ("subject_id", "mutated-subject"),
        ("detail_hash", _hash("mutated-residual-detail")),
    ),
)
def test_mutated_first_link_residual_identity_fails_closed(
    carrier_kind: str,
    field_name: str,
    changed_value: object,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="first-link-test-blocker",
        blocking=True,
        subject_id="first-link-scope",
        detail_hash=_hash("original-residual-detail"),
    )
    if carrier_kind == "source":
        source_set = replace(dossier.source_witness_set, residuals=(residual,))
        claim = replace(
            dossier.candidate_claim,
            source_witness_set_id=source_set.source_witness_set_id,
        )
        changed = _rebind_downstream(
            dossier,
            source_witness_set=source_set,
            claim=claim,
        )
    else:
        candidate_set = replace(dossier.candidate_set, residuals=(residual,))
        claim = replace(
            dossier.candidate_claim,
            candidate_set_hash=candidate_set.candidate_set_hash,
        )
        changed = _rebind_downstream(
            dossier,
            candidate_set=candidate_set,
            claim=claim,
        )
    object.__setattr__(residual, field_name, changed_value)
    assert _mint_rejection(changed) is (PermitMintRejectionCode.RESIDUAL_INTEGRITY_MISMATCH)


def test_duplicate_declared_coverage_ids_fail_after_refreshed_rebind() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    object.__setattr__(
        candidate_set.coverage,
        "candidate_ids",
        ("candidate:fi:1", "candidate:fi:1"),
    )
    refreshed_hash = candidate_set.recompute_hash()
    object.__setattr__(candidate_set, "candidate_set_hash", refreshed_hash)
    claim = replace(dossier.candidate_claim, candidate_set_hash=refreshed_hash)
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CANDIDATE_SET_SNAPSHOT_MISMATCH)


def test_injected_record_residual_is_reconciled_against_live_record() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_claim is not None
    source_set = dossier.source_witness_set
    record = source_set.records[0]
    blocker = PromotionResidual(code="injected-record-blocker", blocking=True)
    object.__setattr__(record, "residuals", (blocker,))
    refreshed_id = source_set.recompute_id()
    object.__setattr__(source_set, "source_witness_set_id", refreshed_id)
    claim = replace(dossier.candidate_claim, source_witness_set_id=refreshed_id)
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.SOURCE_WITNESS_SET_SNAPSHOT_MISMATCH)


@pytest.mark.parametrize("carrier_kind", ("source", "candidate_set"))
def test_duplicate_caller_residuals_remain_blocking(carrier_kind: str) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.source_witness_set is not None
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    residual = PromotionResidual(
        code="duplicate-closed-residual",
        blocking=False,
        open=False,
    )
    if carrier_kind == "source":
        source_set = replace(
            dossier.source_witness_set,
            residuals=(residual, residual),
        )
        claim = replace(
            dossier.candidate_claim,
            source_witness_set_id=source_set.source_witness_set_id,
        )
        changed = _rebind_downstream(
            dossier,
            source_witness_set=source_set,
            claim=claim,
        )
        expected = PermitMintRejectionCode.SOURCE_WITNESS_SET_INCOMPLETE
    else:
        candidate_set = replace(
            dossier.candidate_set,
            residuals=(residual, residual),
        )
        claim = replace(
            dossier.candidate_claim,
            candidate_set_hash=candidate_set.candidate_set_hash,
        )
        changed = _rebind_downstream(
            dossier,
            candidate_set=candidate_set,
            claim=claim,
        )
        expected = PermitMintRejectionCode.CANDIDATE_SET_NOT_MINTABLE
    assert _mint_rejection(changed) is expected


def test_complete_coverage_with_live_missing_count_fails_closed() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    candidate_set = dossier.candidate_set
    object.__setattr__(candidate_set.coverage, "missing_candidate_count", 1)
    refreshed_hash = candidate_set.recompute_hash()
    object.__setattr__(candidate_set, "candidate_set_hash", refreshed_hash)
    claim = replace(dossier.candidate_claim, candidate_set_hash=refreshed_hash)
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CANDIDATE_SET_SNAPSHOT_MISMATCH)


def test_malformed_coverage_member_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    object.__setattr__(dossier.candidate_set.coverage, "candidate_ids", ([],))
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_foreign_dependency_status_enum_cannot_bypass_retraction() -> None:
    class ForeignDependencyStatus(StrEnum):
        RETRACTED = "retracted"

    *_, dossier = _promotion_fixture()
    dependency = dossier.dependencies[0]
    object.__setattr__(
        dependency,
        "dependency_status",
        ForeignDependencyStatus.RETRACTED,
    )
    changed = replace(dossier, adjudication_decision_id="")
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_plain_downstream_status_returns_typed_rejection_before_recompute() -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier.authorization_assessment,
        "authorization_status",
        "eligible_for_dry_run",
    )
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_same_valued_foreign_adjudication_enum_cannot_pass() -> None:
    class ForeignAdjudicationStatus(StrEnum):
        SOURCE_PROOF_SUFFICIENT = "source_proof_sufficient"

    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier.adjudication_decision,
        "resolution_status",
        ForeignAdjudicationStatus.SOURCE_PROOF_SUFFICIENT,
    )
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_plain_source_quirks_status_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    evidence = dossier.source_witness_set.records[0].lane_selection
    object.__setattr__(evidence, "quirks_disposition", "record")
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


@pytest.mark.parametrize(
    ("lane_kind", "field_name", "changed_value"),
    (
        ("rejected", "reason", 7),
        ("rejected", "reason_code", 7),
        ("rejected", "blocking", 1),
        ("pending", "reason", 7),
        ("pending", "reason_code", 7),
        ("pending", "condition", "unknown_condition"),
    ),
)
def test_malformed_candidate_lane_metadata_is_typed_rejection(
    lane_kind: str,
    field_name: str,
    changed_value: object,
) -> None:
    *_, dossier = _promotion_fixture()
    assert dossier.candidate_set is not None
    assert dossier.candidate_claim is not None
    record = _candidate_record("candidate:fi:unselected")
    if lane_kind == "rejected":
        wrapper = RejectedItem(
            item=record,
            reason="not selected",
            reason_code="candidate.not_selected",
            blocking=False,
        )
        candidates = FilterResult(
            accepted_items=dossier.candidate_set.candidates.accepted_items,
            rejected_items=(wrapper,),
        )
    else:
        wrapper = PendingItem(
            item=record,
            reason="awaiting instrument",
            reason_code="candidate.awaiting_instrument",
            condition="later_instrument",
        )
        candidates = FilterResult(
            accepted_items=dossier.candidate_set.candidates.accepted_items,
            pending_items=(wrapper,),
        )
    candidate_set = replace(dossier.candidate_set, candidates=candidates)
    object.__setattr__(wrapper, field_name, changed_value)
    refreshed_hash = candidate_set.recompute_hash()
    object.__setattr__(candidate_set, "candidate_set_hash", refreshed_hash)
    claim = replace(dossier.candidate_claim, candidate_set_hash=refreshed_hash)
    changed = _rebind_downstream(
        dossier,
        candidate_set=candidate_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_postconstruction_duplicate_dossier_residuals_are_conserved() -> None:
    *_, dossier = _promotion_fixture()
    residual = PromotionResidual(
        code="duplicate-dossier-residual",
        blocking=False,
        open=False,
    )
    object.__setattr__(dossier, "residuals", (residual, residual))
    object.__setattr__(
        dossier,
        "promotion_dossier_root",
        dossier.recompute_root(),
    )
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.DOSSIER_RESIDUAL_MULTIPLICITY)


def test_postconstruction_duplicate_dependency_heads_are_conserved() -> None:
    *_, dossier = _promotion_fixture()
    dependency = dossier.dependencies[0]
    decision = dossier.adjudication_decision
    object.__setattr__(dossier, "dependencies", (dependency, dependency))
    object.__setattr__(
        decision,
        "dependency_heads",
        (dependency, dependency),
    )
    object.__setattr__(
        decision,
        "adjudication_decision_id",
        decision.recompute_id(),
    )
    object.__setattr__(
        dossier,
        "adjudication_decision_id",
        decision.adjudication_decision_id,
    )
    object.__setattr__(
        dossier,
        "promotion_dossier_root",
        dossier.recompute_root(),
    )
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.DEPENDENCY_MULTIPLICITY)


def test_non_dependency_node_is_rejected_before_id_access() -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(dossier, "dependencies", (7,))
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


@pytest.mark.parametrize(
    ("field_name", "changed_value"),
    (
        ("determinism_execution_count", "2"),
        ("checker_equivalent_proof", 1),
    ),
)
def test_downstream_scalar_contract_is_rebuilt_before_use(
    field_name: str,
    changed_value: object,
) -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier.dry_run_transition_proof,
        field_name,
        changed_value,
    )
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_duplicate_predicted_receipts_fail_normalized_rebuild() -> None:
    *_, dossier = _promotion_fixture()
    proof = dossier.dry_run_transition_proof
    receipt_id = proof.predicted_write_receipt_ids[0]
    object.__setattr__(proof, "predicted_write_receipt_ids", (receipt_id, receipt_id))
    object.__setattr__(
        proof,
        "predicted_receipt_set_root",
        proof.recompute_predicted_receipt_set_root(),
    )
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_dossier_residual_scalar_contract_is_rebuilt() -> None:
    *_, dossier = _promotion_fixture()
    residual = PromotionResidual(code="closed", blocking=False, open=False)
    object.__setattr__(residual, "blocking", 0)
    object.__setattr__(residual, "residual_id", residual.recompute_id())
    object.__setattr__(dossier, "residuals", (residual,))
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_source_locator_bool_byte_count_is_not_an_integer() -> None:
    *_, dossier = _promotion_fixture()
    locator = dossier.source_witness_set.records[0].manifestation.locator
    object.__setattr__(locator, "byte_count", True)
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_filter_lane_container_must_remain_normalized_tuple() -> None:
    *_, dossier = _promotion_fixture()
    candidates = dossier.candidate_set.candidates
    object.__setattr__(candidates, "accepted_items", list(candidates.accepted_items))
    assert _mint_rejection(dossier) is (PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH)


def test_duplicate_allowed_adjudication_status_is_not_silently_deduplicated() -> None:
    *_, dossier = _promotion_fixture()
    status = dossier.adjudication_decision.resolution_status
    object.__setattr__(dossier, "allowed_adjudication_statuses", (status, status))
    assert _mint_rejection(dossier) is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_open_blocking_residual_returns_typed_rejection() -> None:
    *_, dossier = _promotion_fixture()
    residual = PromotionResidual(
        code="PROMOTION.TEST_BLOCKER",
        blocking=True,
        detail_hash=_hash("blocking-residual-detail"),
    )
    blocked = replace(dossier, residuals=(residual,))
    result = mint_execution_permit(
        blocked,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.BLOCKING_RESIDUAL
    assert result.rejection.residual_ids == (residual.residual_id,)


@pytest.mark.parametrize(
    ("blocking", "open"),
    ((False, False), (False, True), (True, False)),
)
def test_dossier_only_residual_disposition_requires_independent_verification(
    blocking: bool,
    open: bool,
) -> None:
    *_, dossier = _promotion_fixture()
    residual = PromotionResidual(
        code="PROMOTION.TEST_UNVERIFIED_DISPOSITION",
        blocking=blocking,
        open=open,
        detail_hash=_hash(f"unverified-{blocking}-{open}"),
    )
    result = mint_execution_permit(
        replace(dossier, residuals=(residual,)),
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is (PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION)
    assert result.rejection.residual_ids == (residual.residual_id,)


class _ResidualExitNameMeta(type):
    def __getattribute__(cls, name):
        if name == "__name__":
            raise SystemExit("hostile metaclass name escaped")
        return super().__getattribute__(name)


class _ResidualExitName(metaclass=_ResidualExitNameMeta):
    pass


class _CandidateExitEqStr(str):
    def __eq__(self, other):  # noqa: ANN001
        raise SystemExit("hostile candidate equality escaped")

    __hash__ = str.__hash__


class _SourceExitNameMeta(type):
    def __getattribute__(cls, name):
        if name == "__name__":
            raise SystemExit("hostile source type name escaped")
        return super().__getattribute__(name)


class _SourceExitName(metaclass=_SourceExitNameMeta):
    pass


@pytest.mark.parametrize("field_name", ("jurisdiction", "work_id_hint"))
def test_source_scalar_is_validated_without_hostile_type_name_dispatch(field_name: str) -> None:
    *_, dossier = _promotion_fixture()
    source_record = dossier.source_witness_set.records[0].source_record
    object.__setattr__(source_record, field_name, _SourceExitName())
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_empty_required_source_identity_cannot_reach_verifier_boundary() -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier.source_witness_set.records[0].source_record,
        "keeper",
        "",
    )
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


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


def test_unregistered_exact_payload_enum_cannot_reach_verifier_boundary() -> None:
    *_, dossier = _promotion_fixture()
    counterfeit = str.__new__(PayloadMaterialityKind, "payload")
    object.__setattr__(counterfeit, "_value_", "payload")
    object.__setattr__(dossier.candidate_claim.candidate, "payload_materiality_kind", counterfeit)
    object.__setattr__(
        dossier.candidate_set.candidates.accepted_items[0],
        "payload_materiality_kind",
        counterfeit,
    )
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_unregistered_exact_source_lane_enum_cannot_reach_verifier_boundary() -> None:
    *_, dossier = _promotion_fixture()
    counterfeit = str.__new__(QuirksDisposition, "record")
    object.__setattr__(counterfeit, "_value_", "record")
    object.__setattr__(counterfeit, "_name_", "COUNTERFEIT")
    object.__setattr__(
        dossier.source_witness_set.records[0].lane_selection,
        "quirks_disposition",
        counterfeit,
    )
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_unregistered_exact_consumption_enum_cannot_reach_verifier_boundary() -> None:
    *_, dossier = _promotion_fixture()
    counterfeit = str.__new__(PermitConsumptionSemantics, "single_use")
    object.__setattr__(counterfeit, "_value_", "single_use")
    object.__setattr__(counterfeit, "_name_", "COUNTERFEIT")
    result = mint_execution_permit(
        dossier,
        issued_at="2026-07-16T09:00:00Z",
        consumption_semantics=counterfeit,
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_uncheckable_source_manifestation_blocks_before_verifier() -> None:
    *_, dossier = _promotion_fixture()
    witness = dossier.source_witness_set.records[0]
    changed_witness = replace(
        witness,
        manifestation=replace(witness.manifestation, availability=Availability.LOST),
    )
    source_set = replace(dossier.source_witness_set, records=(changed_witness,))
    claim = replace(
        dossier.candidate_claim,
        source_witness_set_id=source_set.source_witness_set_id,
    )
    changed = _rebind_downstream(
        dossier,
        source_witness_set=source_set,
        claim=claim,
    )
    assert _mint_rejection(changed) is PermitMintRejectionCode.SOURCE_WITNESS_SET_INCOMPLETE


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
        manifestation_id=manifestation.manifestation_id,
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
    assert source_twice.is_complete is False
    assert source_thrice.is_complete is False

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
    assert candidate_twice.is_mintable is False
    assert candidate_thrice.is_mintable is False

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


class _DownstreamExitStr:
    def __str__(self) -> str:
        raise SystemExit("hostile downstream string escaped")


def test_downstream_sequence_is_validated_before_hostile_string_dispatch() -> None:
    *_, dossier = _promotion_fixture()
    object.__setattr__(
        dossier.authorization_assessment,
        "satisfied_clauses",
        (_DownstreamExitStr(),),
    )
    result = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


@pytest.mark.parametrize("carrier", ("claim", "accepted_record"))
def test_candidate_string_sequence_is_validated_before_hostile_equality(
    carrier: str,
) -> None:
    *_, dossier = _promotion_fixture()
    target = dossier.candidate_claim.candidate if carrier == "claim" else dossier.candidate_set.candidates.accepted_items[0]
    object.__setattr__(target, "target_region", (_CandidateExitEqStr("section:1"),))
    result = mint_execution_permit(
        dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


@pytest.mark.parametrize(
    "mutation",
    ("deleted_slot", "non_tuple", "hostile_nested", "hostile_baseexception"),
)
def test_public_minter_malformed_exact_dossier_returns_typed_rejection(
    mutation: str,
) -> None:
    *_, dossier = _promotion_fixture()
    if mutation == "deleted_slot":
        object.__delattr__(dossier, "source_witness_set")
    elif mutation == "non_tuple":
        object.__setattr__(dossier, "residuals", object())
    elif mutation == "hostile_nested":
        object.__setattr__(dossier, "residuals", (object(),))
    else:
        object.__setattr__(dossier, "residuals", (_ResidualExitName(),))
    result = mint_execution_permit(
        dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.CARRIER_FIELD_INVALID


def test_rejected_adjudication_returns_typed_rejection() -> None:
    dependency, claim, assessment, proof, decision, dossier = _promotion_fixture()
    rejected_decision = replace(decision, resolution_status=AdjudicationStatus.REJECTED)
    rejected_dossier = replace(
        dossier,
        adjudication_decision=rejected_decision,
        adjudication_decision_id="",
        dependencies=(dependency,),
    )
    result = mint_execution_permit(
        rejected_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.ADJUDICATION_REJECTED
    assert result.permit is None
    # Keep fixture variables live so a mistaken helper rewrite cannot silently
    # drop the exact candidate/proof bindings this negative case depends on.
    assert rejected_decision.candidate_claim_id == claim.candidate_claim_id
    assert rejected_decision.dry_run_proof_id == proof.dry_run_proof_id
    assert rejected_decision.policy_id == assessment.policy_id


@pytest.mark.parametrize(
    "resolution_status",
    (
        AdjudicationStatus.MANUAL_FRONTIER,
        AdjudicationStatus.NON_COMMENSURABLE,
        AdjudicationStatus.UNRESOLVED,
    ),
)
def test_nonterminal_adjudication_cannot_be_made_permit_eligible(
    resolution_status: AdjudicationStatus,
) -> None:
    dependency, _, _, _, decision, dossier = _promotion_fixture()
    nonterminal_decision = replace(decision, resolution_status=resolution_status)
    permissive_dossier = replace(
        dossier,
        adjudication_decision=nonterminal_decision,
        adjudication_decision_id="",
        dependencies=(dependency,),
        allowed_adjudication_statuses=(resolution_status,),
    )
    result = mint_execution_permit(
        permissive_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.ADJUDICATION_NOT_ALLOWED
    assert result.rejection.actual == resolution_status.value
    assert result.permit is None


def test_retracted_dependency_returns_typed_rejection() -> None:
    dependency, _, _, _, decision, dossier = _promotion_fixture()
    retracted = replace(dependency, dependency_status=DependencyStatus.RETRACTED)
    retracted_decision = replace(decision, dependency_heads=(retracted,))
    retracted_dossier = replace(
        dossier,
        adjudication_decision=retracted_decision,
        adjudication_decision_id="",
        dependencies=(retracted,),
    )
    result = mint_execution_permit(
        retracted_dossier,
        issued_at="2026-07-16T09:00:00Z",
    )
    assert result.rejection is not None
    assert result.rejection.code is PermitMintRejectionCode.RETRACTED_DEPENDENCY
    assert result.rejection.dependency_ids == (dependency.dependency_id,)


def test_permit_minter_never_returns_none() -> None:
    *_, dossier = _promotion_fixture()
    good = mint_execution_permit(dossier, issued_at="2026-07-16T09:00:00Z")
    bad = mint_execution_permit(
        replace(dossier, dry_run_transition_proof=None),
        issued_at="2026-07-16T09:00:00Z",
    )
    assert isinstance(good, PermitMintResult)
    assert isinstance(bad, PermitMintResult)
    assert good.permit_mint_result_id == good.recompute_id()
    assert bad.permit_mint_result_id == bad.recompute_id()


def test_separate_equal_claim_owned_record_satisfies_semantic_membership() -> None:
    *_, dossier = _promotion_fixture()
    accepted = dossier.candidate_set.candidates.accepted_items[0]
    separate = replace(accepted)
    assert separate is not accepted and separate == accepted
    claim = replace(dossier.candidate_claim, candidate=separate)
    changed = _rebind_downstream(dossier, claim=claim)
    assert validate_first_link_bindings(changed).valid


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
    assert not result.valid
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
    assert not result.valid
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
    assert validate_first_link_bindings(changed).valid


__all__ = [name for name in globals() if name.startswith("test_")]
