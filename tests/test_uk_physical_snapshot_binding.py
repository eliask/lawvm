"""Production-path tests for UK physical timeline snapshot binding."""

from __future__ import annotations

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
from lawvm.core.timeline import compile_timelines, materialize_pit
from lawvm.uk_legislation.replay_executor import UKReplayExecutor, replay_uk_ops
from lawvm.uk_legislation.replay_state import UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID
from lawvm.uk_legislation.timeline_invariants_probe import (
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
    materialized = materialize_pit(timelines, "2021-01-01", base=base)
    assert [
        child.text for child in materialized.body.children[0].children
    ] == ["first", "changed"]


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
    materialized = materialize_pit(timelines, "2021-01-01", base=base)
    assert [child.text for child in materialized.body.children] == [
        "first",
        "changed",
    ]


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
    materialized = materialize_pit(timelines, "2021-01-01", base=base)
    assert materialized.body.children[1].text == "body local authority target"
    assert materialized.supplements[1].text == "schedule local authority target"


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
    """Canonical projection drops only anonymous carriers, never named scope."""

    path = (
        ("part", "PART I"),
        ("crossheading", "Definitions"),
        ("p1group", ""),
        ("section", "2A"),
    )

    assert UKReplayExecutor._canonical_snapshot_path(path) == (
        ("part", "PART I"),
        ("crossheading", "Definitions"),
        ("section", "2A"),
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
