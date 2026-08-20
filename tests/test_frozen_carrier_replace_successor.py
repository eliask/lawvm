"""Falsifiers for frozen-carrier replace vs named-successor semantics (PY-124).

Evidence for TASK-100 / packet1 #1. Does not authorize replay.
"""

from dataclasses import dataclass, replace

import pytest

from lawvm.core.text_instruction_scope import (
    SourceUnitCharSpan,
    TextInstructionScopeError,
    TextSourceInstructionOccurrence,
    _fresh_occurrence,
    canonical_text_hash,
)

_UNIT_ID = canonical_text_hash("synthetic-unit-id")


def test_replace_recomputes_init_false_occurrence_id_from_inputs() -> None:
    """Changing an init field reruns __post_init__ and derived identity."""
    first = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    second = replace(first, span=SourceUnitCharSpan(1, 5))
    assert second.occurrence_id != first.occurrence_id
    assert second.occurrence_id == second.recompute_id()


def test_init_false_fields_cannot_be_patched_through_replace() -> None:
    """Python rejects replace() on init=False fields — callers must not bypass."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    with pytest.raises(TypeError, match="init=False"):
        replace(occurrence, occurrence_id="forged-id")


def test_post_construction_setattr_on_init_false_identity_is_stale() -> None:
    """Fresh helpers detect cached init=False identity tampering after replace."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    cloned = replace(occurrence)
    object.__setattr__(cloned, "occurrence_id", "stale-forged-id")
    with pytest.raises(TextInstructionScopeError, match="stale"):
        _fresh_occurrence(cloned)


@dataclass(frozen=True)
class _ReplaceSafeSample:
    label: str
    count: int = 0

    def __post_init__(self) -> None:
        if self.count < 0:
            raise ValueError("count must be non-negative")


def test_replace_safe_plain_validation_carrier_allows_field_patch() -> None:
    """Replace-safe: independent fields with validation-only __post_init__."""
    base = _ReplaceSafeSample(label="a", count=1)
    patched = replace(base, count=2)
    assert patched == _ReplaceSafeSample(label="a", count=2)
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, count=-1)
