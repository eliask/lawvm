from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal, cast

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
from lawvm.tools.uk_accepted_subset_audit import (
    UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID,
    UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
    UK_ACCEPTED_SUBSET_MISSING_EVIDENCE_RULE_ID,
    UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID,
    UK_ACCEPTED_SUBSET_MUTATION_RULE_ID,
    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
    UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID,
    UKAcceptedOperationEvidence,
    UKAcceptedSubsetFinding,
    UKAcceptedSubsetStatus,
    build_uk_accepted_subset_audit,
)
from lawvm.tools.uk_structural_comparison_v2 import UKComparisonNodeKey
from lawvm.uk_legislation.effect_feed_account import build_effect_feed_account
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
)


_SID = "ukpga/test/accepted"
_PAGE = "https://example.test/effects.feed"
_PATH = (("section", "1"),)
_ROOTED_PATH = (("lawvm_root", "body"), *_PATH)


def _account():
    body = (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        "<leg:totalPages>1</leg:totalPages>"
        '<entry><ukm:Effect EffectId="effect-1" Type="inserted" Applied="true"/>'
        "</entry></feed>"
    ).encode()
    return build_effect_feed_account(_SID, ((_PAGE, body),))


def _coordinate() -> UKCheckpointCommensurability:
    digest = "c" * 64
    return UKCheckpointCommensurability(
        left_digest=digest,
        right_digest=digest,
        status=UKCheckpointCommensurabilityStatus.EXACT,
        reason="test coordinate is exact",
    )


def _evidence(
    *,
    audit_status: str = "clean",
    operation_id: str = "op-1",
    operation_index: int = -1,
) -> UKAcceptedOperationEvidence:
    key = UKComparisonNodeKey(
        statute_id=_SID,
        address=LegalAddress(path=_PATH, root="body"),
    )
    receipt = WriteReceipt(
        op_id=operation_id,
        helper="test",
        action="replace",
        bound_target_path=_ROOTED_PATH,
        landed_primary_path=_ROOTED_PATH,
        replaced_paths=(_ROOTED_PATH,),
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    observed_paths = (_ROOTED_PATH,)
    undeclared_paths = ()
    if audit_status == "violation":
        extra_path = (("lawvm_root", "body"), ("section", "2"))
        observed_paths = (_ROOTED_PATH, extra_path)
        undeclared_paths = (extra_path,)
    audit = ObservedWriteAudit(
        op_id=operation_id,
        observed_changed_paths=observed_paths,
        receipt_declared_paths=(_ROOTED_PATH,),
        undeclared_paths=undeclared_paths,
        unobserved_declared_paths=(),
        audit_status=cast(
            Literal["clean", "qualified", "violation"], audit_status
        ),
        matched_rule_ids=("qualified-rule",) if audit_status == "qualified" else (),
    )
    event = MutationEvent(
        op_id=operation_id,
        source_statute=_SID,
        action="replace",
        helper="test",
        outcome="replaced_node",
        resolved_target_path=_ROOTED_PATH,
        replaced_paths=(_ROOTED_PATH,),
    )
    account = _account()
    occurrence = account.occurrences[0]
    return UKAcceptedOperationEvidence(
        operation_id=operation_id,
        target=key,
        source_effect_id=occurrence.effect_id,
        source_occurrence_id=occurrence.occurrence_id,
        source_account_root=account.account_root,
        coordinate_digest="c" * 64,
        receipt=receipt,
        write_audit=audit,
        mutation_event=event,
        operation_index=operation_index,
    )


def test_exact_accepted_subset_is_conserved_and_checker_derived() -> None:
    account = _account()
    audit = build_uk_accepted_subset_audit(
        ("op-2", "op-1"),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=("op-2",),
        evidence=(_evidence(),),
        source_account=account,
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.EXACT
    assert audit.accounting_complete is True
    assert audit.accepted_proof_complete is True
    assert audit.certificate_root
    assert audit.certificate_valid is True
    assert audit.recompute_certificate_root() == audit.certificate_root
    assert audit.to_dict()["accepted_proof_complete"] is True
    assert audit.to_dict()["certificate_valid"] is True


def test_missing_evidence_and_coordinate_block_claimed_acceptance() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(),
        source_account=_account(),
        commensurability=None,
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert audit.accounting_complete is True
    rule_ids = {finding.rule_id for finding in audit.findings}
    assert UK_ACCEPTED_SUBSET_MISSING_EVIDENCE_RULE_ID in rule_ids
    assert UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID in rule_ids


def test_failed_write_audit_cannot_look_exact() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(audit_status="violation"),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert any(
        finding.rule_id == UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID
        for finding in audit.findings
    )


def test_empty_operation_universe_is_unsupported_not_proof_complete() -> None:
    audit = build_uk_accepted_subset_audit(
        (),
        accepted_operation_ids=(),
        rejected_operation_ids=(),
        evidence=(),
        source_account=None,
        commensurability=None,
    )

    assert audit.status is UKAcceptedSubsetStatus.UNSUPPORTED
    assert audit.accounting_complete is True
    assert audit.accepted_proof_complete is False


def test_accepted_subset_carrier_rejects_untyped_partition_and_status() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(),),
        source_account=_account(),
        commensurability=_coordinate(),
    )
    with pytest.raises(TypeError, match="operation_ids must be a tuple"):
        replace(audit, operation_ids=cast(Any, ["op-1"]))
    with pytest.raises(TypeError, match="status must be UKAcceptedSubsetStatus"):
        replace(audit, status=cast(Any, "exact"))


def test_duplicate_operation_ids_are_conserved_by_explicit_positions() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-dup", "op-dup"),
        accepted_operation_ids=("op-dup", "op-dup"),
        rejected_operation_ids=(),
        evidence=(
            _evidence(operation_id="op-dup", operation_index=0),
            _evidence(operation_id="op-dup", operation_index=1),
        ),
        source_account=_account(),
        commensurability=_coordinate(),
        accepted_operation_indices=(0, 1),
        rejected_operation_indices=(),
    )

    assert audit.status is UKAcceptedSubsetStatus.EXACT
    assert audit.accounting_complete is True
    assert audit.accepted_proof_complete is True
    assert audit.accepted_operation_indices == (0, 1)
    assert audit.to_dict()["accepted_operation_indices"] == [0, 1]


def test_duplicate_operation_ids_without_positions_remain_blocked() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-dup", "op-dup"),
        accepted_operation_ids=("op-dup", "op-dup"),
        rejected_operation_ids=(),
        evidence=(_evidence(operation_id="op-dup"),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert audit.accounting_complete is False


def test_evidence_for_rejected_operation_is_not_silent() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-accepted", "op-rejected"),
        accepted_operation_ids=("op-accepted",),
        rejected_operation_ids=("op-rejected",),
        evidence=(_evidence(operation_id="op-rejected"),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert any(
        finding.rule_id == UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID
        and "accepted operation lane" in finding.reason
        for finding in audit.findings
    )


def test_certificate_root_commits_load_bearing_evidence_fields() -> None:
    baseline = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(),),
        source_account=_account(),
        commensurability=_coordinate(),
    )
    altered = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(replace(_evidence(), coordinate_digest="d" * 64),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert baseline.certificate_root != altered.certificate_root


def test_certificate_root_commits_sparse_target_ordinals() -> None:
    baseline = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(),),
        source_account=_account(),
        commensurability=_coordinate(),
    )
    ordinal_target = UKComparisonNodeKey(
        statute_id=_SID,
        address=LegalAddress(path=_PATH, root="body", ordinals=((0, 2),)),
    )
    altered = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(replace(_evidence(), target=ordinal_target),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert baseline.certificate_root != altered.certificate_root


def test_tampered_certificate_root_is_not_proof_complete() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(),),
        source_account=_account(),
        commensurability=_coordinate(),
    )
    tampered = replace(audit, certificate_root="f" * 64)

    assert tampered.certificate_valid is False
    assert tampered.accepted_proof_complete is False
    assert tampered.to_dict()["certificate_valid"] is False
    assert tampered.derived_status is UKAcceptedSubsetStatus.BLOCKED
    assert tampered.to_dict()["status"] == UKAcceptedSubsetStatus.BLOCKED.value


def test_accepted_subset_rejects_unrooted_receipt_or_event_target() -> None:
    evidence = _evidence()
    bad_receipt = replace(evidence.receipt, bound_target_path=_PATH)
    bad_event = replace(evidence.mutation_event, resolved_target_path=_PATH)
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(replace(evidence, receipt=bad_receipt, mutation_event=bad_event),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID in {
        finding.rule_id for finding in audit.findings
    }
    assert UK_ACCEPTED_SUBSET_MUTATION_RULE_ID in {
        finding.rule_id for finding in audit.findings
    }


def test_accepted_subset_rejects_receipt_audit_footprint_mismatch() -> None:
    evidence = _evidence()
    mismatched_audit = replace(
        evidence.write_audit,
        receipt_declared_paths=(),
        observed_changed_paths=(),
    )
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(replace(evidence, write_audit=mismatched_audit),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert any(
        finding.rule_id == UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID
        and "declared footprint" in finding.reason
        for finding in audit.findings
    )


def test_accepted_subset_rejects_mutation_event_outside_receipt_footprint() -> None:
    evidence = _evidence()
    mismatched_event = replace(
        evidence.mutation_event,
        replaced_paths=(
            _ROOTED_PATH,
            (("lawvm_root", "body"), ("section", "2")),
        ),
    )
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(replace(evidence, mutation_event=mismatched_event),),
        source_account=_account(),
        commensurability=_coordinate(),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert any(
        finding.rule_id == UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID
        and "touched paths" in finding.reason
        for finding in audit.findings
    )


def test_accepted_subset_conserves_orphan_side_channel_findings() -> None:
    audit = build_uk_accepted_subset_audit(
        ("op-1",),
        accepted_operation_ids=("op-1",),
        rejected_operation_ids=(),
        evidence=(_evidence(),),
        source_account=_account(),
        commensurability=_coordinate(),
        side_channel_findings=(
            UKAcceptedSubsetFinding(
                operation_id="op-orphan",
                rule_id=UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                reason="orphan mutation event",
            ),
        ),
    )

    assert audit.status is UKAcceptedSubsetStatus.BLOCKED
    assert any(
        finding.operation_id == "op-orphan"
        and finding.rule_id == UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID
        for finding in audit.findings
    )
