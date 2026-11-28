"""Repeated UK address-pair migrations keep one event id per occurrence.

A single source can renumber A to B, later B to A, then A to B again.
Those two A-to-B events share source, addresses, and kind. Their event ids
stay distinct when the mutation event's operation id or effective date
differs, and the identity ledger admits each occurrence. The same
discriminator still mints one id, and the ledger refuses that duplicate
without the emitter dropping either event.
"""

import pytest

from lawvm.core.identity_ledger import (
    DuplicateMigrationEventIdentityError,
    IdentityLedger,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_events import MutationEvent
from lawvm.uk_legislation.uk_migration_events import derive_uk_migration_events

_A = (("section", "1"),)
_B = (("section", "2"),)
_SOURCE = "ukpga/2020/1"


def _renumber(
    *,
    old: tuple[tuple[str, str], ...],
    new: tuple[tuple[str, str], ...],
    op_id: str,
    intrinsic_operation_id: str,
    source_effective: str,
) -> MutationEvent:
    return MutationEvent(
        op_id=op_id,
        intrinsic_operation_id=intrinsic_operation_id,
        source_statute=_SOURCE,
        source_effective=source_effective,
        action="replace",
        helper="_renumber_node",
        outcome="renumbered_node",
        renumbered_paths=((old, new),),
    )


def _id(from_label: str, to_label: str, occurrence: str) -> str:
    return f"uk:mig:{_SOURCE}:section:{from_label}\u2192section:{to_label}:renumber:{occurrence}"


def test_return_trip_keeps_both_a_to_b_occurrences() -> None:
    """A→B, B→A, A→B with distinct intrinsic ids and dates are all admitted."""
    events = derive_uk_migration_events(
        (
            _renumber(
                old=_A,
                new=_B,
                op_id="op-ab-1",
                intrinsic_operation_id="intr-ab-1",
                source_effective="2020-01-01",
            ),
            _renumber(
                old=_B,
                new=_A,
                op_id="op-ba",
                intrinsic_operation_id="intr-ba",
                source_effective="2021-06-01",
            ),
            _renumber(
                old=_A,
                new=_B,
                op_id="op-ab-2",
                intrinsic_operation_id="intr-ab-2",
                source_effective="2022-03-01",
            ),
        )
    )

    assert len(events) == 3
    assert events[0].from_address == LegalAddress(path=_A)
    assert events[0].to_address == LegalAddress(path=_B)
    assert events[1].from_address == LegalAddress(path=_B)
    assert events[1].to_address == LegalAddress(path=_A)
    assert events[2].from_address == LegalAddress(path=_A)
    assert events[2].to_address == LegalAddress(path=_B)
    assert tuple(event.event_id for event in events) == (
        _id("1", "2", "intr-ab-1@2020-01-01"),
        _id("2", "1", "intr-ba@2021-06-01"),
        _id("1", "2", "intr-ab-2@2022-03-01"),
    )
    ledger = IdentityLedger.from_events(events)
    assert ledger.event_count() == 3
    assert tuple(event.event_id for event in ledger.events) == tuple(event.event_id for event in events)


def test_same_occurrence_discriminator_is_still_refused() -> None:
    """Same source, addresses, kind, operation id, and date stay one id."""
    events = derive_uk_migration_events(
        (
            _renumber(
                old=_A,
                new=_B,
                op_id="op-same",
                intrinsic_operation_id="intr-same",
                source_effective="2020-01-01",
            ),
            _renumber(
                old=_A,
                new=_B,
                op_id="op-same",
                intrinsic_operation_id="intr-same",
                source_effective="2020-01-01",
            ),
        )
    )

    assert len(events) == 2
    assert events[0].event_id == events[1].event_id
    assert events[0].event_id == _id("1", "2", "intr-same@2020-01-01")
    with pytest.raises(DuplicateMigrationEventIdentityError) as error:
        IdentityLedger.from_events(events)
    assert error.value.event_id == events[0].event_id
    assert error.value.first_event == events[0]
    assert error.value.duplicate_event == events[1]


def test_date_alone_or_operation_id_alone_splits_the_pair() -> None:
    """Either half of the occurrence key is enough to admit both events."""
    by_date = derive_uk_migration_events(
        (
            _renumber(
                old=_A,
                new=_B,
                op_id="op-shared",
                intrinsic_operation_id="intr-shared",
                source_effective="2020-01-01",
            ),
            _renumber(
                old=_A,
                new=_B,
                op_id="op-shared",
                intrinsic_operation_id="intr-shared",
                source_effective="2024-01-01",
            ),
        )
    )
    assert [event.event_id for event in by_date] == [
        _id("1", "2", "intr-shared@2020-01-01"),
        _id("1", "2", "intr-shared@2024-01-01"),
    ]
    assert IdentityLedger.from_events(by_date).event_count() == 2

    by_operation = derive_uk_migration_events(
        (
            _renumber(
                old=_A,
                new=_B,
                op_id="op-1",
                intrinsic_operation_id="",
                source_effective="2020-01-01",
            ),
            _renumber(
                old=_A,
                new=_B,
                op_id="op-2",
                intrinsic_operation_id="",
                source_effective="2020-01-01",
            ),
        )
    )
    assert [event.event_id for event in by_operation] == [
        _id("1", "2", "op-1@2020-01-01"),
        _id("1", "2", "op-2@2020-01-01"),
    ]
    assert IdentityLedger.from_events(by_operation).event_count() == 2
