"""Minimal closed-outcome toy for LawVM Python standard adoption dry-run."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import assert_never


class SelectStatus(Enum):
    SELECTED = "selected"
    ABSENT = "absent"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class Selected:
    value: str


@dataclass(frozen=True, slots=True)
class Absent:
    reason: str


@dataclass(frozen=True, slots=True)
class Rejected:
    reason: str


SelectOutcome = Selected | Absent | Rejected


def select_unique(candidates: tuple[str, ...], *, key: str) -> SelectOutcome:
    """Return a closed outcome over an explicit candidate population."""
    matches = tuple(c for c in candidates if c == key)
    if len(matches) == 1:
        return Selected(value=matches[0])
    if len(matches) == 0:
        return Absent(reason="no_match")
    return Rejected(reason="ambiguous")


def describe(outcome: SelectOutcome) -> str:
    match outcome:
        case Selected(value=value):
            return f"selected:{value}"
        case Absent(reason=reason):
            return f"absent:{reason}"
        case Rejected(reason=reason):
            return f"rejected:{reason}"
        case _ as unreachable:
            assert_never(unreachable)
