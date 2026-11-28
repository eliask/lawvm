"""Shared replay artifact contracts.

API tier
--------
Stable cross-jurisdiction reporting/transport contract for replay summaries and
step records.
"""
from dataclasses import dataclass, field
from typing import Protocol, TypedDict
from collections.abc import Callable, Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import (
    FrozenDict,
    FrozenDiagnosticValue,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.ir import IRNode
from lawvm.core.projection_rows import require_string_key_mapping

REPLAY_AMENDMENT_STEP_DETAIL_RULE_ID = "replay_contracts.amendment_step_detail_mapping"
REPLAY_SUMMARY_DETAIL_RULE_ID = "replay_contracts.summary_detail_mapping"


class ReplayAmendmentStepWire(TypedDict):
    source_id: str
    action: str
    amendment_status: str
    effective_date: str
    op_count: int
    detail: dict[str, WireValue]


class ReplayTextViewWire(TypedDict):
    format: str
    content: str


class ReplaySummaryWire(TypedDict):
    jurisdiction: str
    base_id: str
    as_of: str
    title: str
    replay_status: str
    error: str | None
    oracle_id: str
    source_id: str
    amendment_count: int
    applied_count: int
    skipped_count: int
    failed_count: int
    op_count: int
    consistent: bool | None
    divergence_count: int | None
    steps: list[ReplayAmendmentStepWire]
    text_view: ReplayTextViewWire | None
    detail: dict[str, WireValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayAmendmentStep:
    """One replay step in a jurisdiction-agnostic amendment chain."""

    source_id: str
    action: str = ""
    amendment_status: str = ""
    effective_date: str = ""
    op_count: int = 0
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_non_empty(self.source_id, "ReplayAmendmentStep.source_id")
        for field_name, value in (
            ("action", self.action),
            ("amendment_status", self.amendment_status),
            ("effective_date", self.effective_date),
        ):
            _require_string(value, f"ReplayAmendmentStep.{field_name}")
        if not isinstance(self.op_count, int) or isinstance(self.op_count, bool):
            raise ValueError("ReplayAmendmentStep.op_count must be an integer")
        if self.op_count < 0:
            raise ValueError("ReplayAmendmentStep.op_count must be non-negative")
        detail = require_string_key_mapping(
            self.detail,
            owner="ReplayAmendmentStep",
            field_name="detail",
            rule_id=REPLAY_AMENDMENT_STEP_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="ReplayAmendmentStep.detail",
            ),
        )

    def to_dict(self) -> ReplayAmendmentStepWire:
        return {
            "source_id": self.source_id,
            "action": self.action,
            "amendment_status": self.amendment_status,
            "effective_date": self.effective_date,
            "op_count": self.op_count,
            "detail": _wire_mapping(self.detail, path="ReplayAmendmentStep.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayTextView:
    """Optional rendered text payload attached to a replay summary."""

    format: str = "text/plain"
    content: str = ""

    def __post_init__(self) -> None:
        _require_non_empty(self.format, "ReplayTextView.format")
        _require_string(self.content, "ReplayTextView.content")

    def to_dict(self) -> ReplayTextViewWire:
        return {"format": self.format, "content": self.content}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaySummary:
    """Shared top-level replay result contract."""

    jurisdiction: str
    base_id: str
    as_of: str
    title: str = ""
    replay_status: str = "ok"
    error: str | None = None
    oracle_id: str = ""
    source_id: str = ""
    amendment_count: int = 0
    applied_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    op_count: int = 0
    consistent: bool | None = None
    divergence_count: int | None = None
    steps: tuple[ReplayAmendmentStep, ...] = ()
    text_view: ReplayTextView | None = None
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_non_empty(self.jurisdiction, "ReplaySummary.jurisdiction")
        _require_non_empty(self.base_id, "ReplaySummary.base_id")
        _require_non_empty(self.as_of, "ReplaySummary.as_of")
        _require_non_empty(self.replay_status, "ReplaySummary.replay_status")
        for field_name, value in (
            ("title", self.title),
            ("oracle_id", self.oracle_id),
            ("source_id", self.source_id),
        ):
            _require_string(value, f"ReplaySummary.{field_name}")
        count_fields = (
            ("amendment_count", self.amendment_count),
            ("applied_count", self.applied_count),
            ("skipped_count", self.skipped_count),
            ("failed_count", self.failed_count),
            ("op_count", self.op_count),
        )
        for field_name, value in count_fields:
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"ReplaySummary.{field_name} must be an integer")
            if value < 0:
                raise ValueError(f"ReplaySummary.{field_name} must be non-negative")
        if self.divergence_count is not None:
            if not isinstance(self.divergence_count, int) or isinstance(self.divergence_count, bool):
                raise ValueError("ReplaySummary.divergence_count must be an integer")
            if self.divergence_count < 0:
                raise ValueError("ReplaySummary.divergence_count must be non-negative")
        if self.error is not None:
            _require_string(self.error, "ReplaySummary.error")
        if self.consistent is not None and not isinstance(self.consistent, bool):
            raise ValueError("ReplaySummary.consistent must be a bool or None")
        steps = tuple(self.steps)
        if not all(isinstance(step, ReplayAmendmentStep) for step in steps):
            raise ValueError("ReplaySummary.steps must contain ReplayAmendmentStep records")
        object.__setattr__(self, "steps", steps)
        if self.amendment_count and len(steps) > self.amendment_count:
            raise ValueError("ReplaySummary.amendment_count is smaller than emitted steps")
        if self.amendment_count and (
            self.applied_count + self.skipped_count + self.failed_count > self.amendment_count
        ):
            raise ValueError("ReplaySummary step status counts exceed amendment_count")
        step_op_count = sum(step.op_count for step in steps)
        if self.op_count and step_op_count > self.op_count:
            raise ValueError("ReplaySummary.op_count is smaller than emitted step op_count total")
        if self.text_view is not None and not isinstance(self.text_view, ReplayTextView):
            raise ValueError("ReplaySummary.text_view must be a ReplayTextView")
        detail = require_string_key_mapping(
            self.detail,
            owner="ReplaySummary",
            field_name="detail",
            rule_id=REPLAY_SUMMARY_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="ReplaySummary.detail",
            ),
        )

    def to_dict(self) -> ReplaySummaryWire:
        return {
            "jurisdiction": self.jurisdiction,
            "base_id": self.base_id,
            "as_of": self.as_of,
            "title": self.title,
            "replay_status": self.replay_status,
            "error": self.error,
            "oracle_id": self.oracle_id,
            "source_id": self.source_id,
            "amendment_count": self.amendment_count,
            "applied_count": self.applied_count,
            "skipped_count": self.skipped_count,
            "failed_count": self.failed_count,
            "op_count": self.op_count,
            "consistent": self.consistent,
            "divergence_count": self.divergence_count,
            "steps": [step.to_dict() for step in self.steps],
            "text_view": (
                self.text_view.to_dict() if self.text_view is not None else None
            ),
            "detail": _wire_mapping(self.detail, path="ReplaySummary.detail"),
        }


# ---------------------------------------------------------------------------
# Replay checkpoint callback — generic version-drift / progress hook
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaySignalRange:
    """Half-open offsets into one typed replay signal stream."""

    start: int = 0
    end: int = 0

    def __post_init__(self) -> None:
        for field_name, value in (("start", self.start), ("end", self.end)):
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"ReplaySignalRange.{field_name} must be a non-negative integer"
                )
        if self.end < self.start:
            raise ValueError("ReplaySignalRange.end must be >= start")

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayCheckpointSignalOffsets:
    """Typed per-step ranges for the replay streams exposed at a checkpoint.

    The ranges are evidence coordinates only: they let a checkpoint consumer
    take exact per-amendment slices from caller-owned immutable-after-callback
    sinks without guessing list boundaries.  They do not assert that omitted
    streams are empty and never grant replay authority.
    """

    compiled_ops: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    legal_operations: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    failed_ops: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    canonical_op_stages: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    findings: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    source_pathologies: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    write_audits: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    write_receipts: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    migration_events: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    temporal_events: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    source_effects: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    effect_relations: ReplaySignalRange = field(default_factory=ReplaySignalRange)
    effect_lifecycle_events: ReplaySignalRange = field(default_factory=ReplaySignalRange)

    def __post_init__(self) -> None:
        value = self.compiled_ops
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "compiled_ops must be an exact ReplaySignalRange"
            )
        value = self.legal_operations
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "legal_operations must be an exact ReplaySignalRange"
            )
        value = self.failed_ops
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "failed_ops must be an exact ReplaySignalRange"
            )
        value = self.canonical_op_stages
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "canonical_op_stages must be an exact ReplaySignalRange"
            )
        value = self.findings
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "findings must be an exact ReplaySignalRange"
            )
        value = self.source_pathologies
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "source_pathologies must be an exact ReplaySignalRange"
            )
        value = self.write_audits
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "write_audits must be an exact ReplaySignalRange"
            )
        value = self.write_receipts
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "write_receipts must be an exact ReplaySignalRange"
            )
        value = self.migration_events
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "migration_events must be an exact ReplaySignalRange"
            )
        value = self.temporal_events
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "temporal_events must be an exact ReplaySignalRange"
            )
        value = self.source_effects
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "source_effects must be an exact ReplaySignalRange"
            )
        value = self.effect_relations
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "effect_relations must be an exact ReplaySignalRange"
            )
        value = self.effect_lifecycle_events
        if type(value) is not ReplaySignalRange:
            raise TypeError(
                "ReplayCheckpointSignalOffsets."
                "effect_lifecycle_events must be an exact ReplaySignalRange"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayCheckpoint:
    """Snapshot emitted at the complete boundary of each amendment step.

    Jurisdictions emit these from their amendment loop.  Consumers (e.g.
    version-drift detection, progress reporting) receive them via a
    ``ReplayCheckpointCallback``.

    The owning replay loop must emit the checkpoint only after the amendment's
    state transition and all same-step typed signal streams (temporal events,
    effect relations/lifecycle events, receipts/audits, findings, and requested
    invariant observations) have been finalized.  The carrier itself remains a
    structural/text view; it does not grant replay authority and does not make a
    partial signal list complete by implication.

    ``serialize_text`` is a callable rather than a pre-computed string because
    serializing the full IR tree is expensive; callers that don't need text
    (e.g. progress bars) can ignore it.

    ``ir_snapshot`` (optional) is a callable returning the live replay IR root
    at this step.  It lets structural consumers (e.g. ``invariant-bisect``) run
    tree detectors against the authoritative per-step tree — the same tree the
    full replay builds, including chapter-seeding and repeal pre-scan — instead
    of re-deriving it from a lightweight fold.  It is a callable for the same
    laziness reason as ``serialize_text``; consumers that only need text or
    progress can ignore it.

    ``signal_offsets`` (when supplied) is the exact half-open range of each
    exposed stream produced by this amendment.  It is an evidence coordinate,
    not a completeness or authority claim.
    """

    parent_id: str
    amendment_id: str
    step_index: int
    total_steps: int
    serialize_text: Callable[[], str]
    ir_snapshot: Callable[[], IRNode] | None = None
    signal_offsets: ReplayCheckpointSignalOffsets | None = None

    def __post_init__(self) -> None:
        _require_non_empty(self.parent_id, "ReplayCheckpoint.parent_id")
        _require_non_empty(self.amendment_id, "ReplayCheckpoint.amendment_id")
        for field_name, value in (
            ("step_index", self.step_index),
            ("total_steps", self.total_steps),
        ):
            if type(value) is not int or isinstance(value, bool):
                raise ValueError(f"ReplayCheckpoint.{field_name} must be an integer")
        if self.step_index < 0:
            raise ValueError("ReplayCheckpoint.step_index must be non-negative")
        if self.total_steps < 0:
            raise ValueError("ReplayCheckpoint.total_steps must be non-negative")
        if self.total_steps and self.step_index >= self.total_steps:
            raise ValueError("ReplayCheckpoint.step_index must be less than total_steps")
        if not callable(self.serialize_text):
            raise ValueError("ReplayCheckpoint.serialize_text must be callable")
        if self.ir_snapshot is not None and not callable(self.ir_snapshot):
            raise ValueError("ReplayCheckpoint.ir_snapshot must be callable or None")
        if self.signal_offsets is not None and type(self.signal_offsets) is not ReplayCheckpointSignalOffsets:
            raise TypeError(
                "ReplayCheckpoint.signal_offsets must be an exact "
                "ReplayCheckpointSignalOffsets or None"
            )

    def require_ir_snapshot(self) -> IRNode:
        """Return the authoritative IR snapshot, validating the lazy result.

        The callback is intentionally lazy because checkpoint consumers may
        need only text or progress metadata.  Once a structural consumer asks
        for the snapshot, however, the replay contract must not let an
        arbitrary object cross the typed waist: invariant detectors operate on
        the authoritative ``IRNode`` tree, not on a dynamically shaped value.
        """

        provider = self.ir_snapshot
        if provider is None:
            raise ValueError(
                "ReplayCheckpoint.ir_snapshot is required for structural consumers"
            )
        snapshot = provider()
        if not isinstance(snapshot, IRNode):
            raise TypeError(
                "ReplayCheckpoint.ir_snapshot must return an IRNode; "
                f"got {type(snapshot).__name__}"
            )
        return snapshot

    def require_serialized_text(self) -> str:
        """Return checkpoint text, rejecting an untyped lazy result."""

        text = self.serialize_text()
        if not isinstance(text, str):
            raise TypeError(
                "ReplayCheckpoint.serialize_text must return a string; "
                f"got {type(text).__name__}"
            )
        return text


class ReplayCheckpointCallback(Protocol):
    """Protocol for replay checkpoint consumers.

    Return value is ignored by the replay loop — consumers accumulate
    state internally (e.g. best-match tracking for version drift).
    """

    def __call__(self, checkpoint: ReplayCheckpoint) -> None: ...


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


def _require_string(value: JsonValue, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


def _require_non_empty(value: JsonValue, name: str) -> None:
    typed_value = _require_string(value, name)
    if not typed_value.strip():
        raise ValueError(f"{name} must be non-empty")
