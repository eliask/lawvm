from dataclasses import replace
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from lawvm.finland.fi_fi_attribution import (
    FiFiCause,
    FiFiCorpusLedger,
    FiFiEvidenceReason,
    FiFiFirstTransitionWitness,
    FiFiIdempotentRepeatProof,
    FiFiOperationOccurrence,
    FiFiParameterSourceProof,
    FiFiReplayEvidence,
    FiFiShardManifest,
    FI_SOURCE_TEXT_QUALITY_RULE_ID,
    FI_EVENT_CTSF_EQUALITY_RULE_ID,
    FI_EXACT_TEXT_PATCH_RULE_ID,
    FI_FIRST_DIVERGENT_TRANSITION_RULE_ID,
    FI_IDEMPOTENT_REPEAT_RULE_ID,
    FI_PARAMETER_SOURCE_JOIN_RULE_ID,
    FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID,
    FI_REPEAL_TOMBSTONE_RULE_ID,
    FI_SOURCE_FURNITURE_RULE_ID,
    FiFiTableProjectionWitness,
    FiFiStateCoordinate,
    FiFiStatuteRow,
    FiFiStatuteResidual,
    FiFiStatuteStatus,
    FI_SOURCE_FOOTING_GAP_RULE_ID,
    FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID,
    FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID,
    FI_TRANSPARENT_DIRECT_SECTION_FAMILY_CHECK_VIOLATION_RULE_ID,
    FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID,
    FI_TEXT_PATCH_MATCH_RULE_ID,
    FI_TABLE_SELECTOR_RULE_ID,
    FiFiTextPatchMatchProof,
    FiFiTableSelectorProof,
    attribute_fi_fi_comparisons,
    build_fi_fi_replay_evidence,
    build_fi_fi_ledger,
    default_fi_fi_statute_ids,
    merge_fi_fi_ledgers,
    partition_fi_fi_statute_ids,
    write_fi_fi_ledger,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.timeline_results import TombstoneRecord
from lawvm.core.ir import TextPatchSpec, TextSelector
from lawvm.core.semantic_types import TextPatchKindEnum
from lawvm.core.table_model import RowKey, TableBody, TableCell, TableRow
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.fi_fi_dossiers import build_first_divergence_dossiers
from lawvm.finland.fi_fi_closure import evaluate_fi_fi_closure
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.corpus import get_consolidated_oracle_inspection
from lawvm.replay_adjudication import OracleCommensurability, OracleCommensurabilityStatus
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import (
    SemanticDiffEvent,
    SemanticStructureFacet,
    SemanticStructureNode,
)
from lawvm.finland.structural_section_comparison import StructuralSectionComparison

def _comparison(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
    *,
    key: str = "1",
    exact_text_relayout: bool = False,
    amb_alternate_match: bool = False,
    amb_witness: str | None = None,
    seg_displacement_match: bool = False,
) -> StructuralSectionComparison:
    result = semantic_diff(left, right)
    return StructuralSectionComparison(
        key=key,
        replay=left,
        oracle=right,
        events=semantic_diff_events(left, right),
        diff_kind=result.kind,
        diff_summary=result.summary,
        support={},
        exact_text_relayout=exact_text_relayout,
        amb_alternate_match=amb_alternate_match,
        amb_witness=amb_witness,
        seg_displacement_match=seg_displacement_match,
    )


def _section(text: str, *, label: str = "1") -> SemanticStructureNode:
    return SemanticStructureNode(
        kind="section",
        label=label,
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                text=text,
            ),
        ),
    )


def test_attribute_rows_keep_unknown_as_unclassified() -> None:
    left = _section("same legal wording")
    right = _section("different legal wording")
    coordinate = FiFiStateCoordinate(
        mode="official_consolidation",
        selector_mode="bench_comparable",
    )

    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": _comparison(left, right)},
        coordinate=coordinate,
    )

    assert statute.status is FiFiStatuteStatus.DIVERGENCE
    assert statute.event_count == len(events) == 1
    assert events[0].cause is FiFiCause.SOURCE_FOOTING_GAP
    assert events[0].witness_rule_id == FI_SOURCE_FOOTING_GAP_RULE_ID
    assert events[0].evidence_reason is FiFiEvidenceReason.TEXT_SOURCE_JOIN_UNPROVED
    assert events[0].raw_edit_mass > 0
    assert events[0].event_id.startswith("fi-fi-event:")
    assert events[0].coordinate == coordinate


def test_event_join_records_unique_typed_operation_receipt_without_promoting_bug() -> None:
    left = _section("old")
    right = _section("new")
    target = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    operation = LegalOperation(
        op_id="source-op-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2006/395"),
    )
    receipt = WriteReceipt(
        op_id="source-op-1",
        helper="synthetic",
        action="REPLACE",
        bound_target_path=target.path,
        landed_primary_path=target.path,
    )
    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))
    occurrence = evidence.operation_occurrences[0]
    evidence = FiFiReplayEvidence(
        operation_occurrences=(
            FiFiOperationOccurrence(
                operation_occurrence_id=occurrence.operation_occurrence_id,
                operation_id=occurrence.operation_id,
                source_statute=occurrence.source_statute,
                sequence=occurrence.sequence,
                action=occurrence.action,
                target_paths=occurrence.target_paths,
                terminal_status=occurrence.terminal_status,
                receipt_rule_ids=occurrence.receipt_rule_ids,
                source_manifestation_id="sha256:source-manifestation",
            ),
        ),
    )
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"chapter:1/section:1": _comparison(left, right, key="chapter:1/section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )

    assert events[0].operation_occurrence_id
    assert events[0].operation_terminal_status == "applied"
    assert events[0].replay_manifestation_id == "sha256:source-manifestation"
    assert "source_manifestation_join" not in events[0].missing_proofs
    assert "operation_receipt_join" not in events[0].missing_proofs
    assert "first_divergent_transition" in events[0].missing_proofs
    assert events[0].cause is FiFiCause.SOURCE_FOOTING_GAP


def test_receipt_source_anchor_join_recovers_normalized_operation_identity() -> None:
    target = LegalAddress(path=(("section", "2"),))
    anchor = SourceAnchor(
        source_artifact_id="2006/395",
        byte_offset=10,
        byte_len=4,
        quote_hash="sha256:" + "1" * 64,
    )
    operation = LegalOperation(
        op_id="landed_exact_timeline_op_0",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2006/395", source_anchor=anchor),
    )
    receipt = WriteReceipt(
        op_id="op_0",
        helper="synthetic",
        action="replace",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        source_anchor=anchor,
    )

    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))

    occurrence = evidence.operation_occurrences[0]
    assert occurrence.terminal_status == "applied"
    assert occurrence.receipt_rule_ids == (FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID,)
    assert occurrence.source_anchor_present is True


def test_receipt_source_anchor_join_refuses_repeated_target_candidates() -> None:
    target = LegalAddress(path=(("section", "2"),))
    anchor = SourceAnchor(
        source_artifact_id="2006/395",
        byte_offset=10,
        byte_len=4,
        quote_hash="sha256:" + "2" * 64,
    )
    operations = tuple(
        LegalOperation(
            op_id=f"landed_exact_timeline_op_{index}",
            sequence=index,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(statute_id="2006/395", source_anchor=anchor),
        )
        for index in (0, 1)
    )
    receipt = WriteReceipt(
        op_id="op_0",
        helper="synthetic",
        action="replace",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        source_anchor=anchor,
    )

    evidence = build_fi_fi_replay_evidence(operations, (receipt,))

    assert all(
        occurrence.terminal_status == "compiled_unlanded"
        for occurrence in evidence.operation_occurrences
    )
    assert all(
        FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID not in occurrence.receipt_rule_ids
        for occurrence in evidence.operation_occurrences
    )


def test_d5_repeal_witness_requires_receipt_tombstone_and_repeat_proof() -> None:
    target = LegalAddress(path=(("section", "3"), ("subsection", "2")))
    operation = LegalOperation(
        op_id="repeal-op-1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=target,
        source=OperationSource(statute_id="1985/694"),
    )
    receipt = WriteReceipt(
        op_id="repeal-op-1",
        helper="synthetic-repeal",
        action="repeal",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        replaced_paths=(target.path,),
        pre_hashes={"section:3/subsection:2": "before"},
        post_hashes={"section:3/subsection:2": "after"},
    )
    tombstone = TombstoneRecord(
        address=target,
        kind="subsection",
        label="2",
        source_statute="1985/694",
    )
    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (receipt,),
        tombstones=(tombstone,),
    )
    comparison = _comparison(_section("old"), _section("new"), key="section:3")
    event = SemanticDiffEvent(
        kind="editorial_repeal_notice",
        semantic_path=("section:3", "subsection:2"),
        match_basis="exact_label",
        unit_kind="subsection",
        unit_label="2",
        left_text="",
        right_text="2 momentti on kumottu.",
    )
    comparison = replace(comparison, events=(event,))
    _, events = attribute_fi_fi_comparisons(
        "1975/701",
        {"section:3": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    witness = events[0].repeal_witness
    assert witness is not None
    assert witness.rule_id == FI_REPEAL_TOMBSTONE_RULE_ID
    assert witness.tombstone_addresses == ("section:3/subsection:2",)
    assert witness.mutation_footprint_status == "proved"
    assert "idempotent_repeat" in witness.missing_proofs
    assert events[0].safe_default == "preserve_residual_without_replay_mutation"


def test_d5_idempotent_repeat_proof_closes_repeat_join_only() -> None:
    target = LegalAddress(path=(("section", "3"), ("subsection", "2")))
    operation = LegalOperation(
        op_id="repeal-op-repeat",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=target,
        source=OperationSource(statute_id="1985/694"),
    )
    receipt = WriteReceipt(
        op_id="repeal-op-repeat",
        helper="synthetic-repeal",
        action="repeal",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        replaced_paths=(target.path,),
        pre_hashes={"section:3/subsection:2": "before"},
        post_hashes={"section:3/subsection:2": "after"},
    )
    tombstone = TombstoneRecord(
        address=target,
        kind="subsection",
        label="2",
        source_statute="1985/694",
    )
    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (receipt,),
        tombstones=(tombstone,),
    )
    occurrence = evidence.operation_occurrences[0]
    repeat = FiFiIdempotentRepeatProof(
        rule_id=FI_IDEMPOTENT_REPEAT_RULE_ID,
        operation_occurrence_id=occurrence.operation_occurrence_id,
        target_path=target.path,
        before_state_root="state:same",
        after_state_root="state:same",
        repeat_operation_id="repeal-op-repeat-2",
        noop_code="FI.REPEAL.TARGET_ABSENT_IDEMPOTENT",
    )
    evidence = replace(evidence, idempotent_repeat_proofs=(repeat,))
    assert repeat.to_dict()["target_path"] == [["section", "3"], ["subsection", "2"]]
    assert repeat.to_dict()["replay_authorized"] is False
    comparison = _comparison(_section("old"), _section("new"), key="section:3")
    event = SemanticDiffEvent(
        kind="editorial_repeal_notice",
        semantic_path=("section:3", "subsection:2"),
        match_basis="exact_label",
        unit_kind="subsection",
        unit_label="2",
        left_text="",
        right_text="2 momentti on kumottu.",
    )
    _, events = attribute_fi_fi_comparisons(
        "1975/701",
        {"section:3": replace(comparison, events=(event,))},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    witness = events[0].repeal_witness
    assert witness is not None
    assert witness.repeat_status == "proved"
    assert "idempotent_repeat" not in witness.missing_proofs
    assert events[0].idempotent_repeat_proof == repeat


def test_d6_exact_match_proof_closes_cardinality_residual() -> None:
    target = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="patch-op-proof",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=OperationSource(
            statute_id="2006/395",
            source_anchor=None,
            expected_apply_count=1,
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="vanha"),
            replacement="uusi",
        ),
    )
    receipt = WriteReceipt(
        op_id="patch-op-proof",
        helper="synthetic-patch",
        action="text_patch",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        replaced_paths=(target.path,),
        pre_hashes={"section:1": "before"},
        post_hashes={"section:1": "after"},
    )
    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))
    occurrence = evidence.operation_occurrences[0]
    proof = FiFiTextPatchMatchProof(
        rule_id=FI_TEXT_PATCH_MATCH_RULE_ID,
        operation_occurrence_id=occurrence.operation_occurrence_id,
        match_count=1,
        expected_match_count=1,
        matched_paths=(target.path,),
        preimage_hashes=(("section:1", "before"),),
        postimage_hashes=(("section:1", "after"),),
        source_anchor_present=False,
    )
    assert proof.to_dict()["matched_paths"] == [[ ["section", "1"] ]]
    assert proof.to_dict()["replay_authorized"] is False
    evidence = replace(evidence, text_patch_match_proofs=(proof,))
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"section:1": _comparison(_section("vanha"), _section("uusi"), key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    witness = events[0].text_patch_witness
    assert witness is not None
    assert witness.exact_match_status == "proved"
    assert "exact_match_count" not in witness.missing_proofs
    assert witness.to_dict()["replay_authorized"] is False
    assert events[0].text_patch_match_proof == proof


def test_d7_parameter_source_proof_is_required_for_parameter_owner() -> None:
    target = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="parameter-op-proof",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2006/395"),
    )
    receipt = WriteReceipt(
        op_id="parameter-op-proof",
        helper="synthetic",
        action="replace",
        bound_target_path=target.path,
        landed_primary_path=target.path,
    )
    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))
    occurrence = evidence.operation_occurrences[0]
    proof = FiFiParameterSourceProof(
        rule_id=FI_PARAMETER_SOURCE_JOIN_RULE_ID,
        operation_occurrence_id=occurrence.operation_occurrence_id,
        source_statute="2006/395",
        source_manifestation_id="sha256:parameter-source",
        parameter_kind="quantity",
        source_anchor_present=True,
        source_clause_digest="sha256:parameter-clause",
    )
    evidence = replace(evidence, parameter_source_proofs=(proof,))
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"section:1": _comparison(_section("2 500 000"), _section("2 700 000"), key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    witness = events[0].parameter_witness
    assert witness is not None
    assert witness.typed_parameter_operation is True
    assert witness.source_manifestation_id == "sha256:parameter-source"
    assert "parameter_source_join" not in witness.missing_proofs
    assert "typed_parameter_operation" not in witness.missing_proofs
    assert witness.to_dict()["replay_authorized"] is False
    assert events[0].parameter_source_proof == proof


def test_first_transition_proof_requires_equal_pre_and_divergent_post_state() -> None:
    target = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    operation = LegalOperation(
        op_id="first-op",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2006/395"),
    )
    receipt = WriteReceipt(
        op_id="first-op",
        helper="synthetic",
        action="replace",
        bound_target_path=target.path,
        landed_primary_path=target.path,
    )
    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))
    _, initial_events = attribute_fi_fi_comparisons(
        "2006/395",
        {
            "chapter:1/section:1": _comparison(
                _section("old"), _section("new"), key="chapter:1/section:1"
            )
        },
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    occurrence = evidence.operation_occurrences[0]
    proof = FiFiFirstTransitionWitness(
        rule_id=FI_FIRST_DIVERGENT_TRANSITION_RULE_ID,
        transition_id="transition:first-op",
        source_statute="2006/395",
        sequence=occurrence.sequence,
        operation_occurrence_id=occurrence.operation_occurrence_id,
        event_ids=(initial_events[0].event_id,),
        replay_before_state_root="state:before",
        oracle_before_state_root="state:before",
        replay_after_state_root="state:replay-after",
        oracle_after_state_root="state:oracle-after",
    )
    assert proof.to_dict()["event_ids"] == [initial_events[0].event_id]
    assert proof.to_dict()["replay_authorized"] is False
    evidence = replace(evidence, first_transition_witnesses=(proof,))
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {
            "chapter:1/section:1": _comparison(
                _section("old"), _section("new"), key="chapter:1/section:1"
            )
        },
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    assert events[0].first_divergent_transition_id == "transition:first-op"
    assert "first_divergent_transition" not in events[0].missing_proofs
    assert events[0].first_transition_witness == proof


def test_d6_text_patch_witness_keeps_exact_match_unproved_without_source_anchor() -> None:
    target = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="patch-op-1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=OperationSource(statute_id="2006/395"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="vanha"),
            replacement="uusi",
        ),
    )
    receipt = WriteReceipt(
        op_id="patch-op-1",
        helper="synthetic-patch",
        action="text_patch",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        replaced_paths=(target.path,),
        pre_hashes={"section:1": "before"},
        post_hashes={"section:1": "after"},
    )
    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))
    comparison = _comparison(_section("vanha"), _section("uusi"), key="section:1")
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"section:1": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    witness = events[0].text_patch_witness
    assert witness is not None
    assert witness.rule_id == FI_EXACT_TEXT_PATCH_RULE_ID
    assert witness.exact_match_status == "unproved"
    assert "exact_match_count" in witness.missing_proofs
    assert events[0].safe_default == "preserve_residual_without_replay_mutation"


def test_event_join_fails_closed_on_two_operations_covering_one_event() -> None:
    target = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    operations = tuple(
        LegalOperation(
            op_id=f"source-op-{sequence}",
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(statute_id="2006/395"),
        )
        for sequence in (1, 2)
    )
    evidence = build_fi_fi_replay_evidence(operations, ())
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"chapter:1/section:1": _comparison(_section("old"), _section("new"), key="chapter:1/section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )

    assert events[0].operation_occurrence_id == ""
    assert events[0].operation_terminal_status == ""
    assert "operation_occurrence_ambiguity" in events[0].missing_proofs


def test_event_rows_carry_typed_checkpoint_commensurability_without_replay_authority() -> None:
    left = _section("old")
    right = _section("new")
    commensurability = OracleCommensurability(
        work_id="synthetic/temporal",
        language="fi",
        legal_as_of="2026-01-01",
        effect_event_id="synthetic/temporal",
        source_account_head="synthetic/temporal",
        included_amendment_root="synthetic/temporal",
        observed_manifestation_id="manifestation:oracle",
        keeper_version_tag="2026/1",
        keeper_date_consolidated="2026-02-01",
        pairing_policy="bench_comparable",
        status=OracleCommensurabilityStatus.KEEPER_VERSION_SKEW,
        reason="keeper manifestation is newer than the replay checkpoint",
    )
    evidence = FiFiReplayEvidence(commensurability=commensurability)
    _, events = attribute_fi_fi_comparisons(
        "synthetic/temporal",
        {"section:1": _comparison(left, right, key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )

    assert events[0].commensurability_status == "KEEPER_VERSION_SKEW"
    assert events[0].commensurable is False
    assert events[0].commensurability_reason.startswith("keeper manifestation")
    assert events[0].commensurability_proof_id == ""
    assert events[0].checkpoint_witness is not None
    assert events[0].checkpoint_witness.source_account_head == "synthetic/temporal"
    assert events[0].checkpoint_witness.latest_common_event_id == "synthetic/temporal"
    assert events[0].checkpoint_witness.to_dict()["replay_authorized"] is False
    assert events[0].cause is FiFiCause.TEMPORAL_MISMATCH
    assert (
        events[0].evidence_reason
        is FiFiEvidenceReason.TEMPORAL_CHECKPOINT_NONCOMMENSURATE
    )
    assert events[0].safe_default == "preserve_residual_without_replay_mutation"
    assert events[0].to_dict()["commensurability_status"] == "KEEPER_VERSION_SKEW"

    ledger = FiFiCorpusLedger(
        statute_rows=(
            FiFiStatuteRow(
                statute_id="synthetic/temporal",
                status=FiFiStatuteStatus.DIVERGENCE,
                section_count=1,
                event_count=1,
                coordinate=events[0].coordinate,
            ),
        ),
        event_rows=events,
        expected_statute_ids=("synthetic/temporal",),
    )
    closure = evaluate_fi_fi_closure(ledger)
    assert closure.passed
    assert closure.summary["temporal_terminal_event_count"] == 1


def test_closure_rejects_temporal_cause_without_typed_checkpoint() -> None:
    left = _section("old")
    right = _section("new")
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/no-checkpoint",
        {"section:1": _comparison(left, right, key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    invalid_event = replace(
        events[0],
        cause=FiFiCause.TEMPORAL_MISMATCH,
        agreement_family="temporal_mismatch",
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=(invalid_event,),
        expected_statute_ids=("synthetic/no-checkpoint",),
    )
    closure = evaluate_fi_fi_closure(ledger)
    assert not closure.passed
    assert any(
        blocker.code == "TEMPORAL_CAUSE_WITHOUT_CHECKPOINT"
        for blocker in closure.blockers
    )


def test_fi_fi_shard_partition_preserves_order_and_conservation() -> None:
    ids = ("1925/34", "1995/386", "2006/395", "2017/320", "2021/978")
    assert partition_fi_fi_statute_ids(ids, shard_size=2) == (
        ("1925/34", "1995/386"),
        ("2006/395", "2017/320"),
        ("2021/978",),
    )
    manifest = FiFiShardManifest(
        shard_id="fi-fi-0001",
        statute_ids=("1925/34", "1995/386"),
        ledger_path="/tmp/fi_fi_shard_0001.jsonl",
    )
    assert manifest.to_dict()["replay_authorized"] is False


def test_fi_fi_shard_merge_rejects_partial_and_duplicate_coverage() -> None:
    first_statute, first_events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": _comparison(_section("old"), _section("new"))},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    first = FiFiCorpusLedger(
        statute_rows=(first_statute,),
        event_rows=first_events,
        expected_statute_ids=("2006/395",),
    )
    agreement_statute, agreement_events = attribute_fi_fi_comparisons(
        "1995/386",
        {"1": _comparison(_section("same"), _section("same"))},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    second = FiFiCorpusLedger(
        statute_rows=(agreement_statute,),
        event_rows=agreement_events,
        expected_statute_ids=("1995/386",),
    )
    merged = merge_fi_fi_ledgers(
        (first, second),
        expected_statute_ids=("2006/395", "1995/386"),
    )
    assert tuple(row.statute_id for row in merged.statute_rows) == (
        "2006/395",
        "1995/386",
    )
    with pytest.raises(ValueError, match="coverage mismatch"):
        merge_fi_fi_ledgers((first,), expected_statute_ids=("2006/395", "1995/386"))
    with pytest.raises(ValueError, match="duplicate statute"):
        merge_fi_fi_ledgers(
            (first, first),
            expected_statute_ids=("2006/395",),
        )
    with pytest.raises(ValueError, match="source mismatch"):
        merge_fi_fi_ledgers(
            (replace(first, source="stale-fi-fi-source.csv"),),
            expected_statute_ids=("2006/395",),
        )


def test_trailing_promulgation_formula_is_a_witnessed_representation_candidate() -> None:
    left = SemanticStructureNode(
        kind="section",
        label="10",
        children=(
            SemanticStructureNode(kind="subsection", label="1", text="voimaantulo"),
            SemanticStructureNode(
                kind="subsection",
                label="2",
                text="Tätä kaikki asianomaiset noudattakoot.",
            ),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="10",
        children=(SemanticStructureNode(kind="subsection", label="1", text="voimaantulo"),),
    )
    _, events = attribute_fi_fi_comparisons(
        "1925/34",
        {"section:10": _comparison(left, right, key="section:10")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(events) == 1
    event = events[0]
    assert event.cause is FiFiCause.REPRESENTATION_ONLY
    assert event.evidence_reason is FiFiEvidenceReason.SOURCE_FURNITURE_CANDIDATE
    assert event.source_furniture_witness is not None
    assert event.source_furniture_witness.rule_id == FI_SOURCE_FURNITURE_RULE_ID
    assert event.source_furniture_witness.semantic_path == (
        "section:10",
        "subsection:2",
    )
    assert event.safe_default == "preserve_residual_without_replay_mutation"
    event_data = event.to_dict()
    furniture_witness = cast(dict[str, Any], event_data["source_furniture_witness"])
    assert furniture_witness["source_text"].startswith("Tätä")


def test_promulgation_formula_not_trailing_stays_unclassified() -> None:
    left = SemanticStructureNode(
        kind="section",
        label="10",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="2",
                text="Tätä kaikki asianomaiset noudattakoot.",
            ),
            SemanticStructureNode(kind="subsection", label="3", text="jatkuu"),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="10",
        children=(SemanticStructureNode(kind="subsection", label="3", text="jatkuu"),),
    )
    _, events = attribute_fi_fi_comparisons(
        "synthetic/negative",
        {"section:10": _comparison(left, right, key="section:10")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(events) == 1
    assert events[0].cause is FiFiCause.SOURCE_FOOTING_GAP
    assert events[0].source_furniture_witness is None
    assert events[0].evidence_reason is FiFiEvidenceReason.STRUCTURAL_OCCUPANCY_UNJOINED


def _table_fixture(*, counterpart_suffix: str = "") -> tuple[
    SemanticStructureNode, SemanticStructureNode
]:
    rows = tuple(
        TableRow(
            row_key=RowKey(basis="named_anchor", value=name, strength="medium"),
            cells=(
                TableCell(column_key="name", text=name),
                TableCell(column_key="value", text=value),
            ),
            source_basis="xml_table",
        )
        for name, value in (("Rannikon metsäkeskus", "Espoo"), ("Lapin metsäkeskus", "Rovaniemi"))
    )
    table = TableBody(table_id="table_0", rows=rows)
    left = SemanticStructureNode(
        kind="section",
        label="2",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                facets=(
                    SemanticStructureFacet(
                        kind="wording",
                        text="Metsäkeskuksien toimipaikat:",
                        tables=(table,),
                    ),
                ),
            ),
        ),
    )
    right_rows = ("Rannikon metsäkeskus Espoo", "Lapin metsäkeskus Rovaniemi")
    right = SemanticStructureNode(
        kind="section",
        label="2",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                text="Metsäkeskuksien toimipaikat:",
                children=tuple(
                    SemanticStructureNode(
                        kind="item",
                        label=str(index),
                        text=f"{value}{counterpart_suffix if index == 2 else ''}",
                    )
                    for index, value in enumerate(right_rows, start=1)
                ),
            ),
        ),
    )
    return left, right


def test_exact_table_to_flat_list_is_evidence_only_representation() -> None:
    left, right = _table_fixture()
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/table",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(statute.table_projection_witnesses) == 1
    witness = statute.table_projection_witnesses[0]
    assert isinstance(witness, FiFiTableProjectionWitness)
    assert witness.coverage == "exact_sequence"
    assert witness.table_side == "replay"
    assert witness.row_count == 2
    assert witness.row_digest == witness.counterpart_digest
    projected = [event for event in events if event.table_projection_witness_ids]
    assert projected
    assert all(event.cause is FiFiCause.REPRESENTATION_ONLY for event in projected)
    assert all(
        event.evidence_reason is FiFiEvidenceReason.TABLE_PROJECTION_CANDIDATE
        for event in projected
    )
    assert all(
        event.safe_default == "preserve_residual_without_replay_mutation"
        for event in projected
    )


def test_table_selector_proof_closes_only_selector_residual() -> None:
    left, right = _table_fixture(counterpart_suffix=" (changed)")
    initial_statute, _events = attribute_fi_fi_comparisons(
        "synthetic/table-selector",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    witness = initial_statute.table_projection_witnesses[0]
    assert witness.coverage == "content_mismatch"
    selector_proof = FiFiTableSelectorProof(
        rule_id=FI_TABLE_SELECTOR_RULE_ID,
        table_witness_id=witness.witness_id,
        selector_kind="row",
        selector_keys=witness.row_selector_keys,
        source_manifestation_id="sha256:table-source",
        source_anchor_present=True,
    )
    evidence = FiFiReplayEvidence(table_selector_proofs=(selector_proof,))
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/table-selector",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )
    attached = statute.table_projection_witnesses[0]
    assert attached.selector_proof_ids == (selector_proof.proof_id,)
    assert "typed_table_selector" not in attached.missing_proofs
    assert "table_row_or_cell_match" in attached.missing_proofs
    assert any(attached.witness_id in event.table_projection_witness_ids for event in events)


def _typed_table_replay_evidence(*, source_anchor: bool = True, duplicate: bool = False) -> FiFiReplayEvidence:
    target = LegalAddress(path=(("section", "2"), ("subsection", "1")))
    anchor = (
        SourceAnchor(
            source_artifact_id="synthetic-table-source",
            byte_offset=0,
            byte_len=1,
            quote_hash="sha256:" + "0" * 64,
        )
        if source_anchor
        else None
    )
    operations = tuple(
        LegalOperation(
            op_id=f"table-op-{index}",
            sequence=index,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.TABLE),
            source=OperationSource(statute_id="2006/395", source_anchor=anchor),
        )
        for index in ((1, 2) if duplicate else (1,))
    )
    receipts = tuple(
        WriteReceipt(
            op_id=operation.op_id,
            helper="synthetic-table",
            action="replace",
            bound_target_path=target.path,
            landed_primary_path=target.path,
        )
        for operation in operations
    )
    evidence = build_fi_fi_replay_evidence(operations, receipts)
    return replace(
        evidence,
        operation_occurrences=tuple(
            replace(
                occurrence,
                source_manifestation_id="sha256:table-source",
            )
            for occurrence in evidence.operation_occurrences
        ),
    )


def test_landed_receipt_anchor_promotes_source_footing_without_operation_copy() -> None:
    target = LegalAddress(path=(("section", "2"),))
    operation = LegalOperation(
        op_id="receipt-anchor-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        source=OperationSource(statute_id="2006/395"),
    )
    receipt = WriteReceipt(
        op_id=operation.op_id,
        helper="synthetic-anchor",
        action="replace",
        bound_target_path=target.path,
        landed_primary_path=target.path,
        source_anchor=SourceAnchor(
            source_artifact_id="synthetic-receipt-source",
            byte_offset=0,
            byte_len=1,
            quote_hash="sha256:" + "0" * 64,
        ),
    )

    evidence = build_fi_fi_replay_evidence((operation,), (receipt,))

    assert evidence.operation_occurrences[0].source_anchor_present is True


def test_typed_table_payload_produces_d8_selector_proof_on_unique_applied_join() -> None:
    left, right = _table_fixture(counterpart_suffix=" (changed)")
    evidence = _typed_table_replay_evidence()
    assert evidence.operation_occurrences[0].typed_table_payload is True

    statute, _events = attribute_fi_fi_comparisons(
        "synthetic/table-typed-payload",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )

    witness = next(
        item for item in statute.table_projection_witnesses if item.table_side == "replay"
    )
    assert witness.selector_proof_ids
    assert "typed_table_selector" not in witness.missing_proofs
    assert "table_row_or_cell_match" in witness.missing_proofs


def test_typed_table_payload_produces_d8_row_cell_match_proof_for_exact_rows() -> None:
    left, right = _table_fixture()
    evidence = _typed_table_replay_evidence()

    statute, _events = attribute_fi_fi_comparisons(
        "synthetic/table-typed-row-match",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
        replay_evidence=evidence,
    )

    witness = next(
        item for item in statute.table_projection_witnesses if item.table_side == "replay"
    )
    assert witness.coverage == "exact_sequence"
    assert witness.row_cell_proof_ids
    assert witness.missing_proofs == ()


def test_typed_table_selector_join_stays_unproved_without_anchor_or_unique_operation() -> None:
    left, right = _table_fixture(counterpart_suffix=" (changed)")
    for evidence in (
        _typed_table_replay_evidence(source_anchor=False),
        _typed_table_replay_evidence(duplicate=True),
    ):
        statute, _events = attribute_fi_fi_comparisons(
            "synthetic/table-typed-payload-negative",
            {"section:2": _comparison(left, right, key="section:2")},
            coordinate=FiFiStateCoordinate(
                mode="official_consolidation", selector_mode="bench_comparable"
            ),
            replay_evidence=evidence,
        )
        witness = next(
            item
            for item in statute.table_projection_witnesses
            if item.table_side == "replay"
        )
        assert witness.selector_proof_ids == ()
        assert "typed_table_selector" in witness.missing_proofs


def test_table_projection_can_include_anchor_subsection_and_following_rows() -> None:
    rows = tuple(
        TableRow(
            row_key=RowKey(basis="named_anchor", value=label, strength="medium"),
            cells=(TableCell(column_key="value", text=value),),
            source_basis="xml_table",
        )
        for label, value in (("A", "A 1"), ("B", "B 2"))
    )
    table = TableBody(table_id="anchor_table", rows=rows)
    left = SemanticStructureNode(
        kind="section",
        label="3",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                facets=(
                    SemanticStructureFacet(
                        kind="wording",
                        text="Taulukko",
                        tables=(table,),
                    ),
                ),
            ),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="3",
        children=(
            SemanticStructureNode(kind="subsection", label="1", text="A 1"),
            SemanticStructureNode(kind="subsection", label="2", text="B 2"),
        ),
    )
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/anchor-table",
        {"section:3": _comparison(left, right, key="section:3")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    assert statute.table_projection_witnesses[0].coverage == "exact_sequence"
    assert statute.table_projection_witnesses[0].counterpart_paths == (
        ("section:3", "subsection:1"),
        ("section:3", "subsection:2"),
    )
    assert any(event.cause is FiFiCause.REPRESENTATION_ONLY for event in events)


def test_table_projection_elides_only_a_proved_anchor_introduction() -> None:
    rows = tuple(
        TableRow(
            row_key=RowKey(basis="named_anchor", value=label, strength="medium"),
            cells=(TableCell(column_key="value", text=value),),
            source_basis="xml_table",
        )
        for label, value in (("A", "A 1"), ("B", "B 2"))
    )
    left = SemanticStructureNode(
        kind="section",
        label="5",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                facets=(
                    SemanticStructureFacet(
                        kind="wording",
                        text="Taulukko",
                        tables=(TableBody(table_id="anchor_intro", rows=rows),),
                    ),
                ),
            ),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="5",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                text="Ohjeelliset arvot ovat seuraavat:A 1",
            ),
            SemanticStructureNode(kind="subsection", label="2", text="B 2"),
        ),
    )
    statute, _events = attribute_fi_fi_comparisons(
        "synthetic/anchor-intro",
        {"section:5": _comparison(left, right, key="section:5")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    witness = statute.table_projection_witnesses[0]
    assert witness.coverage == "exact_sequence"
    assert witness.row_digest == witness.counterpart_digest
    assert witness.normalization_rule_ids == (
        "fi.table_projection.anchor_intro_elision.v1",
    )


def test_table_projection_anchor_candidate_rejects_extra_sibling_content() -> None:
    rows = (
        TableRow(
            row_key=RowKey(basis="named_anchor", value="A", strength="medium"),
            cells=(TableCell(column_key="value", text="A 1"),),
            source_basis="xml_table",
        ),
    )
    left = SemanticStructureNode(
        kind="section",
        label="4",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                facets=(
                    SemanticStructureFacet(
                        kind="wording",
                        text="Taulukko",
                        tables=(TableBody(table_id="anchor_table", rows=rows),),
                    ),
                ),
            ),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="4",
        children=(
            SemanticStructureNode(kind="subsection", label="1", text="A 1"),
            SemanticStructureNode(kind="subsection", label="2", text="unowned"),
        ),
    )
    statute, _events = attribute_fi_fi_comparisons(
        "synthetic/anchor-table-negative",
        {"section:4": _comparison(left, right, key="section:4")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    assert statute.table_projection_witnesses[0].coverage == "content_mismatch"


def test_table_content_mismatch_remains_a_typed_frontier() -> None:
    left, right = _table_fixture(counterpart_suffix=" (muutos)")
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/table-negative",
        {"section:2": _comparison(left, right, key="section:2")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(statute.table_projection_witnesses) == 1
    assert statute.table_projection_witnesses[0].coverage == "content_mismatch"
    assert events
    assert not any(
        event.evidence_reason is FiFiEvidenceReason.TABLE_PROJECTION_CANDIDATE
        for event in events
    )
    assert all(event.cause is not FiFiCause.REPLAY_BUG for event in events)


def test_real_1997_746_table_dossier_preserves_mismatch_witness(
    tmp_path: Path,
) -> None:
    """Native protected assembly refusal projects as diagnostic residuals.

    Earlier protective refuse is conserved; do not expect parent-composition
    residual evidence after that refuse. Assemble/build sentinels prove no
    retry into fold-backed product build. Persisted JSONL facts are checked
    against producer evaluation identities captured before export.
    """

    from lawvm.finland import replay_entrypoint
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    assemble_calls: list[int] = []
    build_calls: list[int] = []
    captured_evaluations: list[Any] = []
    real_assemble = assembly_module.assemble_replay_products
    real_build = assembly_module.build_replay_products

    def counting_assemble(request: Any) -> Any:
        assemble_calls.append(1)
        try:
            return real_assemble(request)
        except TransparentDirectSectionFamilyAssemblyRefusal as exc:
            captured_evaluations.append(exc.evaluation)
            raise

    def counting_build(**kwargs: Any) -> Any:
        build_calls.append(1)
        return real_build(**kwargs)

    with (
        patch.object(replay_entrypoint, "assemble_replay_products", counting_assemble),
        patch.object(assembly_module, "build_replay_products", counting_build),
    ):
        ledger = build_fi_fi_ledger(
            ("1997/746",),
            mode="official_consolidation",
            oracle_selector_mode="bench_comparable",
            as_of=None,
            workers=1,
        )
    row = ledger.statute_rows[0]
    assert len(captured_evaluations) == 1
    evaluation = captured_evaluations[0]
    expected_outside = tuple(evaluation.outside_fragment_residuals)
    expected_outside_family_ids = tuple(evaluation.outside_family_residual_ids)
    expected_detail = evaluation.detail
    expected_binding = evaluation.binding
    expected_declared_count = evaluation.outside_fragment_residual_count

    assert assemble_calls == [1]
    assert build_calls == []
    assert row.error_code == ""
    assert row.error_detail == ""
    assert row.status is FiFiStatuteStatus.DIVERGENCE
    assert row.section_count == 0
    assert row.event_count == 0
    assert ledger.event_rows == ()
    assert row.residuals
    terminal = row.residuals[0]
    assert terminal.rule_id == (
        FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID
    )
    assert terminal.family == "transparent_direct_section_family_assembly"
    assert terminal.phase == "replay_products"
    assert terminal.blocking is True
    assert terminal.to_dict()["replay_authorized"] is False
    assert FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID not in {
        residual.rule_id for residual in row.residuals
    }
    outside_rows = [
        residual
        for residual in row.residuals
        if residual.rule_id
        == FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID
    ]
    # Live structural count only — do not freeze a corpus-specific eleven.
    assert expected_declared_count == len(expected_outside) == len(outside_rows)
    assert all(residual.blocking is True for residual in row.residuals)
    assert all(residual.to_dict()["replay_authorized"] is False for residual in row.residuals)
    assert row.coordinate.oracle_manifestation_id.startswith("sha256:")
    ledger.validate()

    with pytest.raises(ValueError, match="blocking_statute_residuals="):
        build_fi_fi_ledger(
            ("1997/746",),
            mode="official_consolidation",
            oracle_selector_mode="bench_comparable",
            workers=1,
            strict=True,
        )

    out = tmp_path / "1997_746_assembly_refusal.jsonl"
    write_fi_fi_ledger(ledger, out)
    persisted = _read_jsonl_statute_row(out)
    assert persisted["status"] == "DIVERGENCE"
    assert persisted["error_code"] == ""
    assert persisted["event_count"] == 0
    assert persisted["section_count"] == 0
    assert all(
        residual["replay_authorized"] is False for residual in persisted["residuals"]
    )
    terminal_tokens = _assert_persisted_terminal_matches_evaluation(
        persisted["residuals"][0],
        evaluation,
    )
    assert terminal_tokens["detail"] == expected_detail
    for field_name in _ASSEMBLY_BINDING_FIELD_NAMES:
        assert terminal_tokens[field_name] == getattr(expected_binding, field_name)
    assert terminal_tokens["outside_family_residual_ids"] == list(
        expected_outside_family_ids
    )
    assert (
        terminal_tokens["outside_fragment_residual_count"]
        == terminal_tokens["outside_fragment_projected_count"]
        == len(expected_outside)
    )
    _assert_persisted_outside_fragments_match_witnesses(
        persisted["residuals"],
        expected_outside,
    )
    _assert_persisted_checker_channels_match(
        persisted["residuals"],
        topology=evaluation.topology_check_violations,
        genesis=evaluation.genesis_check_violations,
        composition=evaluation.composition_check_violations,
    )


@pytest.mark.parametrize("statute_id", ("2006/395", "2017/320"))
def test_real_alignment_uses_typed_sequence_witness_without_oracle_absence(
    statute_id: str,
) -> None:
    """Pin the anti-cascade aligner on two FI divergence-heavy statutes."""

    from lawvm.finland.structural_section_comparison import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        statute_id,
        support_mode="diff_only",
    )

    assert comparisons
    assert not oracle_content_absent
    sequence_events = tuple(
        event
        for comparison in comparisons.values()
        for event in comparison.events
        if event.match_basis == "sequence_alignment"
    )
    assert sequence_events
    assert all(event.semantic_path for event in sequence_events)


def test_real_1925_34_promulgation_residual_has_typed_evidence() -> None:
    from lawvm.finland.structural_section_comparison import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        "1925/34",
        support_mode="diff_only",
    )
    assert not oracle_content_absent
    _, events = attribute_fi_fi_comparisons(
        "1925/34",
        comparisons,
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    furniture = [
        event
        for event in events
        if event.evidence_reason is FiFiEvidenceReason.SOURCE_FURNITURE_CANDIDATE
    ]
    assert len(furniture) == 1
    assert furniture[0].source_furniture_witness is not None
    assert furniture[0].source_furniture_witness.rule_id == FI_SOURCE_FURNITURE_RULE_ID


def test_ordinal_alignment_residual_gets_typed_evidence_reason() -> None:
    left = _section("left")
    right = _section("right")
    base = _comparison(left, right)
    comparison = StructuralSectionComparison(
        key=base.key,
        replay=base.replay,
        oracle=base.oracle,
        events=(
            SemanticDiffEvent(
                kind="wording_text_changed",
                semantic_path=("section:1", "subsection:1"),
                match_basis="ordinal_fallback",
                unit_kind="subsection",
                unit_label="1",
                left_text="left",
                right_text="right",
            ),
        ),
        diff_kind=base.diff_kind,
        diff_summary=base.diff_summary,
        support={},
    )
    _, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert events[0].cause is FiFiCause.SOURCE_FOOTING_GAP
    assert events[0].evidence_reason is FiFiEvidenceReason.ALIGNMENT_ORDINAL_UNPROVED


def test_source_text_quality_candidate_is_evidence_only() -> None:
    prefix = "Tässä pitkässä säännöksessä käsitellään kunnan jaotuksen vaikutuksia "
    left = _section(prefix + "Millojn jaotuksen muutos koskee kolmea tai useampaa kuntaa.")
    right = _section(prefix + "Milloin jaotuksen muutos koskee kolmea tai useampaa kuntaa.")

    _, events = attribute_fi_fi_comparisons(
        "synthetic/source-quality",
        {"section:1": _comparison(left, right, key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(events) == 1
    event = events[0]
    assert event.cause is FiFiCause.SOURCE_FOOTING_GAP
    assert event.evidence_reason is FiFiEvidenceReason.SOURCE_TEXT_QUALITY_CANDIDATE
    assert event.source_text_quality_witness is not None
    assert event.source_text_quality_witness.rule_id == FI_SOURCE_TEXT_QUALITY_RULE_ID
    assert event.source_text_quality_witness.changed_left_token == "Millojn"
    assert event.source_text_quality_witness.changed_right_token == "Milloin"
    assert "source_unit_join" in event.source_text_quality_witness.missing_proofs
    assert event.safe_default == "preserve_residual_without_replay_mutation"


def test_source_text_quality_candidate_rejects_negation_change() -> None:
    prefix = "Tässä pitkässä säännöksessä käsitellään kunnan jaotuksen vaikutuksia "
    left = _section(prefix + "Määräystä ei sovelleta tähän tilanteeseen eikä seuraavaan.")
    right = _section(prefix + "Määräystä on sovelleta tähän tilanteeseen eikä seuraavaan.")

    _, events = attribute_fi_fi_comparisons(
        "synthetic/source-quality-negation",
        {"section:1": _comparison(left, right, key="section:1")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert len(events) == 1
    assert events[0].source_text_quality_witness is None
    assert events[0].evidence_reason is FiFiEvidenceReason.TEXT_SOURCE_JOIN_UNPROVED


def test_real_1972_572_millojn_residual_gets_source_quality_candidate() -> None:
    from lawvm.finland.structural_section_comparison import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        "1972/572",
        support_mode="diff_only",
    )
    assert not oracle_content_absent
    _, events = attribute_fi_fi_comparisons(
        "1972/572",
        comparisons,
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    witness_events = [
        event
        for event in events
        if event.source_text_quality_witness is not None
        and event.source_text_quality_witness.changed_left_token == "Millojn"
    ]
    assert len(witness_events) == 1
    assert witness_events[0].cause is FiFiCause.SOURCE_FOOTING_GAP


def test_event_ctsf_equal_heading_is_representation_only_inside_non_equal_section() -> None:
    left = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(
            SemanticStructureFacet(
                kind="heading",
                text="Postimerkkien julkaiseminen ja postimaksu-merkinnän käyttäminen",
            ),
        ),
        children=(SemanticStructureNode(kind="subsection", label="1", text="old"),),
    )
    right = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(
            SemanticStructureFacet(
                kind="heading",
                text="Postimerkkien julkaiseminen ja postimaksumerkinnän käyttäminen",
            ),
        ),
        children=(SemanticStructureNode(kind="subsection", label="1", text="new"),),
    )
    _, events = attribute_fi_fi_comparisons(
        "synthetic/event-ctsf",
        {"section:27": _comparison(left, right, key="section:27")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    heading = next(event for event in events if event.event_kind == "heading_text_changed")
    assert heading.section_ctsf_equal is False
    assert heading.cause is FiFiCause.REPRESENTATION_ONLY
    assert heading.evidence_reason is FiFiEvidenceReason.EVENT_CTSF_EQUAL
    assert heading.event_ctsf_witness is not None
    assert heading.event_ctsf_witness.rule_id == FI_EVENT_CTSF_EQUALITY_RULE_ID
    assert heading.event_ctsf_witness.left_normalized_text == heading.event_ctsf_witness.right_normalized_text
    wording = next(event for event in events if event.event_kind == "wording_text_changed")
    assert wording.cause is FiFiCause.SOURCE_FOOTING_GAP
    assert wording.event_ctsf_witness is None


def test_event_ctsf_equal_heading_does_not_hide_a_real_typo() -> None:
    left = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(
            SemanticStructureFacet(kind="heading", text="Postimaksumerkinnän käyttäminen"),
        ),
    )
    right = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(
            SemanticStructureFacet(kind="heading", text="Postimaksumerkinnän käyttäjminen"),
        ),
    )
    _, events = attribute_fi_fi_comparisons(
        "synthetic/event-ctsf-negative",
        {"section:27": _comparison(left, right, key="section:27")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert events[0].event_ctsf_witness is None
    assert events[0].cause is FiFiCause.SOURCE_FOOTING_GAP


def test_event_ctsf_witness_heading_flag_uses_typed_subject() -> None:
    left = _section("left")
    right = _section("right")
    base = _comparison(left, right, key="section:27")
    comparison = StructuralSectionComparison(
        key=base.key,
        replay=base.replay,
        oracle=base.oracle,
        events=(
            SemanticDiffEvent(
                # Keep the production event family so the attribution lane is
                # exercised, but deliberately give it a non-heading subject.
                kind="heading_text_changed",
                semantic_path=("section:27", "subsection:1"),
                match_basis="exact_label",
                unit_kind="subsection",
                unit_label="1",
                facet_kind="wording",
                left_text="Tjänste- förhållande",
                right_text="Tjänsteförhållande",
            ),
        ),
        diff_kind=base.diff_kind,
        diff_summary=base.diff_summary,
        support={},
    )

    _, events = attribute_fi_fi_comparisons(
        "synthetic/event-ctsf-typed-heading",
        {"section:27": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    witness = events[0].event_ctsf_witness
    assert witness is not None
    assert witness.heading is False
    assert witness.normalization_basis == "ctsf.wording"


def test_event_ctsf_witness_passes_closure_without_replay_authority() -> None:
    left = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(SemanticStructureFacet(kind="heading", text="A- B"),),
    )
    right = SemanticStructureNode(
        kind="section",
        label="27",
        facets=(SemanticStructureFacet(kind="heading", text="A-B"),),
    )
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/event-ctsf-closure",
        {"section:27": _comparison(left, right, key="section:27")},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=events,
        expected_statute_ids=("synthetic/event-ctsf-closure",),
    )

    report = evaluate_fi_fi_closure(ledger)
    assert report.passed
    assert report.summary["event_ctsf_equal_count"] == 1
    assert report.to_dict()["replay_authorized"] is False


def test_real_heading_hyphenation_gets_event_ctsf_witness() -> None:
    from lawvm.finland.structural_section_comparison import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        "1993/907",
        support_mode="diff_only",
    )
    assert not oracle_content_absent
    _, events = attribute_fi_fi_comparisons(
        "1993/907",
        comparisons,
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )

    assert any(
        event.event_ctsf_witness is not None
        and event.evidence_reason is FiFiEvidenceReason.EVENT_CTSF_EQUAL
        for event in events
    )


def test_ctsf_equal_representation_event_is_not_replay_bug() -> None:
    left = _section("1. text with  extra whitespace")
    right = _section("text with extra whitespace")
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")

    comparison = _comparison(left, right)
    # The semantic diff normalizer quite correctly suppresses this pure
    # presentation edit.  Inject a typed event to exercise the attribution
    # seam without re-scanning raw text or weakening that comparator.
    comparison = StructuralSectionComparison(
        key=comparison.key,
        replay=comparison.replay,
        oracle=comparison.oracle,
        events=(
            SemanticDiffEvent(
                kind="wording_text_changed",
                semantic_path=("section:1", "subsection:1"),
                match_basis="exact_label",
                unit_kind="subsection",
                unit_label="1",
                left_text="1. text with  extra whitespace",
                right_text="text with extra whitespace",
            ),
        ),
        diff_kind=comparison.diff_kind,
        diff_summary=comparison.diff_summary,
        support=comparison.support,
    )
    statute, events = attribute_fi_fi_comparisons(
        "1968/796",
        {"1": comparison},
        coordinate=coordinate,
    )

    assert statute.status is FiFiStatuteStatus.DIVERGENCE
    assert events[0].section_ctsf_equal is True
    assert events[0].cause is FiFiCause.REPRESENTATION_ONLY


def test_ledger_requires_total_statute_and_event_accounting() -> None:
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")
    row = FiFiStatuteRow(
        statute_id="2000/1",
        status=FiFiStatuteStatus.AGREEMENT,
        section_count=0,
        event_count=0,
        coordinate=coordinate,
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(row,),
        event_rows=(),
        expected_statute_ids=("2000/1",),
    )
    ledger.validate()
    assert ledger.summary()["statute_count"] == 1

    bad = FiFiCorpusLedger(
        statute_rows=(),
        event_rows=(),
        expected_statute_ids=("2000/1",),
    )
    with pytest.raises(ValueError, match="statute conservation"):
        bad.validate()


def test_statute_selection_blocker_is_typed_residual_not_generic_error() -> None:
    coordinate = FiFiStateCoordinate(
        mode="official_consolidation", selector_mode="bench_comparable"
    )
    residual = FiFiStatuteResidual(
        rule_id="fi_cross_act_commencement_target_unqualified",
        family="temporal_recovery",
        phase="acquisition",
        source_statute="2000/588",
        reason="affected provision is not source-qualified",
        source_snippet="muuttanut ... päätöksen (238/1998) ...",
    )
    row = FiFiStatuteRow(
        statute_id="1998/238",
        status=FiFiStatuteStatus.DIVERGENCE,
        section_count=0,
        event_count=0,
        coordinate=coordinate,
        residuals=(residual,),
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(row,),
        event_rows=(),
        expected_statute_ids=("1998/238",),
    )
    report = evaluate_fi_fi_closure(ledger)
    assert not report.passed
    assert [blocker.code for blocker in report.blockers] == [
        "STATUTE_RESIDUAL_BLOCKER"
    ]
    record = row.to_dict()
    assert record["error_code"] == ""
    assert record["residuals"][0]["replay_authorized"] is False


def test_operation_occurrence_preserves_explicit_root_footprint() -> None:
    occurrence = FiFiOperationOccurrence(
        operation_occurrence_id="occ-root",
        operation_id="op-root",
        source_statute="2020/1256",
        sequence=1,
        action="renumber",
        target_paths=((
            ("part", "2"),
            ("chapter", "1"),
        ),),
        terminal_status="applied",
        replaced_paths=((),),
    )
    assert occurrence.to_dict()["root_footprint_rule_id"] == (
        "fi.fi.operation_occurrence.root_footprint.v1"
    )


def test_default_ids_are_the_fi_fi_bench_and_not_sv() -> None:
    ids = default_fi_fi_statute_ids()
    assert len(ids) == 3546
    assert ids[0] == "1925/34"
    assert all("sv" not in sid.casefold() for sid in ids)


def test_parallel_fi_fi_export_preserves_deterministic_records() -> None:
    ids = ("1962/420", "1997/746")

    serial = build_fi_fi_ledger(ids, mode="legal_pit", workers=1)
    parallel = build_fi_fi_ledger(ids, mode="legal_pit", workers=2)

    assert parallel.records() == serial.records()
    assert tuple(row.statute_id for row in parallel.statute_rows) == ids
    parallel.validate()


def test_real_fi_ledger_carries_selected_oracle_manifestation_root() -> None:
    ledger = build_fi_fi_ledger(
        ("1995/386",),
        mode="official_consolidation",
        workers=1,
    )
    row = ledger.statute_rows[0]

    inspection = get_consolidated_oracle_inspection(
        "1995/386", selector=ConsolidatedArtifactSelector.bench_comparable()
    )
    assert inspection.manifestation_digest
    assert row.coordinate.oracle_manifestation_id == (
        f"sha256:{inspection.manifestation_digest}"
    )
    assert row.coordinate.oracle_version_tag == inspection.version_tag
    assert row.status is FiFiStatuteStatus.DIVERGENCE
    assert row.error_code == ""
    assert row.error_detail == ""
    assert any(
        residual.rule_id == FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID
        and residual.blocking
        and residual.to_dict()["replay_authorized"] is False
        for residual in row.residuals
    )
    assert row.event_count == 0
    assert ledger.event_rows == ()
    ledger.validate()


def test_duplicate_structural_event_is_accounted_by_typed_multiplicity() -> None:
    ledger = build_fi_fi_ledger(
        ("2015/549",),
        mode="official_consolidation",
        workers=1,
    )

    statute = ledger.statute_rows[0]
    duplicate_rows = [
        row for row in ledger.event_rows if row.occurrence_count > 1
    ]

    assert statute.event_count == 12
    assert len(ledger.event_rows) == 11
    assert [row.occurrence_count for row in duplicate_rows] == [2]
    summary = ledger.summary()
    assert summary["event_count"] == 12
    assert summary["event_row_count"] == 11
    assert sum(summary["cause_counts"].values()) == 12
    dossiers = build_first_divergence_dossiers(ledger)
    assert sum(d.event_occurrence_count for d in dossiers) == 12
    assert sum(d.raw_edit_mass for d in dossiers) == sum(
        row.raw_edit_mass * row.occurrence_count for row in ledger.event_rows
    )
    ledger.validate()


def test_first_divergence_dossier_links_cascade_without_claiming_transition() -> None:
    left = _section("one")
    right = _section("two")
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")
    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {
            "1": _comparison(left, right),
            "2": _comparison(left, right, key="2"),
        },
        coordinate=coordinate,
    )
    ledger = FiFiCorpusLedger(
        statute_rows=(statute,),
        event_rows=events,
        expected_statute_ids=("2006/395",),
    )
    dossiers = build_first_divergence_dossiers(ledger)
    assert len(dossiers) == 2
    assert all(d.status == "candidate_unresolved" for d in dossiers)
    assert all(not d.first_divergent_transition_id for d in dossiers)
    assert all(d.candidate_root_event_id in d.event_ids for d in dossiers)


def test_first_divergence_dossier_weights_duplicate_event_multiplicity() -> None:
    left = _section("one")
    right = _section("two")
    coordinate = FiFiStateCoordinate(mode="official_consolidation", selector_mode="bench_comparable")
    statute, events = attribute_fi_fi_comparisons(
        "2006/395",
        {"1": _comparison(left, right)},
        coordinate=coordinate,
    )
    duplicated_event = replace(events[0], occurrence_count=2)
    ledger = FiFiCorpusLedger(
        statute_rows=(replace(statute, event_count=2),),
        event_rows=(duplicated_event,),
        expected_statute_ids=("2006/395",),
    )

    dossier = build_first_divergence_dossiers(ledger)[0]

    assert dossier.event_occurrence_count == 2
    assert dossier.raw_edit_mass == duplicated_event.raw_edit_mass * 2
    assert dossier.to_dict()["event_occurrence_count"] == 2


def _synthetic_assembly_binding(**overrides: Any) -> Any:
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentFamilyAssemblyBinding,
    )

    binding = TransparentFamilyAssemblyBinding(
        revision_id="rev:synthetic:assembly-refusal",
        work_id="synthetic/assembly-refusal",
        content_digest="ab" * 32,
        topology_profile_id="synthetic.topology",
        parser_freeze_policy_id="synthetic.parser_freeze",
        genesis_profile_id="synthetic.genesis",
        interpretation_policy_id="synthetic.interpretation",
        plain_content_profile_id="synthetic.plain_content",
        fragment_elaboration_profile_id="synthetic.fragment_elaboration",
        composition_profile_id="synthetic.composition",
        assembly_profile_id="synthetic.assembly",
        fragment_profile_pairing_id="synthetic.pairing",
    )
    return replace(binding, **overrides) if overrides else binding


def _synthetic_outside_fragment_witness(
    *,
    occurrence_id: str = "occ:synthetic:1",
    snippet: str | None = "sibling-witness",
) -> Any:
    from lawvm.finland.enactment_genesis import (
        InterpretationResidualRuleId,
        InterpretationResidualScopeKind,
        InterpretationResidualWitnessRow,
    )

    return InterpretationResidualWitnessRow(
        revision_id="rev:synthetic:assembly-refusal",
        occurrence_id=occurrence_id,
        residual_rule_id=InterpretationResidualRuleId.NESTED_OR_FOREIGN_WRAPPER,
        witness_snippet=snippet,
        scope_kind=InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE,
        section_candidate_id=None,
        section_source_occurrence_id=None,
        source_region_root_occurrence_id="region:1",
        source_body_occurrence_id="body:1",
        syntax_unit_id="syntax:1",
        source_occurrence_leaf="leaf:1",
        local_syntax_evidence_root="evidence:1",
        residual_root="residual:1",
    )


def _synthetic_assembly_evaluation(
    *,
    route: Any,
    admission: Any | None,
    reason_code: str = "synthetic_assembly_reason",
    detail: str = "synthetic detail",
    outside_fragment_residuals: tuple[Any, ...] = (),
    outside_fragment_residual_count: int | None = None,
    outside_family_residual_ids: tuple[str, ...] = (),
    topology_check_violations: tuple[Any, ...] = (),
    genesis_check_violations: tuple[Any, ...] = (),
    composition_check_violations: tuple[Any, ...] = (),
    cut2_outcome: Any | None = None,
    composition_outcome: Any | None = None,
    selected_legal_state_present: bool = False,
    positive_carrier_count: int = 0,
    binding: Any | None = None,
) -> Any:
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentFamilyAssemblyEvaluation,
    )

    residuals = outside_fragment_residuals
    declared = (
        len(residuals)
        if outside_fragment_residual_count is None
        else outside_fragment_residual_count
    )
    return TransparentFamilyAssemblyEvaluation(
        binding=binding if binding is not None else _synthetic_assembly_binding(),
        route=route,
        admission=admission,
        cut2_outcome=cut2_outcome,
        composition_outcome=composition_outcome,
        selected_legal_state_present=selected_legal_state_present,
        positive_carrier_count=positive_carrier_count,
        outside_fragment_residual_count=declared,
        outside_fragment_residuals=residuals,
        documentary_outside_value_residuals=(),
        outside_family_residual_ids=outside_family_residual_ids,
        topology_check_violations=topology_check_violations,
        scoped_source_legal_topology_outcome=None,
        scoped_source_legal_topology_profile_id=None,
        scoped_source_legal_topology_check_violations=(),
        scoped_source_legal_topology_check_root=None,
        scoped_source_legal_topology_residual_codes=(),
        genesis_check_violations=genesis_check_violations,
        composition_check_violations=composition_check_violations,
        reason_code=reason_code,
        detail=detail,
    )


def _ledger_from_replay_raise(
    exc: BaseException, *, statute_id: str = "synthetic/assembly-refusal"
) -> FiFiCorpusLedger:
    from lawvm.finland import replay_entrypoint

    def _raise(**_kwargs: Any) -> Any:
        raise exc

    with patch.object(replay_entrypoint, "replay_xml", side_effect=_raise):
        return build_fi_fi_ledger((statute_id,), workers=1)


_ASSEMBLY_BINDING_FIELD_NAMES: tuple[str, ...] = (
    "revision_id",
    "work_id",
    "content_digest",
    "topology_profile_id",
    "parser_freeze_policy_id",
    "genesis_profile_id",
    "interpretation_policy_id",
    "plain_content_profile_id",
    "fragment_elaboration_profile_id",
    "composition_profile_id",
    "assembly_profile_id",
    "fragment_profile_pairing_id",
)

_OUTSIDE_FRAGMENT_IDENTITY_FIELDS: tuple[str, ...] = (
    "revision_id",
    "occurrence_id",
    "residual_rule_id",
    "residual_root",
    "scope_kind",
    "section_candidate_id",
    "section_source_occurrence_id",
    "source_region_root_occurrence_id",
    "source_body_occurrence_id",
    "syntax_unit_id",
    "source_occurrence_leaf",
    "local_syntax_evidence_root",
)


def _test_diagnostic_token(name: str, value: object) -> str:
    """Test-only escaped token matching the production diagnostic formatter."""

    import json

    return f"{name}={json.dumps(value, ensure_ascii=False)}"


def _parse_diagnostic_reason_tokens(reason: str) -> dict[str, object]:
    """Test-only reader for ``name=json.dumps(value)`` tokens joined by ``;``.

    Starts at the first ``stage=`` token so a leading ``str(exc)`` prefix is
    skipped, then advances with ``JSONDecoder.raw_decode`` so separators inside
    JSON string values cannot spawn false tokens.
    """

    import json
    import re

    decoder = json.JSONDecoder()
    stage_at = reason.find("stage=")
    assert stage_at >= 0, "diagnostic reason missing stage token"
    cursor = stage_at
    tokens: dict[str, object] = {}
    while cursor < len(reason):
        if cursor > stage_at:
            assert reason[cursor] == ";", (
                f"diagnostic tokens must be ';' separated near {reason[cursor:cursor+40]!r}"
            )
            cursor += 1
        match = re.match(r"[a-z][a-z0-9_]*", reason[cursor:])
        assert match is not None, f"expected diagnostic token name at {reason[cursor:cursor+40]!r}"
        name = match.group(0)
        cursor += len(name)
        assert reason[cursor : cursor + 1] == "=", f"expected '=' after {name}"
        value, next_cursor = decoder.raw_decode(reason, cursor + 1)
        tokens[name] = value
        cursor = next_cursor
    return tokens


def _read_jsonl_statute_row(path: Path) -> dict[str, Any]:
    """Parse the statute record from a real ``write_fi_fi_ledger`` JSONL file."""

    import json

    statute_records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("record_type") == "statute":
            statute_records.append(record)
    assert len(statute_records) == 1
    return statute_records[0]


def _expected_outside_fragment_identity(witness: Any) -> dict[str, object]:
    return {
        "revision_id": witness.revision_id,
        "occurrence_id": witness.occurrence_id,
        "residual_rule_id": str(witness.residual_rule_id),
        "residual_root": witness.residual_root,
        "scope_kind": str(witness.scope_kind),
        "section_candidate_id": witness.section_candidate_id,
        "section_source_occurrence_id": witness.section_source_occurrence_id,
        "source_region_root_occurrence_id": witness.source_region_root_occurrence_id,
        "source_body_occurrence_id": witness.source_body_occurrence_id,
        "syntax_unit_id": witness.syntax_unit_id,
        "source_occurrence_leaf": witness.source_occurrence_leaf,
        "local_syntax_evidence_root": witness.local_syntax_evidence_root,
    }


def _assert_persisted_terminal_matches_evaluation(
    persisted_terminal: dict[str, Any],
    evaluation: Any,
    *,
    expect_summary_truncated: bool | None = None,
) -> dict[str, object]:
    """Assert terminal JSONL reason conserves producer evaluation facts."""

    assert persisted_terminal["rule_id"] == (
        FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID
    )
    assert persisted_terminal["replay_authorized"] is False
    tokens = _parse_diagnostic_reason_tokens(persisted_terminal["reason"])
    binding = evaluation.binding
    assert tokens["stage"] == "terminal"
    assert tokens["route"] == evaluation.route.value
    assert tokens["admission"] == evaluation.admission.value
    assert tokens["reason_code"] == evaluation.reason_code
    assert tokens["detail"] == evaluation.detail
    assert _test_diagnostic_token("detail", evaluation.detail) in persisted_terminal[
        "reason"
    ]
    for field_name in _ASSEMBLY_BINDING_FIELD_NAMES:
        assert tokens[field_name] == getattr(binding, field_name)
    assert tokens["outside_family_residual_ids"] == list(
        evaluation.outside_family_residual_ids
    )
    assert tokens["positive_carrier_count"] == evaluation.positive_carrier_count
    assert (
        tokens["outside_fragment_residual_count"]
        == evaluation.outside_fragment_residual_count
    )
    assert tokens["outside_fragment_projected_count"] == len(
        evaluation.outside_fragment_residuals
    )
    assert tokens["topology_n"] == len(evaluation.topology_check_violations)
    assert tokens["genesis_n"] == len(evaluation.genesis_check_violations)
    assert tokens["composition_n"] == len(evaluation.composition_check_violations)
    assert tokens["selected_legal_state_present"] is (
        evaluation.selected_legal_state_present
    )
    cut2 = None if evaluation.cut2_outcome is None else evaluation.cut2_outcome.value
    composition = (
        None
        if evaluation.composition_outcome is None
        else evaluation.composition_outcome.value
    )
    assert tokens["cut2"] == cut2
    assert tokens["composition"] == composition
    if expect_summary_truncated is not None:
        assert tokens["summary_truncated"] is expect_summary_truncated
    return tokens


def _assert_persisted_outside_fragments_match_witnesses(
    persisted_residuals: list[dict[str, Any]],
    witnesses: tuple[Any, ...],
) -> None:
    """Assert outside-fragment JSONL rows conserve producer witness identities."""

    outside_rows = [
        residual
        for residual in persisted_residuals
        if residual["rule_id"]
        == FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID
    ]
    assert len(outside_rows) == len(witnesses)
    for residual, witness in zip(outside_rows, witnesses, strict=True):
        assert residual["replay_authorized"] is False
        tokens = _parse_diagnostic_reason_tokens(residual["reason"])
        assert tokens["stage"] == "outside_fragment"
        expected = _expected_outside_fragment_identity(witness)
        for field_name in _OUTSIDE_FRAGMENT_IDENTITY_FIELDS:
            assert tokens[field_name] == expected[field_name]
        raw_snippet = witness.witness_snippet
        if raw_snippet is None:
            assert residual["source_snippet"] == ""
            assert tokens["snippet_truncated"] is False
        elif len(raw_snippet) <= 400:
            assert residual["source_snippet"] == raw_snippet
            assert tokens["snippet_truncated"] is False
        else:
            assert tokens["snippet_truncated"] is True
            assert residual["source_snippet"].endswith("…[truncated]")
            assert len(residual["source_snippet"]) <= 400


def _assert_persisted_checker_channels_match(
    persisted_residuals: list[dict[str, Any]],
    *,
    topology: tuple[Any, ...],
    genesis: tuple[Any, ...],
    composition: tuple[Any, ...],
) -> None:
    """Assert checker JSONL rows conserve cross-stage order, owners, and values."""

    checker_rows = [
        residual
        for residual in persisted_residuals
        if residual["rule_id"]
        == FI_TRANSPARENT_DIRECT_SECTION_FAMILY_CHECK_VIOLATION_RULE_ID
    ]
    allowed_stages = (
        "check_topology",
        "check_genesis",
        "check_composition",
    )

    def _member_owner_value(members: tuple[Any, ...]) -> list[tuple[str, str]]:
        return [(type(member).__name__, member.value) for member in members]

    # Ungrouped observed sequence — do not normalize/group before asserting.
    observed: list[tuple[str, str, str]] = []
    for residual in checker_rows:
        assert residual["replay_authorized"] is False
        tokens = _parse_diagnostic_reason_tokens(residual["reason"])
        stage = tokens["stage"]
        assert type(stage) is str
        assert stage in allowed_stages
        owner = tokens["owner"]
        value = tokens["value"]
        assert type(owner) is str and type(value) is str
        observed.append((stage, owner, value))

    # Producer emission order: topology → genesis → composition.
    expected: list[tuple[str, str, str]] = [
        *(
            ("check_topology", owner, value)
            for owner, value in _member_owner_value(topology)
        ),
        *(
            ("check_genesis", owner, value)
            for owner, value in _member_owner_value(genesis)
        ),
        *(
            ("check_composition", owner, value)
            for owner, value in _member_owner_value(composition)
        ),
    ]
    assert observed == expected
    assert [stage for stage, _owner, _value in observed].count("check_topology") == len(
        topology
    )
    assert [stage for stage, _owner, _value in observed].count("check_genesis") == len(
        genesis
    )
    assert [stage for stage, _owner, _value in observed].count(
        "check_composition"
    ) == len(composition)


def test_typed_assembly_refusal_vs_lookalike_value_error_accounting() -> None:
    """Typed refusal and equal-message ValueError must diverge at the consumer."""

    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
    )

    evaluation = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.IN_FAMILY,
        admission=TransparentFamilyAdmissionDisposition.WITHHELD,
        reason_code="synthetic_withheld",
        detail="lookalike discrimination",
    )
    typed = TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    lookalike = ValueError(str(typed))

    typed_ledger = _ledger_from_replay_raise(typed)
    lookalike_ledger = _ledger_from_replay_raise(lookalike)
    typed_row = typed_ledger.statute_rows[0]
    lookalike_row = lookalike_ledger.statute_rows[0]

    assert typed_row.status is FiFiStatuteStatus.DIVERGENCE
    assert typed_row.error_code == ""
    assert typed_row.residuals
    assert typed_row.residuals[0].rule_id == (
        FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID
    )
    assert typed_row.residuals[0].family == (
        "transparent_direct_section_family_assembly"
    )

    assert lookalike_row.status is FiFiStatuteStatus.ERROR
    assert lookalike_row.error_code == "FI_FI_COMPARISON_FAILURE"
    assert lookalike_row.residuals == ()
    assert typed_row.to_dict() != lookalike_row.to_dict()

    with pytest.raises(ValueError, match="blocking_statute_residuals="):
        from lawvm.finland import replay_entrypoint

        def _raise_typed(**_kwargs: Any) -> Any:
            raise typed

        with patch.object(replay_entrypoint, "replay_xml", side_effect=_raise_typed):
            build_fi_fi_ledger(("synthetic/assembly-refusal",), workers=1, strict=True)

    with pytest.raises(ValueError, match="errors=1"):
        from lawvm.finland import replay_entrypoint

        def _raise_lookalike(**_kwargs: Any) -> Any:
            raise lookalike

        with patch.object(replay_entrypoint, "replay_xml", side_effect=_raise_lookalike):
            build_fi_fi_ledger(("synthetic/assembly-refusal",), workers=1, strict=True)


@pytest.mark.parametrize(
    ("route_member", "admission_member"),
    [
        ("IN_FAMILY", "WITHHELD"),
        ("IN_FAMILY", "UNAVAILABLE"),
        ("IN_FAMILY", "CONTRADICTED"),
        ("UNKNOWN", "WITHHELD"),
        ("UNKNOWN", "UNAVAILABLE"),
        ("UNKNOWN", "CONTRADICTED"),
    ],
)
def test_synthetic_protected_route_admission_cells_project_tokens(
    route_member: str,
    admission_member: str,
) -> None:
    """Six protected route/admission cells retain diagnostic tokens."""

    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
    )

    route = TransparentFamilyRouteMembership[route_member]
    admission = TransparentFamilyAdmissionDisposition[admission_member]
    evaluation = _synthetic_assembly_evaluation(
        route=route,
        admission=admission,
        reason_code=f"synthetic_{route_member.lower()}_{admission_member.lower()}",
        detail=f"synthetic cell {route_member}/{admission_member}",
    )
    ledger = _ledger_from_replay_raise(
        TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    )
    row = ledger.statute_rows[0]
    terminal = row.residuals[0]
    assert row.status is FiFiStatuteStatus.DIVERGENCE
    assert row.error_code == ""
    assert f'route="{route.value}"' in terminal.reason
    assert f'admission="{admission.value}"' in terminal.reason
    assert f'detail="synthetic cell {route_member}/{admission_member}"' in terminal.reason


def test_not_applicable_rewrite_and_outside_family_continuation_control() -> None:
    """NOT_APPLICABLE rewrites; OUTSIDE_FAMILY continues without raise."""

    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
        refuse_protected_transparent_family_assembly,
    )

    not_applicable = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.NOT_APPLICABLE,
        admission=TransparentFamilyAdmissionDisposition.WITHHELD,
        reason_code="surface_not_applicable",
        detail="prior not applicable",
    )
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
        refuse_protected_transparent_family_assembly(not_applicable)
    rewritten = raised.value.evaluation
    assert rewritten.route is TransparentFamilyRouteMembership.UNKNOWN
    assert rewritten.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert rewritten.reason_code == "not_applicable_continuation_forbidden"

    ledger = _ledger_from_replay_raise(raised.value)
    terminal = ledger.statute_rows[0].residuals[0]
    assert f'route="{TransparentFamilyRouteMembership.UNKNOWN.value}"' in terminal.reason
    assert (
        f'admission="{TransparentFamilyAdmissionDisposition.UNAVAILABLE.value}"'
        in terminal.reason
    )

    outside = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.OUTSIDE_FAMILY,
        admission=None,
        reason_code="outside_family_control",
        detail="continuation control",
    )
    refuse_protected_transparent_family_assembly(outside)

    # Continuation may reach the build alias; stop at a sentinel (not success).
    from contextlib import ExitStack

    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.replay_product_assembly import assemble_replay_products
    from lawvm.finland.transparent_direct_section_family_assembly import (
        evaluate_transparent_direct_section_family_assembly,
    )
    from tests.test_transparent_direct_section_family_assembly_refusal import (
        _assembly_request,
        _patch_oracle_and_sentinels,
    )

    owned = get_corpus().read_source("2002/1248")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2002/1248", owned_bytes=owned
    )
    assert evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY
    request = _assembly_request(parent_id="2002/1248", owned_bytes=owned)
    build_calls: list[int] = []

    def _sentinel_build(**_kwargs: Any) -> Any:
        build_calls.append(1)
        raise RuntimeError("outside-family predecessor sentinel")

    patches, _calls, _sentinel = _patch_oracle_and_sentinels(
        assembly_module, build_should_run=True
    )
    with ExitStack() as stack:
        for item in patches:
            stack.enter_context(item)
        stack.enter_context(
            patch.object(
                assembly_module,
                "build_replay_products",
                side_effect=_sentinel_build,
            )
        )
        stack.enter_context(
            patch.object(
                assembly_module,
                "_normalize_product_trees",
                side_effect=lambda products: products,
            )
        )
        with pytest.raises(RuntimeError, match="predecessor sentinel"):
            assemble_replay_products(request)
    assert build_calls == [1]


def test_synthetic_three_channel_checker_transport_preserves_owners(
    tmp_path: Path,
) -> None:
    """Nonempty topology/genesis/composition rows keep owner+value+stage."""

    from lawvm.finland.enactment_genesis import (
        EnactmentGenesisCheckViolation,
        FragmentCompositionCheckViolation,
    )
    from lawvm.finland.exact_source_topology import ExactSourceTopologyCheckViolation
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
    )

    shared = "request_root_mismatch"
    assert ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH.value == shared
    assert EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH.value == shared

    topology = (
        ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH,
        ExactSourceTopologyCheckViolation.REQUEST_CONTENT_MISMATCH,
    )
    genesis = (
        EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH,
        ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH,
        EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH,
    )
    composition = (FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH,)
    evaluation = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.IN_FAMILY,
        admission=TransparentFamilyAdmissionDisposition.CONTRADICTED,
        reason_code="synthetic_checker_transport",
        detail="three-channel checkers",
        topology_check_violations=topology,
        genesis_check_violations=genesis,
        composition_check_violations=composition,
    )
    expected_detail = evaluation.detail
    expected_binding = evaluation.binding
    ledger = _ledger_from_replay_raise(
        TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    )
    row = ledger.statute_rows[0]
    assert row.status is FiFiStatuteStatus.DIVERGENCE

    out = tmp_path / "checker_transport.jsonl"
    write_fi_fi_ledger(ledger, out)
    persisted = _read_jsonl_statute_row(out)
    assert all(
        residual["replay_authorized"] is False for residual in persisted["residuals"]
    )
    terminal_tokens = _assert_persisted_terminal_matches_evaluation(
        persisted["residuals"][0],
        evaluation,
    )
    assert terminal_tokens["detail"] == expected_detail
    for field_name in _ASSEMBLY_BINDING_FIELD_NAMES:
        assert terminal_tokens[field_name] == getattr(expected_binding, field_name)
    _assert_persisted_checker_channels_match(
        persisted["residuals"],
        topology=topology,
        genesis=genesis,
        composition=composition,
    )


def test_binding_mismatch_detail_and_outside_family_ids_retained(
    tmp_path: Path,
) -> None:
    """Full detail discriminates binding fields; outside-family ids retain order."""

    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAssemblyBinding,
        evaluate_transparent_direct_section_family_assembly,
        refuse_protected_transparent_family_assembly,
    )

    owned = get_corpus().read_source("2023/127")
    assert owned is not None
    honest = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=owned
    )

    def _refuse_for(field_name: str) -> TransparentDirectSectionFamilyAssemblyRefusal:
        wrong = replace(honest.binding, **{field_name: "review:foreign-binding"})
        mismatch = evaluate_transparent_direct_section_family_assembly(
            work_id="2023/127",
            owned_bytes=owned,
            require_profiles=wrong,
        )
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
            refuse_protected_transparent_family_assembly(mismatch)
        return raised.value

    work_refusal = _refuse_for("work_id")
    topology_refusal = _refuse_for("topology_profile_id")
    assert str(work_refusal) == str(topology_refusal)
    work_detail = work_refusal.evaluation.detail
    topology_detail = topology_refusal.evaluation.detail
    assert work_detail != topology_detail
    assert "work_id" in work_detail
    assert "topology_profile_id" in topology_detail

    work_ledger = _ledger_from_replay_raise(work_refusal, statute_id="2023/127")
    topology_ledger = _ledger_from_replay_raise(
        topology_refusal, statute_id="2023/127"
    )
    work_out = tmp_path / "binding_work_id.jsonl"
    topology_out = tmp_path / "binding_topology_profile_id.jsonl"
    write_fi_fi_ledger(work_ledger, work_out)
    write_fi_fi_ledger(topology_ledger, topology_out)
    work_persisted = _read_jsonl_statute_row(work_out)
    topology_persisted = _read_jsonl_statute_row(topology_out)
    work_tokens = _assert_persisted_terminal_matches_evaluation(
        work_persisted["residuals"][0],
        work_refusal.evaluation,
    )
    topology_tokens = _assert_persisted_terminal_matches_evaluation(
        topology_persisted["residuals"][0],
        topology_refusal.evaluation,
    )
    assert work_tokens["detail"] == work_detail
    assert topology_tokens["detail"] == topology_detail
    assert work_tokens["detail"] != topology_tokens["detail"]
    assert _test_diagnostic_token("detail", work_detail) in work_persisted["residuals"][
        0
    ]["reason"]
    assert _test_diagnostic_token("detail", topology_detail) in topology_persisted[
        "residuals"
    ][0]["reason"]

    unknown = owned.replace(
        b'name="statuteProvisionsWrapper"',
        b'name="statuteProvisionsWrapper" unknown="review-probe"',
    )
    # Nested sibling under body keeps outside-family residual ids while refusing.
    from tests.test_transparent_direct_section_family_assembly_refusal import (
        _with_outside_sibling_under_body,
    )

    unresolved_plus_sibling = _with_outside_sibling_under_body(unknown)
    combined = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=unresolved_plus_sibling
    )
    expected_outside_family_ids = tuple(combined.outside_family_residual_ids)
    assert expected_outside_family_ids
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
        refuse_protected_transparent_family_assembly(combined)
    combined_refusal = raised.value
    combined_ledger = _ledger_from_replay_raise(
        combined_refusal, statute_id="2023/127"
    )
    assert combined_ledger.statute_rows[0].status is FiFiStatuteStatus.DIVERGENCE
    combined_out = tmp_path / "outside_family_ids.jsonl"
    write_fi_fi_ledger(combined_ledger, combined_out)
    combined_persisted = _read_jsonl_statute_row(combined_out)
    combined_tokens = _assert_persisted_terminal_matches_evaluation(
        combined_persisted["residuals"][0],
        combined_refusal.evaluation,
    )
    assert combined_tokens["outside_family_residual_ids"] == list(
        expected_outside_family_ids
    )
    assert _test_diagnostic_token(
        "outside_family_residual_ids", list(expected_outside_family_ids)
    ) in combined_persisted["residuals"][0]["reason"]
    _assert_persisted_outside_fragments_match_witnesses(
        combined_persisted["residuals"],
        combined_refusal.evaluation.outside_fragment_residuals,
    )
    assert type(honest.binding) is TransparentFamilyAssemblyBinding


def test_summary_and_snippet_bounds_and_count_mismatch_fail_projector(
    tmp_path: Path,
) -> None:
    """Overflow stays valid JSON; count mismatch fails the projector."""

    import json

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionOutcome,
        FragmentElaborationOutcome,
    )
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
    )

    long_digest = "d" * 500
    overflow_detail = (
        'overflow detail retained with "quotes"; semicolons\\backslashes\nand '
        "Unicode åäö"
    )
    outside_witness = _synthetic_outside_fragment_witness(
        occurrence_id="occ:synthetic:overflow",
        snippet="x" * 450,
    )
    # Non-palindromic (duplicates retained): reversal must change list equality.
    outside_family_ids = (
        "fi.outside.one",
        "fi.outside.two",
        "fi.outside.one",
        "fi.outside.three",
    )
    overflow_eval = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.IN_FAMILY,
        admission=TransparentFamilyAdmissionDisposition.WITHHELD,
        reason_code="synthetic_summary_overflow",
        detail=overflow_detail,
        binding=_synthetic_assembly_binding(content_digest=long_digest),
        cut2_outcome=FragmentElaborationOutcome.PRODUCED,
        composition_outcome=FragmentCompositionOutcome.WITHHELD,
        selected_legal_state_present=True,
        positive_carrier_count=3,
        outside_fragment_residuals=(outside_witness,),
        outside_family_residual_ids=outside_family_ids,
    )
    expected_binding = overflow_eval.binding
    expected_detail = overflow_eval.detail
    expected_outside_family_ids = tuple(overflow_eval.outside_family_residual_ids)
    ledger = _ledger_from_replay_raise(
        TransparentDirectSectionFamilyAssemblyRefusal(evaluation=overflow_eval)
    )
    row = ledger.statute_rows[0]
    terminal = row.residuals[0]
    assert "summary_truncated=true" in terminal.reason
    assert json.loads(terminal.source_snippet)
    assert len(terminal.source_snippet) <= 400
    summary = json.loads(terminal.source_snippet)
    assert summary["cut2"] == FragmentElaborationOutcome.PRODUCED.value
    assert summary["composition"] == FragmentCompositionOutcome.WITHHELD.value
    assert summary["selected_legal_state_present"] is True

    out = tmp_path / "bounds.jsonl"
    write_fi_fi_ledger(ledger, out)
    persisted = _read_jsonl_statute_row(out)
    assert all(
        residual["replay_authorized"] is False for residual in persisted["residuals"]
    )
    terminal_tokens = _assert_persisted_terminal_matches_evaluation(
        persisted["residuals"][0],
        overflow_eval,
        expect_summary_truncated=True,
    )
    assert terminal_tokens["detail"] == expected_detail
    assert _test_diagnostic_token("detail", expected_detail) in persisted["residuals"][
        0
    ]["reason"]
    for field_name in _ASSEMBLY_BINDING_FIELD_NAMES:
        assert terminal_tokens[field_name] == getattr(expected_binding, field_name)
    assert terminal_tokens["content_digest"] == long_digest
    assert terminal_tokens["outside_family_residual_ids"] == list(
        expected_outside_family_ids
    )
    assert terminal_tokens["positive_carrier_count"] == 3
    assert terminal_tokens["outside_fragment_residual_count"] == 1
    assert terminal_tokens["outside_fragment_projected_count"] == 1
    assert terminal_tokens["summary_truncated"] is True
    persisted_summary = json.loads(persisted["residuals"][0]["source_snippet"])
    assert len(persisted["residuals"][0]["source_snippet"]) <= 400
    assert persisted_summary["selected_legal_state_present"] is True
    _assert_persisted_outside_fragments_match_witnesses(
        persisted["residuals"],
        (outside_witness,),
    )

    mismatched = _synthetic_assembly_evaluation(
        route=TransparentFamilyRouteMembership.IN_FAMILY,
        admission=TransparentFamilyAdmissionDisposition.WITHHELD,
        reason_code="synthetic_count_mismatch",
        detail="declared count disagrees with tuple",
        outside_fragment_residuals=(),
        outside_fragment_residual_count=2,
    )
    with pytest.raises(ValueError, match="projection count mismatch"):
        _ledger_from_replay_raise(
            TransparentDirectSectionFamilyAssemblyRefusal(evaluation=mismatched)
        )
