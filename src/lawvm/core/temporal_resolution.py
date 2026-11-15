"""Shared temporal-resolution evidence projection.

This module does not parse commencement language or decide legal temporal
policy. Frontends own those rules. Core only provides a stable diagnostic
shape for the point where a frontend has resolved, deferred, or rejected a
temporal fact.
"""

from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import FrozenDiagnosticValue, FrozenDict, require_frozen_diagnostic_mapping
from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import JsonValue

TemporalResolutionStatus = Literal[
    "fixed_date",
    "immediate",
    "source_backed_override",
    "certified_untriggered",
    "unresolved_contingent",
    "unknown_effective_date",
    "future_effective_date",
]

TEMPORAL_RESOLUTION_FAMILY = "temporal_resolution"
TEMPORAL_RECOVERY_FAMILY = "temporal_recovery"
TEMPORAL_FIXED_DATE: TemporalResolutionStatus = "fixed_date"
TEMPORAL_IMMEDIATE: TemporalResolutionStatus = "immediate"
TEMPORAL_SOURCE_BACKED_OVERRIDE: TemporalResolutionStatus = "source_backed_override"
TEMPORAL_CERTIFIED_UNTRIGGERED: TemporalResolutionStatus = "certified_untriggered"
TEMPORAL_UNRESOLVED_CONTINGENT: TemporalResolutionStatus = "unresolved_contingent"
TEMPORAL_UNKNOWN_EFFECTIVE_DATE: TemporalResolutionStatus = "unknown_effective_date"
TEMPORAL_FUTURE_EFFECTIVE_DATE: TemporalResolutionStatus = "future_effective_date"
TEMPORAL_RESOLUTION_DETAIL_RULE_ID = "temporal_resolution.detail_mapping"

_VALID_TEMPORAL_RESOLUTION_STATUSES = frozenset(
    {
        TEMPORAL_FIXED_DATE,
        TEMPORAL_IMMEDIATE,
        TEMPORAL_SOURCE_BACKED_OVERRIDE,
        TEMPORAL_CERTIFIED_UNTRIGGERED,
        TEMPORAL_UNRESOLVED_CONTINGENT,
        TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        TEMPORAL_FUTURE_EFFECTIVE_DATE,
    }
)
_VALID_TEMPORAL_FAMILIES = frozenset(
    {
        TEMPORAL_RESOLUTION_FAMILY,
        TEMPORAL_RECOVERY_FAMILY,
    }
)
_RESERVED_TEMPORAL_KEYS = frozenset(
    {
        "temporal_resolution_status",
        "effective_date",
        "as_of",
        "source_locator",
        "authority_layer",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalResolutionEvidence:
    """Evidence envelope for frontend-owned temporal resolution decisions."""

    rule_id: str
    phase: str
    reason: str
    temporal_evidence_status: TemporalResolutionStatus
    blocking: bool = False
    family: str = TEMPORAL_RESOLUTION_FAMILY
    effective_date: str = ""
    as_of: str = ""
    source_locator: str = ""
    authority_layer: str = ""
    strict_disposition: str = ""
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("reason", self.reason),
            ("temporal_evidence_status", self.temporal_evidence_status),
        ):
            _require_non_empty_string(
                f"TemporalResolutionEvidence.{field_name}",
                value,
            )
        object.__setattr__(
            self,
            "family",
            _required_string(
                "TemporalResolutionEvidence.family",
                self.family,
            ),
        )
        object.__setattr__(self, 'effective_date',
            _optional_string(
                "TemporalResolutionEvidence.effective_date",
                self.effective_date,
            ),
        )
        object.__setattr__(self, 'as_of',
            _optional_string(
                "TemporalResolutionEvidence.as_of",
                self.as_of,
            ),
        )
        object.__setattr__(self, 'source_locator',
            _optional_string(
                "TemporalResolutionEvidence.source_locator",
                self.source_locator,
            ),
        )
        object.__setattr__(self, 'authority_layer',
            _optional_string(
                "TemporalResolutionEvidence.authority_layer",
                self.authority_layer,
            ),
        )
        object.__setattr__(self, 'strict_disposition',
            _optional_string(
                "TemporalResolutionEvidence.strict_disposition",
                self.strict_disposition,
            ),
        )
        _require_bool("TemporalResolutionEvidence.blocking", self.blocking)
        if not isinstance(self.quirks_disposition, QuirksDisposition):
            raise TypeError(
                "TemporalResolutionEvidence.quirks_disposition must be a "
                "QuirksDisposition"
            )
        if self.temporal_evidence_status not in _VALID_TEMPORAL_RESOLUTION_STATUSES:
            raise ValueError(
                f"TemporalResolutionEvidence.status must be one of "
                f"{sorted(_VALID_TEMPORAL_RESOLUTION_STATUSES)}"
            )
        if self.family not in _VALID_TEMPORAL_FAMILIES:
            raise ValueError(
                f"TemporalResolutionEvidence.family must be one of "
                f"{sorted(_VALID_TEMPORAL_FAMILIES)}"
            )
        object.__setattr__(
            self,
            "detail",
            _frozen_temporal_resolution_detail(self.detail),
        )
        if self.temporal_evidence_status in {
            TEMPORAL_FIXED_DATE,
            TEMPORAL_SOURCE_BACKED_OVERRIDE,
            TEMPORAL_FUTURE_EFFECTIVE_DATE,
        } and not self.effective_date:
            raise ValueError(
                f"TemporalResolutionEvidence(status={self.temporal_evidence_status!r}) requires effective_date"
            )
        if (
            self.temporal_evidence_status == TEMPORAL_CERTIFIED_UNTRIGGERED
            and not self.source_locator
            and not self.authority_layer
            and not self.detail.get("trigger_coverage")
        ):
            raise ValueError(
                "TemporalResolutionEvidence(status='certified_untriggered') "
                "requires source_locator, authority_layer, or trigger_coverage"
            )
        _reject_temporal_overrides(self.detail)

    def to_diagnostic_detail(self) -> dict[str, FrozenDiagnosticValue]:
        temporal_fields: dict[str, str] = {
            "temporal_resolution_status": self.temporal_evidence_status
        }
        if self.effective_date:
            temporal_fields["effective_date"] = self.effective_date
        if self.as_of:
            temporal_fields["as_of"] = self.as_of
        if self.source_locator:
            temporal_fields["source_locator"] = self.source_locator
        if self.authority_layer:
            temporal_fields["authority_layer"] = self.authority_layer
        return diagnostic_detail(
            rule_id=self.rule_id,
            family=self.family,
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition or ("block" if self.blocking else "record"),
            quirks_disposition=self.quirks_disposition,
            **temporal_fields,
            detail=self.detail,
        )


def _reject_temporal_overrides(values: Mapping[str, JsonValue]) -> None:
    overlaps = sorted(_RESERVED_TEMPORAL_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(f"TemporalResolutionEvidence.detail must not override temporal keys: {joined}")


def _frozen_temporal_resolution_detail(values: Mapping[str, JsonValue]) -> FrozenDict:
    detail = require_string_key_mapping(
        values,
        owner="TemporalResolutionEvidence",
        field_name="detail",
        rule_id=TEMPORAL_RESOLUTION_DETAIL_RULE_ID,
    )
    return require_frozen_diagnostic_mapping(
        detail,
        path="TemporalResolutionEvidence.detail",
    )


def _require_non_empty_string(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value.strip():
        raise ValueError(f"{field_name} must be non-empty")


def _required_string(field_name: str, value: JsonValue) -> str:
    _require_non_empty_string(field_name, value)
    return value


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _require_bool(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a boolean")
