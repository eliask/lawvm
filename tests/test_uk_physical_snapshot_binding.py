"""Production-path tests for UK physical timeline snapshot binding."""

import json
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.mutation_events import MutationEvent, MutationEventCoordinate
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline import compile_timelines, materialize_pit, materialize_pit_ex
from lawvm.core.timeline_invariants import check_all_timeline_invariants_typed
from lawvm.core.timeline_results import TimelineIssue
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_executor import UKReplayExecutor, replay_uk_ops
from lawvm.uk_legislation.replay_state import UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID
from lawvm.uk_legislation.text_selectors import US
from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.timeline_invariants_probe import (
    UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_RULE_ID,
    UK_TIMELINE_CROSS_SOURCE_INSERT_ACTION_FAMILY_RULE_ID,
    UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_RULE_ID,
    UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_RULE_ID,
    UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_KIND,
    UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_KIND,
    UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID,
    UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID,
    UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID,
    UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_KIND,
    UKTimelineCompleteParentSnapshotBinding,
    UKTimelineDefinitionParentSnapshotBinding,
    UKTimelineSchedulePartitionTextPatchBinding,
    UKTimelineAnonymousContainerSnapshotBinding,
    UKTimelineTableColumnSnapshotBinding,
    UKTimelineParentSnapshotLeafBinding,
    UKTimelineScheduleRootAliasBinding,
    UK_TIMELINE_SNAPSHOT_COMPOSITION_RULE_ID,
    _timeline_ops_with_physical_snapshots,
    probe_uk_timeline_invariants,
)
from lawvm.uk_legislation.witness_builders import _uk_temporal_events_from_ops

def _section(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=text,
        attrs={"eId": f"section-{label}"},
    )


def _source() -> OperationSource:
    return OperationSource(
        statute_id="ukpga/2020/1",
        title="Amending Act",
        effective="2020-01-01",
    )


def _insert(label: str) -> LegalOperation:
    return LegalOperation(
        op_id=f"insert-{label}",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", label),)),
        payload=_section(label, f"Inserted section {label}."),
        source=_source(),
        group_id="insert-group",
    )


def _wrapped_base() -> IRStatute:
    part = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(_section("1", "one"), _section("3", "three")),
    )
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
    )


def _flat_base() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(_section("1", "one"), _section("3", "three")),
        ),
    )


def _anonymous_wrapper_base() -> IRStatute:
    """Two anonymous carriers model the repeated UK ``p1group`` shape."""

    part = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(_section("1", "one"),),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(_section("3", "three"),),
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
    )


def test_production_insert_binds_snapshot_to_unique_physical_wrapper() -> None:
    """The real UK fold uses the mutation-site path, even without event output."""

    snapshots: list[LegalOperation] = []
    replayed = replay_uk_ops(
        _wrapped_base(),
        [_insert("2A")],
        lo_ops_out=snapshots,
    )

    assert replayed.body.children[0].children[1].label == "2A"
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    assert snapshot.target.path == (("part", "PART I"), ("section", "2A"))
    assert snapshot.action is StructuralAction.INSERT
    assert snapshot.witness_rule_id == UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID
    assert snapshot.payload is not None
    assert snapshot.payload.label == "2A"

    timelines = compile_timelines(
        _wrapped_base(),
        snapshots,
        base_date="2000-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            snapshots,
            target_statute="ukpga/2000/1",
        ),
    )
    physical_address = LegalAddress(
        path=(("part", "PART I"), ("section", "2A")),
    )
    assert physical_address in timelines
    materialized = materialize_pit(timelines, "2021-01-01", base=_wrapped_base())
    assert [child.label for child in materialized.body.children[0].children] == [
        "1",
        "2A",
        "3",
    ]


def test_production_insert_keeps_canonical_snapshot_for_flat_body() -> None:
    """A normal body-root insertion must not acquire a wrapper alias."""

    snapshots: list[LegalOperation] = []
    replay_uk_ops(_flat_base(), [_insert("2A")], lo_ops_out=snapshots)

    assert len(snapshots) == 1
    assert snapshots[0].target.path == (("section", "2A"),)
    assert snapshots[0].witness_rule_id is None


def test_production_top_level_schedule_insert_keeps_insert_action_for_timeline() -> None:
    """A new schedule snapshot must remain an INSERT at the timeline waist."""

    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                text="Schedule 1",
                attrs={"eId": "schedule-1"},
                children=(),
            ),
        ),
    )
    source = OperationSource(statute_id="ukpga/2001/1", effective="2001-01-01")
    operation = LegalOperation(
        op_id="insert-schedule-a1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "a1"),),
        ),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE A1",
            text="Schedule A1",
            attrs={"eId": "schedule-a1"},
            children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new"),),
        ),
        source=source,
        group_id="insert-schedule-a1",
    )
    snapshots: list[LegalOperation] = []

    replayed = replay_uk_ops(base, [operation], allow_oracle_alignment=False, lo_ops_out=snapshots)

    assert replayed.supplements[-1].label == "SCHEDULE A1"
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    assert snapshot.action is StructuralAction.INSERT
    assert snapshot.target == LegalAddress(
        root="supplements",
        path=(("schedule", "SCHEDULE A1"),),
    )

    timelines = compile_timelines(
        base,
        snapshots,
        base_date="2000-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            snapshots,
            target_statute=base.statute_id,
        ),
    )
    assert snapshot.target in timelines
    assert timelines[snapshot.target].versions[-1].content == snapshot.payload


def _schedule_parent_with_crossheadings(*paragraphs: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE A1",
        children=tuple(
            IRNode(
                kind=IRNodeKind.CROSSHEADING,
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label=label),),
            )
            for label in paragraphs
        ),
    )


def _schedule_parent_insert_and_child_replace(
    *,
    duplicate_child: bool = False,
) -> tuple[IRStatute, tuple[LegalOperation, LegalOperation]]:
    parent_source = OperationSource(
        statute_id="ukpga/2021/11",
        effective="2021-06-29",
    )
    child_source = OperationSource(
        statute_id="ukpga/2026/20",
        effective="2022-04-06",
    )
    parent = LegalOperation(
        op_id="insert-schedule-a1-parent",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE A1"),),
        ),
        payload=_schedule_parent_with_crossheadings(
            "4",
            "4" if duplicate_child else "5",
        ),
        source=parent_source,
        group_id="schedule-a1-parent",
    )
    child = LegalOperation(
        op_id="replace-schedule-a1-paragraph-4",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE A1"), ("paragraph", "4")),
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            text="replacement paragraph",
        ),
        source=child_source,
        group_id="schedule-a1-child",
    )
    return (
        IRStatute(
            statute_id="ukpga/2020/17",
            title="Test Act",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        ),
        (parent, child),
    )


def test_timeline_binds_child_replace_through_anonymous_active_parent() -> None:
    """A uniquely named child remains addressable below an inserted carrier tree."""

    base, operations = _schedule_parent_insert_and_child_replace()
    issues: list[TimelineIssue] = []
    timelines = compile_timelines(
        base,
        list(operations),
        base_date="2020-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            operations,
            target_statute=base.statute_id,
        ),
        issue_sink=issues,
    )

    address = operations[1].target
    assert address in timelines
    assert timelines[address].versions[-1].content == operations[1].payload
    assert any(
        issue.kind == "target_bound_from_active_ancestor"
        and issue.address == address
        and not issue.blocking
        for issue in issues
    )
    assert not any(
        issue.kind == "missing_replace_target" and issue.address == address
        for issue in issues
    )


def test_timeline_keeps_ambiguous_anonymous_parent_child_unresolved() -> None:
    """Duplicate transparent carriers never select a first matching child."""

    base, operations = _schedule_parent_insert_and_child_replace(
        duplicate_child=True,
    )
    issues: list[TimelineIssue] = []
    timelines = compile_timelines(
        base,
        list(operations),
        base_date="2020-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            operations,
            target_statute=base.statute_id,
        ),
        issue_sink=issues,
    )

    address = operations[1].target
    assert address not in timelines
    assert any(
        issue.kind == "missing_replace_target" and issue.address == address
        for issue in issues
    )
    assert not any(
        issue.kind == "target_bound_from_active_ancestor" and issue.address == address
        for issue in issues
    )


_UK_FARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


@pytest.mark.skipif(not _UK_FARCHIVE.exists(), reason="UK farchive is not available")
def test_real_ukpga_2020_17_top_level_schedule_inserts_have_timeline_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The A1 and 17A inserts from CTS Act 2021 stay visible to timelines."""

    from farchive import Farchive

    statute_id = "ukpga/2020/17"
    with Farchive(_UK_FARCHIVE, readonly=True) as archive:
        enacted_url = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"
        enacted_payload = archive.get(enacted_url)
        if enacted_payload is None:
            pytest.fail(f"missing enacted archive payload: {enacted_url}")
        base = parse_uk_statute_ir_bytes(
            enacted_payload,
            statute_id=statute_id,
            version_label="enacted",
            source_path=enacted_url,
        )
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            statute_id,
            archive=archive,
            allow_metadata_backfill=False,
            allow_metadata_only_effects=False,
            authority_mode="source_text_only",
        )
        snapshots: list[LegalOperation] = []
        replayed = replay_uk_ops(
            base,
            ops,
            allow_oracle_alignment=False,
            lo_ops_out=snapshots,
        )
        complete_bindings: list[UKTimelineCompleteParentSnapshotBinding] = []
        anonymous_bindings: list[UKTimelineAnonymousContainerSnapshotBinding] = []
        table_column_bindings: list[UKTimelineTableColumnSnapshotBinding] = []
        projected = _timeline_ops_with_physical_snapshots(
            ops,
            snapshots,
            complete_parent_snapshot_bindings_out=complete_bindings,
            anonymous_container_snapshot_bindings_out=anonymous_bindings,
            table_column_snapshot_bindings_out=table_column_bindings,
        )
        timeline_issues: list[TimelineIssue] = []
        timelines = compile_timelines(
            base,
            projected,
            base_date="2020-01-01",
            temporal_events=_uk_temporal_events_from_ops(
                projected,
                target_statute=statute_id,
            ),
            issue_sink=timeline_issues,
        )

    for label in ("SCHEDULE A1", "SCHEDULE 17A"):
        address = LegalAddress(
            root="supplements",
            path=(("schedule", label),),
        )
        assert address in timelines
        assert any(
            version.effective == "2021-06-29"
            and version.content is not None
            and version.content.label == label
            for version in timelines[address].versions
        )

    paragraph_1a = LegalAddress(
        root="supplements",
        path=(("schedule", "SCHEDULE 20"), ("paragraph", "1A")),
    )
    assert paragraph_1a in timelines
    assert any(
        version.effective == "2022-04-06"
        and version.content is not None
        and version.content.label == "1A"
        for version in timelines[paragraph_1a].versions
    )

    # The enacted Schedule 13 is seeded at the legacy rootless timeline waist,
    # while the replay snapshot is explicitly supplements-rooted.  The core
    # alias seam must bind that exact rooted replacement without broadening to
    # another schedule or dropping the new PART children.
    schedule_13_part_1 = LegalAddress(
        path=(("schedule", "SCHEDULE 13"), ("part", "PART 1")),
    )
    schedule_13_part_2 = LegalAddress(
        path=(("schedule", "SCHEDULE 13"), ("part", "PART 2")),
    )
    for address in (schedule_13_part_1, schedule_13_part_2):
        assert address in timelines
        assert any(
            version.source is not None
            and version.source.statute_id == "ukpga/2021/11"
            and version.content is not None
            and version.content.label == address.path[-1][1]
            for version in timelines[address].versions
        )
    schedule_13_bindings = [
        binding
        for binding in complete_bindings
        if binding.logical_target.root == "supplements"
        and binding.logical_target.path == (("schedule", "13"),)
    ]
    assert len(schedule_13_bindings) == 1
    assert {
        1775,
        1787,
        1840,
        1841,
        1927,
        1960,
        2053,
        2055,
        2211,
        2219,
        2236,
        2239,
    } <= {binding.operation_sequence for binding in anonymous_bindings}
    column_122_bindings = [
        binding
        for binding in table_column_bindings
        if binding.operation_sequence == 2084
    ]
    assert len(column_122_bindings) == 1
    assert column_122_bindings[0].rule_id == (
        UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID
    )
    assert column_122_bindings[0].inserted_row_count == 6
    assert column_122_bindings[0].adjusted_span_row_count == 1
    assert all(
        binding.rule_id == UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID
        for binding in anonymous_bindings
    )
    schedule_13_projection = next(
        operation
        for operation in projected
        if operation.target == schedule_13_bindings[0].physical_target
    )
    assert schedule_13_projection.payload is not None
    assert schedule_13_projection.snapshot_ownership == "complete_subtree"
    assert "lawvm_payload_completeness_kind" not in schedule_13_projection.payload.attrs
    assert "lawvm_tail_policy" not in schedule_13_projection.payload.attrs
    assert sum(
        issue.kind == "schedule_root_presentation_alias_bound"
        for issue in timeline_issues
    ) >= 1
    assert not any(
        issue.kind == "missing_replace_target"
        and issue.address is not None
        and issue.address.path[:1] == (("schedule", "SCHEDULE 13"),)
        for issue in timeline_issues
    )
    section_122 = LegalAddress(
        path=(
            ("part", "PART 7"),
            ("chapter", "CHAPTER 1"),
            ("section", "122"),
        ),
    )
    assert section_122 in timelines
    assert any(
        version.source is not None
        and version.source.statute_id == "ukpga/2022/32"
        and version.content is not None
        and version.content.label == "122"
        for version in timelines[section_122].versions
    )
    adjudications: list[CompileAdjudication] = []
    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")
    probe_uk_timeline_invariants(
        base,
        ops,
        adjudications_out=adjudications,
        source_statute=statute_id,
        pit_date="2026-08-10",
        materialized_ir=replayed,
        replay_snapshots=snapshots,
    )
    assert any(
        adjudication.kind == UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_KIND
        and adjudication.detail["operation_sequence"] == 2084
        and adjudication.detail["rule_id"]
        == UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID
        for adjudication in adjudications
    )

    schedule_a1_paragraph_4 = LegalAddress(
        root="supplements",
        path=(("schedule", "SCHEDULE A1"), ("paragraph", "4")),
    )
    assert schedule_a1_paragraph_4 in timelines
    assert any(
        version.source is not None
        and version.source.statute_id == "ukpga/2026/20"
        and version.content is not None
        and version.content.label == "4"
        for version in timelines[schedule_a1_paragraph_4].versions
    )
    assert any(
        issue.kind == "target_bound_from_active_ancestor"
        and issue.address == schedule_a1_paragraph_4
        and not issue.blocking
        for issue in timeline_issues
    )
    assert not any(
        issue.kind == "missing_replace_target"
        and issue.address == schedule_a1_paragraph_4
        for issue in timeline_issues
    )


def test_production_snapshot_resolves_unique_leaf_through_repeated_anonymous_wrappers() -> None:
    """Repeated carriers do not force a broad Part snapshot when the leaf is unique."""

    part = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(
            IRNode(kind=IRNodeKind.P1GROUP, children=(_section("1", "one"),)),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(_section("2A", "old"),),
            ),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
    )
    operation = LegalOperation(
        op_id="replace-2A",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "2A"),)),
        payload=_section("2A", "new"),
        source=_source(),
        group_id="replace-group",
    )
    snapshots: list[LegalOperation] = []
    replayed = replay_uk_ops(
        base,
        [operation],
        allow_oracle_alignment=False,
        lo_ops_out=snapshots,
    )

    assert len(snapshots) == 1
    snapshot = snapshots[0]
    assert snapshot.target.path == (
        ("part", "PART I"),
        ("section", "2A"),
    )
    assert snapshot.action is StructuralAction.REPLACE
    assert snapshot.witness_rule_id == UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID
    assert replayed.body.children[0].children[1].children[0].text == "new"

    violations = probe_uk_timeline_invariants(
        base,
        (operation,),
        pit_date="2021-01-01",
        materialized_ir=replayed,
        replay_snapshots=snapshots,
    )
    assert not {
        violation.kind
        for violation in violations
        if violation.kind
        in {"ir_without_timeline", "timeline_without_ir", "content_mismatch"}
    }


def test_schedule_root_alias_binds_exact_leaf_snapshot() -> None:
    """Numeric source roots bind only to the typed prefixed schedule root."""

    source = OperationSource(
        statute_id="ukpga/2020/1",
        effective="2020-01-01",
    )
    operation = LegalOperation(
        op_id="logical-schedule-leaf",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "22"), ("paragraph", "87a")),
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="87A",
            text="updated paragraph",
            attrs={"eId": "schedule-22-paragraph-87A"},
        ),
        source=source,
        group_id="schedule-alias-effect",
    )
    snapshot = LegalOperation(
        op_id="snapshot_logical-schedule-leaf",
        sequence=operation.sequence,
        action=operation.action,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE 22"), ("paragraph", "87A")),
        ),
        payload=operation.payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id="uk_replay_physical_snapshot_path_bound",
    )
    aliases: list[UKTimelineScheduleRootAliasBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        schedule_root_alias_bindings_out=aliases,
    )

    assert projected == [snapshot]
    assert len(aliases) == 1
    assert aliases[0].logical_target == operation.target
    assert aliases[0].physical_target == snapshot.target
    assert aliases[0].logical_schedule_label == "22"
    assert aliases[0].physical_schedule_label == "SCHEDULE 22"


def test_schedule_root_alias_rejects_different_schedule() -> None:
    """A numeric root alias cannot select a different schedule sibling."""

    source = OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01")
    operation = LegalOperation(
        op_id="logical-schedule-leaf-negative",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "22"), ("paragraph", "87a")),
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="87A"),
        source=source,
        group_id="schedule-alias-negative",
    )
    snapshot = LegalOperation(
        op_id="snapshot_logical-schedule-leaf-negative",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "23"), ("paragraph", "87A")),
        ),
        payload=operation.payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id="uk_replay_physical_snapshot_path_bound",
    )
    aliases: list[UKTimelineScheduleRootAliasBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        schedule_root_alias_bindings_out=aliases,
    )

    assert projected == [operation]
    assert aliases == []


def test_complete_schedule_parent_snapshot_owns_older_direct_children() -> None:
    """A proven whole-schedule replacement marks omitted legacy children complete."""

    base_schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 13",
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old direct one"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="2", text="old direct two"),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/2020/17",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(base_schedule,),
    )
    source = OperationSource(statute_id="ukpga/2021/11", effective="2021-04-30")
    payload = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 13",
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="PART 1",
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new one"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="replace-schedule-13",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "13"),),
        ),
        payload=payload,
        source=source,
        group_id="schedule-13-replacement",
    )
    snapshot = LegalOperation(
        op_id="snapshot_replace-schedule-13",
        sequence=operation.sequence,
        action=operation.action,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE 13"),),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineCompleteParentSnapshotBinding] = []
    aliases: list[UKTimelineScheduleRootAliasBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        complete_parent_snapshot_bindings_out=bindings,
        schedule_root_alias_bindings_out=aliases,
    )

    assert len(bindings) == 1
    assert bindings[0].rule_id == UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_RULE_ID
    assert len(aliases) == 1
    assert projected[0].payload is not None
    assert projected[0].snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in projected[0].payload.attrs
    assert "lawvm_payload_completeness_kind" not in projected[0].payload.attrs
    assert operation.payload is not None
    assert operation.snapshot_ownership == "unresolved"
    assert "lawvm_payload_completeness_kind" not in operation.payload.attrs
    assert snapshot.payload is not None
    assert snapshot.snapshot_ownership == "unresolved"
    assert "lawvm_payload_completeness_kind" not in snapshot.payload.attrs

    timelines = compile_timelines(
        base,
        projected,
        base_date="2020-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            projected,
            target_statute=base.statute_id,
        ),
    )
    assert any(
        version.snapshot_ownership == "complete_subtree"
        and version.source is not None
        and version.source.statute_id == source.statute_id
        for timeline in timelines.values()
        for version in timeline.versions
    )
    materialized = materialize_pit_ex(timelines, "2022-01-01", base=base).statute
    typed = check_all_timeline_invariants_typed(
        materialized,
        timelines,
        "2022-01-01",
    )
    assert not any(
        violation.kind == "timeline_without_ir"
        and violation.address_path.removeprefix("@supplements ").startswith(
            "schedule:SCHEDULE 13/"
        )
        and violation.address_path.count("/") == 1
        for violation in typed
    )


def test_complete_schedule_parent_snapshot_requires_exact_payload() -> None:
    """A changed replay payload cannot self-declare a complete parent."""

    source = OperationSource(statute_id="ukpga/2021/11", effective="2021-04-30")
    operation = LegalOperation(
        op_id="replace-schedule-13-negative",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(root="supplements", path=(("schedule", "13"),)),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE 13",
            children=(IRNode(kind=IRNodeKind.PART, label="PART 1"),),
        ),
        source=source,
        group_id="schedule-13-negative",
    )
    snapshot = LegalOperation(
        op_id="snapshot_replace-schedule-13-negative",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE 13"),),
        ),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE 13",
            children=(IRNode(kind=IRNodeKind.PART, label="PART 2"),),
        ),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineCompleteParentSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        complete_parent_snapshot_bindings_out=bindings,
    )

    assert bindings == []
    assert projected == [snapshot]
    assert projected[0].payload is not None
    assert projected[0].snapshot_ownership == "unresolved"
    assert "lawvm_payload_completeness_kind" not in projected[0].payload.attrs


def test_definition_child_delete_marks_same_date_parent_snapshot_complete(monkeypatch) -> None:
    """A typed definition-child repeal owns one absent child in its parent snapshot."""

    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")

    source = OperationSource(statute_id="ukpga/2026/2", effective="2026-05-11")
    operation = LegalOperation(
        op_id="definition-child-delete",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("section", "46"), ("subsection", "2")),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_relevant failure\x1fc",
            ),
        ),
        source=source,
        group_id="definition-child-effect",
        provenance_tags=(
            "text_rewrite_rule:uk_effect_definition_child_repeal_text_patch",
        ),
    )
    payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={
            "source_definition_list_class": "Definition",
            "source_definition_list_rule_id": "uk_definition_unordered_list_source_marker",
        },
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                text="relevant failure means—",
                attrs={"definition_term": "relevant failure"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="a",
                        text="a first child",
                        attrs={
                            "definition_term": "relevant failure",
                            "definition_child_label": "a",
                        },
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="b",
                        text="b second child",
                        attrs={
                            "definition_term": "relevant failure",
                            "definition_child_label": "b",
                        },
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_definition-child-delete",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("part", "PART 3"),
                ("chapter", "CHAPTER 4"),
                ("section", "46"),
                ("subsection", "2"),
            ),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineDefinitionParentSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        definition_parent_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert bindings[0].rule_id == UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_RULE_ID
    assert bindings[0].definition_term == "relevant failure"
    assert bindings[0].definition_child_label == "c"
    assert projected[0].payload is not None
    assert projected[0].snapshot_ownership == "complete_subtree"
    assert "lawvm_payload_completeness_kind" not in projected[0].payload.attrs
    assert "lawvm_tail_policy" not in projected[0].payload.attrs
    assert operation.payload is None
    assert snapshot.payload is payload
    assert snapshot.snapshot_ownership == "unresolved"

    import lawvm.uk_legislation.timeline_invariants_probe as probe_module

    monkeypatch.setattr(
        probe_module,
        "compile_timelines",
        lambda *_args, **_kwargs: {},
    )
    monkeypatch.setattr(
        probe_module,
        "check_all_timeline_invariants_typed",
        lambda *_args, **_kwargs: [],
    )
    adjudications: list[CompileAdjudication] = []
    probe_uk_timeline_invariants(
        IRStatute(
            statute_id="ukpga/2026/2",
            title="",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
            supplements=(),
        ),
        (operation,),
        pit_date="2026-05-11",
        materialized_ir=IRStatute(
            statute_id="ukpga/2026/2",
            title="",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
            supplements=(),
        ),
        replay_snapshots=(snapshot,),
        adjudications_out=adjudications,
        source_statute="ukpga/2026/2",
    )
    rows = [
        row
        for row in adjudications
        if row.kind == UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_KIND
    ]
    assert len(rows) == 1
    assert rows[0].detail["reason_code"] == "definition_parent_snapshot_bound"
    assert rows[0].detail["selector_family"] == "definition_child_delete"


def test_definition_child_parent_snapshot_requires_typed_absence_witness() -> None:
    """A still-present child or missing Definition marker stays unresolved."""

    source = OperationSource(statute_id="ukpga/2026/2", effective="2026-05-11")
    operation = LegalOperation(
        op_id="definition-child-delete-negative",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "46"), ("subsection", "2"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text="TEXT_DEFINITION_CHILD_PARAGRAPH_relevant failure\x1fc",
            ),
        ),
        source=source,
        group_id="definition-child-negative",
        provenance_tags=(
            "text_rewrite_rule:uk_effect_definition_child_repeal_text_patch",
        ),
    )
    payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={"source_definition_list_class": "Definition"},
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                text="relevant failure means—",
                attrs={"definition_term": "relevant failure"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="c",
                        text="c still present",
                        attrs={
                            "definition_term": "relevant failure",
                            "definition_child_label": "c",
                        },
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_definition-child-delete-negative",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("part", "PART 3"),
                ("chapter", "CHAPTER 4"),
                ("section", "46"),
                ("subsection", "2"),
            ),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineDefinitionParentSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        definition_parent_snapshot_bindings_out=bindings,
    )

    assert bindings == []
    assert projected == [snapshot]
    assert projected[0].payload is payload
    assert projected[0].snapshot_ownership == "unresolved"
    assert "lawvm_payload_completeness_kind" not in projected[0].payload.attrs


@pytest.mark.parametrize(
    ("selector", "rule_id", "patch_kind", "replacement", "family"),
    (
        (
            "TEXT_IN_DEFINITION_CHILD_TAIL"
            + US
            + "extended sentence"
            + US
            + "paragraph"
            + US
            + "a"
            + US
            + "AFTER"
            + US
            + "Scotland"
            + US
            + "TO_END",
            "uk_effect_definition_child_tail_after_anchor_to_end_text_patch",
            TextPatchKindEnum.REPLACE,
            "rewritten tail",
            "definition_child_tail",
        ),
        (
            "TEXT_AFTER_DEFINITION_sentencing guidelines",
            "uk_effect_after_definition_text_insertion_patch",
            TextPatchKindEnum.APPEND,
            "new definition text",
            "definition_anchor_insert",
        ),
    ),
)
def test_definition_list_rewrite_parent_snapshot_marks_complete(
    selector: str,
    rule_id: str,
    patch_kind: TextPatchKindEnum,
    replacement: str,
    family: str,
) -> None:
    """Typed Definition-tail and anchor rewrites own complete parent snapshots."""

    source = OperationSource(statute_id="ukpga/2020/17", effective="2020-12-31")
    operation = LegalOperation(
        op_id=f"definition-parent-{family}",
        sequence=3,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("section", "273"), ("subsection", "12")),
        ),
        text_patch=TextPatchSpec(
            kind=patch_kind,
            selector=TextSelector(match_text=selector),
            replacement=replacement,
        ),
        source=source,
        group_id=f"definition-parent-{family}-group",
        provenance_tags=(f"text_rewrite_rule:{rule_id}",),
    )
    payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="12",
        attrs={
            "source_definition_list_class": "Definition",
            "source_definition_list_rule_id": "uk_definition_unordered_list_source_marker",
        },
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                text="extended sentence means—",
                attrs={"definition_term": "extended sentence"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="a",
                        text="a child",
                        attrs={
                            "definition_term": "extended sentence",
                            "definition_child_label": "a",
                        },
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id=f"uk_snapshot_{operation.op_id}",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("part", "PART 10"),
                ("chapter", "CHAPTER 3"),
                ("section", "273"),
                ("subsection", "12"),
            ),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineDefinitionParentSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        definition_parent_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert bindings[0].selector_family == family
    assert bindings[0].definition_term == (
        "extended sentence" if family == "definition_child_tail" else "sentencing guidelines"
    )
    assert projected[0].payload is not None
    assert projected[0].snapshot_ownership == "complete_subtree"
    assert "lawvm_payload_completeness_kind" not in projected[0].payload.attrs
    assert "lawvm_tail_policy" not in projected[0].payload.attrs


def _anonymous_container_fixture(
    *, duplicate_payload: bool = False, target_label: str = "1"
) -> tuple[LegalOperation, LegalOperation]:
    source = OperationSource(statute_id="ukpga/2021/11", effective="2021-04-30")
    inserted_row = IRNode(
        kind=IRNodeKind.ROW,
        children=(
            IRNode(kind=IRNodeKind.CELL, text="new entry"),
            IRNode(kind=IRNodeKind.CELL, text="new value"),
        ),
    )
    rows = (inserted_row, inserted_row) if duplicate_payload else (inserted_row,)
    container = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="CHAPTER 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                children=(IRNode(kind=IRNodeKind.TABLE, children=rows),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="insert-anonymous-row",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", target_label), ("subsection", "1")),
        ),
        payload=inserted_row,
        source=source,
        group_id="anonymous-row-group",
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_part_PART_I_insert-anonymous-row",
        sequence=operation.sequence,
        action=operation.action,
        target=LegalAddress(path=(("part", "PART I"),)),
        payload=container,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    return operation, snapshot


def test_anonymous_payload_binds_unique_named_container_snapshot() -> None:
    """Exact unlabelled rows may refresh their unique physical container only."""

    operation, snapshot = _anonymous_container_fixture()
    bindings: list[UKTimelineAnonymousContainerSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        anonymous_container_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert bindings[0].rule_id == UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID
    assert projected[0].target == LegalAddress(
        path=(
            ("part", "PART I"),
            ("chapter", "CHAPTER 1"),
            ("section", "1"),
            ("subsection", "1"),
        ),
    )
    assert snapshot.payload is not None
    assert projected[0].payload is snapshot.payload.children[0].children[0].children[0]
    assert projected[0].action is StructuralAction.INSERT
    assert operation.payload is not None
    assert operation.payload.label is None


def test_anonymous_payload_rejects_duplicate_or_wrong_target_witness() -> None:
    """Duplicate rows and an absent source target never select by position."""

    duplicate_operation, duplicate_snapshot = _anonymous_container_fixture(
        duplicate_payload=True,
    )
    duplicate_bindings: list[UKTimelineAnonymousContainerSnapshotBinding] = []
    assert _timeline_ops_with_physical_snapshots(
        (duplicate_operation,),
        (duplicate_snapshot,),
        anonymous_container_snapshot_bindings_out=duplicate_bindings,
    ) == [duplicate_operation]
    assert duplicate_bindings == []

    wrong_operation, wrong_snapshot = _anonymous_container_fixture(target_label="2")
    wrong_bindings: list[UKTimelineAnonymousContainerSnapshotBinding] = []
    assert _timeline_ops_with_physical_snapshots(
        (wrong_operation,),
        (wrong_snapshot,),
        anonymous_container_snapshot_bindings_out=wrong_bindings,
    ) == [wrong_operation]
    assert wrong_bindings == []


def test_anonymous_table_payload_binds_only_when_each_row_is_unique() -> None:
    """A rebuilt table wrapper may bind through exact unique source rows."""

    source = OperationSource(statute_id="ukpga/2022/32", effective="2022-04-28")
    row_one = IRNode(kind=IRNodeKind.ROW, children=(IRNode(kind=IRNodeKind.CELL, text="A"),))
    row_two = IRNode(kind=IRNodeKind.ROW, children=(IRNode(kind=IRNodeKind.CELL, text="B"),))
    payload = IRNode(kind=IRNodeKind.TABLE, children=(row_one, row_two))
    container = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="3",
        children=(IRNode(kind=IRNodeKind.TABLE, children=(row_one, row_two)),),
    )
    operation = LegalOperation(
        op_id="insert-table-rows",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("section", "190"), ("subsection", "3")),
        ),
        payload=payload,
        source=source,
        group_id="table-row-group",
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_subsection-3_insert-table-rows",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("part", "PART 9"), ("chapter", "CHAPTER 1"), ("section", "190")),
        ),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="190",
            children=(container,),
        ),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineAnonymousContainerSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        anonymous_container_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert projected[0].target == LegalAddress(
        path=(
            ("part", "PART 9"),
            ("chapter", "CHAPTER 1"),
            ("section", "190"),
            ("subsection", "3"),
        ),
    )


def test_table_column_payload_binds_through_typed_geometry_witness() -> None:
    """A one-column source insert binds only after post-replay cell alignment."""

    selector = {
        "rule_id": "uk_effect_table_column_insert",
        "selector_mode": "between_columns",
        "after_column_index": 2,
        "before_column_index": 3,
        "source_payload_mode": "single_column_table",
        "payload_row_count": 2,
        "allow_implicit_subsection_one_table": True,
    }
    source = OperationSource(statute_id="ukpga/2022/32", effective="2022-06-28")
    payload = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.HEADER_CELL, text="inserted"),),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text="B"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="insert-column",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "122"),)),
        payload=payload,
        source=source,
        group_id="column-group",
        provenance_tags=(f"table_column_insert_selector:{json.dumps(selector)}",),
        witness_rule_id="uk_effect_table_column_insert",
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="122",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.TABLE,
                        children=(
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.HEADER_CELL,
                                        text="Amount of fine",
                                        attrs={"colspan": "3"},
                                    ),
                                ),
                            ),
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="old"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="old-2"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="inserted"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="after"),
                                ),
                            ),
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(kind=IRNodeKind.CELL, text="A"),
                                    IRNode(kind=IRNodeKind.CELL, text="A-2"),
                                    IRNode(kind=IRNodeKind.CELL, text="B"),
                                    IRNode(kind=IRNodeKind.CELL, text="C"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_part_I_insert-column",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("part", "PART I"),)),
        payload=IRNode(
            kind=IRNodeKind.PART,
            label="PART I",
            children=(section,),
        ),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineTableColumnSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        table_column_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert bindings[0].rule_id == UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID
    assert bindings[0].inserted_row_count == 2
    assert bindings[0].adjusted_span_row_count == 1
    assert projected[0].target == LegalAddress(
        path=(("part", "PART I"), ("section", "122")),
    )
    assert projected[0].payload is section


def test_table_column_snapshot_binding_preserves_supplement_schedule_scope() -> None:
    """The production projection carries the schedule path into physical_target."""

    selector = {
        "rule_id": "uk_effect_table_column_insert",
        "selector_mode": "between_columns",
        "after_column_index": 2,
        "before_column_index": 3,
        "source_payload_mode": "single_column_table",
        "payload_row_count": 2,
        "allow_implicit_subsection_one_table": True,
    }
    source = OperationSource(statute_id="ukpga/2022/32", effective="2022-06-28")
    payload = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.HEADER_CELL, text="inserted"),),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text="B"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="insert-supplement-column",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("section", "122"),),
        ),
        payload=payload,
        source=source,
        group_id="supplement-column-group",
        provenance_tags=(f"table_column_insert_selector:{json.dumps(selector)}",),
        witness_rule_id="uk_effect_table_column_insert",
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="122",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.TABLE,
                        children=(
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.HEADER_CELL,
                                        text="Amount of fine",
                                        attrs={"colspan": "3"},
                                    ),
                                ),
                            ),
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="old"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="old-2"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="inserted"),
                                    IRNode(kind=IRNodeKind.HEADER_CELL, text="after"),
                                ),
                            ),
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(kind=IRNodeKind.CELL, text="A"),
                                    IRNode(kind=IRNodeKind.CELL, text="A-2"),
                                    IRNode(kind=IRNodeKind.CELL, text="B"),
                                    IRNode(kind=IRNodeKind.CELL, text="C"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_schedule_1_insert-supplement-column",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "SCHEDULE 1"),),
        ),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE 1",
            children=(section,),
        ),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineTableColumnSnapshotBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        table_column_snapshot_bindings_out=bindings,
    )

    assert len(bindings) == 1
    assert bindings[0].physical_target == LegalAddress(
        root="supplements",
        path=(
            ("schedule", "SCHEDULE 1"),
            ("section", "122"),
        ),
    )


def test_table_column_payload_rejects_mismatched_post_replay_cell() -> None:
    """A typed selector cannot widen to a merely similar physical table."""

    selector = {
        "rule_id": "uk_effect_table_column_insert",
        "selector_mode": "between_columns",
        "after_column_index": 2,
        "before_column_index": 3,
        "source_payload_mode": "single_column_table",
        "payload_row_count": 1,
        "allow_implicit_subsection_one_table": True,
    }
    source = OperationSource(statute_id="ukpga/2022/32", effective="2022-06-28")
    payload = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text="expected"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="insert-column-mismatch",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "122"),)),
        payload=payload,
        source=source,
        group_id="column-mismatch-group",
        provenance_tags=(f"table_column_insert_selector:{json.dumps(selector)}",),
        witness_rule_id="uk_effect_table_column_insert",
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="122",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.TABLE,
                        children=(
                            IRNode(
                                kind=IRNodeKind.ROW,
                                children=(
                                    IRNode(kind=IRNodeKind.CELL, text="wrong"),
                                    IRNode(kind=IRNodeKind.CELL, text="after"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_part_I_insert-column-mismatch",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("part", "PART I"),)),
        payload=IRNode(kind=IRNodeKind.PART, label="PART I", children=(section,)),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineTableColumnSnapshotBinding] = []

    assert _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        table_column_snapshot_bindings_out=bindings,
    ) == [operation]
    assert bindings == []


def test_production_snapshot_preserves_duplicate_section_ordinal() -> None:
    """A physical timeline snapshot must retain the selected duplicate leaf."""

    part = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(_section("1", "first"), _section("1", "second")),
    )
    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
    )
    operation = LegalOperation(
        op_id="replace-duplicate-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        ),
        payload=_section("1", "changed"),
        source=_source(),
        group_id="replace-duplicate-group",
    )
    snapshots: list[LegalOperation] = []

    replayed = replay_uk_ops(
        base,
        [operation],
        allow_oracle_alignment=False,
        lo_ops_out=snapshots,
    )

    assert replayed.body.children[0].children[0].text == "first"
    assert replayed.body.children[0].children[1].text == "changed"
    assert len(snapshots) == 1
    assert snapshots[0].target == LegalAddress(
        path=(("part", "PART I"), ("section", "1")),
        ordinals=((1, 2),),
    )
    assert snapshots[0].payload is not None
    assert snapshots[0].payload.text == "changed"

    timelines = compile_timelines(
        base,
        snapshots,
        base_date="2000-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            snapshots,
            target_statute="ukpga/2000/1",
        ),
    )
    materialized = materialize_pit_ex(timelines, "2021-01-01", base=base)
    assert [
        child.text for child in materialized.statute.body.children[0].children
    ] == ["first", "changed"]
    assert materialized.materialization_status == "degraded_timeline_issues"
    assert materialized.account.blocking_rule_ids == (
        "timeline.duplicate_base_address_descendant_overlay",
        "timeline.duplicate_same_label_child_carried_continuity",
    )
    assert tuple(issue.kind for issue in materialized.issues) == (
        "duplicate_base_address_descendant_overlay",
        "duplicate_same_label_child_carried_continuity",
    )


def test_production_snapshot_preserves_duplicate_body_section_ordinal() -> None:
    """An unwrapped duplicate leaf keeps its ordinal in the top snapshot."""

    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(_section("1", "first"), _section("1", "second")),
        ),
    )
    operation = LegalOperation(
        op_id="replace-body-duplicate-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),), ordinals=((0, 2),)),
        payload=_section("1", "changed"),
        source=_source(),
        group_id="replace-body-duplicate-group",
    )
    snapshots: list[LegalOperation] = []

    replayed = replay_uk_ops(
        base,
        [operation],
        allow_oracle_alignment=False,
        lo_ops_out=snapshots,
    )

    assert replayed.body.children[0].text == "first"
    assert replayed.body.children[1].text == "changed"
    assert len(snapshots) == 1
    assert snapshots[0].target == operation.target
    assert snapshots[0].payload is not None
    assert snapshots[0].payload.text == "changed"

    timelines = compile_timelines(
        base,
        snapshots,
        base_date="2000-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            snapshots,
            target_statute="ukpga/2000/1",
        ),
    )
    materialized = materialize_pit_ex(timelines, "2021-01-01", base=base)
    assert [child.text for child in materialized.statute.body.children] == [
        "first",
        "changed",
    ]
    assert materialized.materialization_status == "degraded_timeline_issues"


def test_whole_act_text_patch_preserves_duplicate_rooted_snapshot_targets() -> None:
    """Whole-Act fan-out must not collapse duplicate body/schedule snapshots."""

    phrase = "local education authority"
    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Duplicate whole-Act roots",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _section("1", "body unaffected"),
                _section("1", f"body {phrase} target"),
            ),
        ),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                text="schedule unaffected",
            ),
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                text=f"schedule {phrase} target",
            ),
        ),
    )
    operation = LegalOperation(
        op_id="whole-act-duplicate-root-patch",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=phrase),
            replacement="local authority",
        ),
        witness_rule_id=(
            "uk_effect_simple_whole_act_all_occurrences_substitution_text_patch"
        ),
        source=_source(),
        group_id="whole-act-duplicate-root-patch",
    )
    snapshots: list[LegalOperation] = []
    mutation_events: list[MutationEvent] = []

    replayed = replay_uk_ops(
        base,
        [operation],
        allow_oracle_alignment=False,
        lo_ops_out=snapshots,
        mutation_events_out=mutation_events,
    )

    assert replayed.body.children[0].text == "body unaffected"
    assert replayed.body.children[1].text == "body local authority target"
    assert replayed.supplements[0].text == "schedule unaffected"
    assert replayed.supplements[1].text == "schedule local authority target"
    assert {snapshot.target for snapshot in snapshots} == {
        LegalAddress(path=(("section", "1"),), ordinals=((0, 2),)),
        LegalAddress(
            path=(("schedule", "1"),),
            ordinals=((0, 2),),
            root="supplements",
        ),
    }
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.replaced_paths == (
        (("lawvm_root", "body"), ("section", "1")),
        (("lawvm_root", "supplements"), ("schedule", "1")),
    )
    assert tuple(
        (coordinate.root, coordinate.path, coordinate.ordinals)
        for coordinate in event.replaced_coordinates
    ) == (
        (None, (("section", "1"),), ((0, 2),)),
        ("supplements", (("schedule", "1"),), ((0, 2),)),
    )

    timelines = compile_timelines(
        base,
        snapshots,
        base_date="2000-01-01",
        temporal_events=_uk_temporal_events_from_ops(
            snapshots,
            target_statute=base.statute_id,
        ),
    )
    materialized = materialize_pit_ex(timelines, "2021-01-01", base=base)
    assert materialized.statute.body.children[1].text == "body local authority target"
    assert materialized.statute.supplements[1].text == "schedule local authority target"
    assert materialized.materialization_status == "degraded_timeline_issues"


def test_ambiguous_physical_roots_do_not_choose_by_iteration_order() -> None:
    """The projection helper leaves an unresolved canonical target untouched."""

    snapshots: list[LegalOperation] = []
    executor = UKReplayExecutor(_wrapped_base(), lo_ops_out=snapshots)
    op = _insert("2A")
    executor._current_mutation_op = op
    executor._uk_snapshot_physical_paths = [
        (("part", "PART I"), ("section", "2A")),
        (("part", "PART II"), ("section", "2A")),
    ]

    executor._emit_top_section_snapshot(op)

    assert snapshots == []


def test_whole_act_mutation_coordinates_preserve_nested_duplicate_ordinals() -> None:
    """Fan-out evidence keeps duplicate descendants below a unique top node."""

    phrase = "local education authority"
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="unaffected"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text=f"{phrase} target"),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/2000/1",
        title="Nested duplicate whole-Act roots",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    operation = LegalOperation(
        op_id="whole-act-nested-duplicate-patch",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=phrase),
            replacement="local authority",
        ),
        witness_rule_id=(
            "uk_effect_simple_whole_act_all_occurrences_substitution_text_patch"
        ),
        source=_source(),
    )
    mutation_events: list[MutationEvent] = []

    replayed = replay_uk_ops(
        base,
        [operation],
        allow_oracle_alignment=False,
        mutation_events_out=mutation_events,
    )

    assert replayed.body.children[0].children[0].text == "unaffected"
    assert replayed.body.children[0].children[1].text == "local authority target"
    assert len(mutation_events) == 1
    assert mutation_events[0].replaced_coordinates == (
        MutationEventCoordinate(
            root=None,
            path=(("section", "1"), ("paragraph", "a")),
            ordinals=((1, 2),),
        ),
    )


def test_snapshot_path_keeps_labeled_transparent_wrapper() -> None:
    """Canonical projection drops anonymous carriers, never named scope."""

    path = (
        ("part", "PART I"),
        ("crossheading", "Definitions"),
        ("p1group", ""),
        ("section", "2A"),
        ("pgroup", ""),
    )

    assert UKReplayExecutor._canonical_snapshot_path(path) == (
        ("part", "PART I"),
        ("crossheading", "Definitions"),
        ("section", "2A"),
    )


def test_snapshot_path_drops_unlabelled_pgroup_carrier() -> None:
    """Timeline addresses flatten an anonymous pgroup like other carriers."""

    assert UKReplayExecutor._canonical_snapshot_path(
        (
            ("part", "PART I"),
            ("chapter", "CHAPTER 2"),
            ("section", "61"),
            ("pgroup", ""),
            ("subsection", "7"),
        )
    ) == (
        ("part", "PART I"),
        ("chapter", "CHAPTER 2"),
        ("section", "61"),
        ("subsection", "7"),
    )


def test_timeline_probe_consumes_unique_physical_snapshot(monkeypatch) -> None:
    """The guard projection follows replay-owned wrapper evidence."""

    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")
    snapshots: list[LegalOperation] = []
    replayed = replay_uk_ops(_wrapped_base(), [_insert("2A")], lo_ops_out=snapshots)
    violations = probe_uk_timeline_invariants(
        _wrapped_base(),
        (_insert("2A"),),
        pit_date="2021-01-01",
        materialized_ir=replayed,
        replay_snapshots=snapshots,
    )

    assert not {
        violation.kind
        for violation in violations
        if violation.kind
        in {"ir_without_timeline", "timeline_without_ir", "content_mismatch"}
    }


def test_timeline_projection_rejects_wrapper_root_snapshot() -> None:
    """A broad physical root never stands in for a leaf source operation."""

    operation = _insert("2A")
    root_snapshot = LegalOperation(
        op_id="uk_snapshot_part_PART_I_insert-2A",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("part", "PART I"),)),
        payload=_wrapped_base().body.children[0],
        source=operation.source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )

    projected = _timeline_ops_with_physical_snapshots((operation,), (root_snapshot,))

    assert projected == [operation]


def test_timeline_projection_binds_unique_leaf_from_exact_parent_snapshot() -> None:
    """A parent CoW snapshot is usable only with an exact payload leaf witness."""

    operation = _insert("2A")
    parent_payload = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(
            _section("1", "one"),
            _section("2A", "Inserted section 2A."),
            _section("3", "three"),
        ),
    )
    parent_snapshot = LegalOperation(
        op_id=operation.op_id,
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("part", "PART I"),)),
        payload=parent_payload,
        source=operation.source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineParentSnapshotLeafBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (parent_snapshot,),
        parent_snapshot_leaf_bindings_out=bindings,
    )

    assert len(projected) == 1
    assert projected[0].action is StructuralAction.INSERT
    assert projected[0].target == LegalAddress(
        path=(("part", "PART I"), ("section", "2A"))
    )
    assert projected[0].payload == parent_payload.children[1]
    assert projected[0].witness_rule_id == (
        "uk_replay_timeline_parent_snapshot_leaf_bound"
    )
    assert len(bindings) == 1
    assert str(bindings[0].physical_target) == "part:PART I/section:2A"


def test_timeline_projection_binds_leaf_snapshot_through_named_carrier() -> None:
    """A flattened source paragraph may replay below an explicit Part carrier."""

    source = _source()
    payload = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="24A",
        text="inserted paragraph",
        attrs={"eId": "paragraph-24A"},
    )
    operation = LegalOperation(
        op_id="insert-schedule-22-24a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "22"), ("paragraph", "24a")),
        ),
        payload=payload,
        source=source,
        group_id="schedule-insert",
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_schedule_22_part_5_paragraph_24a_insert-schedule-22-24a",
        sequence=operation.sequence,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "SCHEDULE 22"),
                ("part", "PART 5"),
                ("paragraph", "24A"),
            ),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineParentSnapshotLeafBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        parent_snapshot_leaf_bindings_out=bindings,
    )

    assert len(projected) == 1
    assert projected[0].target == snapshot.target
    assert projected[0].payload == payload
    assert projected[0].witness_rule_id == (
        "uk_replay_timeline_parent_snapshot_leaf_bound"
    )
    assert len(bindings) == 1
    assert bindings[0].logical_target == operation.target
    assert bindings[0].physical_target == snapshot.target
    assert bindings[0].leaf_eid == "paragraph-24A"


def test_timeline_projection_rejects_named_carrier_leaf_label_mismatch() -> None:
    """A carrier path cannot smuggle a sibling leaf into a timeline row."""

    source = _source()
    payload = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="24A",
        text="inserted paragraph",
        attrs={"eId": "paragraph-24A"},
    )
    operation = LegalOperation(
        op_id="insert-schedule-22-24a-mismatch",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "22"), ("paragraph", "24a")),
        ),
        payload=payload,
        source=source,
        group_id="schedule-insert",
    )
    mismatched_snapshot = LegalOperation(
        op_id="uk_snapshot-sibling-insert-schedule-22-24a-mismatch",
        sequence=operation.sequence,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "SCHEDULE 22"),
                ("part", "PART 5"),
                ("paragraph", "25A"),
            ),
        ),
        payload=payload,
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )

    assert _timeline_ops_with_physical_snapshots(
        (operation,),
        (mismatched_snapshot,),
    ) == [operation]


def test_timeline_projection_binds_text_patch_through_schedule_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed patch keeps its action while following one physical Part carrier."""

    source = _source()
    operation = LegalOperation(
        op_id="patch-schedule-22-item-ii",
        sequence=2000,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "22"),
                ("paragraph", "73"),
                ("item", "a"),
                ("item", "ii"),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="274"),
            replacement="274, 274A",
        ),
        source=source,
        group_id="schedule-partition-patch",
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_schedule_22_part_5_item_ii_patch-schedule-22-item-ii",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "SCHEDULE 22"),
                ("part", "PART 5"),
                ("paragraph", "73"),
                ("item", "a"),
                ("item", "ii"),
            ),
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="ii", text="omit 274, 274A"),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    bindings: list[UKTimelineSchedulePartitionTextPatchBinding] = []

    projected = _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
        schedule_partition_text_patch_bindings_out=bindings,
    )

    assert len(projected) == 1
    assert projected[0].action is StructuralAction.TEXT_PATCH
    assert projected[0].target == snapshot.target
    assert projected[0].payload == snapshot.payload
    assert projected[0].text_patch == operation.text_patch
    assert projected[0].witness_rule_id == (
        UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID
    )
    assert len(bindings) == 1
    assert bindings[0].logical_target == operation.target
    assert bindings[0].physical_target == snapshot.target
    assert bindings[0].partition_kind == "part"
    assert bindings[0].partition_label == "PART 5"

    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")
    import lawvm.uk_legislation.timeline_invariants_probe as probe_module

    monkeypatch.setattr(probe_module, "compile_timelines", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        probe_module,
        "check_all_timeline_invariants_typed",
        lambda *_args, **_kwargs: [],
    )
    adjudications: list[CompileAdjudication] = []
    empty_statute = IRStatute(
        statute_id=source.statute_id,
        title="",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(),
    )
    probe_uk_timeline_invariants(
        empty_statute,
        (operation,),
        pit_date=source.effective,
        materialized_ir=empty_statute,
        replay_snapshots=(snapshot,),
        adjudications_out=adjudications,
        source_statute=source.statute_id,
    )
    rows = [
        row
        for row in adjudications
        if row.kind == UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_KIND
    ]
    assert len(rows) == 1
    assert rows[0].detail["reason_code"] == (
        "schedule_partition_text_patch_bound"
    )
    assert rows[0].detail["partition_label"] == "PART 5"


@pytest.mark.parametrize(
    "physical_path",
    [
        (
            ("schedule", "SCHEDULE 22"),
            ("chapter", "CHAPTER 5"),
            ("paragraph", "73"),
            ("item", "a"),
            ("item", "ii"),
        ),
        (
            ("schedule", "SCHEDULE 22"),
            ("part", "PART 5"),
            ("paragraph", "74"),
            ("item", "a"),
            ("item", "ii"),
        ),
    ],
)
def test_timeline_projection_rejects_nonmatching_schedule_partition_text_patch(
    physical_path: tuple[tuple[str, str], ...],
) -> None:
    """A different carrier or descendant cannot widen a text-patch target."""

    source = _source()
    operation = LegalOperation(
        op_id="patch-schedule-22-item-ii-negative",
        sequence=2000,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "22"),
                ("paragraph", "73"),
                ("item", "a"),
                ("item", "ii"),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="274"),
            replacement="274, 274A",
        ),
        source=source,
        group_id="schedule-partition-patch-negative",
    )
    snapshot = LegalOperation(
        op_id="uk_snapshot_schedule-22-negative_patch-schedule-22-item-ii-negative",
        sequence=operation.sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(root="supplements", path=physical_path),
        payload=IRNode(kind=IRNodeKind.ITEM, label="ii", text="wrong"),
        source=source,
        group_id=operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )

    assert _timeline_ops_with_physical_snapshots(
        (operation,),
        (snapshot,),
    ) == [operation]


def test_timeline_projection_composes_sequential_fragments_of_one_effect() -> None:
    """Two physical snapshots from one source effect are one final timeline state."""

    source = OperationSource(
        statute_id="ukpga/2026/2",
        effective="2026-05-11",
    )
    target = LegalAddress(path=(("section", "46"), ("subsection", "2")))
    physical_target = LegalAddress(
        path=(
            ("part", "PART 3"),
            ("chapter", "CHAPTER 4"),
            ("section", "46"),
            ("subsection", "2"),
        )
    )
    operations = tuple(
        LegalOperation(
            op_id=f"effect-fragment-{suffix}",
            sequence=2302,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            source=source,
            group_id="effect-definition-child",
        )
        for suffix in ("0", "1")
    )
    snapshots = tuple(
        LegalOperation(
            op_id=f"uk_snapshot_{suffix}_effect-fragment-{suffix}",
            sequence=2302,
            action=StructuralAction.REPLACE,
            target=physical_target,
            payload=_section("2", f"fragment {suffix}"),
            source=source,
            group_id="effect-definition-child",
            witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
        )
        for suffix in ("0", "1")
    )
    compositions = []

    projected = _timeline_ops_with_physical_snapshots(
        operations,
        snapshots,
        composition_observations_out=compositions,
    )

    assert len(projected) == 1
    assert projected[0] is snapshots[1]
    assert len(compositions) == 1
    composition = compositions[0]
    assert composition.rule_id == UK_TIMELINE_SNAPSHOT_COMPOSITION_RULE_ID
    assert composition.source_op_ids == (
        "effect-fragment-0",
        "effect-fragment-1",
    )
    assert composition.snapshot_op_ids == (
        "uk_snapshot_0_effect-fragment-0",
        "uk_snapshot_1_effect-fragment-1",
    )
    assert composition.retained_snapshot_op_id == snapshots[1].op_id


def test_timeline_projection_does_not_compose_distinct_effect_groups() -> None:
    """Same-date snapshots from separate source effects remain competing rows."""

    source = OperationSource(statute_id="ukpga/2026/2", effective="2026-05-11")
    target = LegalAddress(path=(("section", "46"),))
    physical_target = LegalAddress(
        path=(("part", "PART 3"), ("section", "46")),
    )
    operations = tuple(
        LegalOperation(
            op_id=f"distinct-effect-{suffix}",
            sequence=2302,
            action=StructuralAction.REPLACE,
            target=target,
            source=source,
            group_id=f"effect-{suffix}",
        )
        for suffix in ("a", "b")
    )
    snapshots = tuple(
        LegalOperation(
            op_id=f"uk_snapshot_distinct-effect-{suffix}",
            sequence=2302,
            action=StructuralAction.REPLACE,
            target=physical_target,
            payload=_section("46", f"effect {suffix}"),
            source=source,
            group_id=f"effect-{suffix}",
            witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
        )
        for suffix in ("a", "b")
    )
    compositions = []

    projected = _timeline_ops_with_physical_snapshots(
        operations,
        snapshots,
        composition_observations_out=compositions,
    )

    assert projected == list(snapshots)
    assert compositions == []


def test_timeline_projection_composes_cross_source_literal_text_patch() -> None:
    """A later source patch may replace an earlier same-date snapshot only
    after the typed selector proves its literal preimage in that snapshot."""

    effective = "2022-04-06"
    phrase = (
        "the date on which paragraph 82 of Schedule 22 comes into force "
        "(or, if earlier, the date on which section 8 of the Offensive "
        "Weapons Act 2019 comes into force)"
    )
    logical_target = LegalAddress(
        path=(("section", "315"), ("subsection", "1A")),
    )
    physical_target = LegalAddress(
        path=(
            ("part", "PART 10"),
            ("chapter", "CHAPTER 7"),
            ("section", "315"),
            ("subsection", "1A"),
        )
    )
    prior_source = OperationSource(
        statute_id="ukpga/2020/17",
        effective=effective,
    )
    patch_source = OperationSource(
        statute_id="uksi/2022/415",
        effective=effective,
    )
    prior_operation = LegalOperation(
        op_id="prior-insert-315-1a",
        sequence=1910,
        action=StructuralAction.INSERT,
        target=logical_target,
        payload=_section("1A", f"before {phrase}"),
        source=prior_source,
        group_id="prior-effect",
    )
    patch_operation = LegalOperation(
        op_id="later-patch-315-1a",
        sequence=1924,
        action=StructuralAction.TEXT_PATCH,
        target=logical_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=phrase),
            replacement="6th April 2022",
        ),
        source=patch_source,
        group_id="later-effect",
    )
    prior_snapshot = LegalOperation(
        op_id="uk_snapshot_prior-insert-315-1a",
        sequence=prior_operation.sequence,
        action=StructuralAction.INSERT,
        target=physical_target,
        payload=prior_operation.payload,
        source=prior_source,
        group_id=prior_operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    patch_snapshot = LegalOperation(
        op_id="uk_snapshot_later-patch-315-1a",
        sequence=patch_operation.sequence,
        action=StructuralAction.REPLACE,
        target=physical_target,
        payload=_section("1A", "after 6th April 2022"),
        source=patch_source,
        group_id=patch_operation.group_id,
        witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
    )
    compositions = []

    projected = _timeline_ops_with_physical_snapshots(
        (prior_operation, patch_operation),
        (prior_snapshot, patch_snapshot),
        cross_source_composition_observations_out=compositions,
    )

    assert len(projected) == 1
    assert projected[0].target == patch_snapshot.target
    assert projected[0].payload == patch_snapshot.payload
    assert projected[0].action is StructuralAction.INSERT
    assert len(compositions) == 1
    assert compositions[0].rule_id == (
        UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_RULE_ID
    )
    assert compositions[0].prior_source_statute_id == "ukpga/2020/17"
    assert compositions[0].patch_source_statute_id == "uksi/2022/415"
    assert compositions[0].match_text == phrase
    assert compositions[0].retained_action is StructuralAction.INSERT
    assert compositions[0].action_family_rule_id == (
        UK_TIMELINE_CROSS_SOURCE_INSERT_ACTION_FAMILY_RULE_ID
    )


def test_timeline_projection_keeps_cross_source_full_replacements_separate() -> None:
    """Same-date cross-source replacements remain competing without a patch
    preimage witness."""

    effective = "2022-04-06"
    source_a = OperationSource(statute_id="ukpga/base", effective=effective)
    source_b = OperationSource(statute_id="uksi/other", effective=effective)
    logical_target = LegalAddress(path=(("section", "315"),))
    physical_target = LegalAddress(
        path=(("part", "PART 10"), ("section", "315")),
    )
    operations = (
        LegalOperation(
            op_id="full-replace-a",
            sequence=10,
            action=StructuralAction.REPLACE,
            target=logical_target,
            payload=_section("315", "first source"),
            source=source_a,
            group_id="effect-a",
        ),
        LegalOperation(
            op_id="full-replace-b",
            sequence=10,
            action=StructuralAction.REPLACE,
            target=logical_target,
            payload=_section("315", "second source"),
            source=source_b,
            group_id="effect-b",
        ),
    )
    snapshots = tuple(
        LegalOperation(
            op_id=f"uk_snapshot_{operation.op_id}",
            sequence=operation.sequence,
            action=StructuralAction.REPLACE,
            target=physical_target,
            payload=operation.payload,
            source=operation.source,
            group_id=operation.group_id,
            witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
        )
        for operation in operations
    )

    compositions = []
    projected = _timeline_ops_with_physical_snapshots(
        operations,
        snapshots,
        cross_source_composition_observations_out=compositions,
    )

    assert projected == list(snapshots)
    assert compositions == []


def test_timeline_projection_rejects_cross_source_patch_without_preimage() -> None:
    """A typed text patch with a missing preimage cannot authorize collapse."""

    effective = "2022-04-06"
    source_a = OperationSource(statute_id="ukpga/base", effective=effective)
    source_b = OperationSource(statute_id="uksi/other", effective=effective)
    logical_target = LegalAddress(path=(("section", "315"),))
    physical_target = LegalAddress(
        path=(("part", "PART 10"), ("section", "315")),
    )
    prior = LegalOperation(
        op_id="preimage-prior",
        sequence=10,
        action=StructuralAction.INSERT,
        target=logical_target,
        payload=_section("315", "the enacted text"),
        source=source_a,
        group_id="prior",
    )
    patch = LegalOperation(
        op_id="preimage-missing-patch",
        sequence=11,
        action=StructuralAction.TEXT_PATCH,
        target=logical_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="not in the prior snapshot"),
            replacement="new text",
        ),
        source=source_b,
        group_id="patch",
    )
    snapshots = tuple(
        LegalOperation(
            op_id=f"uk_snapshot_{operation.op_id}",
            sequence=operation.sequence,
            action=(
                StructuralAction.INSERT
                if operation is prior
                else StructuralAction.REPLACE
            ),
            target=physical_target,
            payload=(
                operation.payload
                if operation is prior
                else _section("315", "new text")
            ),
            source=operation.source,
            group_id=operation.group_id,
            witness_rule_id=UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
        )
        for operation in (prior, patch)
    )

    compositions = []
    projected = _timeline_ops_with_physical_snapshots(
        (prior, patch),
        snapshots,
        cross_source_composition_observations_out=compositions,
    )

    assert projected == list(snapshots)
    assert compositions == []
