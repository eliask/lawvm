"""Falsifiers for the evidence-only FI A6 sequential account."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, replace
from pathlib import Path
import subprocess

import pytest

from tests.corpus_pin_helpers import replay_xml_for_test

from lawvm.finland.ordinary_candidate_population import FiOrdinaryCandidateDossier
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalkCode,
    FiOrdinaryApplySubjectCrosswalkRejection,
)
from lawvm.finland.operation_account_qualification import (
    FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID,
)
from lawvm.finland.ordinary_operation_account import (
    FiOrdinaryOperationBatchClosed,
    FiOrdinaryOperationBatchIncomplete,
    FiOrdinaryOperationBatchIncompleteReason,
    FiOrdinaryOperationBatchRejected,
    FiOrdinaryOperationBatchRejectionCode,
    build_fi_ordinary_operation_batch_account,
)
from lawvm.finland.promotion_apply_occurrence import FiPromotionApplyOccurrence
from lawvm.finland.statute import ReplayResult
from lawvm.tools.a6_private_bundle_preflight import (
    PrivateEvidenceBundleCandidateV1,
    PrivateEvidenceBundleRefusalCode,
    PrivateEvidenceBundleRefusalV1,
    build_private_evidence_bundle_from_replay,
    validate_private_evidence_bundle_candidate,
    write_private_evidence_bundle,
)


@dataclass(frozen=True, slots=True)
class _RealA6Packet:
    plain: ReplayResult
    observed: ReplayResult
    dossier: FiOrdinaryCandidateDossier
    occurrences: tuple[FiPromotionApplyOccurrence, ...]
    account: FiOrdinaryOperationBatchClosed


@pytest.fixture(scope="module")
def real_a6_packet() -> _RealA6Packet:
    plain = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    account_results: list[object] = []
    observed = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_operation_account_results_out=account_results,
    )

    assert len(account_results) == 1
    if type(account_results[0]) is not FiOrdinaryOperationBatchClosed:
        pytest.skip(
            "A5 apply subject owner is unratified; the real A6 closed packet "
            "is intentionally unavailable"
        )
    account = account_results[0]
    assert type(account) is FiOrdinaryOperationBatchClosed
    assert len(account.accounts) == 2
    dossier = account.accounts[0].crosswalk.dossier
    assert type(dossier) is FiOrdinaryCandidateDossier
    occurrences = tuple(singleton.occurrence for singleton in account.accounts)
    assert all(
        singleton.crosswalk.dossier.dossier_id == dossier.dossier_id
        for singleton in account.accounts
    )
    return _RealA6Packet(
        plain=plain,
        observed=observed,
        dossier=dossier,
        occurrences=tuple(occurrences),
        account=account,
    )


def test_real_a5_owner_block_keeps_a6_as_typed_incomplete_terminal() -> None:
    """The real witness stops at the explicit A5 owner boundary."""

    dossiers: list[object] = []
    accounts: list[object] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_candidate_dossiers_out=dossiers,
        ordinary_operation_account_results_out=accounts,
    )

    assert len(dossiers) == 1
    assert type(dossiers[0]) is FiOrdinaryCandidateDossier
    assert len(accounts) == 1
    assert type(accounts[0]) is FiOrdinaryOperationBatchIncomplete
    blocked = accounts[0]
    assert blocked.reasons == (
        FiOrdinaryOperationBatchIncompleteReason.CROSSWALK_RESIDUAL_PRESENT,
        FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,
    )
    assert blocked.authorizes_mutation is False
    assert blocked.replay_authorized is False


def test_real_two_member_witness_closes_sequential_nonatomic_account(
    real_a6_packet: _RealA6Packet,
) -> None:
    account = real_a6_packet.account

    assert account.disposition == "closed"
    assert account.execution_mode == "sequential_nonatomic"
    assert account.atomicity_status == "source_group_atomicity_unproved"
    assert account.proves_atomic_commit is False
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False
    assert account.coverage.is_partition()
    assert account.coverage.total == 2
    assert account.coverage.owned == 2
    assert tuple(row.source_group_order for row in account.accounts) == (0, 1)
    assert len(account.continuity) == 1
    assert account.continuity[0].relation == "after_state_equals_next_before_state"
    assert (
        account.continuity[0].predecessor_after_state_root
        == account.continuity[0].successor_before_state_root
    )
    assert all(member.qualified for member in account.accounts)
    assert all(
        row.outcome_row.subtype.value == "landed"
        and row.operation_account_row.status.value == "qualified"
        and row.operation_account_row.observation_frame_rule_id
        == FI_OPERATION_ACCOUNT_OBSERVATION_FRAME_RULE_ID
        for row in account.accounts
    )


def test_account_sink_is_noninterfering_with_ordinary_replay() -> None:
    plain = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    account_results: list[object] = []
    observed = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_operation_account_results_out=account_results,
    )
    assert len(account_results) == 1
    assert type(account_results[0]) is FiOrdinaryOperationBatchIncomplete

    assert plain.ctx.base_ir == observed.ctx.base_ir
    assert plain.ctx.base_xml_bytes == observed.ctx.base_xml_bytes
    assert plain.state == observed.state
    assert plain.products.replay_fold_state == observed.products.replay_fold_state
    assert plain.products.timelines == observed.products.timelines
    assert plain.products.migration_events == observed.products.migration_events
    assert plain.findings == observed.findings
    assert plain.write_receipts == observed.write_receipts


def test_occurrence_sink_requests_a5_observation_without_dossier_sink() -> None:
    """An occurrence destination cannot bypass the unratified A5 owner."""

    occurrences: list[FiPromotionApplyOccurrence] = []
    rejections: list[FiOrdinaryApplySubjectCrosswalkRejection] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )

    assert occurrences == []
    assert len(rejections) == 2
    assert {
        rejection.code
        for rejection in rejections
    } == {FiOrdinaryApplySubjectCrosswalkCode.APPLY_OWNER_UNAVAILABLE}
    assert all(rejection.authorizes_mutation is False for rejection in rejections)


def test_missing_member_is_retained_as_incomplete_terminal(
    real_a6_packet: _RealA6Packet,
) -> None:
    result = build_fi_ordinary_operation_batch_account(
        dossier=real_a6_packet.dossier,
        occurrences=real_a6_packet.occurrences[:1],
    )

    assert type(result) is FiOrdinaryOperationBatchIncomplete
    assert result.reasons == (
        FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,
    )
    assert result.accounts == ()
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_duplicate_member_is_rejected_instead_of_deduplicated(
    real_a6_packet: _RealA6Packet,
) -> None:
    first, second = real_a6_packet.occurrences
    result = build_fi_ordinary_operation_batch_account(
        dossier=real_a6_packet.dossier,
        occurrences=(first, first, second),
    )

    assert type(result) is FiOrdinaryOperationBatchRejected
    assert result.code is FiOrdinaryOperationBatchRejectionCode.DUPLICATE_MEMBER
    crosswalk = first.ordinary_subject_crosswalk
    assert crosswalk is not None
    assert result.member_ids == (crosswalk.ordinary_member.member_id,)
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_closed_batch_rejects_a_tampered_ordered_handoff(
    real_a6_packet: _RealA6Packet,
) -> None:
    account = real_a6_packet.account
    continuity = account.continuity[0]
    tampered = replace(
        continuity,
        successor_before_state_root=(
            account.accounts[0].occurrence.before_state.snapshot_root
        ),
    )

    with pytest.raises(ValueError, match="continuity row does not bind"):
        replace(account, continuity=(tampered,))


def test_landed_write_evidence_rejects_detached_audit_and_path_state(
    real_a6_packet: _RealA6Packet,
) -> None:
    evidence = real_a6_packet.occurrences[0].landed_write_evidence
    assert evidence is not None

    detached_audit = copy(evidence.audit)
    object.__setattr__(detached_audit, "receipt_declared_paths", ())
    with pytest.raises(ValueError, match="exact receipt declared footprint"):
        replace(evidence, audit=detached_audit)

    path_state = next(
        state for state in evidence.path_states if state.before_node is not None
    )
    assert path_state.before_node is not None
    tampered_path_state = replace(
        path_state,
        before_node=replace(
            path_state.before_node,
            text=path_state.before_node.text + " detached evidence",
        ),
    )
    with pytest.raises(ValueError, match="before-node disagrees with receipt"):
        replace(
            evidence,
            path_states=tuple(
                tampered_path_state if state is path_state else state
                for state in evidence.path_states
            ),
        )


def test_landed_write_evidence_links_full_tree_to_occurrence_state(
    real_a6_packet: _RealA6Packet,
) -> None:
    occurrence = real_a6_packet.occurrences[0]
    evidence = occurrence.landed_write_evidence
    assert evidence is not None
    assert evidence.full_tree_after is not None

    detached_after = replace(
        evidence.full_tree_after,
        text=evidence.full_tree_after.text + " detached full-tree evidence",
    )
    detached_evidence = replace(evidence, full_tree_after=detached_after)

    with pytest.raises(
        ValueError,
        match="landed evidence after tree disagrees with occurrence after state",
    ):
        replace(occurrence, landed_write_evidence=detached_evidence)


def test_nearby_statute_without_the_declared_dossier_is_rejected() -> None:
    results: list[object] = []
    replay_xml_for_test(
        "2021/978",
        mode="legal_pit",
        quiet=True,
        ordinary_operation_account_results_out=results,
    )

    assert len(results) == 1
    assert type(results[0]) is FiOrdinaryOperationBatchRejected
    assert results[0].code is FiOrdinaryOperationBatchRejectionCode.DOSSIER_INVALID
    assert results[0].authorizes_mutation is False
    assert results[0].replay_authorized is False


def test_crosswalk_rejection_is_retained_as_a_batch_residual(
    real_a6_packet: _RealA6Packet,
) -> None:
    member_id = real_a6_packet.dossier.members[0].member_id
    rejection = FiOrdinaryApplySubjectCrosswalkRejection(
        dossier_id=real_a6_packet.dossier.dossier_id,
        member_id=member_id,
        code=FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH,
        detail="synthetic resolver binding residual",
    )

    result = build_fi_ordinary_operation_batch_account(
        dossier=real_a6_packet.dossier,
        occurrences=(),
        crosswalk_rejections=(rejection,),
    )

    assert type(result) is FiOrdinaryOperationBatchIncomplete
    assert result.reasons == (
        FiOrdinaryOperationBatchIncompleteReason.CROSSWALK_RESIDUAL_PRESENT,
        FiOrdinaryOperationBatchIncompleteReason.MEMBER_TERMINAL_MISSING,
    )
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_rc2_private_bundle_consumes_real_replay_and_is_reference_closed(
    real_a6_packet: _RealA6Packet,
) -> None:
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    candidate = build_private_evidence_bundle_from_replay(
        replay_result=real_a6_packet.observed,
        account_results=(real_a6_packet.account,),
        write_receipts=real_a6_packet.observed.write_receipts,
        starting_commit=commit,
    )

    assert type(candidate) is PrivateEvidenceBundleCandidateV1
    assert candidate.authorizes_mutation is False
    assert candidate.replay_authorized is False
    assert candidate.publishes_claim is False
    validate_private_evidence_bundle_candidate(candidate)
    assert candidate.bundle_root.startswith("sha256:")
    assert candidate.account_projection["execution_mode"] == "sequential_nonatomic"
    assert candidate.account_projection["atomicity_status"] == (
        "source_group_atomicity_unproved"
    )


def test_rc2_private_bundle_retains_missing_a6_as_typed_refusal(
    real_a6_packet: _RealA6Packet,
) -> None:
    result = build_private_evidence_bundle_from_replay(
        replay_result=real_a6_packet.observed,
        account_results=(),
        write_receipts=real_a6_packet.observed.write_receipts,
        starting_commit="a" * 40,
    )

    assert type(result) is PrivateEvidenceBundleRefusalV1
    assert result.code is PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_rc2_private_bundle_rejects_receipt_set_mismatch(
    real_a6_packet: _RealA6Packet,
) -> None:
    result = build_private_evidence_bundle_from_replay(
        replay_result=real_a6_packet.observed,
        account_results=(real_a6_packet.account,),
        write_receipts=real_a6_packet.observed.write_receipts[:1],
        starting_commit="a" * 40,
    )

    assert type(result) is PrivateEvidenceBundleRefusalV1
    assert result.code is PrivateEvidenceBundleRefusalCode.RECEIPT_PARITY_FAILED
    assert result.input_root == real_a6_packet.account.batch_root


def test_rc2_private_bundle_rejects_rerooted_reference_graph(
    real_a6_packet: _RealA6Packet,
) -> None:
    candidate = build_private_evidence_bundle_from_replay(
        replay_result=real_a6_packet.observed,
        account_results=(real_a6_packet.account,),
        write_receipts=real_a6_packet.observed.write_receipts,
        starting_commit="a" * 40,
    )
    assert type(candidate) is PrivateEvidenceBundleCandidateV1
    detached = replace(
        candidate.reference_graph[0], referenced_root="sha256:" + "f" * 64
    )
    tampered = replace(
        candidate,
        reference_graph=(detached, *candidate.reference_graph[1:]),
    )

    with pytest.raises(ValueError, match="reference graph is not closed"):
        validate_private_evidence_bundle_candidate(tampered)


def test_rc2_private_bundle_write_failure_is_typed(
    real_a6_packet: _RealA6Packet,
    tmp_path: Path,
) -> None:
    candidate = build_private_evidence_bundle_from_replay(
        replay_result=real_a6_packet.observed,
        account_results=(real_a6_packet.account,),
        write_receipts=real_a6_packet.observed.write_receipts,
        starting_commit="a" * 40,
    )
    assert type(candidate) is PrivateEvidenceBundleCandidateV1
    parent_file = tmp_path / "not-a-directory"
    parent_file.write_text("occupied", encoding="utf-8")
    result = write_private_evidence_bundle(
        candidate=candidate,
        path=parent_file / "bundle.json",
    )

    assert type(result) is PrivateEvidenceBundleRefusalV1
    assert result.code is PrivateEvidenceBundleRefusalCode.OUTPUT_WRITE_FAILED
