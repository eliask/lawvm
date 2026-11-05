"""Slot-list sharing for timeline map workspace publication."""

from unittest.mock import patch

from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_occurrence import (
    OperationVersionProducer,
    TimelineDeclaredProducerPopulation,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    _MapVersionSlot,
)

_INPUT = "sha256:" + ("11" * 32)
_LANDING_COUNT = 3


def _account_root(index: int) -> str:
    return "sha256:" + (f"{index:02x}" * 32)


def _version(text: str) -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective="1990-01-01",
        enacted="1990-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
    )


def _producer(index: int) -> OperationVersionProducer:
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


def _address(index: int) -> LegalAddress:
    return LegalAddress(path=(("section", str(index)),))


def _population(
    producers: tuple[OperationVersionProducer, ...],
) -> TimelineDeclaredProducerPopulation:
    return TimelineDeclaredProducerPopulation(
        base=(),
        operation=producers,
        temporal_event=(),
        migration=(),
        committed_contribution=(),
    )


def _workspace(
    producers: tuple[OperationVersionProducer, ...],
) -> TimelineMapWorkspace:
    workspace = TimelineMapWorkspace(input_account_root=_INPUT)
    workspace.declare_producer_population(_population(producers))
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


def _slot_lists(workspace: TimelineMapWorkspace) -> dict[LegalAddress, list[_MapVersionSlot]]:
    return dict(workspace._state.slots)


def _version_texts(workspace: TimelineMapWorkspace) -> tuple[tuple[object, ...], ...]:
    rows = []
    for address, timeline in workspace.iter_timeline_items():
        texts = []
        for version in timeline.versions:
            content = version.content
            assert content is not None
            texts.append(content.text)
        rows.append((address.path, tuple(texts)))
    return tuple(rows)


def test_n_and_2n_landings_share_untouched_slot_lists_and_fault_preserves_prior_state() -> None:
    """N then 2N landings replace only the touched slot list.

    A publication fault after the candidate is built leaves the prior
    workspace, including those list objects, equal to its pre-fault state.
    """

    count = _LANDING_COUNT
    producers = tuple(_producer(index) for index in range(2 * count + 1))
    faulted = _workspace(producers)
    clean = _workspace(producers)
    addresses = tuple(_address(index) for index in range(count))
    first_versions = tuple(_version(f"first-{index}") for index in range(count))
    second_versions = tuple(_version(f"second-{index}") for index in range(count))

    retained: dict[LegalAddress, list[_MapVersionSlot]] = {}
    for index, address in enumerate(addresses):
        before = _slot_lists(faulted)
        _land(
            faulted,
            producers[index],
            address=address,
            version=first_versions[index],
        )
        _land(
            clean,
            producers[index],
            address=address,
            version=first_versions[index],
        )
        after = _slot_lists(faulted)
        assert address in after
        assert after[address] is not before.get(address)
        for prior_address, prior_slots in before.items():
            assert after[prior_address] is prior_slots
        retained[address] = after[address]
        assert len(retained[address]) == 1

    for index, address in enumerate(addresses):
        before = _slot_lists(faulted)
        prior_touched = before[address]
        prior_length = len(prior_touched)
        _land(
            faulted,
            producers[count + index],
            address=address,
            version=second_versions[index],
        )
        _land(
            clean,
            producers[count + index],
            address=address,
            version=second_versions[index],
        )
        after = _slot_lists(faulted)
        assert after[address] is not prior_touched
        assert len(prior_touched) == prior_length
        assert len(after[address]) == prior_length + 1
        for prior_address, prior_slots in before.items():
            if prior_address != address:
                assert after[prior_address] is prior_slots
        retained[address] = after[address]

    assert len(retained) == count
    prior_state = faulted._state
    prior_texts = _version_texts(faulted)
    prior_handle = faulted._state.next_handle
    prior_rows = tuple(faulted._state.row_drafts)
    fault_address = addresses[0]
    with patch.object(
        TimelineMapWorkspace,
        "_publish_candidate",
        side_effect=RuntimeError("publication fault"),
    ):
        try:
            _land(
                faulted,
                producers[2 * count],
                address=fault_address,
                version=_version("faulted"),
            )
        except RuntimeError as exc:
            assert str(exc) == "publication fault"
        else:
            raise AssertionError("publication fault did not leave the workspace")

    assert faulted._state is prior_state
    assert faulted._state.next_handle == prior_handle
    assert tuple(faulted._state.row_drafts) == prior_rows
    assert _version_texts(faulted) == prior_texts
    after_fault = _slot_lists(faulted)
    for address, prior_slots in retained.items():
        assert after_fault[address] is prior_slots
        assert len(prior_slots) == 2

    faulted_bundle = faulted.finish()
    clean_bundle = clean.finish()
    expected_texts = []
    for index, address in enumerate(addresses):
        first_content = first_versions[index].content
        assert first_content is not None
        second_content = second_versions[index].content
        assert second_content is not None
        expected_texts.append((address.path, (first_content.text, second_content.text)))
    assert _version_texts(faulted) == tuple(expected_texts)
    assert faulted_bundle.produced_version_population.row_count == 2 * count
    assert (
        faulted_bundle.produced_version_population.population_root
        == clean_bundle.produced_version_population.population_root
    )
    assert tuple(
        (
            row.population_coordinate,
            row.address,
            row.final_version,
            row.row_root,
        )
        for row in faulted_bundle.produced_version_population.rows
    ) == tuple(
        (
            row.population_coordinate,
            row.address,
            row.final_version,
            row.row_root,
        )
        for row in clean_bundle.produced_version_population.rows
    )
