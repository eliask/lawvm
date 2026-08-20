"""Shared event-summary helpers for core carrier surfaces."""

from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from lawvm.core.provenance import OperationSource


class _EventKindCarrier(Protocol):
    kind: str


class _TemporalEventSummaryCarrier(_EventKindCarrier, Protocol):
    has_activation_rule: bool
    activation_rule_kind: str
    source: "OperationSource | None"  # pep649-forward-ref: TYPE_CHECKING-only import


def distinct_event_kinds(events: Iterable[_EventKindCarrier]) -> tuple[str, ...]:
    return tuple(sorted({event.kind for event in events}))


def count_events_with_activation_rules(events: Iterable[_TemporalEventSummaryCarrier]) -> int:
    return sum(1 for event in events if event.has_activation_rule)


def count_events_with_source(events: Iterable[_TemporalEventSummaryCarrier]) -> int:
    return sum(1 for event in events if event.source is not None)


def distinct_activation_rule_kinds(events: Iterable[_TemporalEventSummaryCarrier]) -> tuple[str, ...]:
    return tuple(sorted({event.activation_rule_kind for event in events if event.has_activation_rule}))
