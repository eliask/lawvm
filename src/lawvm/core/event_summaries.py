"""Shared event-summary helpers for core carrier surfaces."""

from collections.abc import Iterable
from typing import Protocol

from lawvm.core.provenance import OperationSource


class EventKindCarrier(Protocol):
    """Common event facet used by migration and temporal summary surfaces."""

    @property
    def kind(self) -> str: ...


class TemporalEventSummaryCarrier(EventKindCarrier, Protocol):
    """Typed temporal facets consumed by the activation/source summaries."""

    @property
    def has_activation_rule(self) -> bool: ...

    @property
    def activation_rule_kind(self) -> str: ...

    @property
    def source(self) -> OperationSource | None: ...


def distinct_event_kinds(events: Iterable[EventKindCarrier]) -> tuple[str, ...]:
    return tuple(sorted({event.kind for event in events}))


def count_events_with_activation_rules(events: Iterable[TemporalEventSummaryCarrier]) -> int:
    return sum(1 for event in events if event.has_activation_rule)


def count_events_with_source(events: Iterable[TemporalEventSummaryCarrier]) -> int:
    return sum(1 for event in events if event.source is not None)


def distinct_activation_rule_kinds(events: Iterable[TemporalEventSummaryCarrier]) -> tuple[str, ...]:
    return tuple(
        sorted({event.activation_rule_kind for event in events if event.has_activation_rule})
    )
