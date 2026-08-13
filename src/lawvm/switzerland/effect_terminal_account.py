"""Closed terminal accounting for every Swiss source/effect/apply row."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CHEffectTerminalStatus(StrEnum):
    APPLIED = "applied"
    DECLARED_NOOP = "declared_noop"
    BLOCKED_SOURCE = "blocked_source"
    BLOCKED_TARGET = "blocked_target"
    BLOCKED_PAYLOAD = "blocked_payload"
    BLOCKED_LANGUAGE = "blocked_language"
    UNSUPPORTED_FAMILY = "unsupported_family"
    DUPLICATE = "duplicate"
    ORPHAN_AUDIT = "orphan_audit"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class CHEffectTerminalRow:
    source_occurrence_id: str
    operation_id: str | None
    status: CHEffectTerminalStatus
    reason: str
    witness_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.source_occurrence_id.strip() or not self.reason.strip():
            raise ValueError("terminal row occurrence/reason is required")
        if self.operation_id is not None and not self.operation_id.strip():
            raise ValueError("operation_id is either None or non-empty")


@dataclass(frozen=True, slots=True)
class CHEffectTerminalCoverage:
    expected_occurrence_ids: tuple[str, ...]
    rows: tuple[CHEffectTerminalRow, ...]
    missing_occurrence_ids: tuple[str, ...]
    duplicate_occurrence_ids: tuple[str, ...]
    orphan_operation_ids: tuple[str, ...]
    complete: bool

    def __post_init__(self) -> None:
        expected = set(self.expected_occurrence_ids)
        observed = [row.source_occurrence_id for row in self.rows]
        if set(self.missing_occurrence_ids) != expected - set(observed):
            raise ValueError("missing terminal IDs do not match rows")
        duplicates = tuple(sorted({item for item in observed if observed.count(item) > 1}))
        if tuple(self.duplicate_occurrence_ids) != duplicates:
            raise ValueError("duplicate terminal IDs do not match rows")
        expected_complete = not self.missing_occurrence_ids and not self.duplicate_occurrence_ids and not self.orphan_operation_ids
        if self.complete is not expected_complete:
            raise ValueError("terminal coverage complete flag is not derived from account")


def close_effect_terminal_account(
    expected_occurrence_ids: tuple[str, ...],
    rows: tuple[CHEffectTerminalRow, ...],
    *,
    orphan_operation_ids: tuple[str, ...] = (),
) -> CHEffectTerminalCoverage:
    if len(set(expected_occurrence_ids)) != len(expected_occurrence_ids):
        raise ValueError("expected occurrence IDs must be unique")
    observed = {row.source_occurrence_id for row in rows}
    missing = tuple(sorted(set(expected_occurrence_ids) - observed))
    duplicates = tuple(sorted({item for item in (row.source_occurrence_id for row in rows) if tuple(r.source_occurrence_id for r in rows).count(item) > 1}))
    return CHEffectTerminalCoverage(
        expected_occurrence_ids=expected_occurrence_ids,
        rows=rows,
        missing_occurrence_ids=missing,
        duplicate_occurrence_ids=duplicates,
        orphan_operation_ids=tuple(sorted(set(orphan_operation_ids))),
        complete=not missing and not duplicates and not orphan_operation_ids,
    )


__all__ = [
    "CHEffectTerminalCoverage",
    "CHEffectTerminalRow",
    "CHEffectTerminalStatus",
    "close_effect_terminal_account",
]
