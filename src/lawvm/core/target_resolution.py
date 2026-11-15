"""Shared target-resolution evidence projection.

This module does not resolve legal targets. Frontends own source grammar,
candidate discovery, and local fallback policy. Core only provides a stable
diagnostic shape for the point where a frontend records how a source target
was resolved, rejected, or left ambiguous.
"""

from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import require_mapping_string
from lawvm.core.quirks_disposition import QuirksDisposition

TargetResolutionStatus = Literal[
    "resolved",
    "unresolved",
    "ambiguous",
    "fallback_resolved",
    "recovered",
    "rejected",
]

TARGET_RESOLUTION_FAMILY = "target_resolution"
TARGET_RESOLVED: TargetResolutionStatus = "resolved"
TARGET_UNRESOLVED: TargetResolutionStatus = "unresolved"
TARGET_AMBIGUOUS: TargetResolutionStatus = "ambiguous"
TARGET_FALLBACK_RESOLVED: TargetResolutionStatus = "fallback_resolved"
TARGET_RECOVERED: TargetResolutionStatus = "recovered"
TARGET_REJECTED: TargetResolutionStatus = "rejected"

SCOPE_CONFIDENCE_EXPLICIT_SOURCE = "explicit_source"
SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT = "explicit_source_with_context"
SCOPE_CONFIDENCE_INFERRED_FROM_GROUP = "inferred_from_group"
SCOPE_CONFIDENCE_INFERRED_FROM_PAYLOAD = "inferred_from_payload"
SCOPE_CONFIDENCE_INFERRED_FROM_LIVE_UNIQUE = "inferred_from_live_unique"
SCOPE_CONFIDENCE_FALLBACK = "fallback"

_VALID_TARGET_RESOLUTION_STATUSES = frozenset(
    {
        TARGET_RESOLVED,
        TARGET_UNRESOLVED,
        TARGET_AMBIGUOUS,
        TARGET_FALLBACK_RESOLVED,
        TARGET_RECOVERED,
        TARGET_REJECTED,
    }
)
_VALID_SCOPE_CONFIDENCES = frozenset(
    {
        SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
        SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
        SCOPE_CONFIDENCE_INFERRED_FROM_GROUP,
        SCOPE_CONFIDENCE_INFERRED_FROM_PAYLOAD,
        SCOPE_CONFIDENCE_INFERRED_FROM_LIVE_UNIQUE,
        SCOPE_CONFIDENCE_FALLBACK,
    }
)
_RESERVED_TARGET_RESOLUTION_KEYS = frozenset(
    {
        "target_resolution_status",
        "source_target",
        "candidate_count",
        "target_candidates",
        "selected_target",
        "scope_confidence",
        "selected_target_differs_from_source",
    }
)
_RESERVED_TARGET_CANDIDATE_KEYS = frozenset({"target", "reason"})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TargetResolutionCandidate:
    """One frontend-owned candidate considered during target resolution."""

    target: str
    reason: str = ""
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_non_empty_string("TargetResolutionCandidate.target", self.target)
        object.__setattr__(
            self,
            "reason",
            _optional_string("TargetResolutionCandidate.reason", self.reason),
        )
        object.__setattr__(
            self,
            "detail",
            _frozen_target_resolution_detail("TargetResolutionCandidate.detail", self.detail),
        )
        _reject_target_candidate_overrides(self.detail)
        _reject_target_resolution_overrides(self.detail)

    def to_dict(self) -> dict[str, WireValue]:
        """Return the exact JSON/storage projection for one candidate."""

        row: dict[str, JsonValue] = {"target": self.target}
        if self.reason:
            row["reason"] = self.reason
        row.update(dict(self.detail))
        return _wire_mapping(row, path="TargetResolutionCandidate")

    def _to_diagnostic_dict(self) -> dict[str, FrozenDiagnosticValue]:
        """Preserve the phase-local diagnostic shape, including tuples."""

        row: dict[str, FrozenDiagnosticValue] = {"target": self.target}
        if self.reason:
            row["reason"] = self.reason
        row.update(dict(self.detail))
        return row


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TargetResolutionCoverage:
    """Evidence envelope for frontend-owned target/slot selection decisions."""

    rule_id: str
    phase: str
    reason: str
    resolution_status: TargetResolutionStatus
    source_target: str
    candidate_count: int = 0
    candidates: tuple[TargetResolutionCandidate, ...] = ()
    selected_target: str = ""
    scope_confidence: str = ""
    blocking: bool = False
    strict_disposition: str = ""
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("reason", self.reason),
            ("resolution_status", self.resolution_status),
            ("source_target", self.source_target),
        ):
            _require_non_empty_string(f"TargetResolutionCoverage.{field_name}", value)
        object.__setattr__(
            self,
            "selected_target",
            _optional_string(
                "TargetResolutionCoverage.selected_target",
                self.selected_target,
            ),
        )
        object.__setattr__(
            self,
            "scope_confidence",
            _optional_string(
                "TargetResolutionCoverage.scope_confidence",
                self.scope_confidence,
            ),
        )
        object.__setattr__(
            self,
            "strict_disposition",
            _optional_string(
                "TargetResolutionCoverage.strict_disposition",
                self.strict_disposition,
            ),
        )
        _require_nonnegative_int(
            "TargetResolutionCoverage.candidate_count",
            self.candidate_count,
        )
        _require_bool("TargetResolutionCoverage.blocking", self.blocking)
        if not isinstance(self.quirks_disposition, QuirksDisposition):
            raise TypeError(
                "TargetResolutionCoverage.quirks_disposition must be a "
                "QuirksDisposition"
            )
        if self.resolution_status not in _VALID_TARGET_RESOLUTION_STATUSES:
            raise ValueError(
                f"TargetResolutionCoverage.resolution_status must be one of "
                f"{sorted(_VALID_TARGET_RESOLUTION_STATUSES)}"
            )
        candidates = tuple(self.candidates)
        if not all(isinstance(candidate, TargetResolutionCandidate) for candidate in candidates):
            raise ValueError(
                "TargetResolutionCoverage.candidates must contain TargetResolutionCandidate records"
            )
        object.__setattr__(self, "candidates", candidates)
        object.__setattr__(
            self,
            "detail",
            _frozen_target_resolution_detail("TargetResolutionCoverage.detail", self.detail),
        )
        if self.candidate_count < len(self.candidates):
            raise ValueError(
                "TargetResolutionCoverage.candidate_count must cover listed candidates"
            )
        if self.resolution_status in {TARGET_RESOLVED, TARGET_FALLBACK_RESOLVED, TARGET_RECOVERED}:
            if not self.selected_target:
                raise ValueError(
                    f"TargetResolutionCoverage(status={self.resolution_status!r}) requires selected_target"
                )
            if self.candidate_count < 1:
                raise ValueError(
                    f"TargetResolutionCoverage(status={self.resolution_status!r}) requires candidate_count >= 1"
                )
            if (
                self.resolution_status == TARGET_RESOLVED
                and self.candidates
                and self.selected_target not in {candidate.target for candidate in self.candidates}
            ):
                raise ValueError(
                    "TargetResolutionCoverage(status='resolved') selected_target must be one of "
                    "the listed candidates"
                )
        if self.scope_confidence and self.scope_confidence not in _VALID_SCOPE_CONFIDENCES:
            raise ValueError(
                f"TargetResolutionCoverage.scope_confidence must be one of "
                f"{sorted(_VALID_SCOPE_CONFIDENCES)}"
            )
        _reject_target_resolution_overrides(self.detail)

    def to_diagnostic_detail(self) -> dict[str, FrozenDiagnosticValue]:
        # ``diagnostic_detail`` is the legacy in-memory evidence envelope and
        # accepts frontend-local values before the exact wire projection below.
        # ``diagnostic_detail`` is the legacy JSON/projection builder.  Keep
        # this late additive field map on the authoritative substrate waist;
        # the carrier's own frozen diagnostic detail remains validated above.
        target_fields: dict[str, JsonValue] = {
            "target_resolution_status": self.resolution_status,
            "source_target": self.source_target,
            "candidate_count": self.candidate_count,
        }
        if self.candidates:
            target_fields["target_candidates"] = tuple(
                    candidate._to_diagnostic_dict() for candidate in self.candidates
                )
        if self.selected_target:
            target_fields["selected_target"] = self.selected_target
            target_fields["selected_target_differs_from_source"] = (
                self.selected_target != self.source_target
            )
        if self.scope_confidence:
            target_fields["scope_confidence"] = self.scope_confidence
        return diagnostic_detail(
            rule_id=self.rule_id,
            family=TARGET_RESOLUTION_FAMILY,
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition or ("block" if self.blocking else "record"),
            quirks_disposition=self.quirks_disposition,
            # ``diagnostic_detail`` accepts the legacy keyword projection;
            # this typed target field map remains owned by this carrier.
            **target_fields,
            detail=self.detail,
        )


def target_resolution_candidate_from_mapping(row: Mapping[str, JsonValue]) -> TargetResolutionCandidate:
    """Build a candidate while preserving frontend-local fields."""

    detail = {key: value for key, value in row.items() if key not in {"target", "reason"}}
    return TargetResolutionCandidate(
        target=require_mapping_string(
            row.get("target"),
            owner="TargetResolutionCandidate",
            field_name="target",
            required=False,
        ),
        reason=require_mapping_string(
            row.get("reason"),
            owner="TargetResolutionCandidate",
            field_name="reason",
            required=False,
        ),
        detail=detail,
    )


def _reject_target_resolution_overrides(values: Mapping[str, JsonValue]) -> None:
    overlaps = sorted(_RESERVED_TARGET_RESOLUTION_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(
            f"target resolution detail must not override target-resolution keys: {joined}"
        )


def _reject_target_candidate_overrides(values: Mapping[str, JsonValue]) -> None:
    overlaps = sorted(_RESERVED_TARGET_CANDIDATE_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(f"target resolution candidate detail must not override candidate keys: {joined}")


def _frozen_target_resolution_detail(source: str, values: Mapping[str, JsonValue]) -> FrozenDict:
    if not isinstance(values, Mapping):
        raise ValueError(f"{source} must be a mapping")
    return require_frozen_diagnostic_mapping(values, path=source)


def _require_non_empty_string(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value.strip():
        raise ValueError(f"{field_name} must be non-empty")


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _require_nonnegative_int(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{field_name} must be an integer")
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative")


def _require_bool(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a boolean")


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
