"""Shared source-lane selection evidence records.

These records describe which source acquisition lane was selected and which
candidate lanes were considered. They do not decide jurisdiction-specific
authority or fallback policy.
"""

from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.quirks_disposition import QuirksDisposition

# Only these statuses prove that an attempted lane supplied the selected
# payload.  Other statuses deliberately remain open-ended for jurisdictional
# diagnostics; in particular, ``selected_parse_failed`` and
# ``context_selected_not_payload`` must never satisfy a routed-selection proof
# merely because they share the ``selected`` prefix.
SOURCE_LANE_SELECTION_SUCCESS_STATUSES: frozenset[str] = frozenset(
    {"selected", "selected_existing_identical"}
)


def is_successful_source_lane_attempt_status(status: str) -> bool:
    """Return whether ``status`` proves a successful source-lane selection.

    The status vocabulary is intentionally not closed for diagnostic rows, but
    this proof boundary is closed and exact.  Callers that need to recognize a
    successful attempt must use this helper rather than a surface prefix test.
    """

    if not isinstance(status, str):
        raise TypeError("source-lane attempt status must be a string")
    return status in SOURCE_LANE_SELECTION_SUCCESS_STATUSES


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceLaneAttempt:
    lane: str
    locator: str = ""
    lane_attempt_status: str = ""
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_non_empty_string("SourceLaneAttempt.lane", self.lane)
        object.__setattr__(
            self,
            "locator",
            _optional_string("SourceLaneAttempt.locator", self.locator),
        )
        _require_non_empty_string(
            "SourceLaneAttempt.lane_attempt_status",
            self.lane_attempt_status,
        )
        object.__setattr__(self, "detail", _frozen_source_lane_detail("SourceLaneAttempt.detail", self.detail))
        _reject_source_lane_overrides("SourceLaneAttempt.detail", self.detail, {"lane", "locator", "lane_attempt_status"})

    def to_dict(self) -> dict[str, WireValue]:
        row: dict[str, WireValue] = {
            "lane": str(self.lane),
            "lane_attempt_status": str(self.lane_attempt_status),
        }
        if self.locator:
            row["locator"] = self.locator
        detail = to_wire_jsonable(
            self.detail,
            path="SourceLaneAttempt.detail",
        )
        if not isinstance(detail, dict):
            raise TypeError("SourceLaneAttempt.detail must encode as a mapping")
        row.update(detail)
        return row

    def _to_diagnostic_dict(self) -> dict[str, FrozenDiagnosticValue]:
        """Preserve the in-memory diagnostic envelope shape.

        ``to_dict`` is the exact persisted wire waist and therefore encodes
        tuples as JSON arrays.  Diagnostic detail remains a phase-local
        evidence projection; keeping its frozen tuple values avoids changing
        the established diagnostic contract while the wire serializer tightens.
        """

        row: dict[str, FrozenDiagnosticValue] = {
            "lane": str(self.lane),
            "lane_attempt_status": str(self.lane_attempt_status),
        }
        if self.locator:
            row["locator"] = str(self.locator)
        row.update(dict(self.detail))
        return row


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceLaneSelectionEvidence:
    rule_id: str
    phase: str
    reason: str
    selected_lane: str
    attempts: tuple[SourceLaneAttempt, ...]
    selected_locator: str = ""
    blocking: bool = False
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("reason", self.reason),
            ("selected_lane", self.selected_lane),
        ):
            _require_non_empty_string(f"SourceLaneSelectionEvidence.{field_name}", value)
        object.__setattr__(
            self,
            "selected_locator",
            _optional_string(
                "SourceLaneSelectionEvidence.selected_locator",
                self.selected_locator,
            ),
        )
        _require_bool("SourceLaneSelectionEvidence.blocking", self.blocking)
        object.__setattr__(
            self,
            "strict_disposition",
            _optional_string(
                "SourceLaneSelectionEvidence.strict_disposition",
                self.strict_disposition,
            ),
        )
        if not isinstance(self.quirks_disposition, QuirksDisposition):
            raise TypeError(
                "SourceLaneSelectionEvidence.quirks_disposition must be a "
                "QuirksDisposition"
            )
        attempts = tuple(self.attempts)
        if not attempts:
            raise ValueError("SourceLaneSelectionEvidence.attempts must be non-empty")
        if not all(isinstance(attempt, SourceLaneAttempt) for attempt in attempts):
            raise ValueError("SourceLaneSelectionEvidence.attempts must contain SourceLaneAttempt records")
        object.__setattr__(self, "attempts", attempts)
        object.__setattr__(
            self,
            "detail",
            _frozen_source_lane_detail("SourceLaneSelectionEvidence.detail", self.detail),
        )
        _validate_source_lane_route_detail(self.detail)
        attempt_lanes = {attempt.lane for attempt in self.attempts}
        selected_attempt_lanes = frozenset(
            attempt.lane
            for attempt in self.attempts
            if is_successful_source_lane_attempt_status(attempt.lane_attempt_status)
        )
        if (
            self.selected_lane not in attempt_lanes
            and not (
                self.detail.get("selected_lane_route_from") in selected_attempt_lanes
                and self.detail.get("selected_lane_routing_rule")
            )
            and not self.selected_lane.startswith("no_source_lane_selected_")
        ):
            raise ValueError(
                "SourceLaneSelectionEvidence.selected_lane must match an attempted lane, "
                "record selected_lane_route_from plus selected_lane_routing_rule, "
                "or use no_source_lane_selected_*"
            )
        _reject_source_lane_overrides(
            "SourceLaneSelectionEvidence.detail",
            self.detail,
            {"selected_source_lane", "selected_source_locator", "source_lane_attempts"},
        )

    def to_diagnostic_detail(self) -> dict[str, FrozenDiagnosticValue]:
        return diagnostic_detail(
            rule_id=self.rule_id,
            family="source_lane_selection",
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
            selected_source_lane=self.selected_lane,
            selected_source_locator=self.selected_locator,
            source_lane_attempts=tuple(
                attempt._to_diagnostic_dict() for attempt in self.attempts
            ),
            detail=self.detail,
        )


def nest_source_lane_selection_detail(
    evidence: SourceLaneSelectionEvidence,
) -> dict[str, FrozenDiagnosticValue]:
    """Flatten typed source-lane evidence only when nesting into diagnostic detail."""

    return evidence.to_diagnostic_detail()


def source_lane_attempt_from_mapping(row: Mapping[str, JsonValue]) -> SourceLaneAttempt:
    if not isinstance(row, Mapping):
        raise TypeError("source_lane_attempt row must be a mapping")
    detail = {key: value for key, value in row.items() if key not in {"lane", "url", "locator", "lane_attempt_status"}}
    return SourceLaneAttempt(
        lane=_mapping_required_string(row, "lane", "SourceLaneAttempt.lane"),
        locator=_mapping_optional_alias_string(
            row,
            ("locator", "url"),
            "SourceLaneAttempt.locator",
        ),
        lane_attempt_status=_mapping_required_string(
            row,
            "lane_attempt_status",
            "SourceLaneAttempt.lane_attempt_status",
        ),
        detail=detail,
    )


def _reject_source_lane_overrides(source: str, values: Mapping[str, JsonValue], reserved: set[str]) -> None:
    overlaps = sorted(reserved.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(f"{source} must not override source-lane keys: {joined}")


def _frozen_source_lane_detail(source: str, values: Mapping[str, JsonValue]) -> FrozenDict:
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


def _require_bool(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a boolean")


def _mapping_required_string(row: Mapping[str, JsonValue], key: str, field_name: str) -> str:
    value = row.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _mapping_optional_alias_string(
    row: Mapping[str, JsonValue],
    keys: tuple[str, ...],
    field_name: str,
) -> str:
    for key in keys:
        value = row.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be a string")
        if value:
            return value
    return ""


def _validate_source_lane_route_detail(values: Mapping[str, JsonValue]) -> None:
    for key in ("selected_lane_route_from", "selected_lane_routing_rule"):
        if key in values and not isinstance(values[key], str):
            raise TypeError(f"SourceLaneSelectionEvidence.detail[{key!r}] must be a string")
