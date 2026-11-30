"""Landing shares untouched timeline-map spines and skips repeated scans.

The observations are the published workspace: an untouched address keeps its
slot list and its map leaf, a finish callback can clear only its own map,
and a missed draft identity index is refused before publication.
"""

from dataclasses import FrozenInstanceError, replace
from typing import Any, Protocol, cast, runtime_checkable
from unittest.mock import patch

import pytest

from collections.abc import Mapping

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    BaseVersionProducer,
    OperationVersionProducer,
    TemporalEventVersionProducer,
    TimelineDeclaredProducerPopulation,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    _SharedOrderMap,
    _TimelineProducedRowDraft,
    _intrinsic_final_version_projection,
    _production_join_root,
)

_INPUT = "sha256:" + ("11" * 32)


@runtime_checkable
class _ClearableTimelineMap(Protocol):
    """Observed clear capability of the detached finish-validation map."""

    def clear(self) -> None: ...


def _account_root(index: int) -> str:
    return "sha256:" + (f"{index:02x}" * 32)


def _version(text: str, *, expires: str = "") -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective="1990-01-01",
        enacted="1990-01-01",
        expires=expires,
        content=content,
        content_hash=irnode_content_hash(content),
    )


def _operation(index: int) -> OperationVersionProducer:
    root = _account_root(index)
    return OperationVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=_INPUT,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=index,
        ),
        operation_occurrence_root=root,
        execution_terminal_receipt_root=root,
        candidate_occurrence_root=root,
    )


def _base(root: str, coordinate: int) -> BaseVersionProducer:
    return BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=coordinate,
        ),
        base_occurrence_root=root,
        terminal_receipt_root=root,
        seed_kind="structural",
    )


def _address(index: int) -> LegalAddress:
    return LegalAddress(path=(("section", str(index)),))


def _workspace(
    *producers: OperationVersionProducer,
) -> TimelineMapWorkspace:
    workspace = TimelineMapWorkspace(input_account_root=_INPUT)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=producers,
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    return workspace


def _land(
    workspace: TimelineMapWorkspace,
    producer: OperationVersionProducer,
    *,
    address: LegalAddress,
    version: ProvisionVersion,
) -> None:
    root = producer.operation_occurrence_root
    workspace.land_operation_primary(
        address=address,
        version=version,
        occurrence_coordinate=producer.input_occurrence_ref.occurrence_coordinate,
        candidate_occurrence_root=root,
        operation_occurrence_root=root,
        execution_terminal_receipt_root=root,
    )


def test_shared_order_map_keeps_insertion_order_and_untouched_leaves() -> None:
    """A detached map shares an untouched leaf until that key is replaced."""

    fresh: _SharedOrderMap[object, object] = _SharedOrderMap()
    assert not fresh
    stored: _SharedOrderMap[int, str] = _SharedOrderMap()
    for index in range(40):
        stored[index] = f"v{index}"
    assert list(dict(stored)) == list(range(40))
    assert [stored[index] for index in range(40)] == [f"v{index}" for index in range(40)]
    detached = stored.detached()
    leaf = stored._value_node(7)
    stored[3] = "replaced"
    assert stored._value_node(7) is leaf
    assert detached._value_node(7) is leaf
    assert detached[3] == "v3"
    assert stored[3] == "replaced"
    detached.clear()
    assert len(detached) == 0
    assert stored[3] == "replaced"
    assert len(stored) == 40

    class _Colliding:
        def __init__(self, name: str) -> None:
            self.name = name

        def __hash__(self) -> int:
            return 5

        def __eq__(self, other: object) -> bool:
            return isinstance(other, _Colliding) and self.name == other.name

    left = _Colliding("left")
    right = _Colliding("right")
    colliding: _SharedOrderMap[_Colliding, str] = _SharedOrderMap()
    colliding[left] = "L"
    colliding[right] = "R"
    assert colliding[left] == "L"
    assert colliding[right] == "R"
    assert list(colliding) == [left, right]


def test_shared_order_map_iteration_fails_loud_when_the_map_grows_or_clears() -> None:
    """Iteration binds the order when it starts; growth or clear mid-way raises.

    The former generator bound its order lazily on the first ``next`` and then
    silently finished over a stale order. Value replacement stays allowed.
    """

    stored: _SharedOrderMap[int, str] = _SharedOrderMap()
    for index in range(3):
        stored[index] = f"v{index}"

    started = iter(stored)
    stored[3] = "late"
    with pytest.raises(RuntimeError, match="changed size during iteration"):
        next(started)

    keys = iter(stored)
    assert next(keys) == 0
    stored[1] = "replaced"
    assert list(keys) == [1, 2, 3]

    cleared = iter(stored)
    assert next(cleared) == 0
    stored.clear()
    with pytest.raises(RuntimeError, match="changed size during iteration"):
        next(cleared)

    detached_source: _SharedOrderMap[int, str] = _SharedOrderMap()
    detached_source[0] = "a"
    detached = detached_source.detached()
    over_source = iter(detached_source)
    detached[1] = "only-detached"
    assert list(over_source) == [0]


@pytest.mark.parametrize("count", (33, 1057, 32801))
def test_order_vector_keeps_tuple_payloads_and_shared_growth_snapshots(monkeypatch, count) -> None:
    from lawvm.core.timeline_occurrence import _PVec, _PVecLeaf

    values = [(index, str(index)) for index in range(count)]
    promoted = []
    original_init = _PVecLeaf.__init__

    def observe_leaf(self, values):
        promoted.append(values)
        original_init(self, values=values)

    monkeypatch.setattr(_PVecLeaf, "__init__", observe_leaf)
    vector: _PVec[tuple[int, str]] = _PVec()
    snapshots = {}
    for index, value in enumerate(values):
        if index in (0, 31, 32, 33, 1056, 1057, 32800):
            snapshots[index] = vector
        previous = vector
        vector = vector.append(value)
        if index == 0 or index % 32:
            assert vector.root is previous.root
        else:
            assert promoted[-1] is previous.tail
        if vector.shift != previous.shift:
            assert type(vector.root) is tuple
            assert vector.root[0] is previous.root
    assert len(promoted) == (count - 1) // 32
    for index, value in enumerate(values):
        assert vector[index] is value
    for length, snapshot in snapshots.items():
        assert snapshot.count == length
        assert all(snapshot[index] is values[index] for index in range(length))
    for invalid in (-1, count):
        with pytest.raises(IndexError) as caught:
            vector[invalid]
        assert caught.value.args == (invalid,)


def test_generic_map_detach_retains_key_and_value_instances_after_deep_order_growth() -> None:
    keys = [(index, str(index)) for index in range(1057)]
    values = [[str(index)] for index in range(1057)]
    stored: _SharedOrderMap[tuple[int, str], list[str]] = _SharedOrderMap()
    for key, value in zip(keys, values, strict=True):
        stored[key] = value
    detached = stored.detached()
    old_order = stored._order
    untouched_leaf = stored._value_node(keys[7])
    equal_key = (keys[3][0], keys[3][1])
    assert equal_key == keys[3] and equal_key is not keys[3]
    replacement = ["replacement"]
    stored[equal_key] = replacement
    assert stored._order is old_order is detached._order
    assert stored._value_node(keys[7]) is untouched_leaf is detached._value_node(keys[7])
    assert stored[keys[3]] is replacement and detached[keys[3]] is values[3]
    assert all(actual is expected for actual, expected in zip(stored, keys, strict=True))
    assert all(detached[key] is value for key, value in zip(keys, values, strict=True))
    detached.clear()
    assert not detached and len(stored) == len(keys)


def test_landing_shares_untouched_map_leaf_and_slot_list() -> None:
    """One more landing path-copies only the written address."""

    count = 40
    producer = _operation(0)
    workspace = _workspace(producer)
    twin = _workspace(producer)
    addresses = tuple(_address(index) for index in range(count))
    versions = tuple(_version(f"text-{index}") for index in range(count))
    for address, version in zip(addresses, versions, strict=True):
        _land(workspace, producer, address=address, version=version)
        _land(twin, producer, address=address, version=version)

    published = workspace._state
    first = addresses[0]
    leaf = published.timelines._value_node(first)
    slot_list = published.slots[first]
    with patch.object(_SharedOrderMap, "__iter__", side_effect=AssertionError("copied timeline population")):
        before_landing = workspace.read_timelines()
    extra = _address(count)
    _land(workspace, producer, address=extra, version=_version("extra"))

    assert workspace._state is not published
    assert workspace._state.timelines is not published.timelines
    assert workspace._state.timelines._value_node(first) is leaf
    assert published.timelines._value_node(first) is leaf
    assert workspace._state.slots[first] is slot_list
    assert workspace._state.slots[extra] is not slot_list
    assert len(slot_list) == 1
    assert len(before_landing) == count and extra not in before_landing
    assert before_landing[first] is workspace.read_timelines()[first]
    extra_content = workspace.read_timelines()[extra].versions[0].content
    assert extra_content is not None
    assert extra_content.text == "extra"

    backward = _workspace(producer)
    for address, version in zip(reversed(addresses), reversed(versions), strict=True):
        _land(backward, producer, address=address, version=version)
    forward_bundle = twin.finish()
    reverse_bundle = backward.finish()
    forward_join = forward_bundle.join_populations.production_joins[0]
    reverse_join = reverse_bundle.join_populations.production_joins[0]
    assert forward_join.produced_row_identities == tuple(sorted(forward_join.produced_row_identities))
    assert forward_join.join_root == reverse_join.join_root
    assert forward_join.join_root == _production_join_root(
        producer_root=producer.producer_root,
        input_occurrence_root=forward_join.input_occurrence_root,
        terminal_receipt_root=forward_join.terminal_receipt_root,
        produced_row_identities=forward_join.produced_row_identities,
        produced_row_roots=forward_join.produced_row_roots,
        enrichment_join_roots=(),
    )
    assert (
        forward_bundle.produced_version_population.population_root
        == reverse_bundle.produced_version_population.population_root
    )


def test_publication_fault_keeps_the_prior_map_and_a_clear_stays_local() -> None:
    producer = _operation(0)
    workspace = _workspace(producer)
    address = _address(1)
    _land(workspace, producer, address=address, version=_version("kept"))
    prior = workspace._state
    slot_list = prior.slots[address]
    with patch.object(
        TimelineMapWorkspace,
        "_publish_candidate",
        side_effect=RuntimeError("publication fault"),
    ):
        with pytest.raises(RuntimeError, match="publication fault"):
            _land(
                workspace,
                producer,
                address=address,
                version=_version("faulted"),
            )
    assert workspace._state is prior
    assert workspace._state.slots[address] is slot_list
    assert slot_list[0].version.content is not None
    assert slot_list[0].version.content.text == "kept"

    def clear_then_raise(timelines: Mapping[LegalAddress, ProvisionTimeline]) -> None:
        assert timelines is not prior.timelines
        assert isinstance(timelines, _ClearableTimelineMap)
        timelines.clear()
        raise RuntimeError("detached timeline-validation failure")

    with pytest.raises(RuntimeError, match="detached timeline-validation failure"):
        workspace.finish(_validate_timeline_map=clear_then_raise)
    assert workspace._state is prior
    assert address in prior.timelines
    bundle = workspace.finish()
    kept_content = bundle.timelines[address].versions[0].content
    assert kept_content is not None
    assert kept_content.text == "kept"


def test_recorded_content_digest_is_the_landed_root_and_a_lie_is_refused() -> None:
    version = _version("hashed")
    digest = irnode_content_hash(version.content)

    def boom(_content: object) -> str:
        raise AssertionError("content was hashed again")

    projection = _intrinsic_final_version_projection(
        version,
        _content_hash=boom,
    )
    assert projection["content_root"] == digest

    calls: list[object] = []

    def record(content: IRNode | None) -> str:
        calls.append(content)
        return irnode_content_hash(content)

    unrecorded = replace(version, content_hash="")
    unrecorded_projection = _intrinsic_final_version_projection(
        unrecorded,
        _content_hash=record,
    )
    assert calls == [version.content]
    assert unrecorded_projection["content_root"] == digest

    producer = _operation(0)
    workspace = _workspace(producer)
    lied = replace(version, content_hash="ab" * 32)
    with pytest.raises(ValueError, match="content_hash does not match"):
        _land(workspace, producer, address=_address(1), version=lied)
    assert not workspace._state.timelines
    _land(workspace, producer, address=_address(1), version=version)
    landed = workspace.read_timelines()[_address(1)].versions[0]
    assert landed.content_hash == digest
    assert timeline_identity_hash(
        _intrinsic_final_version_projection(landed, _content_hash=boom)
    ) == timeline_identity_hash(_intrinsic_final_version_projection(landed))


def test_enrichment_uses_the_draft_identity_index_and_a_miss_does_not_publish() -> None:
    base_root = _account_root(1)
    event_root = _account_root(2)
    base = _base(base_root, 0)
    temporal = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=base_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=event_root,
    )
    operation = _operation(3)
    address = _address(1)
    other = _address(2)
    initial = _version("base")
    workspace = TimelineMapWorkspace(input_account_root=_INPUT)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base,),
            operation=(operation,),
            temporal_event=(temporal,),
            migration=(),
            committed_contribution=(),
        )
    )
    workspace.seed_base_structural_version(
        address=address,
        version=initial,
        producer=base,
    )
    _land(workspace, operation, address=other, version=_version("other"))
    operation_draft = workspace._state.row_drafts[1]
    assert workspace._state.row_draft_index_by_identity[id(operation_draft)] == 1
    clone = replace(
        operation_draft, enrichment_chain_root=operation_draft.enrichment_chain_root
    )
    assert clone is not operation_draft
    assert clone.row_root == operation_draft.row_root
    assert id(clone) not in workspace._state.row_draft_index_by_identity

    after = _version("base", expires="2000-01-01")
    workspace.enrich_landed_version(
        address=address,
        occurrence_handle=0,
        before_version=initial,
        after_version=after,
        temporal_event_producer=temporal,
        creator_producer_root=base.producer_root,
    )
    updated = workspace._state.row_drafts[0]
    assert updated.final_version.expires == "2000-01-01"
    assert workspace._state.row_draft_index_by_identity[id(updated)] == 0
    assert workspace._state.row_drafts[1] is operation_draft
    assert workspace._state.row_draft_index_by_identity[id(operation_draft)] == 1

    missed = workspace._state
    del missed.row_draft_index_by_identity[id(updated)]
    with pytest.raises(ValueError, match="identity index missed its draft"):
        workspace.enrich_landed_version(
            address=address,
            occurrence_handle=0,
            before_version=after,
            after_version=_version("base", expires="2001-01-01"),
            temporal_event_producer=temporal,
            creator_producer_root=base.producer_root,
        )
    assert workspace._state is missed
    assert workspace._state.row_drafts[0] is updated
    assert updated.final_version.expires == "2000-01-01"


def test_standalone_replace_copies_only_the_written_slot_list() -> None:
    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.ir import OperationSource
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline_occurrence import (
        STANDALONE_EVENT_PLANNING_POLICY_ID,
        StandaloneEventOperationlessWriterSubject,
        StandaloneEventPlanApplied,
        timeline_temporal_event_occurrence_root,
    )
    from lawvm.core.timeline_temporal_events import plan_standalone_temporal_event

    from tests.test_timeline_input_occurrence_ref import TestDeclaredProducerPopulation

    helper = TestDeclaredProducerPopulation()
    first = _address(1)
    second = _address(2)
    first_root = _account_root(4)
    second_root = _account_root(5)
    first_producer = _base(first_root, 0)
    second_producer = _base(second_root, 1)
    source = OperationSource(statute_id="test/amendment", enacted="2000-01-01")
    event = TemporalEvent(
        event_id="expire-one-address",
        kind="expire",
        effective="2000-01-01",
        expires="2000-01-01",
        scope=TemporalScope(
            target_statute="test/statute",
            exact_addresses=(first,),
        ),
        source=source,
    )
    input_population = helper._standalone_inputs(events=(event,))
    population_input_root = input_population.temporal_event_population.input_account_root
    temporal = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=population_input_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=timeline_temporal_event_occurrence_root(event),
    )
    workspace = TimelineMapWorkspace(
        base_statute_id="test/statute",
        input_account_root=population_input_root,
    )
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(first_producer, second_producer),
            operation=(),
            temporal_event=(temporal,),
            migration=(),
            committed_contribution=(),
        )
    )
    workspace.seed_base_structural_version(
        address=first,
        version=_version("first"),
        producer=first_producer,
    )
    workspace.seed_base_structural_version(
        address=second,
        version=_version("second"),
        producer=second_producer,
    )
    subject = StandaloneEventOperationlessWriterSubject(
        event=event,
        event_producer=temporal,
        target_statute="test/statute",
        authority_source=source,
        branch_context=branch_context_from_source(source),
        planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
    )
    workspace.bind_standalone_event_input_population(
        input_population,
        planner=plan_standalone_temporal_event,
    )
    outcome = plan_standalone_temporal_event(workspace.build_standalone_event_planning_request(subject))
    untouched_slots = workspace._state.slots[second]
    untouched_leaf = workspace._state.timelines._value_node(second)
    prior = workspace._state
    with patch.object(
        TimelineMapWorkspace,
        "_publish_candidate",
        side_effect=RuntimeError("publication fault"),
    ):
        with pytest.raises(RuntimeError, match="publication fault"):
            workspace.apply_standalone_event_plan(outcome)
    assert workspace._state is prior
    assert workspace._state.slots[second] is untouched_slots
    assert workspace._state.timelines._value_node(second) is untouched_leaf

    applied = workspace.apply_standalone_event_plan(outcome)
    assert type(applied) is StandaloneEventPlanApplied
    assert workspace._state.slots[second] is untouched_slots
    assert workspace._state.timelines._value_node(second) is untouched_leaf
    assert workspace._state.slots[first] is not untouched_slots
    second_content = workspace.read_timelines()[second].versions[0].content
    assert second_content is not None
    assert second_content.text == "second"
    assert workspace.read_timelines()[first].versions[0].expires == "2000-01-01"


def test_stale_next_handle_is_refused_by_finish_totality() -> None:
    """Landing trusts the allocator; finish refuses a rewound handle."""

    first = _operation(1)
    second = _operation(2)
    workspace = _workspace(first, second)
    _land(workspace, first, address=_address(1), version=_version("one"))
    workspace._state.next_handle = 0
    _land(workspace, second, address=_address(2), version=_version("two"))
    with pytest.raises(ValueError, match="occurrence handles must be unique"):
        workspace.finish()


def test_row_drafts_are_immutable_and_shared_into_finish() -> None:
    """Finish consumes the exact landed draft and its stored row root."""

    producer = _operation(1)
    workspace = _workspace(producer)
    _land(workspace, producer, address=_address(1), version=_version("one"))
    (draft,) = workspace._state.row_drafts
    with pytest.raises(FrozenInstanceError):
        cast(Any, draft).row_root = _account_root(9)
    seen: list[object] = []

    def record_totality(**values: object) -> None:
        seen.extend(cast(list[object], values["row_drafts"]))

    bundle = workspace.finish(_require_totality=record_totality)
    assert seen == [draft] and seen[0] is draft
    (row,) = bundle.produced_version_population.rows
    assert row.row_root == draft.row_root


def test_finish_totality_charges_each_stored_row_root_to_its_own_producer() -> None:
    """A join charged with another producer's stored row root is refused."""

    first = _operation(1)
    second = _operation(2)
    workspace = _workspace(first, second)
    _land(workspace, first, address=_address(1), version=_version("one"))
    _land(workspace, second, address=_address(2), version=_version("two"))
    state = workspace._state
    first_draft, second_draft = state.row_drafts
    index = state.join_index_by_producer_root[first.producer_root]
    join = state.production_joins[index]
    state.production_joins[index] = replace(
        join,
        produced_row_identities=(first_draft.row_identity,),
        produced_row_roots=(second_draft.row_root,),
        join_root=_production_join_root(
            producer_root=first.producer_root,
            input_occurrence_root=join.input_occurrence_root,
            terminal_receipt_root=join.terminal_receipt_root,
            produced_row_identities=(first_draft.row_identity,),
            produced_row_roots=(second_draft.row_root,),
            enrichment_join_roots=(),
        ),
    )
    with pytest.raises(
        ValueError,
        match="production join output account does not match workspace rows",
    ):
        workspace.finish()


@pytest.mark.parametrize("corruption", ("equal_field_clone", "deleted_entry"))
def test_finish_refuses_a_draft_index_that_does_not_hold_the_exact_drafts(
    corruption: str,
) -> None:
    """The key index must hold the exact shared drafts, not equal copies."""

    first = _operation(1)
    second = _operation(2)
    workspace = _workspace(first, second)
    _land(workspace, first, address=_address(1), version=_version("one"))
    _land(workspace, second, address=_address(2), version=_version("two"))
    state = workspace._state
    draft = state.row_drafts[0]
    key_root = draft.output_key.key_root
    assert state.draft_by_output_key_root[key_root] is draft
    if corruption == "equal_field_clone":
        clone = _TimelineProducedRowDraft(
            producer=draft.producer,
            output_role=draft.output_role,
            output_subject=draft.output_subject,
            address=draft.address,
            initial_version=draft.initial_version,
            final_version=draft.final_version,
            occurrence_handle=draft.occurrence_handle,
            enrichment_chain_root=draft.enrichment_chain_root,
        )
        assert clone.row_root == draft.row_root and clone is not draft
        state.draft_by_output_key_root[key_root] = clone
    else:
        del state.draft_by_output_key_root[key_root]
    with pytest.raises(ValueError, match="workspace output-key draft index is stale"):
        workspace.finish()
