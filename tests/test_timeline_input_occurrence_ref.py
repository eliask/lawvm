"""Occurrence-coordinate identity for timeline input populations."""

import copy
import json
import os
import pickle
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Literal, Any, Never, cast

import pytest

from lawvm.core.ir import LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    classify_timeline_snapshot_ownership,
    name_timeline_snapshot_ownership,
    TimelineBindingSeedInput,
    TimelineBindingWorkAccount,
    TimelineBindingWorkDisposition,
    TimelineBindingWorkItem,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineBoundVersionSeedAccount,
    TimelineTargetBindingAccount,
    TimelineTargetBindingDisposition,
    TimelineTargetBindingMethod,
    TimelineVersionDescendantPolicy,
    TimelineVersionExecutionAccount,
    TimelineVersionExecutionDisposition,
    TimelineVersionIndexAccount,
    TimelineVersionIndexDisposition,
    TimelineVersionSeedDisposition,
    assemble_timeline_version_execution_account,
    assemble_timeline_version_index,
    assign_timeline_input_occurrence_refs,
    bind_timeline_binding_work_account,
    bind_timeline_input_occurrence,
    bind_timeline_named_source_target,
    consume_timeline_binding_seed_input,
    execute_timeline_bound_version_seed,
    seed_timeline_target_binding_account,
    unique_timeline_input_occurrence_ref,
)

_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)
















_TIMELINE_CARRIER_FORBIDDEN_AUTHORITY_MEMBERS = frozenset(
    {
        "admits_nonempty_contribution",
        "authorizes_operation_execution",
        "replay_authorized",
        "authorizes_mutation",
        "indexes_versions",
        "certified",
        "selected",
        "execute",
        "apply",
        "bind",
        "resolve",
        "mutate",
        "to_wire",
    }
)


def _assert_timeline_carrier_has_no_authority_surface(carrier: object) -> None:
    """Timeline carriers expose no permission or capability surface."""

    for name in _TIMELINE_CARRIER_FORBIDDEN_AUTHORITY_MEMBERS:
        assert not hasattr(carrier, name), name
























def test_equal_but_distinct_rows_keep_distinct_coordinates() -> None:
    left = {"label": "3"}
    right = {"label": "3"}
    assert left == right
    assert left is not right
    population = (left, right)
    first = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=0,
        occurrence=left,
    )
    second = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=1,
        occurrence=right,
    )
    assert first != second
    assert first.occurrence_coordinate == 0
    assert second.occurrence_coordinate == 1


def test_repeated_same_object_rows_keep_distinct_coordinates() -> None:
    row = {"label": "3"}
    population = (row, row)
    refs = assign_timeline_input_occurrence_refs(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrences=population,
    )
    assert refs[0].occurrence_coordinate == 0
    assert refs[1].occurrence_coordinate == 1
    assert refs[0] != refs[1]


def test_deep_copy_is_not_the_original_occurrence() -> None:
    row = {"label": "3"}
    copied = copy.deepcopy(row)
    population = (row,)
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=population,
            occurrence_coordinate=0,
            occurrence=copied,
        )


def test_duplicate_events_and_wrong_root_or_coordinate_fail_loud() -> None:
    event = {"kind": "commence"}
    other = {"kind": "commence"}
    population = (event, other)
    bound = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        population=population,
        occurrence_coordinate=0,
        occurrence=event,
    )
    assert bound.input_account_root == _ROOT_A
    with pytest.raises(ValueError, match="outside the input population"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=2,
            occurrence=event,
        )
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=1,
            occurrence=event,
        )
    other_root = TimelineInputOccurrenceRef(
        input_account_root=_ROOT_B,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    assert bound != other_root


def test_hash_seed_stable_and_wire_has_no_object_id() -> None:
    row = object()
    ref = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.MIGRATION_EVENT,
        population=(row,),
        occurrence_coordinate=0,
        occurrence=row,
    )
    wire = ref.to_wire()
    assert wire == {
        "input_account_root": _ROOT_A,
        "population_kind": "migration_event",
        "occurrence_coordinate": 0,
        "replay_authorized": False,
    }
    assert str(id(row)) not in str(wire)
    assert os.environ.get("PYTHONHASHSEED") is None or ref.to_wire() == wire
    assert ref.authorizes_mutation is False
    assert ref.replay_authorized is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineInputOccurrenceRef(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
            replay_authorized=True,
        )


def test_binding_seed_input_does_not_bind_or_seed() -> None:
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    assert seed_input.authorizes_mutation is False
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
            replay_authorized=True,
        )
    work_account = consume_timeline_binding_seed_input(seed_input)
    assert type(work_account) is TimelineBindingWorkAccount
    assert work_account.authorizes_mutation is False
    assert work_account.binds_targets is False
    assert work_account.seeds_versions is False
    assert work_account.operation_items == ()
    assert work_account.event_items == ()
    binding_account = bind_timeline_binding_work_account(
        work_account,
        owned_addresses={},
    )
    assert type(binding_account) is TimelineTargetBindingAccount
    assert binding_account.binds_targets is True
    assert binding_account.seeds_versions is False
    assert binding_account.authorizes_mutation is False
    assert binding_account.operation_bindings == ()
    assert binding_account.event_bindings == ()
    seed_account = seed_timeline_target_binding_account(
        binding_account,
        versions_by_address={},
    )
    assert type(seed_account) is TimelineBoundVersionSeedAccount
    assert seed_account.seeds_versions is True
    assert seed_account.binds_targets is False
    assert seed_account.authorizes_mutation is False
    assert seed_account.operation_seeds == ()
    assert seed_account.event_seeds == ()


def test_unique_occurrence_lookup_rejects_repeats_and_copies() -> None:
    row = {"label": "3"}
    other = {"label": "3"}
    unique = unique_timeline_input_occurrence_ref(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=(row, other),
        occurrence=row,
    )
    assert unique.occurrence_coordinate == 0
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row, row),
            occurrence=row,
        )
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row,),
            occurrence=copy.deepcopy(row),
        )


def test_compile_timelines_keeps_distinct_occurrence_indexes_and_event_membership() -> None:
    from lawvm.core.branch_authority import DRAFT_AUTHORITY
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    import inspect
    import lawvm.core.timeline as timeline_mod

    source = inspect.getsource(timeline_mod.compile_timelines)
    assert "row_occurrence_index_by_id" not in source
    assert "executable_event_ids" not in source
    assert "id(event)" not in source
    assert "id(row)" not in source

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/t1-occurrence-compile",
        title="T1 occurrence compile",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    first_op = LegalOperation(
        op_id="t1-op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    second_op = LegalOperation(
        op_id="t1-op-2",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-2"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    enacted_event = TemporalEvent(
        event_id="t1-event-enacted",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(first_address, second_address),
        ),
        effective="2024-01-01",
        group_id="t1-group",
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
    )
    draft_event = TemporalEvent(
        event_id="t1-event-draft",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(second_address,),
        ),
        effective="2024-01-01",
        source=OperationSource(
            statute_id="2024/t1-draft",
            effective="2024-01-01",
            authority_layer=DRAFT_AUTHORITY,
            branch_id="draft-t1",
        ),
    )
    result = compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        include_plan=True,
    )
    assert result.timeline_plan is not None
    operations = {item.reference.operation_id: item for item in result.timeline_plan.operations}
    assert operations["t1-op-1"].reference.occurrence_index == 0
    assert operations["t1-op-2"].reference.occurrence_index == 1
    events = {item.event_id: item for item in result.timeline_plan.events}
    assert events["t1-event-enacted"].excluded_authority_context is False
    assert events["t1-event-draft"].excluded_authority_context is True
    binding_seed_inputs: list[TimelineBindingSeedInput] = []
    binding_work_accounts: list[TimelineBindingWorkAccount] = []
    target_binding_accounts: list[TimelineTargetBindingAccount] = []
    version_seed_accounts: list[TimelineBoundVersionSeedAccount] = []
    version_execution_accounts: list[TimelineVersionExecutionAccount] = []
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        binding_seed_input_out=binding_seed_inputs,
        binding_work_account_out=binding_work_accounts,
        target_binding_account_out=target_binding_accounts,
        version_seed_account_out=version_seed_accounts,
        version_execution_account_out=version_execution_accounts,
        version_index_account_out=version_index_accounts,
    )
    assert len(binding_seed_inputs) == 1
    seed_input = binding_seed_inputs[0]
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    assert tuple(ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs) == (0, 1)
    assert seed_input.excluded_operation_refs == ()
    assert tuple(ref.occurrence_coordinate for ref in seed_input.executable_event_refs) == (0,)
    assert tuple(ref.occurrence_coordinate for ref in seed_input.excluded_event_refs) == (1,)
    assert len(binding_work_accounts) == 1
    work_account = binding_work_accounts[0]
    assert work_account.binds_targets is False
    assert work_account.seeds_versions is False
    assert work_account.authorizes_mutation is False
    assert [item.disposition for item in work_account.operation_items] == [
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
    ]
    assert [item.named_source_target for item in work_account.operation_items] == [first_address, second_address]
    assert [item.disposition for item in work_account.event_items] == [
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    assert len(target_binding_accounts) == 1
    target_account = target_binding_accounts[0]
    assert target_account.binds_targets is True
    assert target_account.seeds_versions is False
    assert target_account.authorizes_mutation is False
    assert [
        item.disposition for item in target_account.operation_bindings
    ] == [
        TimelineTargetBindingDisposition.BOUND,
        TimelineTargetBindingDisposition.BOUND,
    ]
    assert [
        None if item.named_binding is None else item.named_binding.bound_target
        for item in target_account.operation_bindings
    ] == [first_address, second_address]
    assert [
        item.disposition for item in target_account.event_bindings
    ] == [
        TimelineTargetBindingDisposition.NOT_REQUIRED,
        TimelineTargetBindingDisposition.EXCLUDED,
    ]
    assert len(version_seed_accounts) == 1
    seed_account = version_seed_accounts[0]
    assert seed_account.seeds_versions is True
    assert seed_account.binds_targets is False
    assert seed_account.authorizes_mutation is False
    assert [
        item.disposition for item in seed_account.operation_seeds
    ] == [
        TimelineVersionSeedDisposition.SEEDED,
        TimelineVersionSeedDisposition.SEEDED,
    ]
    assert [item.address for item in seed_account.operation_seeds] == [
        first_address,
        second_address,
    ]
    assert seed_account.operation_seeds[0].version is not None
    assert seed_account.operation_seeds[0].version.content is not None
    assert seed_account.operation_seeds[0].version.content.text == "old-1"
    assert seed_account.operation_seeds[1].version is not None
    assert seed_account.operation_seeds[1].version.content is not None
    assert seed_account.operation_seeds[1].version.content.text == "old-2"
    assert [
        item.disposition for item in seed_account.event_seeds
    ] == [
        TimelineVersionSeedDisposition.NOT_REQUIRED,
        TimelineVersionSeedDisposition.SKIPPED_EXCLUDED,
    ]
    assert len(version_execution_accounts) == 1
    execution_account = version_execution_accounts[0]
    assert type(execution_account) is TimelineVersionExecutionAccount
    assert execution_account.executes_versions is True
    assert execution_account.authorizes_mutation is False
    assert execution_account.binds_targets is False
    assert execution_account.seeds_versions is False
    assert [
        item.disposition for item in execution_account.operation_executions
    ] == [
        TimelineVersionExecutionDisposition.EXECUTED,
        TimelineVersionExecutionDisposition.EXECUTED,
    ]
    assert [item.write_address for item in execution_account.operation_executions] == [
        first_address,
        second_address,
    ]
    first_delta = execution_account.operation_executions[0].deltas[0].version
    second_delta = execution_account.operation_executions[1].deltas[0].version
    assert first_delta.content is not None
    assert first_delta.content.text == "new-1"
    assert second_delta.content is not None
    assert second_delta.content.text == "new-2"
    assert seed_account.operation_seeds[0].version is not None
    assert seed_account.operation_seeds[0].version.content is not None
    assert seed_account.operation_seeds[0].version.content.text == "old-1"
    assert [
        item.disposition for item in execution_account.event_executions
    ] == [
        TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED,
        TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED,
    ]
    assert len(version_index_accounts) == 1
    index_account = version_index_accounts[0]
    assert type(index_account) is TimelineVersionIndexAccount
    assert index_account.indexes_versions is True
    assert index_account.executes_versions is False
    assert index_account.authorizes_mutation is False
    assert index_account.binds_targets is False
    assert index_account.seeds_versions is False
    assert [
        item.disposition for item in index_account.operation_items
    ] == [
        TimelineVersionIndexDisposition.INDEXED,
        TimelineVersionIndexDisposition.INDEXED,
    ]
    assert [item.address for item in index_account.operation_items] == [
        first_address,
        second_address,
    ]
    assert index_account.operation_items[0].version is first_delta
    assert index_account.operation_items[1].version is second_delta
    assert [
        item.disposition for item in index_account.event_items
    ] == [
        TimelineVersionIndexDisposition.SKIPPED_NOT_REQUIRED,
        TimelineVersionIndexDisposition.SKIPPED_EXCLUDED,
    ]
    assert tuple(item.occurrence_index for item in result.timeline_plan.selected_operation_order) == tuple(
        ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs
    )
    first_content = result.timelines[first_address].versions[-1].content
    second_content = result.timelines[second_address].versions[-1].content
    assert first_content is not None
    assert first_content.text == "new-1"
    assert second_content is not None
    assert second_content.text == "new-2"


def test_compile_timelines_records_write_family_payload_failure_on_executor() -> None:
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/t-version-exec-missing",
        title="Version execution missing payload",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="missing-payload-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=None,
        source=OperationSource(statute_id="2024/missing", effective="2024-01-01"),
        group_id="missing-group",
    )
    event = TemporalEvent(
        event_id="missing-event",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2024-01-01",
        group_id="missing-group",
        source=OperationSource(statute_id="2024/missing", effective="2024-01-01"),
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2024-01-01",
        ),
    )
    version_execution_accounts: list[TimelineVersionExecutionAccount] = []
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        version_execution_account_out=version_execution_accounts,
        version_index_account_out=version_index_accounts,
    )
    assert len(version_execution_accounts) == 1
    execution = version_execution_accounts[0].operation_executions[0]
    assert execution.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert execution.authorizes_mutation is False
    assert execution.deltas == ()
    assert any(issue.kind == "missing_replace_payload" for issue in compiled.issues)
    assert len(version_index_accounts) == 1
    assert (
        version_index_accounts[0].operation_items[0].disposition
        is TimelineVersionIndexDisposition.SKIPPED_FAILED
    )
    assert version_index_accounts[0].authorizes_mutation is False
    latest = compiled.timelines[address].versions[-1].content
    assert latest is not None
    assert latest.text == "old"














def _project_timeline_regression_surfaces(compiled, pit):
    from lawvm.core.ir_helpers import irnode_content_hash

    def timeline_projection(timelines):
        rows = []
        for addr in sorted(timelines, key=lambda a: str(a)):
            tl = timelines[addr]
            rows.append(
                {
                    "address": {
                        "path": [[k, l] for k, l in addr.path],
                        "ordinals": [list(p) for p in addr.ordinals],
                        "root": addr.root,
                        "special": addr.special.value if addr.special else None,
                    },
                    "versions": [
                        {
                            "effective": v.effective,
                            "enacted": v.enacted,
                            "expires": v.expires,
                            "content_hash": v.content_hash,
                            "variant_kind": v.variant_kind,
                            "operation_sequence": v.operation_sequence,
                            "source_statute_id": (None if v.source is None else v.source.statute_id),
                        }
                        for v in tl.versions
                    ],
                }
            )
        return rows

    import json

    from lawvm.substrate.canonical_json import canonical_json_bytes

    product = compiled.frozen_output_product
    agreement = compiled.output_verification_agreement
    assert product is not None
    assert agreement is not None
    body = {
        "fixture_provenance": {
            "accounting": "timelines_issues_accounts_wire_artifact_pit",
            "kind": "current_regression_witness",
            "source": "compile_timelines_ex+materialize_pit_ex",
            "surface": "timeline_projection",
        },
        "timelines": timeline_projection(compiled.timelines),
        "issues": [{"kind": i.kind, "blocking": i.blocking, "message": i.message} for i in compiled.issues],
        "legacy_input_root": (compiled.input_account.account_root if compiled.input_account else None),
        "legacy_input_wire": (compiled.input_account.to_wire() if compiled.input_account else None),
        "frozen_output_verification": {
            "verifier_id": agreement.verifier_id,
            "boundary": agreement.boundary,
            "value_map_root": agreement.value_map_root,
            "occurrence_mapping_root": agreement.occurrence_mapping_root,
            "output_account_root": agreement.output_account_root,
            "declared_partition_counts": agreement.declared_partition_counts,
            "producer_terminal_count": agreement.producer_terminal_count,
            "produced_occurrence_count": agreement.produced_occurrence_count,
            "final_placement_count": agreement.final_placement_count,
        },
        "wire_artifact_payload": compiled.to_wire_artifact().payload,
        "pit": {
            "body_hash": (None if pit.statute is None else irnode_content_hash(pit.statute.body)),
            "issues": [{"kind": i.kind, "blocking": i.blocking, "message": i.message} for i in pit.issues],
            "pit_body_text": (
                None
                if pit.statute is None
                else [{"label": child.label, "text": child.text} for child in pit.statute.body.children]
            ),
        },
    }
    # Canonical JSON round-trip collapses tuple/list empty containers so the
    # The live projection compares exactly to the current regression witness.
    return json.loads(canonical_json_bytes(body).decode("utf-8"))


def test_timeline_projection_regression_witness() -> None:
    """Current regression witness for the timeline projection surfaces."""
    import json
    from pathlib import Path

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
    from lawvm.substrate.canonical_json import canonical_json_bytes

    fixture_path = Path(__file__).resolve().parent / "data" / "timeline_projection_regression_current.json"
    frozen = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert frozen["fixture_provenance"]["kind"] == "current_regression_witness"

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/timeline-projection-regression",
        title="Timeline projection regression witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="timeline-projection-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/timeline-projection", effective="2024-01-01"),
        group_id="g:timeline-projection",
    )
    events = (
        TemporalEvent(
            event_id="g:timeline-projection:commence",
            kind="commence",
            group_id="g:timeline-projection",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=events, include_plan=True)
    pit = materialize_pit_ex(compiled.timelines, "2024-06-01", base=base)
    observed = _project_timeline_regression_surfaces(compiled, pit)
    assert canonical_json_bytes(observed) == canonical_json_bytes(frozen)
    for key in (
        "timelines",
        "issues",
        "legacy_input_root",
        "legacy_input_wire",
        "frozen_output_verification",
        "wire_artifact_payload",
        "pit",
    ):
        assert observed[key] == frozen[key], key




def test_compile_rejects_foreign_typed_complete_history_input_account() -> None:
    """A foreign typed account is rejected even without raw roots."""
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import compile_timelines, compile_timelines_ex

    base_a = IRStatute(
        statute_id="test/foreign-account-a",
        title="A",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    base_b = IRStatute(
        statute_id="test/foreign-account-b",
        title="B",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    foreign = compile_timelines_ex(base_b, []).complete_history_input_account
    assert foreign is not None
    with pytest.raises(ValueError, match="does not match the rebuilt"):
        compile_timelines(
            base_a,
            [],
            complete_history_input_account=foreign,
        )



















def test_renumber_family_accepts_primary_and_descendant_writes() -> None:
    """Positive witness: a genuine RENUMBER, including a descendant
    payload carried under the renumbered destination, finalizes cleanly.

    This is the required positive counterpart to the forgery-rejection
    tests above: the same typed sealed-origin/descendant-prefix ledger that
    rejects a forged extra address must not reject a real production
    renumber that legitimately writes a primary destination plus its
    carried descendant subtree.
    """

    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        ProvisionWriteOrigin,
    )
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/renumber-positive",
        title="Renumber positive",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="old",
                    children=(IRNode(kind=IRNodeKind.SUBSECTION, label="(1)", text="child"),),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="renumber-positive-op",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=address,
        payload=None,
        destination=destination,
        source=OperationSource(statute_id="2024/renumber-positive", effective="2024-01-01"),
        group_id="g:renumber-positive",
    )
    event = TemporalEvent(
        event_id="g:renumber-positive:commence",
        kind="commence",
        group_id="g:renumber-positive",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,), include_plan=True)
    assert destination in compiled.timelines
    destination_version = compiled.timelines[destination].versions[-1]
    assert destination_version.replay_origin is not None
    assert type(destination_version.replay_origin) is ProvisionWriteOrigin
    assert destination_version.replay_origin.action is StructuralAction.RENUMBER
    assert destination_version.replay_origin.landed_target == destination




def test_occurrence_root_refuses_an_indistinguishable_repeated_input() -> None:
    """An exact repeated operation collides instead of gaining position identity."""
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/exact-repeat",
        title="Exact repeat",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="repeated-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/repeat", effective="2024-01-01"),
        group_id="g:repeat",
    )
    events = (
        TemporalEvent(
            event_id="g:repeat:commence",
            kind="commence",
            group_id="g:repeat",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(
            base,
            [operation, operation],
            temporal_events=events,
        )




















@pytest.mark.parametrize(
    "disposition_name",
    [
        "SKIPPED_WITHHELD",
        "SKIPPED_EXCLUDED",
        "SKIPPED_UNAVAILABLE",
        "SKIPPED_FAILED",
        "SKIPPED_UNBOUND",
        "SKIPPED_NOT_REQUIRED",
        "SKIPPED_PREWRITE",
    ],
)
def _empty_plan(*, observation_status: Literal["complete", "unavailable"] = "complete"):
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    unavailable = observation_status == "unavailable"
    return TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status=observation_status,
        declared_population_status="complete",
        identity_capture_status="unavailable" if unavailable else "complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )


def _operation_ref(coordinate: int = 0) -> TimelineInputOccurrenceRef:
    return TimelineInputOccurrenceRef(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        occurrence_coordinate=coordinate,
    )


def _event_ref(coordinate: int = 0) -> TimelineInputOccurrenceRef:
    return TimelineInputOccurrenceRef(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=coordinate,
    )


def test_binding_seed_rejects_overlapping_and_wrong_kind_partitions() -> None:
    plan = _empty_plan()
    accepted = _operation_ref(0)
    with pytest.raises(ValueError, match="disjoint"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(accepted,),
            withheld_operation_refs=(accepted,),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
        )
    with pytest.raises(ValueError, match="operation_row"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(_event_ref(0),),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
        )


def test_binding_work_names_planned_source_target_without_live_binding() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationRef,
    )

    named_target = LegalAddress(path=(("section", "99"),))
    reference = TimelinePlanOperationRef(
        source_statute="2026/87",
        operation_id="op-99",
        sequence=0,
        target=named_target,
        occurrence_index=0,
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(
            TimelinePlanOperation(
                reference=reference,
                action="replace",
                effective="2026-01-01",
                disposition="planned",
            ),
        ),
        events=(),
        migrations=(),
        selected_operation_order=(reference,),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    account = consume_timeline_binding_seed_input(seed_input)
    assert len(account.operation_items) == 1
    item = account.operation_items[0]
    assert type(item) is TimelineBindingWorkItem
    assert item.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
    assert item.named_source_target == named_target
    assert item.binds_targets is False
    assert item.seeds_versions is False
    assert item.authorizes_mutation is False
    assert account.binds_targets is False
    assert account.seeds_versions is False
    assert account.authorizes_mutation is False
    owned = {named_target: object()}
    missing = LegalAddress(path=(("section", "100"),))
    exact = bind_timeline_named_source_target(
        named_target,
        owned_addresses=cast(Any, owned),
    )
    assert exact.method is TimelineTargetBindingMethod.EXACT
    assert exact.bound_target == named_target
    assert exact.binds_targets is True
    assert exact.seeds_versions is False
    assert exact.authorizes_mutation is False
    unbound = bind_timeline_named_source_target(
        missing,
        owned_addresses=cast(Any, owned),
    )
    assert unbound.method is TimelineTargetBindingMethod.NONE
    assert unbound.bound_target is None
    live = bind_timeline_binding_work_account(
        account,
        owned_addresses=cast(Any, owned),
    )
    assert live.binds_targets is True
    assert live.seeds_versions is False
    assert live.authorizes_mutation is False
    assert live.operation_bindings[0].disposition is TimelineTargetBindingDisposition.BOUND
    assert live.operation_bindings[0].named_binding is not None
    assert live.operation_bindings[0].named_binding.bound_target == named_target
    missing_live = bind_timeline_binding_work_account(
        account,
        owned_addresses={},
    )
    assert missing_live.operation_bindings[0].disposition is TimelineTargetBindingDisposition.UNBOUND
    from lawvm.core.ir import ProvisionVersion

    seed_version = ProvisionVersion(
        effective="2000-01-01",
        enacted="2000-01-01",
        content=None,
    )
    seeded = seed_timeline_target_binding_account(
        live,
        versions_by_address=cast(Any, {named_target: (seed_version,)}),
    )
    assert seeded.seeds_versions is True
    assert seeded.authorizes_mutation is False
    assert seeded.operation_seeds[0].disposition is TimelineVersionSeedDisposition.SEEDED
    assert seeded.operation_seeds[0].address == named_target
    assert seeded.operation_seeds[0].version is seed_version
    skipped = seed_timeline_target_binding_account(
        missing_live,
        versions_by_address={},
    )
    assert skipped.operation_seeds[0].disposition is TimelineVersionSeedDisposition.SKIPPED_UNBOUND
    assert skipped.operation_seeds[0].version is None
    with pytest.raises(ValueError, match="no seeded timeline"):
        seed_timeline_target_binding_account(
            live,
            versions_by_address={},
        )
    from lawvm.core.ir import IRNode, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    replace_op = LegalOperation(
        op_id="seed-exec-replace",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=named_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    executed = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        replace_op,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert executed.disposition is TimelineVersionExecutionDisposition.EXECUTED
    assert executed.executes_versions is True
    assert executed.authorizes_mutation is False
    assert executed.descendant_policy is TimelineVersionDescendantPolicy.ALL
    assert executed.deltas[0].version.content is not None
    assert executed.deltas[0].version.content.text == "new"
    assert seeded.operation_seeds[0].version is seed_version
    missing_payload = LegalOperation(
        op_id="seed-exec-missing",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=named_target,
        payload=None,
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    failed = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        missing_payload,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert failed.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert failed.executes_versions is False
    assert failed.authorizes_mutation is False
    assert failed.deltas == ()
    assert failed.issues[0].kind == "missing_replace_payload"
    renumber_op = LegalOperation(
        op_id="seed-exec-renumber",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=named_target,
        destination=LegalAddress(path=(("section", "2"),)),
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    skipped_renumber = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        renumber_op,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert skipped_renumber.disposition is TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY
    assert skipped_renumber.executes_versions is False
    assert skipped_renumber.authorizes_mutation is False
    assembled = assemble_timeline_version_execution_account(
        seeded,
        operation_executions=(executed,),
    )
    assert assembled.executes_versions is True
    assert assembled.authorizes_mutation is False
    assert assembled.operation_executions[0] is executed
    indexed = assemble_timeline_version_index(
        assembled,
        versions_by_address=cast(Any, {
            named_target: (seed_version, executed.deltas[0].version),
        }),
    )
    assert indexed.indexes_versions is True
    assert indexed.executes_versions is False
    assert indexed.authorizes_mutation is False
    assert indexed.operation_items[0].disposition is TimelineVersionIndexDisposition.INDEXED
    assert indexed.operation_items[0].version is executed.deltas[0].version
    assert (
        indexed.operation_items[0].snapshot_ownership
        is TimelineSnapshotOwnership.NODE_ONLY
    )
    assert indexed.names_snapshot_ownership is True
    with pytest.raises(ValueError, match="not present at the write address"):
        assemble_timeline_version_index(
            assembled,
            versions_by_address=cast(Any, {named_target: (seed_version,)}),
        )
    other_target = LegalAddress(path=(("section", "9"),))
    with pytest.raises(ValueError, match="seeded bound address"):
        execute_timeline_bound_version_seed(
            seeded.operation_seeds[0],
            replace_op,
            write_address=other_target,
            effective="2024-01-01",
            enacted="2024-01-01",
            temporal_expires="",
            temporal_applicability=(),
            operation_applicability=(),
            replay_origin=None,
        )


def test_materialize_pit_ex_consumes_indexed_snapshot_ownership() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex

    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    base = IRStatute(
        statute_id="test/snapshot-ownership-pit",
        title="Indexed snapshot ownership",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="stale child"),
                    ),
                ),
            ),
        ),
    )
    complete_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="snapshot child"),),
    )
    compiled = compile_timelines_ex(
        base,
        [
            LegalOperation(
                op_id="own-replace",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=parent,
                payload=complete_payload,
                source=OperationSource(statute_id="2024/own", effective="2024-01-01"),
                group_id="own-group",
                snapshot_ownership="complete_subtree",
            )
        ],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="own-commence",
                kind="commence",
                scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(parent,)),
                effective="2024-01-01",
                group_id="own-group",
                source=OperationSource(statute_id="2024/own", effective="2024-01-01"),
                activation_rule=ActivationRule(
                    kind="fixed_date",
                    effective_date="2024-01-01",
                ),
            ),
        ),
    )
    assert compiled.version_index_account is not None
    indexed = [
        item
        for item in compiled.version_index_account.operation_items
        if item.address == parent
        and item.snapshot_ownership is TimelineSnapshotOwnership.COMPLETE_SUBTREE
        and item.disposition.name != "SKIPPED_PREWRITE"
    ]
    assert indexed
    stripped_timelines = {
        address: dc_replace(
            timeline,
            versions=tuple(
                dc_replace(
                    version,
                    content=(
                        None
                        if version.content is None
                        else dc_replace(version.content, attrs={})
                    ),
                )
                for version in timeline.versions
            ),
        )
        for address, timeline in compiled.timelines.items()
    }
    result = materialize_pit_ex(
        stripped_timelines,
        "2024-06-01",
        base=base,
        version_index_account=compiled.version_index_account,
    )
    section = result.statute.body.children[0]
    assert section.kind is IRNodeKind.SECTION
    subsections = [node for node in section.children if node.kind is IRNodeKind.SUBSECTION]
    assert [(node.label, node.text) for node in subsections] == [("1", "snapshot child")]
    import inspect

    from lawvm.core import timeline as timeline_mod
    from lawvm.core import timeline_materialization as materialization

    source = inspect.getsource(materialization)
    pit_source = inspect.getsource(materialize_pit_ex)
    compile_source = inspect.getsource(timeline_mod)
    classify_source = inspect.getsource(classify_timeline_snapshot_ownership)
    name_source = inspect.getsource(name_timeline_snapshot_ownership)
    for blob in (source, pit_source, compile_source, classify_source, name_source):
        assert "lawvm_payload_completeness_kind" not in blob
        assert "lawvm_materialization_policy" not in blob
        assert "lawvm_tail_policy" not in blob


def test_indexed_versions_name_snapshot_ownership() -> None:
    from lawvm.core.ir import IRNode, ProvisionVersion
    from lawvm.core.semantic_types import IRNodeKind

    node_only = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="plain"),
        snapshot_ownership="node_only",
    )
    complete = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="complete"),
        snapshot_ownership="complete_subtree",
    )
    sparse = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="sparse"),
        snapshot_ownership="sparse_overlay",
    )
    tombstone = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=None,
    )
    repeal = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="",
            attrs={"lawvm_repeal_placeholder": "1"},
        ),
    )
    assert classify_timeline_snapshot_ownership(node_only) is TimelineSnapshotOwnership.NODE_ONLY
    assert (
        classify_timeline_snapshot_ownership(complete)
        is TimelineSnapshotOwnership.COMPLETE_SUBTREE
    )
    assert classify_timeline_snapshot_ownership(sparse) is TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert classify_timeline_snapshot_ownership(tombstone) is TimelineSnapshotOwnership.TOMBSTONE
    assert classify_timeline_snapshot_ownership(repeal) is TimelineSnapshotOwnership.TOMBSTONE


def test_binding_work_records_unavailable_plan_without_naming_a_target() -> None:
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=_empty_plan(observation_status="unavailable"),
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(_operation_ref(1),),
        excluded_operation_refs=(_operation_ref(2),),
        executable_event_refs=(_event_ref(0),),
        excluded_event_refs=(_event_ref(1),),
    )
    account = consume_timeline_binding_seed_input(seed_input)
    assert [item.disposition for item in account.operation_items] == [
        TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        TimelineBindingWorkDisposition.WITHHELD,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    assert all(item.named_source_target is None for item in account.operation_items)
    assert [item.disposition for item in account.event_items] == [
        TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    live = bind_timeline_binding_work_account(account, owned_addresses={})
    assert [item.disposition for item in live.operation_bindings] == [
        TimelineTargetBindingDisposition.PLAN_UNAVAILABLE,
        TimelineTargetBindingDisposition.WITHHELD,
        TimelineTargetBindingDisposition.EXCLUDED,
    ]
    assert all(item.named_binding is None for item in live.operation_bindings)


def test_binding_work_rejects_plan_seed_disagreement() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationRef,
    )

    reference = TimelinePlanOperationRef(
        source_statute="2026/87",
        operation_id="op-1",
        sequence=0,
        target=LegalAddress(path=(("section", "1"),)),
        occurrence_index=0,
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(
            TimelinePlanOperation(
                reference=reference,
                action="replace",
                effective="2026-01-01",
                disposition="withheld",
            ),
        ),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    with pytest.raises(ValueError, match="does not match the seed partition"):
        consume_timeline_binding_seed_input(seed_input)










def test_absent_occurrence_id_partial_verdict_is_shared_with_plan() -> None:
    """The population owner and plan retain the same partial identity verdict."""
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/absent-occurrence",
        title="Absent occurrence",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )

    def _compile(operation: LegalOperation):
        events = (
            TemporalEvent(
                event_id=f"{operation.group_id}:commence",
                kind="commence",
                group_id=operation.group_id or "g",
                effective="2024-01-01",
                scope=TemporalScope(target_statute=base.statute_id),
                source=operation.source,
            ),
        )
        return compile_timelines_ex(base, [operation], temporal_events=events, include_plan=True)

    # partial: effect_id present, occurrence_id absent, residual codes present
    partial_op = LegalOperation(
        op_id="partial-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="partial"),
        source=OperationSource(statute_id="2024/partial", effective="2024-01-01"),
        group_id="g:partial",
    )
    partial = _compile(partial_op)
    assert partial.timeline_plan is not None
    partial_identity = partial.timeline_plan.operations[0].reference.identity
    assert partial_identity.identity_status == "partial"
    assert partial_identity.occurrence_id is None
    assert partial_identity.effect_id
    assert partial_identity.residual_codes


def test_plan_construction_rejects_out_of_population_event_coordinate() -> None:
    """A plan's sole event row must own coordinate 0, not an
    arbitrary unique value.

    A regression found the prior check tested only coordinate *uniqueness*
    (``len(coordinates) != len(set(coordinates))``), so a plan declaring
    exactly one event could carry coordinate 99 -- unique, but outside the
    dense 0..len(events)-1 range the plan itself declares. Every event row
    must own exactly one coordinate in that exact range.
    """

    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    root = "sha256:" + ("d1" * 32)
    out_of_range_event = TimelinePlanEvent(
        event_id="e",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/e",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=99,
        authority_context=BranchContext(),
    )
    with pytest.raises(ValueError, match="form the exact dense population range"):
        TimelineCompilationPlan(
            input_account_root=root,
            observation_status="complete",
            declared_population_status="complete",
            identity_capture_status="complete",
            execution_observation_status="not_observed",
            operations=(),
            events=(out_of_range_event,),
            migrations=(),
            selected_operation_order=(),
            standalone_event_ids=("e",),
            dependencies=(),
        )


def _source_identity_projection_fixture():
    from lawvm.core.ir import IRNode, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
    from lawvm.core.semantic_types import IRNodeKind

    anchor = SourceAnchor(
        source_artifact_id="artifact:2024/1",
        byte_offset=10,
        byte_len=20,
        quote_hash="sha256:" + ("1a" * 32),
    )
    source = OperationSource(
        statute_id="2024/1",
        title="Source title",
        enacted="2023-12-20",
        effective="2024-01-01",
        expires="2026-01-01",
        expires_original="2025-01-01",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2025/2",
                source_title="Extension title",
                enacted="2025-01-02",
                effective="2025-02-01",
                new_expires="2026-01-01",
                section_labels=frozenset({"1"}),
            ),
        ),
        raw_text="source wording",
        source_anchor=anchor,
        corrected_by="corr/2024/1",
        commencement_source="si/2024/1",
        commencement_title="Commencement title",
        authority_layer="enacted",
        legal_status="commenced",
        branch_id="branch-a",
        scenario_id="scenario-a",
        expected_apply_count=1,
    )
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="legal value")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-20",
        expires="2026-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        source=source,
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    return source, version


def test_full_version_projection_captures_complete_derivation_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    from lawvm.core.ir import ProvisionWriteOrigin, ScopePredicate
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline_occurrence import _full_provision_version_projection

    _source, version = _source_identity_projection_fixture()
    address = LegalAddress(path=(("section", "1"),))
    projected_version = replace(
        version,
        applicability=(
            ScopePredicate(
                dimension="territory",
                includes=frozenset({"FI"}),
            ),
        ),
        replay_origin=ProvisionWriteOrigin(
            op_id="captured-full-projection",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
            resolved_effective="2024-01-01",
        ),
    )
    baseline = _full_provision_version_projection(projected_version)

    def replacement(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("replacement helper must not be traversed")

    for helper_name in (
        "_applicability_projection",
        "_replay_origin_projection",
        "irnode_content_hash",
        "_timeline_input_source_projection",
    ):
        monkeypatch.setattr(occurrence_module, helper_name, replacement)

    assert _full_provision_version_projection(projected_version) == baseline


@pytest.mark.parametrize(
    "field_name",
    (
        "title",
        "enacted",
        "expires",
        "expires_original",
        "expiry_chain",
        "raw_text",
        "corrected_by",
        "commencement_source",
        "commencement_title",
        "expected_apply_count",
    ),
)
def test_source_account_fields_do_not_remint_final_version_identity(
    field_name: str,
) -> None:
    from lawvm.core.provenance import ExpiryOverride
    from lawvm.core.timeline_occurrence import (
        _full_provision_version_projection,
        _provision_version_root,
    )

    source, version = _source_identity_projection_fixture()
    replacements: dict[str, object] = {
        "title": "Altered title",
        "enacted": "2023-12-21",
        "expires": "2027-01-01",
        "expires_original": "2025-02-01",
        "expiry_chain": (
            ExpiryOverride(source_statute_id="2025/3", new_expires="2027-01-01"),
        ),
        "raw_text": "altered source wording",
        "corrected_by": "corr/2024/2",
        "commencement_source": "si/2024/2",
        "commencement_title": "Altered commencement title",
        "expected_apply_count": 2,
    }
    altered_version = replace(
        version,
        source=replace(source, **{field_name: replacements[field_name]}),
    )

    assert _provision_version_root(altered_version) == _provision_version_root(version)
    assert _full_provision_version_projection(
        altered_version
    ) != _full_provision_version_projection(version)


@pytest.mark.parametrize(
    "field_name",
    (
        "statute_id",
        "effective",
        "source_artifact_id",
        "byte_offset",
        "byte_len",
        "quote_hash",
        "authority_layer",
        "legal_status",
        "branch_id",
        "scenario_id",
    ),
)
def test_closed_source_occurrence_fields_move_final_version_identity(
    field_name: str,
) -> None:
    from lawvm.core.timeline_occurrence import _provision_version_root

    source, version = _source_identity_projection_fixture()
    anchor = source.source_anchor
    assert anchor is not None
    if field_name in {"source_artifact_id", "byte_offset", "byte_len", "quote_hash"}:
        anchor_replacements: dict[str, object] = {
            "source_artifact_id": "artifact:2024/2",
            "byte_offset": 11,
            "byte_len": 21,
            "quote_hash": "sha256:" + ("2b" * 32),
        }
        altered_source = replace(
            source,
            source_anchor=replace(
                anchor,
                **{field_name: anchor_replacements[field_name]},
            ),
        )
    else:
        source_replacements: dict[str, object] = {
            "statute_id": "2024/2",
            "effective": "2024-01-02",
            "authority_layer": "proposal",
            "legal_status": "uncommenced",
            "branch_id": "branch-b",
            "scenario_id": "scenario-b",
        }
        altered_source = replace(
            source,
            **{field_name: source_replacements[field_name]},
        )
    assert _provision_version_root(
        replace(version, source=altered_source)
    ) != _provision_version_root(version)


















class TestDeclaredProducerPopulation:
    """The five-partition producer denominator is fixed before any write."""

    @staticmethod
    def _version():
        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash

        node = IRNode(kind=IRNodeKind.SECTION, label="1", text="declared")
        return ProvisionVersion(
            effective="1990-01-01",
            enacted="1990-01-01",
            content=node,
            content_hash=irnode_content_hash(node),
        )

    @staticmethod
    def _base_producer(
        root: str,
        *,
        coordinate: int = 0,
        seed_kind: Literal["structural", "title_or_facet"] = "structural",
    ):
        from lawvm.core.timeline_occurrence import BaseVersionProducer

        return BaseVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            base_occurrence_root=root,
            terminal_receipt_root=root,
            seed_kind=seed_kind,
        )

    @staticmethod
    def _operation_producer(
        root: str,
        *,
        input_root: str | None = None,
        coordinate: int = 0,
    ):
        from lawvm.core.timeline_occurrence import OperationVersionProducer

        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=root if input_root is None else input_root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            operation_occurrence_root=root,
            execution_terminal_receipt_root=root,
            candidate_occurrence_root=root,
        )

    @staticmethod
    def _temporal_producer(
        event_root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        from lawvm.core.timeline_occurrence import TemporalEventVersionProducer

        return TemporalEventVersionProducer(
            event_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=input_root,
                population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
                occurrence_coordinate=coordinate,
            ),
            event_occurrence_root=event_root,
        )

    @staticmethod
    def _population(**overrides):
        from lawvm.core.timeline_occurrence import TimelineDeclaredProducerPopulation

        fields = {
            "base": (),
            "operation": (),
            "temporal_event": (),
            "migration": (),
            "committed_contribution": (),
        }
        fields.update(overrides)
        return TimelineDeclaredProducerPopulation(**fields)

    @staticmethod
    def _standalone_inputs(
        *,
        events,
        operations=(),
        base_statute_id: str = "test/statute",
        input_root: str = _ROOT_A,
    ):
        from lawvm.core.ir import build_legal_operation_without_scope_confidence
        from lawvm.core.operation_calculus import (
            project_operation_identity_population,
        )
        from lawvm.core.timeline import _temporal_event_authority_binding
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAuthoritySelectionPopulation,
            StandaloneEventPlanningInputPopulation,
            TimelineHistoryEventOccurrencePopulation,
            _ordered_temporal_event_root_from_tuple,
            _temporal_event_root_from_ordered_events,
        )
        from lawvm.core.timeline_results import (
            TimelineCompilationInputAccount,
            TimelineCompleteHistoryInputAccount,
        )

        operation_tuple = tuple(operations)
        event_tuple = tuple(events)
        legacy_account = TimelineCompilationInputAccount(
            base_statute_id=base_statute_id,
            base_date="",
            base_enacted_date="",
            base_root=input_root,
            operation_root=input_root,
            temporal_event_root=_temporal_event_root_from_ordered_events(
                event_tuple
            ),
            migration_event_root=input_root,
            authorization_root=input_root,
            authority_context_root=input_root,
            label_normalization_root=input_root,
            operation_count=len(operation_tuple),
            temporal_event_count=len(event_tuple),
            migration_event_count=0,
            authorization_count=0,
        )
        complete_account = TimelineCompleteHistoryInputAccount.from_legacy(
            legacy_account,
            ordered_temporal_event_root=(
                _ordered_temporal_event_root_from_tuple(event_tuple)
            ),
        )
        event_population = TimelineHistoryEventOccurrencePopulation.build(
            events=event_tuple,
            complete_history_input_root=complete_account.account_root,
            input_account_root=legacy_account.account_root,
        )
        authority_population = StandaloneEventAuthoritySelectionPopulation(
            selections=tuple(
                _temporal_event_authority_binding(
                    event,
                    list(operation_tuple),
                    event_occurrence_coordinate=event_coordinate,
                )
                for event_coordinate, event in enumerate(event_tuple)
            ),
            temporal_event_population=event_population,
            complete_history_input_account=complete_account,
        )
        return StandaloneEventPlanningInputPopulation(
            base_statute_id=base_statute_id,
            operations=operation_tuple,
            operation_identity_population=project_operation_identity_population(
                tuple(
                    build_legal_operation_without_scope_confidence(operation)
                    for operation in operation_tuple
                )
            ),
            temporal_event_population=event_population,
            authority_selection_population=authority_population,
        )

    @staticmethod
    def _standalone_operation_producer(input_population, *, coordinate: int = 0):
        from lawvm.core.timeline_identity import timeline_identity_hash
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineInputOccurrenceRef,
            TimelineInputPopulationKind,
        )

        operation_root = (
            input_population.operation_identity_population.rows[
                coordinate
            ].producer_identity.producer_occurrence_root
        )
        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=(
                    input_population.temporal_event_population.input_account_root
                ),
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            operation_occurrence_root=operation_root,
            candidate_occurrence_root=timeline_identity_hash(
                {
                    "schema": "timeline.operation_candidate_occurrence.internal.v2",
                    "operation_occurrence_root": operation_root,
                }
            ),
            execution_terminal_receipt_root=timeline_identity_hash(
                {
                    "schema": "timeline.operation_terminal.internal.v2",
                    "operation_occurrence_root": operation_root,
                }
            ),
        )

    @classmethod
    def _standalone_operationless_plan(
        cls,
        *,
        event: Any,
        seeded_versions: tuple[tuple[LegalAddress, ProvisionVersion], ...],
        subject_target: str = "test/statute",
        base_statute_id: str = "test/statute",
        input_events: tuple[Any, ...] | None = None,
        event_coordinate: int = 0,
    ) -> tuple[Any, Any]:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        if event.source is None:
            raise AssertionError("operationless test event requires an exact source")
        if len(seeded_versions) > 2:
            raise AssertionError("test fixture supports at most two seeded addresses")
        roots = (_ROOT_A, _ROOT_B)
        base_producers = tuple(
            cls._base_producer(roots[coordinate], coordinate=coordinate)
            for coordinate, _seed in enumerate(seeded_versions)
        )
        input_population = cls._standalone_inputs(
            events=(event,) if input_events is None else input_events,
            base_statute_id=base_statute_id,
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = cls._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
            coordinate=event_coordinate,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id=base_statute_id,
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            cls._population(
                base=base_producers,
                temporal_event=(event_producer,),
            )
        )
        for (address, version), producer in zip(
            seeded_versions,
            base_producers,
            strict=True,
        ):
            workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute=subject_target,
            authority_source=event.source,
            branch_context=branch_context_from_source(event.source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        return workspace, plan_standalone_temporal_event(request)

    @staticmethod
    def _standalone_workspace_state(workspace: Any) -> dict[str, object]:
        private = workspace
        state = private._state

        def draft_state(draft: Any) -> tuple[object, ...]:
            return (
                id(draft),
                draft.producer,
                draft.output_role,
                draft.output_subject,
                draft.output_key,
                draft.address,
                draft.initial_version,
                draft.final_version,
                draft.enrichment_chain_root,
                draft.row_identity,
                draft.occurrence_handle,
            )

        return {
            "owner_id": id(state.owner),
            "state_id": id(state),
            "timelines_id": id(state.timelines),
            "timelines": dict(state.timelines),
            "timeline_value_ids": {
                address: id(timeline)
                for address, timeline in state.timelines.items()
            },
            "slots_id": id(state.slots),
            "slots": {
                address: (
                    id(slots),
                    tuple((id(slot), slot) for slot in slots),
                )
                for address, slots in state.slots.items()
            },
            "row_drafts_id": id(state.row_drafts),
            "row_drafts": tuple(
                draft_state(draft) for draft in state.row_drafts
            ),
            "production_joins_id": id(state.production_joins),
            "production_joins": tuple(
                (id(join), join) for join in state.production_joins
            ),
            "enrichment_joins_id": id(state.enrichment_joins),
            "enrichment_joins": tuple(
                (id(join), join) for join in state.enrichment_joins
            ),
            "draft_index_id": id(state.draft_by_output_key_root),
            "draft_index": {
                key_root: draft_state(draft)
                for key_root, draft in state.draft_by_output_key_root.items()
            },
            "next_handle": state.next_handle,
            "handle_index_id": id(state.handle_by_version_id),
            "handle_index": dict(state.handle_by_version_id),
            "declared_producers_id": id(state.declared_producers),
            "declared_producers": state.declared_producers,
            "standalone_binding_id": id(
                state.standalone_event_input_binding
            ),
            "standalone_binding": state.standalone_event_input_binding,
            "join_index_id": id(state.join_index_by_producer_root),
            "join_index": dict(state.join_index_by_producer_root),
            "application_ledger_id": id(state.standalone_event_applications),
            "application_ledger": tuple(
                (id(application), application)
                for application in state.standalone_event_applications
            ),
            "receipt_ledger_id": id(state.transformation_receipts),
            "receipt_ledger": tuple(
                (id(receipt), receipt)
                for receipt in state.transformation_receipts
            ),
            "finished": private._finished,
        }

    @classmethod
    def _assert_standalone_plan_refused_without_state_change(
        cls,
        *,
        workspace: Any,
        outcome: Any,
        expected_kind: Any,
    ) -> Any:
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplicationContradicted,
        )

        before = cls._standalone_workspace_state(workspace)
        application = workspace.apply_standalone_event_plan(outcome)
        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert application.contradiction.kind is expected_kind
        assert cls._standalone_workspace_state(workspace) == before
        return application

    def test_write_without_declaration_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                producer=self._base_producer(_ROOT_A),
            )

    def test_declaration_is_one_shot(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population())
        with pytest.raises(ValueError, match="already declared"):
            workspace.declare_producer_population(self._population())

    def test_declaration_after_map_mutation_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.install_empty_timeline(LegalAddress(path=(("section", "1"),)))
        with pytest.raises(ValueError, match="before any timeline write"):
            workspace.declare_producer_population(self._population())

    def test_undeclared_producer_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(self._base_producer(_ROOT_A),))
        )
        with pytest.raises(
            ValueError, match="not in the declared producer population"
        ):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                producer=self._base_producer(_ROOT_B),
            )

    def test_migration_partition_must_be_empty(self) -> None:
        from lawvm.core.timeline_occurrence import MigrationVersionProducer

        with pytest.raises(ValueError, match="must be exactly empty"):
            self._population(
                migration=(
                    MigrationVersionProducer(migration_occurrence_root=_ROOT_A),
                )
            )

    def test_contribution_partition_may_be_nonempty(self) -> None:
        from lawvm.core.timeline_occurrence import (
            CommittedContributionVersionProducer,
        )

        producer = CommittedContributionVersionProducer(
            contribution_occurrence_root=_ROOT_A
        )
        population = self._population(committed_contribution=(producer,))
        assert population.committed_contribution == (producer,)

    def test_partition_member_types_are_exact(self) -> None:
        with pytest.raises(TypeError, match="base partition must contain only"):
            self._population(
                base=(
                    self._base_producer(_ROOT_A),
                    object(),
                )
            )

    def test_duplicate_producer_roots_are_refused(self) -> None:
        producer = self._base_producer(_ROOT_A)
        with pytest.raises(ValueError, match="duplicate producer root"):
            self._population(base=(producer, producer))

    def test_duplicate_operation_coordinates_are_refused(self) -> None:
        with pytest.raises(
            ValueError, match="duplicate operation occurrence coordinate"
        ):
            self._population(
                operation=(
                    self._operation_producer(_ROOT_A),
                    self._operation_producer(_ROOT_B),
                )
            )

    def test_duplicate_temporal_event_refs_are_refused(self) -> None:
        with pytest.raises(ValueError, match="duplicate temporal-event occurrence ref"):
            self._population(
                temporal_event=(
                    self._temporal_producer(_ROOT_A),
                    self._temporal_producer(_ROOT_B),
                )
            )

    def test_base_second_seed_refusal_preserves_workspace_state(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        first_address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=producer,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(ValueError, match="exactly one timeline version"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "2"),)),
                version=self._version(),
                producer=producer,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert tuple(bundle.timelines) == (first_address,)
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        assert len(bundle.join_populations.production_joins) == 1
        assert bundle.join_populations.production_joins[0].output_count == 1

        mismatched_timelines = dict(bundle.timelines)
        mismatched_timelines[first_address] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "999"),)),
            versions=bundle.timelines[first_address].versions,
        )
        with pytest.raises(
            ValueError,
            match="mapping key must equal ProvisionTimeline.address.*canonical",
        ):
            replace(bundle, timelines=mismatched_timelines)

    def test_workspace_finish_refuses_mapping_key_timeline_address_split(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=producer,
        )
        cast(Any, workspace)._state.timelines[address] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "999"),)),
            versions=workspace.read_timelines()[address].versions,
        )

        with pytest.raises(
            ValueError,
            match="mapping key must equal ProvisionTimeline.address.*canonical",
        ):
            workspace.finish()

    def test_operation_producer_root_mismatch_is_refused_before_write(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        base_address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=base_address,
            version=self._version(),
            producer=base_producer,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(
            ValueError, match="not in the declared producer population"
        ):
            workspace.land_operation_primary(
                address=LegalAddress(path=(("section", "2"),)),
                version=self._version(),
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_B,
                execution_terminal_receipt_root=_ROOT_B,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert tuple(bundle.timelines) == (base_address,)
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[base_producer.producer_root].output_count == 1
        assert by_root[operation_producer.producer_root].output_count == 0

    def test_temporal_outputs_and_enrichment_charge_exact_producer_joins(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import (
            TimelineEnrichmentWriterSubject,
            TimelineMapWorkspace,
            TimelineSuccessorEnrichmentTransformation,
            _provision_version_root,
        )

        base_producer = self._base_producer(_ROOT_A)
        event_a = self._temporal_producer(_ROOT_A, coordinate=0)
        event_b = self._temporal_producer(_ROOT_B, coordinate=1)
        base_address = LegalAddress(path=(("section", "1"),))
        base_version = self._version()
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_a, event_b),
            )
        )
        workspace.seed_base_structural_version(
            address=base_address,
            version=base_version,
            producer=base_producer,
        )
        workspace.land_temporal_event_output(
            address=LegalAddress(path=(("section", "2"),)),
            version=self._version(),
            event_occurrence_ref=event_a.event_occurrence_ref,
            event_occurrence_root=event_a.event_occurrence_root,
        )
        workspace.land_temporal_event_output(
            address=LegalAddress(path=(("section", "3"),)),
            version=self._version(),
            event_occurrence_ref=event_b.event_occurrence_ref,
            event_occurrence_root=event_b.event_occurrence_root,
        )
        workspace.enrich_landed_version(
            address=base_address,
            occurrence_handle=0,
            before_version=base_version,
            after_version=dc_replace(base_version, expires="2000-01-01"),
            temporal_event_producer=event_b,
            creator_producer_root=base_producer.producer_root,
        )

        bundle = workspace.finish()
        joins = bundle.join_populations.production_joins
        by_root = {join.producer.producer_root: join for join in joins}
        assert by_root[event_a.producer_root].output_count == 1
        assert by_root[event_a.producer_root].enrichment_count == 0
        assert by_root[event_b.producer_root].output_count == 1
        assert by_root[event_b.producer_root].enrichment_count == 1
        assert len(bundle.transformation_receipts) == 1
        transformation_receipt = bundle.transformation_receipts[0]
        transformation = transformation_receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        assert type(transformation.writer_subject) is TimelineEnrichmentWriterSubject
        assert transformation.writer_subject.temporal_event_producer == event_b
        assert transformation.creator_producer_root == base_producer.producer_root
        assert transformation.predecessor_version_commitment == (
            _provision_version_root(base_version)
        )
        assert transformation.successor_version_commitment == (
            _provision_version_root(dc_replace(base_version, expires="2000-01-01"))
        )
        assert transformation.changed_fields == ("expires",)
        assert tuple(
            (receipt.before_coordinate, receipt.after_coordinate)
            for receipt in transformation_receipt.coordinate_receipts
        ) == ((0, None), (None, 0))
        for producer_root, join in by_root.items():
            actual_rows = tuple(
                sorted(
                    (
                        (row.row_identity, row.row_root)
                        for row in bundle.produced_version_population.rows
                        if row.producer.producer_root == producer_root
                    ),
                    key=lambda pair: pair[0],
                )
            )
            assert tuple(
                zip(
                    join.produced_row_identities,
                    join.produced_row_roots,
                    strict=True,
                )
            ) == actual_rows

    def test_enrichment_refuses_applicability_change_after_projector_replacement(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module

        from lawvm.core.ir import ScopePredicate
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base_producer = self._base_producer(_ROOT_A)
        temporal_producer = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        base_version = self._version()
        after_version = replace(
            base_version,
            expires="2000-01-01",
            variant_kind="temporary",
            applicability=(
                ScopePredicate(
                    dimension="territory",
                    includes=frozenset({"FI"}),
                ),
            ),
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=base_version,
            producer=base_producer,
        )
        before_refusal = workspace.read_timelines()
        monkeypatch.setattr(
            occurrence_module,
            "_applicability_projection",
            lambda _predicates: (),
        )

        with pytest.raises(
            ValueError,
            match="outside expires/variant_kind",
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=base_version,
                after_version=after_version,
                temporal_event_producer=temporal_producer,
                creator_producer_root=base_producer.producer_root,
            )

        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.timelines[address].versions == (base_version,)

    def test_standalone_ref_root_mismatch_is_refused_before_map_mutation(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanPreflightContradictionKind,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        base_producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(statute_id="test/amendment", enacted="2000-01-01")
        event = TemporalEvent(
            event_id="mismatched-root",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_root = timeline_temporal_event_occurrence_root(event)
        input_population = self._standalone_inputs(events=(event, event))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            event_root,
            input_root=population_input_root,
        )
        mismatched_ref_producer = self._temporal_producer(
            event_root,
            input_root=population_input_root,
            coordinate=1,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=mismatched_ref_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        before_refusal = workspace.read_timelines()
        application = workspace.apply_standalone_event_plan(outcome)

        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert (
            application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
        )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.timelines[address].versions[0].expires == ""
        assert bundle.standalone_event_applications == ()
        assert bundle.transformation_receipts == ()
        assert bundle.produced_version_population.rows[0].final_version.expires == ""
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[temporal_producer.producer_root].output_count == 0
        assert by_root[temporal_producer.producer_root].enrichment_count == 0

    @pytest.mark.parametrize(
        ("event_kind", "expected_transformation"),
        (
            ("set_applicability", "origin"),
            ("expire", "enrichment"),
            ("suspend", "enrichment"),
            ("commence", "origin"),
            ("revive", "origin"),
        ),
    )
    def test_standalone_event_plan_preserves_each_incumbent_map_transition(
        self,
        event_kind: str,
        expected_transformation: str,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource, ScopePredicate
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplied,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorEnrichmentTransformation,
            _enrichment_provision_version_projection,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )
        from lawvm.substrate.canonical_json import canonical_json_bytes

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        initial = self._version()
        if event_kind in {"commence", "revive"}:
            initial = replace(initial, expires="1995-01-01")
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        predicates = (
            (
                ScopePredicate(
                    dimension="territory",
                    includes=frozenset({"FI"}),
                ),
            )
            if event_kind == "set_applicability"
            else ()
        )
        event = TemporalEvent(
            event_id=f"event:{event_kind}",
            kind=cast(Any, event_kind),
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
                predicates=predicates,
            ),
            source=source,
        )
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=initial,
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=temporal_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        application = workspace.apply_standalone_event_plan(outcome)

        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 1
        assert type(application) is StandaloneEventPlanApplied
        assert len(application.transformation_receipts) == 1
        receipt = application.transformation_receipts[0]
        assert receipt.transformation.writer_subject == subject
        assert len(receipt.coordinate_receipts) == (
            2 if expected_transformation == "enrichment" else 1
        )
        bundle = workspace.finish()
        assert bundle.standalone_event_applications == (application,)
        assert bundle.transformation_receipts == (receipt,)
        versions = bundle.timelines[address].versions
        if event_kind in {"expire", "suspend"}:
            expected_versions = (
                replace(
                    initial,
                    expires="2000-01-01",
                    variant_kind="temporary",
                ),
            )
        elif event_kind == "set_applicability":
            expected_versions = (
                initial,
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted=initial.enacted,
                    expires=initial.expires,
                    variant_kind=initial.variant_kind,
                    content=initial.content,
                    source=source,
                    applicability=predicates,
                    content_hash=initial.content_hash,
                ),
            )
        else:
            expected_versions = (
                initial,
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted=source.enacted,
                    content=initial.content,
                    source=source,
                    applicability=initial.applicability,
                    content_hash=initial.content_hash,
                ),
            )
        assert canonical_json_bytes(
            [
                _enrichment_provision_version_projection(version)
                for version in versions
            ]
        ) == canonical_json_bytes(
            [
                _enrichment_provision_version_projection(version)
                for version in expected_versions
            ]
        )
        if expected_transformation == "enrichment":
            assert type(receipt.transformation) is (
                TimelineSuccessorEnrichmentTransformation
            )
            assert len(versions) == 1
            assert versions[0].effective == initial.effective
            assert versions[0].expires == "2000-01-01"
            assert versions[0].variant_kind == "temporary"
            assert versions[0].content == initial.content
            assert versions[0].content is not initial.content
            predecessor_coordinate, successor_coordinate = (
                receipt.coordinate_receipts
            )
            transformation = receipt.transformation
            assert predecessor_coordinate.output_occurrence_id == (
                transformation.predecessor_output_occurrence_id
            )
            assert predecessor_coordinate.before_coordinate == 0
            assert predecessor_coordinate.after_coordinate is None
            assert successor_coordinate.output_occurrence_id == (
                transformation.successor_output_occurrence_id
            )
            assert successor_coordinate.before_coordinate is None
            assert successor_coordinate.after_coordinate == 0
            assert len(bundle.join_populations.enrichment_joins) == 1
        else:
            assert type(receipt.transformation) is (
                TimelineOriginInstallationTransformation
            )
            assert len(versions) == 2
            successor = versions[1]
            assert successor.effective == "2000-01-01"
            assert successor.content == initial.content
            assert successor.content is not initial.content
            assert successor.source == source
            coordinate = receipt.coordinate_receipts[0]
            assert coordinate.before_coordinate is None
            assert coordinate.after_coordinate == 1
            if event_kind == "set_applicability":
                assert successor.applicability == predicates
            else:
                assert successor.enacted == "2000-01-01"
            assert bundle.join_populations.enrichment_joins == ()

    def test_standalone_event_multiwrite_noncanonical_predecessor_is_atomic(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_producer = self._base_producer(_ROOT_A)
        second_producer = self._base_producer(_ROOT_B, coordinate=1)
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:atomic-expiry",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address, second_address),
            ),
            source=source,
        )
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(first_producer, second_producer),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=first_producer,
        )
        workspace.seed_base_structural_version(
            address=second_address,
            version=self._version(),
            producer=second_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=temporal_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 2
        first_write, second_write = outcome.writes
        assert type(first_write) is StandaloneEventReplaceVersion
        assert type(second_write) is StandaloneEventReplaceVersion
        contradicted_batch = replace(
            outcome,
            writes=(
                first_write,
                replace(
                    second_write,
                    expected_predecessor_version_commitment=_ROOT_B,
                ),
            ),
        )
        before_state = (
            workspace.read_timelines(),
            {
                address: tuple(slots)
                for address, slots in cast(Any, workspace)._state.slots.items()
            },
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        issue_product: list[object] = []

        application = workspace.apply_standalone_event_plan(
            contradicted_batch
        )

        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert (
            application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
        )
        assert issue_product == []
        after_state = (
            workspace.read_timelines(),
            {
                address: tuple(slots)
                for address, slots in cast(Any, workspace)._state.slots.items()
            },
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        assert after_state == before_state
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.standalone_event_applications == ()
        assert bundle.transformation_receipts == ()
        assert all(
            version.expires == ""
            for timeline in bundle.timelines.values()
            for version in timeline.versions
        )

    def test_standalone_event_refuses_redirected_expiry_write(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            _provision_version_root,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_version = self._version()
        second_version = replace(
            self._version(),
            effective="1991-01-01",
            enacted="1991-01-01",
        )
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:redirected-expiry",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=(
                (first_address, first_version),
                (second_address, second_version),
            ),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (canonical_write,) = outcome.writes
        assert type(canonical_write) is StandaloneEventReplaceVersion
        second_slot = workspace._state.slots[second_address][0]
        redirected_write = replace(
            canonical_write,
            address=second_address,
            expected_predecessor_output_id=second_slot.output_key.key_root,
            expected_predecessor_version_commitment=(
                _provision_version_root(second_version)
            ),
            output_role=second_slot.output_key.output_role,
            successor_version=replace(
                second_version,
                expires="2000-01-01",
                variant_kind="temporary",
            ),
        )
        redirected_outcome = replace(outcome, writes=(redirected_write,))

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=redirected_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_publishes_only_canonical_successor_provenance(
        self,
    ) -> None:
        from lawvm.core.ir import (
            LegalOperation,
            OperationSource,
            ProvisionWriteOrigin,
            StructuralAction,
        )
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplied,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            TimelineSuccessorEnrichmentTransformation,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/canonical-successor-amendment",
            enacted="1990-01-01",
        )
        operation = LegalOperation(
            op_id="operation:canonical-successor",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            source=source,
        )
        canonical_compile_root = "sha256:" + ("11" * 32)
        canonical_operation_root = "sha256:" + ("22" * 32)
        substituted_compile_root = "sha256:" + ("33" * 32)
        substituted_operation_root = "sha256:" + ("44" * 32)
        canonical_origin = ProvisionWriteOrigin._from_compilation(
            operation,
            address,
            compile_context_root=canonical_compile_root,
            accepted_operation_root=canonical_operation_root,
        )
        substituted_origin = ProvisionWriteOrigin._from_compilation(
            operation,
            address,
            compile_context_root=substituted_compile_root,
            accepted_operation_root=substituted_operation_root,
        )
        assert canonical_origin == substituted_origin
        initial = replace(
            self._version(),
            source=source,
            replay_origin=canonical_origin,
        )
        event = TemporalEvent(
            event_id="event:canonical-successor-provenance",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, canonical_proposal = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, initial),),
        )
        assert type(canonical_proposal) is StandaloneEventWriteBatch
        (canonical_write,) = canonical_proposal.writes
        assert type(canonical_write) is StandaloneEventReplaceVersion
        substituted_successor = replace(
            canonical_write.successor_version,
            replay_origin=substituted_origin,
        )
        substituted_proposal = replace(
            canonical_proposal,
            writes=(
                replace(
                    canonical_write,
                    successor_version=substituted_successor,
                ),
            ),
        )
        assert substituted_proposal == canonical_proposal

        application = workspace.apply_standalone_event_plan(
            substituted_proposal
        )

        assert type(application) is StandaloneEventPlanApplied
        assert application.planning_outcome is not substituted_proposal
        assert type(application.planning_outcome) is StandaloneEventWriteBatch
        (published_write,) = application.planning_outcome.writes
        published_origin = published_write.successor_version.replay_origin
        assert published_origin is not None
        assert published_origin.compile_context_root == canonical_compile_root
        assert published_origin.accepted_operation_root == (
            canonical_operation_root
        )
        (receipt,) = application.transformation_receipts
        transformation = receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        transformation_origin = transformation.successor_version.replay_origin
        assert transformation_origin is not None
        assert transformation_origin.compile_context_root == (
            canonical_compile_root
        )
        timeline = workspace.get_timeline(address)
        assert timeline is not None
        (published_version,) = timeline.versions
        workspace_origin = published_version.replay_origin
        assert workspace_origin is not None
        assert workspace_origin.compile_context_root == canonical_compile_root
        assert workspace_origin.accepted_operation_root == (
            canonical_operation_root
        )

    def test_standalone_event_refuses_duplicated_append_with_altered_date(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource, ScopePredicate
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressWrites,
            StandaloneEventAppendVersion,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:duplicated-append",
            kind="set_applicability",
            effective="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
                predicates=(
                    ScopePredicate(
                        dimension="territory",
                        includes=frozenset({"FI"}),
                    ),
                ),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (canonical_write,) = outcome.writes
        (address_outcome,) = outcome.address_outcomes
        assert type(canonical_write) is StandaloneEventAppendVersion
        assert type(address_outcome) is StandaloneEventAddressWrites
        duplicated_outcome = replace(
            outcome,
            writes=(
                canonical_write,
                replace(
                    canonical_write,
                    successor_version=replace(
                        canonical_write.successor_version,
                        effective="2001-01-01",
                    ),
                ),
            ),
            address_outcomes=(replace(address_outcome, write_count=2),),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=duplicated_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_refuses_terminal_with_stripped_diagnostic(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventUnavailable,
        )

        live_address = LegalAddress(path=(("section", "1"),))
        absent_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:stripped-diagnostic",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(absent_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((live_address, self._version()),),
        )
        assert type(outcome) is StandaloneEventUnavailable
        assert tuple(issue.kind for issue in outcome.diagnostics) == (
            "temporal_event_not_matched",
        )
        stripped_outcome = replace(outcome, diagnostics=())

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=stripped_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_records_one_terminal_per_event_occurrence(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventUnavailable,
        )

        live_address = LegalAddress(path=(("section", "1"),))
        absent_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:one-terminal",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(absent_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((live_address, self._version()),),
        )
        assert type(outcome) is StandaloneEventUnavailable

        first_application = workspace.apply_standalone_event_plan(outcome)
        second_application = workspace.apply_standalone_event_plan(outcome)

        assert type(first_application) is StandaloneEventPlanApplied
        assert type(second_application) is StandaloneEventPlanApplicationContradicted
        assert (
            second_application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.EVENT_ALREADY_APPLIED
        )
        bundle = workspace.finish()
        assert bundle.standalone_event_applications == (first_application,)
        assert bundle.transformation_receipts == ()

    def test_standalone_event_refuses_omitted_multi_address_write(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:omitted-address",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address, second_address),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=(
                (first_address, self._version()),
                (second_address, self._version()),
            ),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 2
        omitted_outcome = replace(
            outcome,
            writes=(outcome.writes[0],),
            address_outcomes=(outcome.address_outcomes[0],),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=omitted_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_refuses_two_writes_for_one_predecessor(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressWrites,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:duplicate-predecessor",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (write,) = outcome.writes
        (address_outcome,) = outcome.address_outcomes
        assert type(address_outcome) is StandaloneEventAddressWrites
        duplicate_outcome = replace(
            outcome,
            writes=(write, write),
            address_outcomes=(replace(address_outcome, write_count=2),),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=duplicate_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    @pytest.mark.parametrize(
        "failure_point",
        ("changed_fields", "row_account"),
    )
    def test_standalone_event_staging_failure_preserves_exact_workspace_state(
        self,
        failure_point: str,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id=f"event:publication:{failure_point}",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        before = self._standalone_workspace_state(workspace)

        def fail_changed_fields(
            _before: ProvisionVersion,
            _after: ProvisionVersion,
        ) -> tuple[str, ...]:
            raise RuntimeError("changed-fields staging failure")

        def fail_row_account(**_values: object) -> str:
            raise RuntimeError("row-account staging failure")

        with pytest.raises(RuntimeError, match="staging failure"):
            if failure_point == "changed_fields":
                workspace.apply_standalone_event_plan(
                    outcome,
                    _derive_changed_fields=fail_changed_fields,
                )
            else:
                workspace.apply_standalone_event_plan(
                    outcome,
                    _row_root=fail_row_account,
                )

        assert self._standalone_workspace_state(workspace) == before
        timeline = workspace.get_timeline(address)
        assert timeline is not None
        assert timeline.versions[0].expires == ""

    def test_standalone_event_ordinary_expiry_receipt_records_replacement_coordinates(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplied,
            StandaloneEventWriteBatch,
            TimelineSuccessorEnrichmentTransformation,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:ordinary-expiry-receipt",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch

        application = workspace.apply_standalone_event_plan(outcome)

        assert type(application) is StandaloneEventPlanApplied
        (receipt,) = application.transformation_receipts
        transformation = receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        assert (
            transformation.predecessor_output_occurrence_id
            != transformation.successor_output_occurrence_id
        )
        predecessor_receipt, successor_receipt = receipt.coordinate_receipts
        assert predecessor_receipt.output_occurrence_id == (
            transformation.predecessor_output_occurrence_id
        )
        assert predecessor_receipt.version_commitment == (
            transformation.predecessor_version_commitment
        )
        assert predecessor_receipt.before_coordinate == 0
        assert predecessor_receipt.after_coordinate is None
        assert successor_receipt.output_occurrence_id == (
            transformation.successor_output_occurrence_id
        )
        assert successor_receipt.version_commitment == (
            transformation.successor_version_commitment
        )
        assert successor_receipt.before_coordinate is None
        assert successor_receipt.after_coordinate == 0
        with pytest.raises(
            ValueError,
            match="requires predecessor and successor coordinate receipts",
        ):
            replace(receipt, coordinate_receipts=(successor_receipt,))

    def test_standalone_event_selector_failure_has_no_workspace_or_issue_effect(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_temporal_events as event_module
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:selector-failure",
            kind="expire",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        base_producer = self._base_producer(_ROOT_A)
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=event_module.plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(
            StandaloneEventOperationlessWriterSubject(
                event=event,
                event_producer=event_producer,
                target_statute="test/statute",
                authority_source=source,
                branch_context=branch_context_from_source(source),
                planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            )
        )
        before = (
            workspace.read_timelines(),
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        issue_product: list[object] = []

        def fail_selector(*_args: object, **_kwargs: object) -> Never:
            raise RuntimeError("selector failure witness")

        monkeypatch.setattr(
            event_module,
            "_latest_eligible_standalone_version",
            fail_selector,
        )
        with pytest.raises(RuntimeError, match="selector failure witness"):
            event_module.plan_standalone_temporal_event(request)

        after = (
            workspace.read_timelines(),
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        assert after == before
        assert issue_product == []

    def test_standalone_event_refuses_nonselected_same_group_operation_subject(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        operation_a = LegalOperation(
            op_id="operation:a",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            source=source,
            group_id="group:standalone",
        )
        operation_b = replace(
            operation_a,
            op_id="operation:b",
            sequence=1,
        )
        event = TemporalEvent(
            event_id="event:producer-for-other-operation",
            kind="expire",
            group_id="group:standalone",
            binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
        )
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation_a, operation_b),
        )
        operation_b_producer = self._standalone_operation_producer(
            input_population,
            coordinate=1,
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        base_producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_b_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventSelectedOperationWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            selected_operation=operation_b,
            selected_operation_producer=operation_b_producer,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
            ),
        )

    def test_standalone_event_refuses_false_operationless_authority_subject(
        self,
    ) -> None:
        from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanPreflightContradictionKind,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        operation = LegalOperation(
            op_id="operation:selected",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            source=source,
            group_id="group:standalone",
        )
        event = TemporalEvent(
            event_id="event:false-operationless",
            kind="expire",
            group_id="group:standalone",
            binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
        )
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation,),
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        operation_producer = self._standalone_operation_producer(
            input_population
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        base_producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=None,
            branch_context=DEFAULT_ENACTED_CONTEXT,
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventContradicted

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
            ),
        )

    def test_standalone_event_binding_refuses_event_id_sibling_population(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event_a = TemporalEvent(
            event_id="event:bound-population-a",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_b = replace(event_a, event_id="event:bound-population-b")
        assert timeline_temporal_event_occurrence_root(event_a) == (
            timeline_temporal_event_occurrence_root(event_b)
        )
        input_population_a = self._standalone_inputs(events=(event_a,))
        input_population_b = self._standalone_inputs(events=(event_b,))
        event_population_a = input_population_a.temporal_event_population
        event_population_b = input_population_b.temporal_event_population
        assert event_population_a.population_root != (
            event_population_b.population_root
        )
        assert event_population_a.input_account_root != (
            event_population_b.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event_a),
            input_root=event_population_a.input_account_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=event_population_a.input_account_root,
        )
        workspace.declare_producer_population(
            self._population(temporal_event=(event_producer,))
        )

        with pytest.raises(
            ValueError,
            match="does not match the workspace input account",
        ):
            workspace.bind_standalone_event_input_population(
                input_population_b,
                planner=plan_standalone_temporal_event,
            )

        workspace.bind_standalone_event_input_population(
            input_population_a,
            planner=plan_standalone_temporal_event,
        )

    def test_standalone_event_refuses_event_with_other_row_coordinate(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event_a = TemporalEvent(
            event_id="event:coordinate-a",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_b = replace(event_a, event_id="event:coordinate-b")
        assert timeline_temporal_event_occurrence_root(event_a) == (
            timeline_temporal_event_occurrence_root(event_b)
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event_a,
            seeded_versions=((address, self._version()),),
            input_events=(event_a, event_b),
            event_coordinate=1,
        )
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.EVENT_OCCURRENCE
            ),
        )

    def test_standalone_event_blank_target_binds_workspace_base_statute(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:blank-target-context",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
            subject_target="different/statute",
        )
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.TARGET_STATUTE
            ),
        )

    def test_standalone_event_selected_operation_provenance_is_exact(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.provenance import SourceAnchor
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanningContradictionKind,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:test/amendment",
                byte_offset=7,
                byte_len=11,
                quote_hash=_ROOT_B,
            ),
        )
        operation = LegalOperation(
            op_id="operation:source",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            source=source,
            group_id="group:standalone",
        )
        event = TemporalEvent(
            event_id="event:operation-provenance",
            kind="expire",
            group_id="group:standalone",
            binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
        )
        base_producer = self._base_producer(_ROOT_A)
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation,),
        )
        operation_producer = self._standalone_operation_producer(
            input_population
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventSelectedOperationWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            selected_operation=operation,
            selected_operation_producer=operation_producer,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventWriteBatch
        application = workspace.apply_standalone_event_plan(outcome)
        assert type(application) is StandaloneEventPlanApplied
        assert application.planning_outcome.request.subject == subject

        mismatched_subject = replace(
            subject,
            selected_operation=replace(operation, group_id="group:other"),
        )
        mismatched_request = replace(request, subject=mismatched_subject)
        contradicted = plan_standalone_temporal_event(mismatched_request)
        assert type(contradicted) is StandaloneEventContradicted
        assert (
            contradicted.contradiction.kind
            is StandaloneEventPlanningContradictionKind.SELECTED_OPERATION
        )
        from lawvm.core.timeline_output_verification import (
            TimelineOutputVerificationAgreement,
            verify_timeline_frozen_output,
        )

        frozen_product = workspace.finish().frozen_product
        verification = verify_timeline_frozen_output(frozen_product)
        assert type(verification) is TimelineOutputVerificationAgreement
        account = json.loads(frozen_product.output_account.canonical_preimage)
        (planning_input,) = account["standalone_planning_inputs"][
            "planning_inputs"
        ]
        selected = planning_input["authority_binding"][
            "selected_operation"
        ]
        assert selected["input_occurrence"]["occurrence_coordinate"] == 0
        assert selected["op_id"] == operation.op_id
        assert selected["source"]["statute_id"] == source.statute_id
        assert selected["selector_or_group"] == {
            "variant": "group",
            "group_id": operation.group_id,
        }
        assert selected["branch_context"] == {
            "authority_layer": source.authority_layer,
            "legal_status": source.legal_status,
            "branch_id": source.branch_id,
            "scenario_id": source.scenario_id,
        }
        identity = selected["operation_identity"]
        assert frozenset(identity) == frozenset(
            {
                "identity_schema",
                "occurrence_preimage",
                "occurrence_id",
                "residual_codes",
            }
        )
        assert identity["occurrence_id"] is None
        assert identity["residual_codes"] == [
            "occurrence_effect_moment_missing"
        ]
        occurrence_preimage = identity["occurrence_preimage"]
        assert occurrence_preimage["variant"] == "unresolved"
        assert occurrence_preimage["effect_body"] is None
        assert occurrence_preimage["predecessor"] is None
        assert occurrence_preimage["derivation"] is None


    def test_standalone_event_planning_outcome_grammar_is_closed(self) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import IRNode, IRNodeKind, OperationSource
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventCurrentOutput,
            StandaloneEventNoWrite,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanningRequest,
            StandaloneEventTimelineSnapshot,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventWriteBatch,
            TimelineProducedVersionOutputRole,
            _provision_version_root,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        other_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        first = replace(self._version(), source=source)
        alternate_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="alternate",
        )
        second = replace(
            first,
            content=alternate_content,
            content_hash=irnode_content_hash(alternate_content),
        )

        def request_for(
            event: TemporalEvent,
            *,
            versions: tuple[ProvisionVersion, ...] = (first,),
            subject_target: str = "test/statute",
        ) -> StandaloneEventPlanningRequest:
            producer = self._temporal_producer(
                timeline_temporal_event_occurrence_root(event)
            )
            output_ids = (_ROOT_A, _ROOT_B)
            return StandaloneEventPlanningRequest(
                subject=StandaloneEventOperationlessWriterSubject(
                    event=event,
                    event_producer=producer,
                    target_statute=subject_target,
                    authority_source=source,
                    branch_context=branch_context_from_source(source),
                    planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
                ),
                input_population=self._standalone_inputs(events=(event,)),
                timeline_snapshots=(
                    StandaloneEventTimelineSnapshot(
                        address=address,
                        outputs=tuple(
                            StandaloneEventCurrentOutput(
                                output_occurrence_id=output_ids[coordinate],
                                version_commitment=_provision_version_root(version),
                                output_role=(
                                    TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                                ),
                                version=version,
                            )
                            for coordinate, version in enumerate(versions)
                        ),
                    ),
                ),
            )

        write_event = TemporalEvent(
            event_id="event:write",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        no_write_event = replace(
            write_event,
            event_id="event:no-write",
            kind="commence",
        )
        unavailable_event = replace(
            write_event,
            event_id="event:unavailable",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(other_address,),
            ),
        )
        conflict_event = replace(
            write_event,
            event_id="event:withheld",
        )
        contradicted_event = replace(
            write_event,
            event_id="event:contradicted",
        )

        outcomes = (
            plan_standalone_temporal_event(request_for(write_event)),
            plan_standalone_temporal_event(request_for(no_write_event)),
            plan_standalone_temporal_event(request_for(unavailable_event)),
            plan_standalone_temporal_event(
                request_for(conflict_event, versions=(first, second))
            ),
            plan_standalone_temporal_event(
                request_for(
                    contradicted_event,
                    subject_target="test/other-statute",
                )
            ),
        )

        assert tuple(type(outcome) for outcome in outcomes) == (
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventContradicted,
        )

    def test_standalone_event_plan_carriers_are_frozen_slotted_and_kw_only(
        self,
    ) -> None:
        import inspect

        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressNoWrite,
            StandaloneEventAddressUnavailable,
            StandaloneEventAddressWithheld,
            StandaloneEventAddressWrites,
            StandaloneEventAppendVersion,
            StandaloneEventContradicted,
            StandaloneEventCurrentOutput,
            StandaloneEventNoWrite,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradiction,
            StandaloneEventPlanningContradiction,
            StandaloneEventPlanningInputPopulation,
            StandaloneEventPlanningRequest,
            StandaloneEventReplaceVersion,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventTimelineSnapshot,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventWriteBatch,
            TimelineChronologicalResealingTransformation,
            TimelineChronologicalResealWriterSubject,
            TimelineEnrichmentWriterSubject,
            TimelineMapCoordinateReceipt,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorEnrichmentTransformation,
            TimelineSuccessorReplacementTransformation,
            TimelineTransformationWriterReceipt,
        )

        carriers = (
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventCurrentOutput,
            StandaloneEventTimelineSnapshot,
            StandaloneEventPlanningInputPopulation,
            StandaloneEventPlanningRequest,
            StandaloneEventAddressWrites,
            StandaloneEventAddressNoWrite,
            StandaloneEventAddressWithheld,
            StandaloneEventAddressUnavailable,
            StandaloneEventAppendVersion,
            StandaloneEventReplaceVersion,
            StandaloneEventPlanningContradiction,
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
            StandaloneEventContradicted,
            TimelineChronologicalResealWriterSubject,
            TimelineEnrichmentWriterSubject,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorReplacementTransformation,
            TimelineSuccessorEnrichmentTransformation,
            TimelineChronologicalResealingTransformation,
            TimelineMapCoordinateReceipt,
            TimelineTransformationWriterReceipt,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradiction,
            StandaloneEventPlanApplicationContradicted,
        )
        for carrier in carriers:
            assert carrier.__dataclass_params__.frozen is True
            assert "__dict__" not in carrier.__slots__
            assert not hasattr(carrier, "__match_args__")
            assert all(
                parameter.kind is inspect.Parameter.KEYWORD_ONLY
                for parameter in inspect.signature(carrier).parameters.values()
            )

    def test_successor_replacement_transformation_binds_exact_preimage(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineSuccessorReplacementTransformation,
            _provision_version_root,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:replacement-carrier",
            kind="commence",
            effective="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event)
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        predecessor = self._version()
        successor = replace(predecessor, effective="2000-01-01")
        predecessor_commitment = _provision_version_root(predecessor)
        successor_commitment = _provision_version_root(successor)
        transformation = TimelineSuccessorReplacementTransformation(
            writer_subject=subject,
            address=address,
            predecessor_output_occurrence_id=_ROOT_A,
            predecessor_version_commitment=predecessor_commitment,
            predecessor_version=predecessor,
            successor_output_occurrence_id=_ROOT_B,
            successor_version_commitment=successor_commitment,
            successor_version=successor,
        )

        assert transformation.predecessor_version_commitment == (
            predecessor_commitment
        )
        assert transformation.successor_version_commitment == successor_commitment
        stale_commitment = (
            _ROOT_A if predecessor_commitment != _ROOT_A else _ROOT_B
        )
        with pytest.raises(ValueError, match="replacement predecessor commitment"):
            replace(
                transformation,
                predecessor_version_commitment=stale_commitment,
            )

    def test_chronological_reseal_records_exact_transformation(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineChronologicalResealingTransformation,
            TimelineMapWorkspace,
            _provision_version_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        later = self._version()
        earlier = replace(
            self._version(),
            effective="1980-01-01",
            enacted="1980-01-01",
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=later,
            producer=base_producer,
        )
        workspace.land_temporal_event_output(
            address=address,
            version=earlier,
            event_occurrence_ref=event_producer.event_occurrence_ref,
            event_occurrence_root=event_producer.event_occurrence_root,
        )
        before_slots = tuple(cast(Any, workspace)._state.slots[address])

        workspace.reseal_chronological_order(address)

        after_slots = tuple(cast(Any, workspace)._state.slots[address])
        assert tuple(slot.version for slot in after_slots) == (earlier, later)
        bundle = workspace.finish()
        assert len(bundle.transformation_receipts) == 1
        receipt = bundle.transformation_receipts[0]
        transformation = receipt.transformation
        assert type(transformation) is TimelineChronologicalResealingTransformation
        assert transformation.before_output_occurrence_ids == tuple(
            slot.output_key.key_root for slot in before_slots
        )
        assert transformation.before_version_commitments == tuple(
            _provision_version_root(slot.version) for slot in before_slots
        )
        assert transformation.after_output_occurrence_ids == tuple(
            slot.output_key.key_root for slot in after_slots
        )
        assert transformation.after_version_commitments == tuple(
            _provision_version_root(slot.version) for slot in after_slots
        )
        assert tuple(
            (item.before_coordinate, item.after_coordinate)
            for item in receipt.coordinate_receipts
        ) == ((1, 0), (0, 1))

    def test_serving_finish_detaches_shared_version_occurrences_independently(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        operation_producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        shared_version = self._version()
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=shared_version,
            producer=base_producer,
        )
        workspace.land_operation_primary(
            address=address,
            version=shared_version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        state = cast(Any, workspace)._state
        slots = tuple(state.slots[address])
        assert len({slot.output_key.key_root for slot in slots}) == 2
        assert all(slot.version is shared_version for slot in slots)
        assert state.handle_by_version_id[id(shared_version)] == (0, 1)

        workspace.reseal_all_chronological_orders()
        bundle = workspace.finish()

        timeline = bundle.timelines[address]
        assert len(timeline.versions) == 2
        assert all(version == shared_version for version in timeline.versions)
        assert timeline.versions[0] is not timeline.versions[1]
        assert all(version is not shared_version for version in timeline.versions)
        assert bundle.produced_version_population.row_count == 2
        assert len(bundle.join_populations.reconciliation_receipts) == 2
        assert bundle.transformation_receipts == ()

    def test_serving_standalone_event_uses_definition_time_planner_binding(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline as timeline_module
        import lawvm.core.timeline_temporal_events as event_module
        from lawvm.core.ir import IRNode, IRNodeKind, IRStatute, OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAuthoritySelection,
            StandaloneEventPlanningOutcome,
        )

        address = LegalAddress(path=(("section", "1"),))
        section = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="definition-time planner",
        )
        base = IRStatute(
            statute_id="test/definition-time-planner",
            title="Definition-time planner",
            body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
        )
        source = OperationSource(
            statute_id="test/definition-time-planner-amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:definition-time-planner",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
            source=source,
        )
        baseline_planning: list[StandaloneEventPlanningOutcome] = []
        baseline_timelines = timeline_module.compile_timelines(
            base,
            [],
            base_date="1990-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=baseline_planning,
        )
        planner_replacement_calls = 0
        authority_replacement_calls = 0

        def replacement_planner(_request: object) -> Never:
            nonlocal planner_replacement_calls
            planner_replacement_calls += 1
            raise AssertionError("replacement planner binding was traversed")

        def suppressing_authority_binding(
            _event: object,
            _operations: object,
            *,
            event_occurrence_coordinate: int = 0,
        ) -> StandaloneEventAuthoritySelection:
            nonlocal authority_replacement_calls
            authority_replacement_calls += 1
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=None,
                selected_operation_occurrence_coordinate=None,
            )

        monkeypatch.setattr(
            event_module,
            "plan_standalone_temporal_event",
            replacement_planner,
        )
        monkeypatch.setattr(
            timeline_module,
            "plan_standalone_temporal_event",
            replacement_planner,
        )
        monkeypatch.setattr(
            timeline_module,
            "_temporal_event_authority_binding",
            suppressing_authority_binding,
        )

        observed_planning: list[StandaloneEventPlanningOutcome] = []
        timelines = timeline_module.compile_timelines(
            base,
            [],
            base_date="1990-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=observed_planning,
        )

        assert planner_replacement_calls == 0
        assert authority_replacement_calls == 0
        assert observed_planning == baseline_planning
        assert timelines == baseline_timelines
        assert len(observed_planning) == 1
        (version,) = timelines[address].versions
        assert version.expires == "2000-01-01"
        assert version.variant_kind == "temporary"

    def test_serving_same_group_authority_uses_definition_time_binding(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline as timeline_module
        from lawvm.core.ir import (
            IRNode,
            IRNodeKind,
            IRStatute,
            LegalOperation,
            OperationSource,
            StructuralAction,
        )
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAuthoritySelection,
            StandaloneEventPlanningOutcome,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        base = IRStatute(
            statute_id="test/definition-time-authority-selection",
            title="Definition-time authority selection",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        text="base",
                    ),
                ),
            ),
        )
        source_a = OperationSource(
            statute_id="test/definition-time-authority-a",
            enacted="2019-01-01",
        )
        source_b = OperationSource(
            statute_id="test/definition-time-authority-b",
            enacted="2019-06-01",
        )
        operation_a = LegalOperation(
            op_id="operation:a",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="operation a",
            ),
            source=source_a,
            group_id="group:definition-time-authority",
        )
        operation_b = LegalOperation(
            op_id="operation:b",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=1,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="operation b",
            ),
            source=source_b,
            group_id="group:definition-time-authority",
        )
        event = TemporalEvent(
            event_id="event:definition-time-authority",
            kind="expire",
            expires="2020-01-01",
            group_id="group:definition-time-authority",
            binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
        )
        baseline_planning: list[StandaloneEventPlanningOutcome] = []
        baseline_timelines = timeline_module.compile_timelines(
            base,
            [operation_a, operation_b],
            base_date="2018-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=baseline_planning,
        )
        replacement_calls = 0

        def redirecting_authority_binding(
            _event: object,
            _operations: object,
            *,
            event_occurrence_coordinate: int = 0,
        ) -> StandaloneEventAuthoritySelection:
            nonlocal replacement_calls
            replacement_calls += 1
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=source_b,
                selected_operation_occurrence_coordinate=1,
            )

        monkeypatch.setattr(
            timeline_module,
            "_temporal_event_authority_binding",
            redirecting_authority_binding,
        )
        observed_planning: list[StandaloneEventPlanningOutcome] = []
        timelines = timeline_module.compile_timelines(
            base,
            [operation_a, operation_b],
            base_date="2018-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=observed_planning,
        )

        assert replacement_calls == 0
        assert observed_planning == baseline_planning
        assert timelines == baseline_timelines
        assert len(observed_planning) == 1
        outcome = observed_planning[0]
        assert type(outcome) is StandaloneEventWriteBatch
        subject = outcome.request.subject
        assert type(subject) is StandaloneEventSelectedOperationWriterSubject
        assert subject.selected_operation is operation_a
        assert subject.authority_source is source_a
        assert (
            subject.selected_operation_producer.input_occurrence_ref.occurrence_coordinate
            == 0
        )
        assert all(
            version.expires == "2020-01-01"
            for version in timelines[address].versions
        )

    def test_serving_standalone_event_route_has_no_mutable_map_or_callback(self) -> None:
        import ast
        from pathlib import Path

        core = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core"
        timeline_tree = ast.parse((core / "timeline.py").read_text(encoding="utf-8"))
        occurrence_tree = ast.parse((core / "timeline_occurrence.py").read_text(encoding="utf-8"))
        event_tree = ast.parse((core / "timeline_temporal_events.py").read_text(encoding="utf-8"))
        event_functions = {node.name: node for node in event_tree.body if isinstance(node, ast.FunctionDef)}
        expected_definition_time_captures = {
            "plan_standalone_temporal_event": ("_validate_subject",),
        }
        for name, expected_captures in expected_definition_time_captures.items():
            function = event_functions[name]
            assert tuple(argument.arg for argument in function.args.args) == ("request",)
            assert tuple(argument.arg for argument in function.args.kwonlyargs) == expected_captures
            assert all(isinstance(default, ast.Name) for default in function.args.kw_defaults)
            assert function.args.vararg is None
            assert function.args.kwarg is None
        forbidden_keywords = {
            "issue_sink",
            "record_issue",
            "timelines",
            "latest_eligible_version_without_scope",
            "latest_substantive_version_at_or_before",
        }
        planner_calls = tuple(
            node
            for tree in (timeline_tree, event_tree)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id
            in {
                "plan_standalone_temporal_event",
                "_standalone_event_planner",
                "_planner",
            }
        )
        assert planner_calls
        assert all(len(call.args) == 1 for call in planner_calls)
        assert all(
            forbidden_keywords.isdisjoint(keyword.arg for keyword in call.keywords if keyword.arg is not None)
            for call in planner_calls
        )
        assert "apply_standalone_temporal_event" not in event_functions
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "sync_slots_after_external_timeline_mutation"
            for node in ast.walk(occurrence_tree)
        )
        workspace_class = next(
            node
            for node in occurrence_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "TimelineMapWorkspace"
        )
        plan_application = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "apply_standalone_event_plan"
        )
        publication = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "_publish_standalone_event_workspace"
        )
        application_state_assignments = tuple(
            node
            for node in ast.walk(plan_application)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == "_state" for target in node.targets)
        )
        assert application_state_assignments == ()
        publication_state_assignments = tuple(
            node
            for node in ast.walk(publication)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == "_state" for target in node.targets)
        )
        assert publication_state_assignments == ()
        assert (
            sum(
                1
                for node in ast.walk(publication)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_publish_candidate"
            )
            == 1
        )
        state_publication = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "_publish_candidate"
        )
        state_assignments = tuple(
            node
            for node in ast.walk(state_publication)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == "_state" for target in node.targets)
        )
        assert len(state_assignments) == 1
        assert isinstance(state_assignments[0].value, ast.Name)
        assert state_assignments[0].value.id == "candidate"

    def test_ops_first_serving_map_has_one_workspace_writer_owner(self) -> None:
        import ast
        from pathlib import Path

        core = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core"
        timeline_tree = ast.parse((core / "timeline.py").read_text(encoding="utf-8"))
        occurrence_tree = ast.parse((core / "timeline_occurrence.py").read_text(encoding="utf-8"))
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(timeline_tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent

        def enclosing_function(node: ast.AST) -> str | None:
            current: ast.AST | None = node
            while current is not None:
                if isinstance(current, ast.FunctionDef):
                    return current.name
                current = parents.get(current)
            return None

        serving_calls: set[str] = set()
        private_calls_by_owner: dict[str, set[str]] = {
            "_apply_checked_contribution_history": set(),
            "_apply_checked_contribution_history_accounts": set(),
        }
        for node in ast.walk(timeline_tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "map_workspace"
            ):
                continue
            owner = enclosing_function(node)
            if owner is not None and owner in private_calls_by_owner:
                private_calls_by_owner[owner].add(node.func.attr)
            else:
                serving_calls.add(node.func.attr)
        assert private_calls_by_owner == {
            "_apply_checked_contribution_history": set(),
            "_apply_checked_contribution_history_accounts": {
                "declare_contribution_zero_output_terminal_accounts",
                "land_committed_contribution_primary",
            },
        }
        singular_owner = next(
            node
            for node in timeline_tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_apply_checked_contribution_history"
        )
        singular_delegations = [
            node
            for node in ast.walk(singular_owner)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_apply_checked_contribution_history_accounts"
        ]
        assert len(singular_delegations) == 1
        (singular_delegation,) = singular_delegations
        assert tuple(
            ast.dump(argument, include_attributes=False)
            for argument in singular_delegation.args
        ) == (
            "Name(id='map_workspace', ctx=Load())",
            "Tuple(elts=[Name(id='account', ctx=Load())], ctx=Load())",
            "Name(id='producers', ctx=Load())",
        )
        assert not singular_delegation.keywords
        assert serving_calls == {
            "apply_standalone_event_plan",
            "bind_standalone_event_input_population",
            "bind_history_composition_projection",
            "build_standalone_event_planning_request",
            "contains_address",
            "declare_producer_population",
            "finish",
            "get_timeline",
            "install_empty_timeline",
            "iter_timeline_items",
            "land_ancestor_derived_descendant",
            "land_operation_primary",
            "land_payload_descendant",
            "land_renumber_destination",
            "land_renumber_source",
            "read_timelines",
            "reseal_all_chronological_orders",
            "seed_base_structural_version",
            "seed_base_title_or_facet_version",
        }

        def rooted_name(node: ast.expr) -> str | None:
            current = node
            while isinstance(current, (ast.Attribute, ast.Subscript)):
                current = current.value
            return current.id if isinstance(current, ast.Name) else None

        serving_target_mutations: list[str] = []
        for node in ast.walk(timeline_tree):
            targets: tuple[ast.expr, ...] = ()
            if isinstance(node, ast.Assign):
                targets = tuple(node.targets)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                targets = (node.target,)
            elif isinstance(node, ast.Delete):
                targets = tuple(node.targets)
            for target in targets:
                if not isinstance(target, (ast.Attribute, ast.Subscript)):
                    continue
                if rooted_name(target) == "map_workspace":
                    if isinstance(target, ast.Attribute):
                        serving_target_mutations.append(target.attr)
                    else:
                        serving_target_mutations.append(f"subscript:{cast(ast.stmt, node).lineno}")
        assert serving_target_mutations == ["_input_account_root"]

        workspace_class = next(
            node
            for node in occurrence_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "TimelineMapWorkspace"
        )
        state_assignments_by_method: dict[str, int] = {}
        for method in workspace_class.body:
            if not isinstance(method, ast.FunctionDef):
                continue
            assignments = tuple(
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and target.attr == "_state"
                    for target in node.targets
                )
            )
            if assignments:
                state_assignments_by_method[method.name] = len(assignments)
        assert state_assignments_by_method == {
            "__init__": 1,
            "_publish_candidate": 1,
        }
        direct_active_collection_stores = tuple(
            node.lineno
            for node in ast.walk(workspace_class)
            if isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == "self"
            and node.value.attr == "_state"
        )
        assert direct_active_collection_stores == ()

        deleted_predecessor_methods = {
            "apply_legacy_temporal_event_without_produced_rows",
            "sync_slots_after_external_timeline_mutation",
            "_sync_timeline_from_slots",
            "_sync_all_timelines_from_slots",
            "_replace_slot_version",
        }
        by_name = {method.name: method for method in workspace_class.body if isinstance(method, ast.FunctionDef)}
        assert deleted_predecessor_methods.isdisjoint(by_name)
        forbidden_predecessor_calls = {
            "sync_slots_after_external_timeline_mutation",
            "_sync_timeline_from_slots",
            "_sync_all_timelines_from_slots",
            "_replace_slot_version",
        }
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in forbidden_predecessor_calls
            for node in ast.walk(timeline_tree)
        )

    def test_finish_without_declared_population_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.finish()
        workspace.declare_producer_population(self._population())
        assert workspace.finish().produced_version_population.row_count == 0

    def test_empty_shell_then_finish_without_declaration_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        address = LegalAddress(path=(("section", "1"),))
        workspace.install_empty_timeline(address)
        before_refusal = workspace.read_timelines()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.finish()
        assert workspace.read_timelines() == before_refusal

    def test_declared_but_unwritten_producer_keeps_zero_output_join(self) -> None:
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineMapWorkspace,
        )

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_B,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
            candidate_occurrence_root=_ROOT_B,
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=LegalAddress(path=(("section", "1"),)),
            version=self._version(),
            producer=base_producer,
        )
        bundle = workspace.finish()
        joins = bundle.join_populations.production_joins
        assert len(joins) == 2
        by_root = {join.producer.producer_root: join for join in joins}
        assert by_root[base_producer.producer_root].output_count == 1
        assert by_root[operation_producer.producer_root].output_count == 0
        assert len(bundle.join_populations.reconciliation_receipts) == 1

    def test_declared_population_is_exposed_and_root_is_membership_bound(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        population = self._population(base=(producer,))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(population)
        assert workspace.declared_producer_population is population
        same = self._population(base=(self._base_producer(_ROOT_A),))
        assert same.population_root == population.population_root
        different = self._population(base=(self._base_producer(_ROOT_B),))
        assert different.population_root != population.population_root

    def test_enrichment_refuses_a_declared_non_temporal_producer(self) -> None:
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineMapWorkspace,
        )

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_B,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
            candidate_occurrence_root=_ROOT_B,
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=base_producer,
        )
        with pytest.raises(
            TypeError, match="exact TemporalEventVersionProducer"
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=self._version(),
                temporal_event_producer=operation_producer,  # ty: ignore[invalid-argument-type]
                creator_producer_root=base_producer.producer_root,
            )
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        rows = bundle.produced_version_population.rows
        assert len(rows) == 1
        assert rows[0].final_version is version
        assert rows[0].enrichment_chain_root is None
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[operation_producer.producer_root].output_count == 0
        assert by_root[operation_producer.producer_root].enrichment_count == 0
        assert by_root[base_producer.producer_root].output_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1

    def test_workspace_refuses_copy_serialization_and_shared_state_writers(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first = TimelineMapWorkspace()
        with pytest.raises(copy.Error, match="shallow"):
            copy.copy(first)
        with pytest.raises(copy.Error, match="deep"):
            copy.deepcopy(first)
        with pytest.raises(TypeError):
            pickle.dumps(first)
        with pytest.raises(TypeError):
            cast(Any, TimelineMapWorkspace)(timelines={})

        second = TimelineMapWorkspace()
        first_private = cast(Any, first)
        second_private = cast(Any, second)
        assert first_private._state is not second_private._state
        assert first_private._owner is not second_private._owner
        second_private._state = first_private._state
        with pytest.raises(RuntimeError, match="does not own"):
            second.install_empty_timeline(
                LegalAddress(path=(("section", "2"),))
            )

        address = LegalAddress(path=(("section", "1"),))
        first.install_empty_timeline(address)
        assert first.contains_address(address)

    @pytest.mark.parametrize(
        "pathology",
        ("missing", "duplicate", "extra_locally_valid"),
    )
    def test_finish_refuses_non_total_zero_output_join_population(
        self,
        pathology: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        state = cast(Any, workspace)._state
        if pathology == "missing":
            state.production_joins.pop()
        elif pathology == "duplicate":
            state.production_joins.append(state.production_joins[0])
        else:
            other_workspace = TimelineMapWorkspace()
            other_workspace.declare_producer_population(
                self._population(base=(self._base_producer(_ROOT_B),))
            )
            other_join = cast(Any, other_workspace)._state.production_joins[0]
            state.production_joins.append(other_join)
        before = self._standalone_workspace_state(workspace)

        with pytest.raises(
            ValueError,
            match="exactly one production join",
        ):
            workspace.finish()

        assert self._standalone_workspace_state(workspace) == before
        assert not cast(Any, workspace)._finished

    def test_finish_failure_does_not_close_the_workspace(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_totality(**_values: object) -> None:
            raise RuntimeError("finish totality failure")

        with pytest.raises(RuntimeError, match="totality failure"):
            workspace.finish(_require_totality=fail_totality)

        assert self._standalone_workspace_state(workspace) == before
        assert not cast(Any, workspace)._finished
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=producer,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    @pytest.mark.parametrize(
        "failure_stage",
        ("timeline_validation", "totality", "reconciliation"),
    )
    def test_finish_stage_mutation_is_detached_and_workspace_remains_usable(
        self,
        failure_stage: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first_producer = self._base_producer(_ROOT_A, coordinate=0)
        second_producer = self._base_producer(_ROOT_B, coordinate=1)
        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(first_producer, second_producer))
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=first_producer,
        )
        active_state = cast(Any, workspace)._state
        before = self._standalone_workspace_state(workspace)

        def mutate_timeline_validation_then_raise(
            timelines: Mapping[LegalAddress, ProvisionTimeline],
        ) -> Never:
            assert timelines is not active_state.timelines
            cast(dict[LegalAddress, ProvisionTimeline], timelines).clear()
            raise RuntimeError("detached timeline-validation failure")

        def mutate_totality_then_raise(**values: object) -> Never:
            row_drafts = cast(list[object], values["row_drafts"])
            assert row_drafts is not active_state.row_drafts
            assert all(
                detached is not active
                for detached, active in zip(
                    row_drafts,
                    active_state.row_drafts,
                    strict=True,
                )
            )
            row_drafts.clear()
            raise RuntimeError("detached totality failure")

        def mutate_reconciliation_then_raise(
            slots: object,
            _population: object,
        ) -> Never:
            detached_slots = cast(
                dict[LegalAddress, list[object]],
                slots,
            )
            assert detached_slots is not active_state.slots
            assert detached_slots[first_address] is not (
                active_state.slots[first_address]
            )
            detached_slots[first_address].clear()
            raise RuntimeError("detached reconciliation failure")

        with pytest.raises(RuntimeError, match="detached .* failure"):
            if failure_stage == "timeline_validation":
                workspace.finish(
                    _validate_timeline_map=(
                        mutate_timeline_validation_then_raise
                    )
                )
            elif failure_stage == "totality":
                workspace.finish(
                    _require_totality=mutate_totality_then_raise
                )
            else:
                workspace.finish(
                    _reconcile=mutate_reconciliation_then_raise
                )

        assert cast(Any, workspace)._state is active_state
        assert self._standalone_workspace_state(workspace) == before
        workspace.seed_base_structural_version(
            address=second_address,
            version=self._version(),
            producer=second_producer,
        )
        state_before_successful_finish = cast(Any, workspace)._state
        bundle = workspace.finish()
        assert cast(Any, workspace)._state is not (
            state_before_successful_finish
        )
        assert bundle.produced_version_population.row_count == 2

    @pytest.mark.parametrize(
        "failure_point",
        ("subject", "row_account", "map_landing", "producer_join"),
    )
    def test_base_landing_preflight_failure_is_atomic(
        self,
        failure_point: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_stage(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError(f"{failure_point} preflight failure")

        with pytest.raises(RuntimeError, match="preflight failure"):
            if failure_point == "subject":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _build_subject=fail_stage,
                )
            elif failure_point == "row_account":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _row_root=fail_stage,
                )
            elif failure_point == "map_landing":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _prepare_landing=fail_stage,
                )
            else:
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _add_base_row=fail_stage,
                )

        assert self._standalone_workspace_state(workspace) == before
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=producer,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    def test_operation_landing_join_failure_is_atomic(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_join(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError("operation join failure")

        with pytest.raises(RuntimeError, match="operation join failure"):
            workspace._land_operation_role(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_B,
                operation_occurrence_root=_ROOT_B,
                execution_terminal_receipt_root=_ROOT_B,
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
                _add_output_row=fail_join,
            )

        assert self._standalone_workspace_state(workspace) == before
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    @pytest.mark.parametrize(
        "failure_point",
        ("carrier", "row_account", "creator_join", "event_join"),
    )
    def test_enrichment_preflight_failure_is_atomic(
        self,
        failure_point: str,
    ) -> None:
        base_producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        before_version = self._version()
        after_version = replace(before_version, expires="2000-01-01")
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=before_version,
            producer=base_producer,
        )
        before = self._standalone_workspace_state(workspace)

        def fail_stage(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError(f"{failure_point} enrichment failure")

        with pytest.raises(RuntimeError, match="enrichment failure"):
            if failure_point == "carrier":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _enrichment_join_type=cast(Any, fail_stage),
                )
            elif failure_point == "row_account":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _row_root=fail_stage,
                )
            elif failure_point == "creator_join":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _replace_output_row=fail_stage,
                )
            else:
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _add_enrichment=fail_stage,
                )

        assert self._standalone_workspace_state(workspace) == before
        workspace.enrich_landed_version(
            address=address,
            occurrence_handle=0,
            before_version=before_version,
            after_version=after_version,
            temporal_event_producer=event_producer,
            creator_producer_root=base_producer.producer_root,
        )
        assert len(workspace.finish().join_populations.enrichment_joins) == 1

    def test_reseal_all_preflight_failure_preserves_multi_address_batch(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            _provision_version_root,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_base = self._base_producer(_ROOT_A, coordinate=0)
        second_base = self._base_producer(_ROOT_B, coordinate=1)
        first_operation = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        second_operation = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
            coordinate=1,
        )
        first_later = self._version()
        second_later = self._version()
        first_earlier = replace(
            self._version(),
            effective="1980-01-01",
            enacted="1980-01-01",
        )
        second_earlier = replace(
            self._version(),
            effective="1981-01-01",
            enacted="1981-01-01",
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(first_base, second_base),
                operation=(first_operation, second_operation),
            )
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=first_later,
            producer=first_base,
        )
        workspace.seed_base_structural_version(
            address=second_address,
            version=second_later,
            producer=second_base,
        )
        workspace.land_operation_primary(
            address=first_address,
            version=first_earlier,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        workspace.land_operation_primary(
            address=second_address,
            version=second_earlier,
            occurrence_coordinate=1,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        before = self._standalone_workspace_state(workspace)

        def fail_second_address(version: ProvisionVersion) -> str:
            if version is second_earlier:
                raise RuntimeError("second-address reseal failure")
            return _provision_version_root(version)

        with pytest.raises(RuntimeError, match="second-address reseal failure"):
            workspace.reseal_all_chronological_orders(
                _version_root=fail_second_address
            )

        assert self._standalone_workspace_state(workspace) == before
        workspace.reseal_all_chronological_orders()
        first_timeline = workspace.get_timeline(first_address)
        second_timeline = workspace.get_timeline(second_address)
        assert first_timeline is not None
        assert second_timeline is not None
        assert first_timeline.versions == (
            first_earlier,
            first_later,
        )
        assert second_timeline.versions == (
            second_earlier,
            second_later,
        )
        bundle = workspace.finish()
        assert len(bundle.transformation_receipts) == 2

    def test_finished_workspace_closes_every_writer_before_argument_reads(
        self,
    ) -> None:
        import ast
        from pathlib import Path

        from lawvm.core.timeline_occurrence import (
            CommittedContributionVersionProducer,
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        contribution_producer = CommittedContributionVersionProducer(
            contribution_occurrence_root=_ROOT_A
        )
        population = self._population(base=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(population)
        state = cast(Any, workspace)._state
        candidate = state.detached()
        bundle = workspace.finish()

        calls: dict[str, Callable[[], object]] = {
            "_publish_candidate": lambda: workspace._publish_candidate(
                expected_state=state,
                candidate=candidate,
            ),
            "declare_producer_population": lambda: workspace.declare_producer_population(population),
            "bind_standalone_event_input_population": lambda: workspace.bind_standalone_event_input_population(
                cast(Any, None),
                planner=cast(Any, None),
            ),
            "install_empty_timeline": lambda: workspace.install_empty_timeline(address),
            "_publish_standalone_event_workspace": lambda: workspace._publish_standalone_event_workspace(
                expected_state=state,
                candidate=candidate,
                application=cast(Any, None),
                transformation_receipts=(),
            ),
            "apply_standalone_event_plan": lambda: workspace.apply_standalone_event_plan(cast(Any, None)),
            "_seed_base_version": lambda: workspace._seed_base_version(
                address=address,
                version=version,
                producer=producer,
                seed_kind="structural",
                output_role=(TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED),
            ),
            "seed_base_structural_version": lambda: workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            ),
            "seed_base_title_or_facet_version": lambda: workspace.seed_base_title_or_facet_version(
                address=address,
                version=version,
                producer=producer,
            ),
            "_land_operation_role": lambda: workspace._land_operation_role(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            ),
            "land_operation_primary": lambda: workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_payload_descendant": lambda: workspace.land_payload_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_renumber_source": lambda: workspace.land_renumber_source(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_renumber_destination": lambda: workspace.land_renumber_destination(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_ancestor_derived_descendant": lambda: workspace.land_ancestor_derived_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_temporal_event_output": lambda: workspace.land_temporal_event_output(
                address=address,
                version=version,
                event_occurrence_ref=event_producer.event_occurrence_ref,
                event_occurrence_root=event_producer.event_occurrence_root,
            ),
            "land_committed_contribution_primary": (
                lambda: workspace.land_committed_contribution_primary(
                    qualified_output=cast(Any, None),
                    address=address,
                    version=version,
                    producer=contribution_producer,
                )
            ),
            "declare_contribution_zero_output_terminal_accounts": (
                lambda: workspace.declare_contribution_zero_output_terminal_accounts(
                    cast(Any, None)
                )
            ),
            "bind_history_composition_projection": (
                lambda: workspace.bind_history_composition_projection(
                    projection=cast(Any, None),
                    expectation=cast(Any, None),
                )
            ),
            "enrich_landed_version": lambda: workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=version,
                temporal_event_producer=event_producer,
                creator_producer_root=producer.producer_root,
            ),
            "reseal_chronological_order": lambda: workspace.reseal_chronological_order(address),
            "reseal_all_chronological_orders": lambda: workspace.reseal_all_chronological_orders(),
            "finish": lambda: workspace.finish(),
        }
        source = (Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core" / "timeline_occurrence.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        workspace_class = next(
            node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TimelineMapWorkspace"
        )
        observed_writers = {
            method.name
            for method in workspace_class.body
            if isinstance(method, ast.FunctionDef)
            and any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_writable_state"
                for node in ast.walk(method)
            )
        }
        assert set(calls) == observed_writers
        for call in calls.values():
            with pytest.raises(RuntimeError, match="finish"):
                call()
        with pytest.raises(RuntimeError, match="finish"):
            workspace.declare_contribution_zero_output_terminals(
                cast(Any, None)
            )

        assert workspace.read_timelines() == bundle.timelines
        assert workspace.iter_timeline_items() == ()
        assert not workspace.contains_address(address)
        frozen_read = workspace.read_timelines()
        with pytest.raises(TypeError):
            cast(Any, frozen_read)[address] = ProvisionTimeline(address=address)


class TestIntrinsicTimelineOutputSubjects:
    """Closed output subjects and stable keys carry intrinsic facts only."""

    @staticmethod
    def _version():
        return TestDeclaredProducerPopulation._version()

    @staticmethod
    def _population(**overrides):
        return TestDeclaredProducerPopulation._population(**overrides)

    @staticmethod
    def _base_producer(
        root: str,
        *,
        coordinate: int = 0,
        seed_kind: Literal["structural", "title_or_facet"] = "structural",
    ):
        return TestDeclaredProducerPopulation._base_producer(
            root,
            coordinate=coordinate,
            seed_kind=seed_kind,
        )

    @staticmethod
    def _operation_producer(
        root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        return TestDeclaredProducerPopulation._operation_producer(
            root,
            input_root=input_root,
            coordinate=coordinate,
        )

    @staticmethod
    def _temporal_producer(
        root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        return TestDeclaredProducerPopulation._temporal_producer(
            root,
            input_root=input_root,
            coordinate=coordinate,
        )

    def test_subject_union_has_exact_eight_lanes_and_refuses_wrong_producer(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineAncestorDerivedDescendantOutputSubject,
            TimelineBaseStructuralSeedOutputSubject,
            TimelineBaseTitleOrFacetSeedOutputSubject,
            TimelineOperationPrimaryOutputSubject,
            TimelinePayloadDescendantOutputSubject,
            TimelineRenumberDestinationOutputSubject,
            TimelineRenumberSourceOutputSubject,
            TimelineTemporalEventOutputSubject,
            TimelineProducedVersionOutputRole,
            _closed_output_subject_for_producer,
        )

        address = LegalAddress(path=(("section", "1"),))
        structural = self._base_producer(_ROOT_A)
        title = self._base_producer(_ROOT_B, seed_kind="title_or_facet")
        operation = self._operation_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        roles_and_producers = (
            (TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED, structural),
            (TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED, title),
            (TimelineProducedVersionOutputRole.OPERATION_PRIMARY, operation),
            (TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT, operation),
            (TimelineProducedVersionOutputRole.RENUMBER_SOURCE, operation),
            (TimelineProducedVersionOutputRole.RENUMBER_DESTINATION, operation),
            (
                TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
                operation,
            ),
            (TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT, event),
        )
        subjects = tuple(
            _closed_output_subject_for_producer(
                output_role=role,
                address=address,
                producer=producer,
            )
            for role, producer in roles_and_producers
        )
        assert tuple(type(subject) for subject in subjects) == (
            TimelineBaseStructuralSeedOutputSubject,
            TimelineBaseTitleOrFacetSeedOutputSubject,
            TimelineOperationPrimaryOutputSubject,
            TimelinePayloadDescendantOutputSubject,
            TimelineRenumberSourceOutputSubject,
            TimelineRenumberDestinationOutputSubject,
            TimelineAncestorDerivedDescendantOutputSubject,
            TimelineTemporalEventOutputSubject,
        )
        assert len({subject.identity_root for subject in subjects}) == 8
        with pytest.raises(TypeError, match="requires OperationVersionProducer"):
            _closed_output_subject_for_producer(
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
                address=address,
                producer=structural,
            )

    def test_input_coordinate_is_evicted_from_intrinsic_output_identity(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineProducerIdentityCollisionError,
            TimelineProducedVersionOutputRole,
            _closed_output_subject_for_producer,
            _compute_output_key,
        )

        first = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        second = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_B,
            coordinate=99,
        )
        assert first.input_occurrence_ref.to_wire() != second.input_occurrence_ref.to_wire()
        assert first.producer_root == second.producer_root

        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        first_subject = _closed_output_subject_for_producer(
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            address=address,
            producer=first,
        )
        second_subject = _closed_output_subject_for_producer(
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            address=address,
            producer=second,
        )
        assert first_subject.identity_root == second_subject.identity_root
        assert _compute_output_key(
            producer=first,
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            output_subject=first_subject,
            address=address,
            final_version=version,
        ).key_root == _compute_output_key(
            producer=second,
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            output_subject=second_subject,
            address=address,
            final_version=version,
        ).key_root
        with pytest.raises(
            TimelineProducerIdentityCollisionError,
            match="duplicate producer root",
        ):
            self._population(operation=(first, second))

        base_first = self._base_producer(_ROOT_A, coordinate=0)
        base_second = self._base_producer(_ROOT_A, coordinate=99)
        assert base_first.producer_root == base_second.producer_root
        event_first = self._temporal_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        event_second = self._temporal_producer(
            _ROOT_A,
            input_root=_ROOT_B,
            coordinate=99,
        )
        assert event_first.producer_root == event_second.producer_root

    def test_duplicate_output_key_refuses_before_operation_slot_mutation(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineOutputKeyCollisionError,
            TimelineProducedVersionPopulation,
        )

        producer = self._operation_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(
            TimelineOutputKeyCollisionError,
            match="duplicate intrinsic OutputKey",
        ):
            workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        row = bundle.produced_version_population.rows[0]
        with pytest.raises(TimelineOutputKeyCollisionError):
            TimelineProducedVersionPopulation(
                rows=(row, dc_replace(row, population_coordinate=1)),
                row_count=2,
                population_root=_ROOT_A,
            )

    def test_same_value_and_address_remain_distinct_for_distinct_producers(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first = self._operation_producer(_ROOT_A, coordinate=0)
        second = self._operation_producer(_ROOT_B, coordinate=1)
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(first, second))
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        for coordinate, root in ((0, _ROOT_A), (1, _ROOT_B)):
            workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=coordinate,
                candidate_occurrence_root=root,
                operation_occurrence_root=root,
                execution_terminal_receipt_root=root,
            )
        bundle = workspace.finish()
        assert bundle.timelines[address].versions == (version, version)
        rows = bundle.produced_version_population.rows
        assert len({row.output_key.key_root for row in rows}) == 2
        assert len(bundle.join_populations.reconciliation_receipts) == 2

    def test_malformed_base_refuses_before_slot_or_map_mutation(self) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        malformed = dc_replace(self._version(), content_hash=_ROOT_B)
        with pytest.raises(ValueError, match="content_hash does not match"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=malformed,
                producer=producer,
            )
        assert dict(workspace.read_timelines()) == {}
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 0
        assert bundle.join_populations.production_joins[0].output_count == 0

    def test_base_producer_refuses_projection_incongruent_lane_string(self) -> None:
        from lawvm.core.timeline_occurrence import BaseVersionProducer

        class ComparisonEqualLane(str):
            def __eq__(self, other: object) -> bool:
                return other == "structural"

            __hash__ = str.__hash__

        lane = ComparisonEqualLane("alternate")
        assert lane == "structural"
        with pytest.raises(TypeError, match="seed_kind must be an exact str"):
            BaseVersionProducer(
                input_occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=_ROOT_A,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=0,
                ),
                base_occurrence_root=_ROOT_A,
                terminal_receipt_root=_ROOT_A,
                seed_kind=cast(Any, lane),
            )

    def test_enrichment_admission_compares_complete_canonical_content(self) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            _enrichment_changed_fields,
        )

        def version_with_flag(flag: bool | int) -> ProvisionVersion:
            content = IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="same text",
                attrs={"flag": flag},
            )
            return ProvisionVersion(
                effective="1990-01-01",
                enacted="1990-01-01",
                content=content,
                content_hash=irnode_content_hash(content),
            )

        stored = version_with_flag(True)
        supplied_before = version_with_flag(1)
        supplied_after = dc_replace(supplied_before, expires="2000-01-01")
        assert stored == supplied_before

        base = self._base_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(base,), temporal_event=(event,))
        )
        workspace.seed_base_structural_version(
            address=address,
            version=stored,
            producer=base,
        )
        with pytest.raises(
            ValueError,
            match="exact current slot version under canonical projection",
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=supplied_before,
                after_version=supplied_after,
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        with pytest.raises(
            ValueError,
            match="outside expires/variant_kind",
        ):
            _enrichment_changed_fields(stored, supplied_after)

        bundle = workspace.finish()
        retained = bundle.timelines[address].versions[0]
        assert retained.content is not None
        assert retained.content.attrs["flag"] is True
        assert bundle.join_populations.enrichment_joins == ()

    def test_version_index_join_uses_derived_roots_without_generated_equality(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.timeline_occurrence import (
            _indexed_version_joins_enrichment_chain,
        )

        indexed = self._version()
        same_root = dc_replace(indexed)
        different_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="different",
        )
        different_root = dc_replace(
            indexed,
            content=different_content,
            content_hash=irnode_content_hash(different_content),
        )

        def replacement_equality(
            _left: ProvisionVersion,
            _right: object,
        ) -> bool:
            raise AssertionError("ProvisionVersion.__eq__ must not be traversed")

        monkeypatch.setattr(ProvisionVersion, "__eq__", replacement_equality)
        assert _indexed_version_joins_enrichment_chain(
            indexed,
            (same_root,),
            (),
        )
        assert not _indexed_version_joins_enrichment_chain(
            different_root,
            (same_root,),
            (),
        )

    def test_enrichment_refuses_wrong_creator_and_stale_current_preimage(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base = self._base_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        after = dc_replace(version, expires="2000-01-01")
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(base,), temporal_event=(event,))
        )
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=base,
        )
        unchanged = workspace.read_timelines()
        with pytest.raises(ValueError, match="creator root"):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=after,
                temporal_event_producer=event,
                creator_producer_root=_ROOT_B,
            )
        assert workspace.read_timelines() == unchanged
        with pytest.raises(ValueError, match="address does not match"):
            workspace.enrich_landed_version(
                address=LegalAddress(path=(("section", "2"),)),
                occurrence_handle=0,
                before_version=version,
                after_version=after,
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        assert workspace.read_timelines() == unchanged
        stale = dc_replace(version, effective="1991-01-01")
        with pytest.raises(ValueError, match="exact current slot version"):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=stale,
                after_version=dc_replace(stale, expires="2000-01-01"),
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        assert workspace.read_timelines() == unchanged
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.produced_version_population.rows[0].final_version == version

    def test_retained_output_carriers_have_no_handle_field(self) -> None:
        from dataclasses import fields, is_dataclass

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=LegalAddress(path=(("section", "1"),)),
            version=self._version(),
            producer=producer,
        )
        bundle = workspace.finish()

        def _assert_no_handle_field(value) -> None:
            if is_dataclass(value) and not isinstance(value, type):
                for carrier_field in fields(value):
                    assert "handle" not in carrier_field.name
                    _assert_no_handle_field(getattr(value, carrier_field.name))
            elif isinstance(value, tuple):
                for member in value:
                    _assert_no_handle_field(member)
            elif isinstance(value, Mapping):
                for key, member in value.items():
                    _assert_no_handle_field(key)
                    _assert_no_handle_field(member)

        _assert_no_handle_field(bundle)

    def test_private_handle_start_does_not_move_any_output_account_root(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        population = self._population(base=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def _finish_with_handle_start(handle_start: int):
            workspace = TimelineMapWorkspace()
            workspace.declare_producer_population(population)
            workspace._state.next_handle = handle_start
            workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            )
            return workspace.finish()

        first = _finish_with_handle_start(0)
        shifted = _finish_with_handle_start(41)
        assert first.timelines == shifted.timelines
        assert (
            first.produced_version_population.population_root
            == shifted.produced_version_population.population_root
        )
        assert (
            first.join_populations.production_join_population_root
            == shifted.join_populations.production_join_population_root
        )
        assert (
            first.join_populations.reconciliation_receipt_population_root
            == shifted.join_populations.reconciliation_receipt_population_root
        )
        first_receipt = first.join_populations.reconciliation_receipts[0]
        shifted_receipt = shifted.join_populations.reconciliation_receipts[0]
        assert first_receipt.map_occurrence == shifted_receipt.map_occurrence
        assert first_receipt.receipt_root == shifted_receipt.receipt_root

    def test_final_version_identity_excludes_legacy_operation_enumeration(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import ProvisionWriteOrigin
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._operation_producer(_ROOT_A)
        population = self._population(operation=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def _finish(*, sequence: int, op_id: str):
            enumerated_version = dc_replace(
                version,
                operation_sequence=sequence,
                replay_origin=ProvisionWriteOrigin(
                    op_id=op_id,
                    action=StructuralAction.REPLACE,
                    original_target=address,
                    landed_target=address,
                    resolved_effective=version.effective,
                ),
            )
            workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
            workspace.declare_producer_population(population)
            workspace.land_operation_primary(
                address=address,
                version=enumerated_version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
            return workspace.finish()

        first = _finish(sequence=1, op_id="batch:1")
        renumbered = _finish(sequence=99, op_id="batch:99")
        (first_row,) = first.produced_version_population.rows
        (renumbered_row,) = renumbered.produced_version_population.rows
        (first_receipt,) = first.join_populations.reconciliation_receipts
        (renumbered_receipt,) = renumbered.join_populations.reconciliation_receipts
        (first_version,) = first.timelines[address].versions
        (renumbered_version,) = renumbered.timelines[address].versions

        assert first_version.operation_sequence == 1
        assert renumbered_version.operation_sequence == 99
        assert first_version.replay_origin is not None
        assert renumbered_version.replay_origin is not None
        assert first_version.replay_origin.op_id == "batch:1"
        assert renumbered_version.replay_origin.op_id == "batch:99"
        assert first_row.output_key == renumbered_row.output_key
        assert first_row.row_identity == renumbered_row.row_identity
        assert first_row.row_root == renumbered_row.row_root
        assert (
            first.produced_version_population.population_root == renumbered.produced_version_population.population_root
        )
        assert first.join_populations == renumbered.join_populations
        assert first_receipt == renumbered_receipt

    def test_output_account_roots_do_not_commit_workspace_allocation_order(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first_producer = self._operation_producer(_ROOT_A, coordinate=0)
        second_producer = self._operation_producer(_ROOT_B, coordinate=1)
        population = self._population(
            operation=(first_producer, second_producer)
        )
        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        version = self._version()
        landings = {
            0: (first_address, _ROOT_A),
            1: (second_address, _ROOT_B),
        }

        def _finish(order: tuple[int, int]):
            workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
            workspace.declare_producer_population(population)
            for coordinate in order:
                address, root = landings[coordinate]
                workspace.land_operation_primary(
                    address=address,
                    version=version,
                    occurrence_coordinate=coordinate,
                    candidate_occurrence_root=root,
                    operation_occurrence_root=root,
                    execution_terminal_receipt_root=root,
                )
            return workspace.finish()

        forward = _finish((0, 1))
        reverse = _finish((1, 0))
        assert forward == reverse
        assert tuple(
            row.row_root for row in forward.produced_version_population.rows
        ) == tuple(
            sorted(
                row.row_root
                for row in forward.produced_version_population.rows
            )
        )
        assert tuple(
            row.population_coordinate
            for row in forward.produced_version_population.rows
        ) == tuple(range(forward.produced_version_population.row_count))
        assert tuple(
            join.join_root for join in forward.join_populations.production_joins
        ) == tuple(
            sorted(
                join.join_root
                for join in forward.join_populations.production_joins
            )
        )
        assert tuple(
            receipt.receipt_root
            for receipt in forward.join_populations.reconciliation_receipts
        ) == tuple(
            sorted(
                receipt.receipt_root
                for receipt in forward.join_populations.reconciliation_receipts
            )
        )

    def test_rebound_subject_constructor_is_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_rebound_validator_helper_and_constructor_are_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0
        validator_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        def _rebound_validation_helper(**_kwargs: Any) -> None:
            nonlocal validator_calls
            validator_calls += 1
            return None

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_validate_output_subject_for_producer_with_types",
            _rebound_validation_helper,
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert validator_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_rebound_outer_validator_and_constructor_are_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0
        validator_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        def _rebound_outer_validator(**_kwargs: Any) -> None:
            nonlocal validator_calls
            validator_calls += 1
            return None

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_validate_output_subject_for_producer",
            _rebound_outer_validator,
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert validator_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_output_identity_refuses_bool_ordinal_address_witness(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionRow,
            _closed_output_subject_for_producer,
            _compute_output_key,
            _compute_row_identity,
            _compute_row_root,
            _validate_output_key_against_row_fields,
        )

        integer_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
        )
        bool_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, True),),
        )
        producer = self._base_producer(_ROOT_A)
        version = self._version()
        role = TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
        subject = _closed_output_subject_for_producer(
            output_role=role,
            address=integer_address,
            producer=producer,
        )
        output_key = _compute_output_key(
            producer=producer,
            output_role=role,
            output_subject=subject,
            address=integer_address,
            final_version=version,
        )
        row_identity = _compute_row_identity(output_key=output_key)

        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _validate_output_key_against_row_fields(
                output_key=output_key,
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=bool_address,
                final_version=version,
            )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _compute_row_root(
                row_identity=row_identity,
                output_key=output_key,
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=bool_address,
                initial_version=version,
                final_version=version,
                enrichment_chain_root=None,
            )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            TimelineProducedVersionRow(
                producer=producer,
                output_role=role,
                output_subject=subject,
                output_key=output_key,
                address=bool_address,
                initial_version=version,
                final_version=version,
                row_identity=row_identity,
                row_root=_ROOT_A,
                population_coordinate=0,
            )

    def test_final_version_identity_refuses_nested_scalar_species(self) -> None:
        from lawvm.core.ir import (
            OperationSource,
            ProvisionWriteOrigin,
            ScopePredicate,
        )
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_occurrence import _provision_version_root

        class TextSubtype(str):
            pass

        bool_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, True),),
        )
        bool_origin = ProvisionWriteOrigin(
            op_id="origin:boolean-ordinal",
            action=StructuralAction.REPLACE,
            original_target=bool_address,
            landed_target=bool_address,
        )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _provision_version_root(
                replace(self._version(), replay_origin=bool_origin)
            )

        with pytest.raises(TypeError, match="OperationSource.statute_id"):
            _provision_version_root(
                replace(
                    self._version(),
                    source=OperationSource(
                        statute_id=TextSubtype("test/source-subtype")
                    ),
                )
            )
        with pytest.raises(TypeError, match="applicability dimension"):
            _provision_version_root(
                replace(
                    self._version(),
                    applicability=(
                        ScopePredicate(
                            dimension=TextSubtype("territory"),
                            includes=frozenset({"FI"}),
                        ),
                    ),
                )
            )
        with pytest.raises(TypeError, match="variant_kind must be an exact str"):
            _provision_version_root(
                replace(
                    self._version(),
                    variant_kind=cast(Any, TextSubtype("permanent")),
                )
            )
        with pytest.raises(
            TypeError,
            match="snapshot_ownership must be an exact str",
        ):
            _provision_version_root(
                replace(
                    self._version(),
                    snapshot_ownership=TextSubtype("unresolved"),
                )
            )

    def test_final_version_identity_uses_captured_replay_address_projector(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.ir import ProvisionWriteOrigin
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_addresses import legal_address_identity_token
        from lawvm.core.timeline_occurrence import _provision_version_root

        address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        )
        origin = ProvisionWriteOrigin(
            op_id="origin:captured-address-projector",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
        )
        version = replace(self._version(), replay_origin=origin)
        baseline = _provision_version_root(version)
        baseline_token = legal_address_identity_token(address)

        monkeypatch.setattr(
            LegalAddress,
            "__str__",
            lambda _address: "replacement-address-rendering",
        )
        assert legal_address_identity_token(address) == baseline_token
        assert _provision_version_root(version) == baseline

        def replacement_projection(_address: LegalAddress | None):
            raise AssertionError(
                "replacement address projection must not be traversed"
            )

        monkeypatch.setattr(
            occurrence_module,
            "_address_structural_identity",
            replacement_projection,
        )
        assert _provision_version_root(version) == baseline

    def test_output_identity_uses_captured_address_projector(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.ir_helpers as ir_helpers_module
        import lawvm.core.promotion_chain_carriers.execution_subject as subject_module
        from lawvm.core.ir import IRNode
        from lawvm.core.timeline_occurrence import (
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionRow,
            _closed_output_subject_for_producer,
            _compute_output_key,
            _compute_row_identity,
            _compute_row_root,
        )

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        role = TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED

        def build_row() -> TimelineProducedVersionRow:
            subject = _closed_output_subject_for_producer(
                output_role=role,
                address=address,
                producer=producer,
            )
            output_key = _compute_output_key(
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=address,
                final_version=version,
            )
            row_identity = _compute_row_identity(output_key=output_key)
            return TimelineProducedVersionRow(
                producer=producer,
                output_role=role,
                output_subject=subject,
                output_key=output_key,
                address=address,
                initial_version=version,
                final_version=version,
                row_identity=row_identity,
                row_root=_compute_row_root(
                    row_identity=row_identity,
                    output_key=output_key,
                    producer=producer,
                    output_role=role,
                    output_subject=subject,
                    address=address,
                    initial_version=version,
                    final_version=version,
                    enrichment_chain_root=None,
                ),
                population_coordinate=0,
            )

        baseline = build_row()

        def replacement_address_projection(_address: LegalAddress | None) -> None:
            raise AssertionError("the replacement projector must not be traversed")

        def replacement_irnode_to_text(_node: IRNode) -> str:
            raise AssertionError("the replacement text helper must not be traversed")

        monkeypatch.setattr(
            subject_module,
            "closed_address_projection",
            replacement_address_projection,
        )
        monkeypatch.setattr(
            ir_helpers_module,
            "irnode_to_text",
            replacement_irnode_to_text,
        )
        recomputed = build_row()
        assert recomputed.output_subject.identity_root == (
            baseline.output_subject.identity_root
        )
        assert recomputed.output_key.key_root == baseline.output_key.key_root
        assert recomputed.row_identity == baseline.row_identity
        assert recomputed.row_root == baseline.row_root

    def test_foreign_root_output_key_wrapper_is_closed_and_cross_checked(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            OutputKey,
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
            _TimelineProducedRowDraft,
            _compute_output_key,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def foreign_root_key(**kwargs: Any) -> OutputKey:
            return replace(
                _compute_output_key(**kwargs),
                producer_root=_ROOT_B,
            )

        def delegating_draft(**kwargs: Any) -> _TimelineProducedRowDraft:
            return _TimelineProducedRowDraft(
                **kwargs,
                _compute_key=occurrence_module._compute_output_key,
            )

        monkeypatch.setattr(
            occurrence_module,
            "_compute_output_key",
            foreign_root_key,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_TimelineProducedRowDraft",
            delegating_draft,
        )
        poisoned_workspace = TimelineMapWorkspace(
            input_account_root=_ROOT_A
        )
        poisoned_workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        with pytest.raises(
            ValueError,
            match="producer_root does not match row producer",
        ):
            poisoned_workspace.land_payload_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert poisoned_workspace.read_timelines() == {}
        assert (
            poisoned_workspace.finish().produced_version_population.row_count
            == 0
        )

        # Restoring only the captured draft class leaves the module-global
        # key wrapper rebound.  Definition-time capture keeps the ordinary
        # land-to-finish path on the original computation.
        monkeypatch.setattr(
            occurrence_module,
            "_TimelineProducedRowDraft",
            _TimelineProducedRowDraft,
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        bundle = workspace.finish()
        row, = bundle.produced_version_population.rows
        assert row.output_key.producer_root == row.producer.producer_root
        assert row.output_key.output_role is row.output_role
        assert row.output_key.output_subject_identity_root == (
            row.output_subject.identity_root
        )
        assert row.output_key.address == row.address

        mismatched_keys = (
            replace(row.output_key, producer_root=_ROOT_B),
            replace(
                row.output_key,
                output_role=TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
            ),
            replace(row.output_key, output_subject_identity_root=_ROOT_B),
            replace(
                row.output_key,
                address=LegalAddress(path=(("section", "2"),)),
            ),
            replace(row.output_key, final_version_root=_ROOT_B),
        )
        for mismatched_key in mismatched_keys:
            with pytest.raises(ValueError, match="output_key .* does not match"):
                replace(row, output_key=mismatched_key)

    def test_workspace_runtime_seal_blocks_install_slot_override_witness(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        def _raising_install_slot(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("an override must never reach a landing")

        with pytest.raises(TypeError, match="runtime-sealed"):
            type(
                "StatefulTimelineMapWorkspace",
                (cast(Any, TimelineMapWorkspace),),
                {"_install_slot": _raising_install_slot},
            )
        assert getattr(TimelineMapWorkspace, "__final__", False) is True
        assert not hasattr(TimelineMapWorkspace, "_install_slot")

    def test_rebinding_role_class_cannot_widen_subject_admission(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        monkeypatch.setattr(
            occurrence_module,
            "TimelinePayloadDescendantOutputSubject",
            TimelineOperationPrimaryOutputSubject,
        )
        workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        with pytest.raises(TypeError, match="exact type does not match"):
            workspace.land_payload_descendant(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert workspace.read_timelines() == {}





def test_temporal_event_projection_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.substrate.canonical_json import JsonValue

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/captured-temporal-event-projection",
        title="Captured temporal event projection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="retained"),
            ),
        ),
    )
    event = TemporalEvent(
        event_id="captured-temporal-event",
        kind="expire",
        expires="2000-01-01",
        source=OperationSource(
            statute_id="test/captured-temporal-event-source",
            expires="2000-01-01",
        ),
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(address,),
        ),
    )
    baseline = compile_timelines_ex(
        base,
        [],
        base_date="1990-01-01",
        temporal_events=(event,),
    )
    assert baseline.input_account is not None
    assert baseline.complete_history_input_account is not None
    original = occurrence_module._timeline_input_temporal_event_projection
    replacement_calls = 0

    def changed_kind(value: TemporalEvent) -> JsonValue:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(value)
        assert isinstance(projection, dict)
        return {**projection, "kind": "replacement-kind"}

    monkeypatch.setattr(
        occurrence_module,
        "_timeline_input_temporal_event_projection",
        changed_kind,
    )
    monkeypatch.setattr(
        timeline_module,
        "_timeline_input_temporal_event_projection",
        changed_kind,
    )
    compiled = compile_timelines_ex(
        base,
        [],
        base_date="1990-01-01",
        temporal_events=(event,),
    )
    assert compiled.input_account is not None
    assert compiled.complete_history_input_account is not None
    assert replacement_calls == 0
    assert (
        compiled.input_account.temporal_event_root
        == baseline.input_account.temporal_event_root
    )
    assert (
        compiled.complete_history_input_account.ordered_temporal_event_root
        == baseline.complete_history_input_account.ordered_temporal_event_root
    )
    assert compiled.timelines == baseline.timelines














def _ordinary_member_capture_subject():
    from lawvm.core.ir import IRNode, IRStatute, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/ordinary-member-capture",
        title="Ordinary member capture",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="ordinary-member-capture-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/ordinary-member-capture",
            effective="2024-01-01",
        ),
    )
    return base, operation
