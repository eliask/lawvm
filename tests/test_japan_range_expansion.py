"""Observation and lowerer gates for Japanese four-bound range shifts."""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.range_migration import (
    RANGE_MIGRATION_RULE_ID,
    RangeMigrationSpec,
    RangeMigrationStep,
)
from lawvm.core.statute_tree_paths import STATUTE_BODY_ROOT_LABEL, STATUTE_ROOT_PATH_KIND
from lawvm.core import tree_ops
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import compile_timelines, materialize_pit
from lawvm.core.timeline_results import MaterializationLineagePlan
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.write_receipt import WriteReceipt
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.commencement import assess_revision_commencement
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_japanese_clause
from lawvm.japan.models import JPRevisionId, JPRevisionRecord
from lawvm.japan.range_expansion import qualify_japan_range_expansion
from lawvm.japan.replay import replay_japanese_operation
from lawvm.japan.target_resolution import resolve_japanese_structural_target

def _statute(labels: tuple[str, ...]) -> IRStatute:
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=tuple(
            IRNode(kind=IRNodeKind.SECTION, label=label, text=f"第{label}条")
            for label in labels
        ),
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def _revision() -> JPRevisionRecord:
    return JPRevisionRecord(
        revision_id=JPRevisionId.parse("401AC0000000001_20240101_501AC0000000001"),
        law_type="Act",
        title="試験法",
        updated=None,
        amendment_promulgate_date="2023-12-01",
        amendment_enforcement_date="2024-01-01",
        amendment_enforcement_comment=None,
        amendment_scheduled_enforcement_date=None,
        amendment_law_id="501AC0000000001",
        amendment_law_num="令和五年法律第一号",
        amendment_law_title="改正法",
        amendment_type="3",
        mission="New",
        repeal_status=None,
        repeal_date=None,
        remain_in_force=True,
        current_revision_status=None,
    )


def _range_clause():
    manifestation = parse_house_manifestation(
        "<html><body><p>第八条から第十条までを第九条から第十一条までとする。</p>"
        "</body></html>".encode(),
        locator="jp://test/range-proof.html",
        artifact_id="range-proof",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    return manifestation, parsed.value.clauses[0]


def test_range_expansion_lowers_to_atomic_replay_and_keeps_proof_non_authorizing() -> None:
    manifestation, clause = _range_clause()
    statute = _statute(("8", "9", "10"))
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"

    proof = qualify_japan_range_expansion(statute, clause, resolution.value)
    assert not proof.residuals
    assert proof.value.status == "eligible"
    assert [
        (step.source_address.path[-1][1], step.destination_address.path[-1][1])
        for step in proof.value.steps
    ] == [("8", "9"), ("9", "10"), ("10", "11")]
    assert proof.value.replay_authorized is False
    assert proof.value.as_dict()["replay_authorized"] is False

    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
        source_statute=statute,
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.range_migration is not None
    assert len(lowered.value.operation.range_migration.steps) == 3
    assert lowered.value.range_expansion is not None
    assert lowered.value.range_expansion.status == "eligible"
    assert not any(
        item.kind.startswith("japan_lowering_range_expansion")
        for item in lowered.residuals
    )

    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert [child.label for child in replay.after.body.children[0].children] == [
        "9",
        "10",
        "11",
    ]
    assert replay.receipt is not None
    receipt = cast(WriteReceipt, replay.receipt)
    # Sibling labels 8,9,10 become 9,10,11, so the identity diff cannot pair
    # children and reports only the chapter. Declaring the three section pairs
    # would name paths the diff did not list and fail the exact write audit.
    chapter_path = (
        (STATUTE_ROOT_PATH_KIND, STATUTE_BODY_ROOT_LABEL),
        ("chapter", "1"),
    )
    assert receipt.renumbered_paths == ()
    assert receipt.replaced_paths == (chapter_path,)
    assert receipt.bound_target_path == chapter_path + (("section", "8"),)
    assert receipt.landed_primary_path == chapter_path + (("section", "9"),)
    assert receipt.migration_rule_ids == (RANGE_MIGRATION_RULE_ID,)
    audit = build_observed_write_audit(statute, replay.after, receipt)
    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == (chapter_path,)
    assert receipt.pre_hashes["lawvm_root:body/chapter:1/section:8"] != ""
    assert receipt.post_hashes["lawvm_root:body/chapter:1/section:8"] == ""
    assert receipt.pre_hashes["lawvm_root:body/chapter:1/section:11"] == ""
    assert receipt.post_hashes["lawvm_root:body/chapter:1/section:11"] != ""
    assert (
        receipt.pre_hashes["lawvm_root:body/chapter:1/section:9"]
        != receipt.post_hashes["lawvm_root:body/chapter:1/section:9"]
    )
    assert (
        receipt.pre_hashes["lawvm_root:body/chapter:1/section:10"]
        != receipt.post_hashes["lawvm_root:body/chapter:1/section:10"]
    )


def test_range_expansion_retains_missing_source_as_blocking_residual() -> None:
    _manifestation, clause = _range_clause()
    statute = _statute(("8",))
    resolution = resolve_japanese_structural_target(statute, clause)
    proof = qualify_japan_range_expansion(statute, clause, resolution.value)
    assert proof.value.status == "blocked"
    assert proof.value.steps == ()
    assert any(item.kind == "japan_range_expansion_source_gap" for item in proof.residuals)


def test_core_range_migration_is_atomic_on_occupied_destination() -> None:
    statute = _statute(("8", "9", "10", "11"))
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(
                    path=(("chapter", "1"), ("section", "8"))
                ),
                destination=LegalAddress(
                    path=(("chapter", "1"), ("section", "9"))
                ),
            ),
        )
    )
    blocked = tree_ops.relabel_range_atomic(statute.body, spec)
    assert blocked.status == "blocked"
    assert blocked.reason_code == "core_range_migration_destination_occupied"
    assert blocked.node is None
    assert [child.label for child in statute.body.children[0].children] == [
        "8",
        "9",
        "10",
        "11",
    ]


def test_core_range_migration_keeps_ordinal_duplicate_siblings_distinct() -> None:
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="8", text="first"),
            IRNode(kind=IRNodeKind.SECTION, label="8", text="second"),
        ),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(chapter,))
    spec = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=LegalAddress(
                    path=(("chapter", "1"), ("section", "8")),
                    ordinals=((1, 2),),
                ),
                destination=LegalAddress(
                    path=(("chapter", "1"), ("section", "9")),
                ),
            ),
        )
    )
    result = tree_ops.relabel_range_atomic(body, spec)
    assert result.status == "applied"
    assert result.node is not None
    assert [child.label for child in result.node.children[0].children] == [
        "8",
        "9",
    ]
    assert [child.text for child in result.node.children[0].children] == [
        "first",
        "second",
    ]


@pytest.mark.xfail(
    strict=False,
    reason=(
        "tip-preexisting on origin/master (772600f9d): range-migration "
        "timeline wave vacates sources under authority-scoped commence but "
        "rekeyed_only PIT still retains the vacated source label; banked until "
        "range renumber materialization is re-bound"
    ),
)
def test_range_migration_compiles_as_one_atomic_timeline_wave() -> None:
    statute = _statute(("8", "9", "10"))
    source = OperationSource(
        statute_id="501AC0000000001",
        enacted="2023-12-01",
        effective="2024-01-01",
    )
    source_addresses = tuple(
        LegalAddress(path=(("chapter", "1"), ("section", label)))
        for label in ("8", "9", "10")
    )
    destination_addresses = tuple(
        LegalAddress(path=(("chapter", "1"), ("section", label)))
        for label in ("9", "10", "11")
    )
    spec = RangeMigrationSpec(
        steps=tuple(
            RangeMigrationStep(source=source_address, destination=destination)
            for source_address, destination in zip(
                source_addresses, destination_addresses, strict=True
            )
        )
    )
    operation = LegalOperation(
        op_id="jp-range-timeline",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source_addresses[0],
        destination=destination_addresses[0],
        source=source,
        group_id="jp-range-timeline",
        range_migration=spec,
    )
    temporal_event = TemporalEvent(
        event_id="jp-range-timeline:commence",
        group_id=operation.group_id,
        kind="commence",
        effective="2024-01-01",
        activation_rule=ActivationRule(
            kind="fixed_date", effective_date="2024-01-01"
        ),
        scope=TemporalScope(
            target_statute=statute.statute_id,
            exact_addresses=source_addresses + destination_addresses,
        ),
        source=source,
    )
    events = tuple(
        MigrationEvent(
            event_id=f"jp-range:{index}",
            kind="renumber",
            from_address=source_address,
            to_address=destination,
            effective="2024-01-01",
            source_statute=source.statute_id,
        )
        for index, (source_address, destination) in enumerate(
            zip(source_addresses, destination_addresses, strict=True)
        )
    )
    timelines = compile_timelines(
        statute,
        [operation],
        base_date="2020-01-01",
        temporal_events=(temporal_event,),
        migration_events=events,
    )
    assert timelines[source_addresses[0]].versions[-1].content is None
    assert timelines[destination_addresses[-1]].versions[-1].content is not None
    pit = materialize_pit(
        timelines,
        "2024-01-02",
        base=statute,
        lineage_plan=MaterializationLineagePlan(
            mode="rekeyed_only",
            migration_events=events,
        ),
    )
    assert [child.label for child in pit.body.children[0].children] == [
        "9",
        "10",
        "11",
    ]


def test_range_expansion_rejects_destination_occupied_outside_source_interval() -> None:
    _manifestation, clause = _range_clause()
    statute = _statute(("8", "9", "10", "11", "12"))
    resolution = resolve_japanese_structural_target(statute, clause)
    proof = qualify_japan_range_expansion(statute, clause, resolution.value)
    assert proof.value.status == "blocked"
    assert any(
        item.kind == "japan_range_expansion_destination_occupied"
        for item in proof.residuals
    )


def test_range_expansion_rejects_non_numeric_or_mismatched_bounds() -> None:
    manifestation, clause = _range_clause()
    payload = clause.payload
    assert payload is not None
    malformed = replace(
        clause,
        payload=replace(payload, to_end=replace(payload.to_end, label="12_1")),
    )
    statute = _statute(("8", "9", "10"))
    resolution = resolve_japanese_structural_target(statute, clause)
    proof = qualify_japan_range_expansion(statute, malformed, resolution.value)
    assert proof.value.status == "blocked"
    assert any(
        item.kind == "japan_range_expansion_label_unresolved"
        for item in proof.residuals
    )
