"""Shared source-chain completeness proof-surface projection.

Source completeness is source-chain diagnostics.  It records whether the
compiler had source artifacts and dates for the amendment chain.  It is not
source identity proof, commencement proof, or replay authorization.
"""

from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.projection_rows import (
    require_string_key_mapping,
    require_typed_sequence,
)
from lawvm.core.quirks_disposition import QuirksDisposition

_SOURCE_COMPLETENESS_REQUIRED_PROOFS: tuple[str, ...] = (
    "source_identity_proof",
    "commencement_or_effective_date_proof",
    "phase_local_replay_authorization",
)
_SOURCE_COMPLETENESS_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "source_completeness_status_as_replay_authorization",
    "source_available_count_as_source_identity_proof",
    "date_available_count_as_commencement_proof",
)
_SOURCE_COMPLETENESS_SAFE_DEFAULT = (
    "treat_source_completeness_as_diagnostic_not_replay_authorization"
)
SOURCE_COMPLETENESS_ORACLE_SUSPECT_FAMILIES = frozenset({
    "oracle_version_effective_after_cutoff",
    "oracle_version_expired_before_cutoff",
    "oracle_missing_version_pin",
})
SOURCE_COMPLETENESS_PENDING_FAMILIES = frozenset({
    "pending_future_effect_after_cutoff",
})
SOURCE_COMPLETENESS_COUNT_RULE_ID = "source_completeness.typed_count_mapping"
SOURCE_COMPLETENESS_STATUTE_ID_RULE_ID = "source_completeness.typed_statute_id_mapping"
SOURCE_COMPLETENESS_DETAIL_RULE_ID = "source_completeness.typed_detail_mapping"
_SOURCE_COMPLETENESS_COUNT_FIELDS = (
    "chain_length",
    "source_available",
    "dates_available",
)


def format_source_completeness_issue_detail(
    families: tuple[str, ...] | list[str],
    reasons: tuple[str, ...] | list[str],
) -> str:
    """Compact report detail for source-completeness issue-family columns."""

    parts: list[str] = []
    for family in families:
        if family:
            parts.append(str(family))
    for reason in reasons:
        if reason:
            parts.append(str(reason))
    return "|".join(parts)


def source_completeness_has_oracle_suspect_family(families: tuple[str, ...] | list[str]) -> bool:
    """Return whether issue families describe oracle-version drift, not missing source XML."""

    return any(family in SOURCE_COMPLETENESS_ORACLE_SUSPECT_FAMILIES for family in families)


def source_completeness_has_pending_family(families: tuple[str, ...] | list[str]) -> bool:
    """Return whether issue families require a later oracle-version check."""

    return any(family in SOURCE_COMPLETENESS_PENDING_FAMILIES for family in families)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceCompletenessStatus:
    """Report-facing source-chain completeness status.

    Counts are factual diagnostics only.  A complete count set means the chain
    had source/date coverage according to the frontend, not that replay is
    authorized or that each source/date has been independently proved.
    """

    jurisdiction: str
    statute_id: str
    chain_length: int
    source_available: int
    dates_available: int
    owner_phase: str = "source_chain_elaboration"
    safe_default: str = _SOURCE_COMPLETENESS_SAFE_DEFAULT
    forbidden_shortcuts: tuple[str, ...] = _SOURCE_COMPLETENESS_FORBIDDEN_SHORTCUTS
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "statute_id",
            _optional_string("statute_id", self.statute_id),
        )
        object.__setattr__(
            self,
            "owner_phase",
            _required_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(self, "chain_length", _nonnegative_int("chain_length", self.chain_length))
        object.__setattr__(self, "source_available", _nonnegative_int("source_available", self.source_available))
        object.__setattr__(self, "dates_available", _nonnegative_int("dates_available", self.dates_available))
        if self.source_available > self.chain_length:
            raise ValueError("SourceCompletenessStatus.source_available cannot exceed chain_length")
        if self.dates_available > self.chain_length:
            raise ValueError("SourceCompletenessStatus.dates_available cannot exceed chain_length")
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("safe_default", self.safe_default),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="SourceCompletenessStatus",
            field_name="detail",
            rule_id=SOURCE_COMPLETENESS_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="SourceCompletenessStatus.detail",
            ),
        )

    @property
    def missing_sources(self) -> int:
        return max(self.chain_length - self.source_available, 0)

    @property
    def missing_dates(self) -> int:
        return max(self.chain_length - self.dates_available, 0)

    @property
    def status(self) -> str:
        return "complete" if self.missing_sources == 0 and self.missing_dates == 0 else "incomplete"

    @property
    def row_id(self) -> str:
        return f"{self.jurisdiction}:{self.statute_id or 'unknown'}:source-completeness"

    @property
    def counts(self) -> dict[str, int]:
        return {
            "chain_length": self.chain_length,
            "source_available": self.source_available,
            "dates_available": self.dates_available,
            "missing_sources": self.missing_sources,
            "missing_dates": self.missing_dates,
        }

    def to_execution_authorization(self) -> ExecutionAuthorization:
        detail_payload = {
            **dict(self.detail),
            "jurisdiction": self.jurisdiction,
            "statute_id": self.statute_id,
            "counts": self.counts,
            "row_status": self.status,
        }
        return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.UNSATISFIED,
            authorization_status=(
                "source_chain_complete_not_replay_authority"
                if self.status == "complete"
                else "source_chain_incomplete"
            ),
            authorization_rule_id=f"{self.row_id}:source-chain-completeness",
            owner_phase=self.owner_phase,
            strict_disposition="record" if self.status == "complete" else "block",
            quirks_disposition=QuirksDisposition.RECORD,
            validator_status="source_chain_completeness_counts_only",
            required_proofs=_SOURCE_COMPLETENESS_REQUIRED_PROOFS,
            safe_default=self.safe_default,
            forbidden_shortcuts=self.forbidden_shortcuts,
            detail=detail_payload,
        )

    def to_dict(self) -> dict[str, WireValue]:
        authorization = self.to_execution_authorization().to_dict()
        authorization_wire = _wire_mapping(
            authorization,
            path="SourceCompletenessStatus.execution_authorization",
        )
        authorization_ref = authorization_wire.get("authorization_rule_id")
        if not isinstance(authorization_ref, str):
            raise TypeError(
                "SourceCompletenessStatus.execution_authorization.authorization_rule_id "
                "must encode as a string"
            )
        counts_wire = _wire_mapping(
            self.counts,
            path="SourceCompletenessStatus.counts",
        )
        forbidden_shortcuts_wire = _wire_list(
            list(self.forbidden_shortcuts),
            path="SourceCompletenessStatus.forbidden_shortcuts",
        )
        detail_wire = _wire_mapping(
            self.detail,
            path="SourceCompletenessStatus.detail",
        )
        return {
            "row_id": self.row_id,
            "subject_id": self.statute_id or self.row_id,
            "jurisdiction": self.jurisdiction,
            "statute_id": self.statute_id,
            "row_status": self.status,
            "owner_phase": self.owner_phase,
            "counts": counts_wire,
            "assessment_verdict": authorization_wire["assessment_verdict"],
            "authorization_status": authorization_wire["authorization_status"],
            "authorization_ref": authorization_ref,
            "execution_authorization": authorization_wire,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": forbidden_shortcuts_wire,
            "detail": detail_wire,
        }


def source_completeness_status_from_mapping(
    payload: Mapping[str, JsonValue],
    *,
    jurisdiction: str,
    owner_phase: str = "source_chain_elaboration",
) -> SourceCompletenessStatus | None:
    """Build a status object from report payload source-completeness counts."""

    if not isinstance(payload, Mapping):
        raise ValueError(
            "SourceCompletenessStatus.payload must be a mapping; "
            f"rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    if "source_completeness" not in payload or payload["source_completeness"] is None:
        return None
    source_completeness = payload["source_completeness"]
    if not isinstance(source_completeness, Mapping):
        raise ValueError(
            "SourceCompletenessStatus.source_completeness must be a mapping; "
            f"rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    source_completeness = require_string_key_mapping(
        source_completeness,
        owner="SourceCompletenessStatus",
        field_name="source_completeness",
        rule_id=SOURCE_COMPLETENESS_COUNT_RULE_ID,
    )
    if not source_completeness:
        return None
    missing_fields = tuple(
        field_name
        for field_name in _SOURCE_COMPLETENESS_COUNT_FIELDS
        if field_name not in source_completeness
    )
    if missing_fields:
        raise ValueError(
            "SourceCompletenessStatus.source_completeness is missing required count fields: "
            f"{', '.join(missing_fields)}; rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    chain_length = _coerce_nonnegative(
        "chain_length", source_completeness["chain_length"]
    )
    source_available = _coerce_nonnegative(
        "source_available", source_completeness["source_available"]
    )
    dates_available = _coerce_nonnegative(
        "dates_available", source_completeness["dates_available"]
    )
    if chain_length == 0 and source_available == 0 and dates_available == 0:
        return None
    # Present null must stay rejectable; do not coalesce None via ``or ""``.
    statute_id_value = payload["statute_id"] if "statute_id" in payload else ""
    statute_id = _mapping_optional_string(
        "statute_id",
        statute_id_value,
        rule_id=SOURCE_COMPLETENESS_STATUTE_ID_RULE_ID,
    )
    return SourceCompletenessStatus(
        jurisdiction=jurisdiction,
        statute_id=statute_id,
        chain_length=chain_length,
        source_available=source_available,
        dates_available=dates_available,
        owner_phase=owner_phase,
        detail=require_frozen_diagnostic_mapping(
            {"source_completeness_input": source_completeness},
            path="SourceCompletenessStatus.detail",
        ),
    )


def source_completeness_evidence_report(
    statuses: SourceCompletenessStatus | tuple[SourceCompletenessStatus, ...],
    *,
    jurisdiction: str,
    report_kind: str = "source_completeness_status",
) -> EvidenceSurfaceReport:
    """Project source-completeness statuses into a shared evidence report."""

    status_rows = require_typed_sequence(
            statuses,
            owner="SourceCompletenessStatus",
            field_name="statuses",
            row_type=SourceCompletenessStatus,
            row_description="source completeness status",
        )
    rows = tuple(
        {"surface": "source_completeness_status", **status.to_dict()}
        for status in status_rows
    )
    status_counts: dict[str, int] = {}
    total_missing_sources = 0
    total_missing_dates = 0
    for status in status_rows:
        status_counts[status.status] = (status_counts[status.status] if status.status in status_counts else 0) + 1
        total_missing_sources += status.missing_sources
        total_missing_dates += status.missing_dates
    summary = {
        "source_completeness_status_count": len(status_rows),
        "status_counts": status_counts,
        "missing_sources": total_missing_sources,
        "missing_dates": total_missing_dates,
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.source_completeness_status.v1",
        truth_claim="source-chain completeness diagnostics",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=rows,
        rows_truncated=False,
        detail={
            "safe_default": _SOURCE_COMPLETENESS_SAFE_DEFAULT,
            "forbidden_shortcuts": _SOURCE_COMPLETENESS_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("source_completeness_status",),
        },
    )


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceCompletenessStatus.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"SourceCompletenessStatus.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceCompletenessStatus.{field_name} must be a string")
    return value


def _mapping_optional_string(field_name: str, value: JsonValue, *, rule_id: str) -> str:
    """Require an optional string field at a report-mapping boundary.

    Missing fields are represented by the caller as the typed empty-string
    default.  A present null or scalar must not be stringified into a subject
    identity.
    """

    if not isinstance(value, str):
        raise ValueError(
            f"SourceCompletenessStatus.{field_name} must be a string; "
            f"got {type(value).__name__}; rule_id={rule_id}"
        )
    return value


def _nonnegative_int(field_name: str, value: JsonValue) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"SourceCompletenessStatus.{field_name} must be a non-negative int")
    return value


def _coerce_nonnegative(field_name: str, value: JsonValue) -> int:
    if isinstance(value, bool):
        raise ValueError(
            f"SourceCompletenessStatus.source_completeness.{field_name} must be a "
            f"non-negative integer; got bool; rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    if isinstance(value, int):
        numeric = value
    elif isinstance(value, str) and value.strip().isdigit():
        digits = value.strip()
        numeric = int(digits)
    else:
        raise ValueError(
            f"SourceCompletenessStatus.source_completeness.{field_name} must be a "
            f"non-negative integer; got {type(value).__name__}; "
            f"rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    if numeric < 0:
        raise ValueError(
            f"SourceCompletenessStatus.source_completeness.{field_name} must be a "
            f"non-negative integer; got {numeric}; rule_id={SOURCE_COMPLETENESS_COUNT_RULE_ID}"
        )
    return numeric


def _string_tuple(field_name: str, values: JsonValue) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(f"SourceCompletenessStatus.{field_name} must be a tuple of strings")
    if not all(isinstance(value, str) for value in values):
        raise TypeError(f"SourceCompletenessStatus.{field_name} must contain strings")
    if not values:
        raise ValueError(f"SourceCompletenessStatus.{field_name} must not be empty")
    return values


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


def _wire_list(value: JsonValue, *, path: str) -> list[WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, list):
        raise TypeError(f"{path} must encode as a list")
    return encoded
