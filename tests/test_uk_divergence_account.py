from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.assumption_register import assumption_register_root
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
from lawvm.tools.uk_divergence_account import (
    UK_DIVERGENCE_ACCOUNT_SCHEMA,
    UKDivergenceNodeEvidence,
    UKDivergenceConservation,
    UKDivergenceCount,
    UKDivergenceSourceStatus,
    UKDivergenceSourceWitness,
    UKDivergenceTerminal,
    build_uk_divergence_account,
    build_uk_divergence_account_for_snapshots,
)
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonProfile,
    compare_snapshots,
    snapshot_from_ir,
)
from lawvm.uk_legislation.effect_feed_account import build_effect_feed_account
from lawvm.uk_legislation.oracle_suspect_claim import (
    OracleKeeperStatusWitness,
    OracleSuspectProofClaim,
    UKKeeperAnnotationStatus,
    UKKeeperEffectStatus,
)
from lawvm.uk_legislation.source_state import assess_uk_source_manifestation
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKEffectCoordinateDisposition,
    UKEffectTerminal,
)
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminal,
    UKApplyTerminalStatus,
)
from lawvm.uk_legislation.uk_assumptions import build_uk_assumption_register


def _statute(*children: IRNode) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/test/causal",
        title="Causal test",
        body=IRNode(kind=IRNodeKind.BODY, children=children),
    )


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _source(
    status: UKDivergenceSourceStatus = UKDivergenceSourceStatus.PARSED_NONEMPTY,
) -> UKDivergenceSourceWitness:
    return UKDivergenceSourceWitness(
        statute_id="ukpga/test/causal",
        status=status,
        locator="archive://enacted.xml",
        body_sha256="a" * 64,
    )


def _account():
    page = "https://example.test/effects.feed"
    body = (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        '<leg:totalPages>1</leg:totalPages>'
        '<entry><ukm:Effect EffectId="effect-1" Type="inserted" Applied="true"/></entry>'
        "</feed>"
    ).encode()
    return build_effect_feed_account(
        "ukpga/test/causal",
        ((page, body),),
    )


def _exact_coordinate() -> UKCheckpointCommensurability:
    return UKCheckpointCommensurability(
        left_digest="b" * 64,
        right_digest="c" * 64,
        status=UKCheckpointCommensurabilityStatus.EXACT,
        reason="test coordinate is exact",
    )


def test_source_witness_projects_typed_manifestation_assessment() -> None:
    assessment = assess_uk_source_manifestation(
        work_id="ukpga/test/causal",
        requested_manifestation="latest_revised",
        source_locator="archive://latest.xml",
        blob=(
            b'<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">'
            b'<Body><P1 id="section-1">text</P1></Body></Legislation>'
        ),
    )

    witness = UKDivergenceSourceWitness.from_assessment(assessment)

    assert witness.requested_manifestation == "latest_revised"
    assert witness.source_quality_tier is not None
    assert witness.schema_identity.endswith("#Legislation")
    assert witness.root_counts is not None
    assert witness.root_counts.body_structural == 1


def test_source_witness_rejects_untyped_identity_and_findings() -> None:
    with pytest.raises(TypeError, match="statute_id must be text"):
        UKDivergenceSourceWitness(
            statute_id=cast(Any, 17),
            status=UKDivergenceSourceStatus.PARSED_NONEMPTY,
        )
    with pytest.raises(TypeError, match="finding_ids must be a tuple"):
        UKDivergenceSourceWitness(
            statute_id="ukpga/test/causal",
            status=UKDivergenceSourceStatus.PARSED_NONEMPTY,
            finding_ids=cast(Any, ["finding-1"]),
        )


def test_node_evidence_rejects_untyped_key_and_sequence() -> None:
    with pytest.raises(TypeError, match="key must be UKComparisonNodeKey"):
        UKDivergenceNodeEvidence(key=cast(Any, "body/section-1"))
    snapshot = snapshot_from_ir(_statute(_section("1", "same")))
    with pytest.raises(TypeError, match="source_effect_ids must be a tuple"):
        UKDivergenceNodeEvidence(
            key=snapshot.nodes[0].key,
            source_effect_ids=cast(Any, ["effect-1"]),
        )


def test_divergence_count_rejects_untyped_count() -> None:
    with pytest.raises(TypeError, match="count must be an integer"):
        UKDivergenceCount(label="same", count=cast(Any, "1"))


def test_divergence_conservation_rejects_untyped_count_lane() -> None:
    conservation = UKDivergenceConservation(
        input_row_count=0,
        accounted_row_count=0,
        replay_universe_count=0,
        oracle_universe_count=0,
        disposition_counts=(),
        terminal_counts=(),
    )
    with pytest.raises(TypeError, match="disposition_counts must be a tuple"):
        replace(conservation, disposition_counts=cast(Any, []))


def test_divergence_account_rejects_malformed_root_carrier() -> None:
    account = build_uk_divergence_account_for_snapshots(
        _statute(_section("1", "same")),
        _statute(_section("1", "same")),
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )
    with pytest.raises(ValueError, match="account_root must be lowercase SHA-256"):
        replace(account, account_root="not-a-root")


def test_exact_agreement_has_a_terminal_and_stable_account_root() -> None:
    replay = snapshot_from_ir(_statute(_section("1", "same")))
    oracle = snapshot_from_ir(_statute(_section("1", "same")))
    rows = compare_snapshots(replay, oracle)

    first = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )
    second = build_uk_divergence_account(
        tuple(reversed(rows)),
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    assert first.accounting_complete is True
    assert first.rows[0].terminal is UKDivergenceTerminal.AGREEMENT_EXACT
    assert first.account_root == second.account_root


def test_divergence_account_commits_the_uk_assumption_register_root() -> None:
    statute = _statute(_section("1", "same"))
    account = build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    expected = assumption_register_root(build_uk_assumption_register())
    assert account.assumption_register_root == expected
    assert account.to_dict()["schema"] == UK_DIVERGENCE_ACCOUNT_SCHEMA
    assert account.to_dict()["assumption_register_root"] == expected


def test_divergence_account_root_changes_when_assumption_root_changes() -> None:
    statute = _statute(_section("1", "same"))
    default = build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )
    alternate = build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        assumptions=(),
    )

    assert alternate.assumption_register_root != default.assumption_register_root
    assert alternate.account_root != default.account_root


def test_effect_coordinate_residual_blocks_a_keyed_divergence_row() -> None:
    statute = _statute(_section("1", "same"))
    rows = compare_snapshots(snapshot_from_ir(statute), snapshot_from_ir(statute))
    coordinate_residual = UKEffectCoordinateDisposition(
        effect_id="effect-1",
        temporal=UKEffectTerminal.SOURCE_MISSING,
        extent=UKEffectTerminal.RESOLVED,
        application=UKEffectTerminal.RESOLVED,
        purpose=UKEffectTerminal.RESOLVED,
        savings=UKEffectTerminal.NOT_APPLICABLE,
        expiry=UKEffectTerminal.RESOLVED,
        prospective=UKEffectTerminal.NOT_APPLICABLE,
        reasons=("source_date_missing",),
        finding_rule_ids=("uk_state_coordinate.effect_dimension_source_missing",),
    )

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        effect_coordinate_dispositions=(coordinate_residual,),
        node_evidence=(
            UKDivergenceNodeEvidence(
                key=rows[0].key,
                source_effect_ids=("effect-1",),
            ),
        ),
    )

    assert account.rows[0].terminal is UKDivergenceTerminal.TEMPORAL_UNKNOWN
    assert account.effect_coordinate_complete is False
    assert account.effect_coordinate_dispositions == (coordinate_residual,)
    assert account.to_dict()["effect_coordinate_dispositions"]


def test_snapshot_entry_point_reuses_rooted_comparison_owner() -> None:
    statute = _statute(_section("1", "same"))
    account = build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    assert account.accounting_complete is True
    assert account.rows[0].terminal is UKDivergenceTerminal.AGREEMENT_EXACT


def test_divergence_account_retains_the_selected_comparison_profile() -> None:
    replay = _statute(_section("1", "2(9) alpha"))
    oracle = _statute(_section("1", "29 alpha"))
    exact = build_uk_divergence_account_for_snapshots(
        replay,
        oracle,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )
    presentation = build_uk_divergence_account_for_snapshots(
        replay,
        oracle,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        comparison_profile=UKComparisonProfile.PRESENTATION_INSPECTION,
    )

    exact_section = next(
        row for row in exact.rows if row.key.address.leaf_kind() == "section"
    )
    presentation_section = next(
        row for row in presentation.rows if row.key.address.leaf_kind() == "section"
    )
    assert exact_section.disposition is UKComparisonDisposition.TEXT_DIFF
    assert presentation_section.disposition is UKComparisonDisposition.SAME
    assert (
        presentation_section.comparison_profile
        is UKComparisonProfile.PRESENTATION_INSPECTION
    )
    payload = presentation.to_dict()
    rows_payload = payload["rows"]
    assert isinstance(rows_payload, list)
    first_row_payload = rows_payload[0]
    assert isinstance(first_row_payload, dict)
    typed_first_row_payload = cast(dict[str, object], first_row_payload)
    assert (
        typed_first_row_payload["comparison_profile_rule_id"]
        == UKComparisonProfile.PRESENTATION_INSPECTION.rule_id
    )
    assert exact.account_root != presentation.account_root


def test_divergence_account_preserves_sparse_duplicate_address_identity() -> None:
    replay = snapshot_from_ir(
        _statute(_section("1", "same"), _section("1", "same"))
    )
    oracle = snapshot_from_ir(_statute())
    rows = compare_snapshots(replay, oracle)

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    section_rows = [
        row for row in account.rows if row.key.address.leaf_kind() == "section"
    ]
    assert {row.key.address.ordinals for row in section_rows} == {
        ((0, 1),),
        ((0, 2),),
    }
    serialized = json.dumps(account.to_dict(), sort_keys=True)
    assert '"address_typed"' in serialized
    assert '"ordinal": 2' in serialized


def test_coordinate_block_is_preserved_for_every_row() -> None:
    replay = snapshot_from_ir(_statute(_section("1", "replay")))
    oracle = snapshot_from_ir(_statute(_section("1", "oracle")))
    rows = compare_snapshots(replay, oracle)

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=None,
    )

    assert account.comparable is False
    assert all(
        row.terminal is UKDivergenceTerminal.COORDINATE_NONCOMMENSURATE
        for row in account.rows
    )


def test_only_oracle_with_complete_source_account_is_compiler_gap() -> None:
    replay = snapshot_from_ir(_statute())
    oracle = snapshot_from_ir(_statute(_section("1", "keeper")))
    rows = compare_snapshots(replay, oracle)

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    section_row = next(row for row in account.rows if row.key.address.leaf_kind() == "section")
    assert section_row.terminal is UKDivergenceTerminal.DETERMINISTIC_COMPILER_GAP


def test_only_replay_requires_receipt_and_independent_mutation_proof() -> None:
    replay = snapshot_from_ir(_statute(_section("1", "replay")))
    oracle = snapshot_from_ir(_statute())
    rows = compare_snapshots(replay, oracle)
    key = next(row.key for row in rows if row.key.address.leaf_kind() == "section")
    path = (("lawvm_root", "body"), ("section", "1"))
    receipt = WriteReceipt(
        op_id="op-1",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    event = MutationEvent(
        op_id="op-1",
        source_statute="ukpga/test/causal",
        action="replace",
        helper="test",
        outcome="replaced_node",
        resolved_target_path=path,
        replaced_paths=(path,),
    )
    evidence = UKDivergenceNodeEvidence(
        key=key,
        operation_ids=("op-1",),
        receipts=(receipt,),
        mutation_events=(event,),
    )

    proved = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        node_evidence=(evidence,),
    )
    unproved = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    proved_section = next(row for row in proved.rows if row.key.address.leaf_kind() == "section")
    unproved_section = next(row for row in unproved.rows if row.key.address.leaf_kind() == "section")
    assert proved_section.terminal is UKDivergenceTerminal.ORACLE_SUSPECT_UNPROVED
    assert unproved_section.terminal is UKDivergenceTerminal.ORACLE_SUSPECT_UNPROVED


def test_evidence_side_channels_cannot_claim_a_different_rooted_subject() -> None:
    replay = snapshot_from_ir(_statute(_section("1", "replay")))
    oracle = snapshot_from_ir(_statute())
    rows = compare_snapshots(replay, oracle)
    key = next(row.key for row in rows if row.key.address.leaf_kind() == "section")
    wrong_path = (("lawvm_root", "supplements"), ("section", "1"))
    receipt = WriteReceipt(
        op_id="wrong-root-op",
        helper="test",
        action="replace",
        bound_target_path=wrong_path,
        landed_primary_path=wrong_path,
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    event = MutationEvent(
        op_id="wrong-root-op",
        source_statute="ukpga/test/causal",
        action="replace",
        helper="test",
        outcome="replaced_node",
        resolved_target_path=wrong_path,
        resolved_target_ordinals=key.address.ordinals,
        replaced_paths=(wrong_path,),
    )

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        node_evidence=(
            UKDivergenceNodeEvidence(
                key=key,
                operation_ids=("wrong-root-op",),
                receipts=(receipt,),
                mutation_events=(event,),
            ),
        ),
    )

    section_row = next(
        row for row in account.rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.terminal is UKDivergenceTerminal.EVIDENCE_CONFLICT
    assert account.accounting_complete is False
    assert "uk_divergence_account_evidence_target_binding_mismatch" in account.conservation.violations


def test_only_oracle_proof_claim_requires_full_exact_chain() -> None:
    replay = snapshot_from_ir(_statute())
    oracle = snapshot_from_ir(_statute(_section("1", "keeper")))
    rows = compare_snapshots(replay, oracle)
    key = next(row.key for row in rows if row.key.address.leaf_kind() == "section")
    path = (("lawvm_root", "body"), ("section", "1"))
    receipt = WriteReceipt(
        op_id="op-1",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id="op-1",
        observed_changed_paths=(path,),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    event = MutationEvent(
        op_id="op-1",
        source_statute="ukpga/test/causal",
        action="replace",
        helper="test",
        outcome="replaced_node",
        resolved_target_path=path,
        replaced_paths=(path,),
    )
    account = _account()
    occurrence = account.occurrences[0]
    coordinate = UKCheckpointCommensurability(
        left_digest="d" * 64,
        right_digest="d" * 64,
        status=UKCheckpointCommensurabilityStatus.EXACT,
        reason="test coordinate is exact",
    )
    claim = OracleSuspectProofClaim(
        claim_id="proof-1",
        statute_id="ukpga/test/causal",
        subject=key,
        effect_id=occurrence.effect_id,
        source_occurrence_id=occurrence.occurrence_id,
        source_account_root=account.account_root,
        source_manifestation_digest="a" * 64,
        coordinate_digest="d" * 64,
        keeper_manifestation_digest="e" * 64,
        keeper_status_source_ref="keeper:section-1",
        keeper_annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
        keeper_effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        receipt_op_ids=("op-1",),
        mutation_event_ids=("op-1",),
    )
    evidence = UKDivergenceNodeEvidence(
        key=key,
        source_effect_ids=(occurrence.effect_id,),
        operation_ids=("op-1",),
        receipts=(receipt,),
        write_audits=(audit,),
        mutation_events=(event,),
        keeper_status=OracleKeeperStatusWitness(
            source_ref="keeper:section-1",
            annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
            effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        ),
    )

    account_result = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=account,
        commensurability=coordinate,
        node_evidence=(evidence,),
        oracle_suspect_claims=(claim,),
        keeper_manifestation_digest="e" * 64,
    )

    section_row = next(
        row for row in account_result.rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.terminal is UKDivergenceTerminal.ORACLE_SUSPECT_PROVED
    assert section_row.oracle_suspect_proof_validation is not None
    assert section_row.oracle_suspect_proof_validation.validated is True
    assert section_row.write_audit_op_ids == ("op-1",)


def test_only_oracle_proof_requires_keeper_status_witness() -> None:
    """A keeper digest without its parser-owned status is not oracle proof."""

    replay = snapshot_from_ir(_statute())
    oracle = snapshot_from_ir(_statute(_section("1", "keeper")))
    rows = compare_snapshots(replay, oracle)
    key = next(row.key for row in rows if row.key.address.leaf_kind() == "section")
    account = _account()
    occurrence = account.occurrences[0]
    coordinate = _exact_coordinate()
    path = (("lawvm_root", "body"), ("section", "1"))
    receipt = WriteReceipt(
        op_id="op-1",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        divergence_kind=DivergenceKind.EXACT_MATCH,
    )
    audit = ObservedWriteAudit(
        op_id="op-1",
        observed_changed_paths=(path,),
        receipt_declared_paths=(path,),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="clean",
    )
    event = MutationEvent(
        op_id="op-1",
        source_statute="ukpga/test/causal",
        action="replace",
        helper="test",
        outcome="replaced_node",
        resolved_target_path=path,
        replaced_paths=(path,),
    )
    claim = OracleSuspectProofClaim(
        claim_id="proof-without-keeper-status",
        statute_id="ukpga/test/causal",
        subject=key,
        effect_id=occurrence.effect_id,
        source_occurrence_id=occurrence.occurrence_id,
        source_account_root=account.account_root,
        source_manifestation_digest="a" * 64,
        coordinate_digest="d" * 64,
        keeper_manifestation_digest="e" * 64,
        keeper_status_source_ref="keeper:section-1",
        keeper_annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
        keeper_effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        receipt_op_ids=("op-1",),
        mutation_event_ids=("op-1",),
    )
    evidence = UKDivergenceNodeEvidence(
        key=key,
        source_effect_ids=(occurrence.effect_id,),
        operation_ids=("op-1",),
        receipts=(receipt,),
        write_audits=(audit,),
        mutation_events=(event,),
    )
    account_result = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=account,
        commensurability=coordinate,
        node_evidence=(evidence,),
        oracle_suspect_claims=(claim,),
        keeper_manifestation_digest="e" * 64,
    )
    section_row = next(
        row for row in account_result.rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.terminal is UKDivergenceTerminal.ORACLE_SUSPECT_UNPROVED
    assert section_row.oracle_suspect_proof_validation is not None
    assert "status witness" in section_row.oracle_suspect_proof_validation.reason


def test_source_frontier_precedes_effect_gap() -> None:
    replay = snapshot_from_ir(_statute())
    oracle = snapshot_from_ir(_statute(_section("1", "keeper")))
    rows = compare_snapshots(replay, oracle)

    account = build_uk_divergence_account(
        rows,
        source=_source(UKDivergenceSourceStatus.METADATA_ONLY),
        effect_account=None,
        commensurability=_exact_coordinate(),
    )

    section_row = next(row for row in account.rows if row.key.address.leaf_kind() == "section")
    assert section_row.terminal is UKDivergenceTerminal.SOURCE_METADATA_ONLY


def test_typed_empty_source_manifestation_has_its_own_terminal() -> None:
    """An explicitly repealed current tree is not ordinary exact agreement."""

    snapshot = snapshot_from_ir(_statute())
    rows = compare_snapshots(snapshot, snapshot)

    account = build_uk_divergence_account(
        rows,
        source=_source(UKDivergenceSourceStatus.PARSED_EMPTY_TYPED_LEGAL_STATE),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    assert account.rows
    assert all(
        row.terminal is UKDivergenceTerminal.SOURCE_TYPED_EMPTY_STATE
        for row in account.rows
    )


def test_duplicate_keyed_evidence_is_a_visible_partition_violation() -> None:
    snapshot = snapshot_from_ir(_statute(_section("1", "same")))
    rows = compare_snapshots(snapshot, snapshot)
    evidence = UKDivergenceNodeEvidence(key=rows[0].key, finding_ids=("f-1",))

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        node_evidence=(evidence, evidence),
    )

    assert account.rows[0].terminal is UKDivergenceTerminal.EVIDENCE_CONFLICT
    assert account.accounting_complete is False
    assert "uk_divergence_account_duplicate_evidence_key" in account.conservation.violations


def test_apply_terminal_status_and_reason_are_projected_per_row() -> None:
    snapshot = snapshot_from_ir(_statute(_section("1", "same")))
    rows = compare_snapshots(snapshot, snapshot)
    section_key = next(
        row.key for row in rows if row.key.address.leaf_kind() == "section"
    )
    terminal = UKApplyTerminal(
        input_index=0,
        op_id="op-no-write",
        terminal_status=UKApplyTerminalStatus.NO_WRITE,
        before_root="sha256:" + "a" * 64,
        after_root="sha256:" + "a" * 64,
        reason_code="uk_apply_terminal_no_write",
    )
    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        node_evidence=(
            UKDivergenceNodeEvidence(
                key=section_key,
                apply_terminals=(terminal,),
            ),
        ),
    )

    section = next(row for row in account.rows if row.key == section_key)
    assert section.apply_terminal_statuses == ("no_write",)
    assert section.apply_terminal_reason_codes == ("uk_apply_terminal_no_write",)
    payload = account.to_dict()
    payload_rows = cast(list[dict[str, object]], payload["rows"])
    payload_row = next(
        row for row in payload_rows if row["address"] == str(section_key.address)
    )
    assert payload_row["apply_terminal_statuses"] == ["no_write"]
    assert payload_row["apply_terminal_reason_codes"] == ["uk_apply_terminal_no_write"]


def test_orphan_evidence_key_is_a_visible_partition_violation() -> None:
    snapshot = snapshot_from_ir(_statute(_section("1", "same")))
    rows = compare_snapshots(snapshot, snapshot)
    orphan_key = UKComparisonNodeKey(
        statute_id="ukpga/test/causal",
        address=LegalAddress(path=(("section", "9"),), root="body"),
    )

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
        node_evidence=(UKDivergenceNodeEvidence(key=orphan_key),),
    )

    assert account.accounting_complete is False
    assert account.conservation.orphan_evidence_keys == (
        '{"ordinals":[],"path":[{"kind":"section","label":"9"}],"root":"body","special":null}',
    )
    assert "uk_divergence_account_orphan_evidence_key" in account.conservation.violations


def test_collision_is_not_resolved_by_first_node() -> None:
    duplicate = IRStatute(
        statute_id="ukpga/test/causal",
        title="Causal test",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(kind=IRNodeKind.SCHEDULE, label="1"),
            IRNode(kind=IRNodeKind.SCHEDULE, label="1"),
        ),
    )
    rows = compare_snapshots(snapshot_from_ir(duplicate), snapshot_from_ir(duplicate))

    account = build_uk_divergence_account(
        rows,
        source=_source(),
        effect_account=_account(),
        commensurability=_exact_coordinate(),
    )

    collision_row = next(
        row
        for row in account.rows
        if row.key.address
        == LegalAddress(path=(("schedule", "1"),), root="supplements")
    )
    assert collision_row.terminal is UKDivergenceTerminal.COMPARISON_IDENTITY_COLLISION
    assert collision_row.key.address == LegalAddress(
        path=(("schedule", "1"),),
        root="supplements",
    )
    assert collision_row.replay_collision_count == 2
    assert collision_row.oracle_collision_count == 2
    assert account.conservation.replay_universe_count == 3
    assert account.conservation.oracle_universe_count == 3
    payload = account.to_dict()
    conservation = cast(dict[str, object], payload["conservation"])
    assert conservation["replay_universe_count"] == 3
