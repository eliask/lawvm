"""Shared event-summary helpers for core carrier surfaces."""

from collections.abc import Iterable
from typing import Any


def distinct_event_kinds(events: Iterable[Any]) -> tuple[str, ...]:
    return tuple(sorted({event.kind for event in events}))


def count_events_with_activation_rules(events: Iterable[Any]) -> int:
    return sum(1 for event in events if event.has_activation_rule)


def count_events_with_source(events: Iterable[Any]) -> int:
    return sum(1 for event in events if event.source is not None)


def distinct_activation_rule_kinds(events: Iterable[Any]) -> tuple[str, ...]:
    return tuple(
        sorted({event.activation_rule_kind for event in events if event.has_activation_rule})
    )
