"""Shared evidence contract for bounded candidate sets."""

from dataclasses import dataclass, field
from lawvm.substrate.canonical_json import JsonValue
from typing import Literal
from collections.abc import Mapping, Iterable

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import (
    FrozenDict,
    FrozenDiagnosticValue,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import (
    require_string_sequence,
    require_string_tuple,
    require_typed_rows,
)

CandidateSetCompletenessStatus = Literal[
    "complete",
    "partial",
    "truncated",
    "unavailable",
    "rejected",
]

CANDIDATE_SET_COMPLETE: CandidateSetCompletenessStatus = "complete"
CANDIDATE_SET_PARTIAL: CandidateSetCompletenessStatus = "partial"
CANDIDATE_SET_TRUNCATED: CandidateSetCompletenessStatus = "truncated"
CANDIDATE_SET_UNAVAILABLE: CandidateSetCompletenessStatus = "unavailable"
CANDIDATE_SET_REJECTED: CandidateSetCompletenessStatus = "rejected"

_VALID_COMPLETENESS_STATUSES = frozenset(
    {
        CANDIDATE_SET_COMPLETE,
        CANDIDATE_SET_PARTIAL,
        CANDIDATE_SET_TRUNCATED,
        CANDIDATE_SET_UNAVAILABLE,
        CANDIDATE_SET_REJECTED,
    }
)
_CANDIDATE_SET_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "candidate_set_coverage_as_replay_authorization",
    "candidate_set_coverage_as_source_cue_exhaustiveness_proof_without_declared_scope",
    "candidate_set_completeness_as_target_uniqueness_proof",
)
_RESERVED_DETAIL_KEYS = frozenset(
    {
        "scope_id",
        "candidate_set_kind",
        "phase",
        "rule_id",
        "reason",
        "completeness_status",
        "candidate_count",
        "candidate_ids",
        "missing_candidate_count",
        "selected_candidate_ids",
        "blocker_counts",
        "blocker_families",
        "next_promotion_allowed",
        "next_promotion_requires",
    }
)
CANDIDATE_SET_DETAIL_RULE_ID = "candidate_set_coverage.typed_detail_mapping"
CANDIDATE_SET_STRING_TUPLE_RULE_ID = "candidate_set_coverage.string_tuple"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CandidateSetCoverage:
    """Evidence envelope for a bounded candidate set.

    The certificate describes completeness for a declared scope. It does not
    make candidates executable and does not authorize replay.
    """

    scope_id: str
    candidate_set_kind: str
    phase: str
    rule_id: str
    reason: str
    completeness_status: CandidateSetCompletenessStatus
    candidate_count: int
    candidate_ids: tuple[str, ...] = ()
    missing_candidate_count: int = 0
    selected_candidate_ids: tuple[str, ...] = ()
    blocker_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    blocker_families: tuple[str, ...] = ()
    next_promotion_allowed: bool = False
    next_promotion_requires: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        scope_id = _required_string("scope_id", self.scope_id)
        candidate_set_kind = _required_string("candidate_set_kind", self.candidate_set_kind)
        phase = _required_string("phase", self.phase)
        rule_id = _required_string("rule_id", self.rule_id)
        reason = _required_string("reason", self.reason)
        status = _required_string("completeness_status", self.completeness_status)
        if status not in _VALID_COMPLETENESS_STATUSES:
            raise ValueError(
                "CandidateSetCoverage.completeness_status must be one of "
                f"{sorted(_VALID_COMPLETENESS_STATUSES)}"
            )
        object.__setattr__(self, "scope_id", scope_id)
        object.__setattr__(self, "candidate_set_kind", candidate_set_kind)
        object.__setattr__(self, "phase", phase)
        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(self, "reason", reason)
        object.__setattr__(self, "completeness_status", status)
        _require_nonnegative_int("candidate_count", self.candidate_count)
        _require_nonnegative_int("missing_candidate_count", self.missing_candidate_count)
        if not isinstance(self.next_promotion_allowed, bool):
            raise ValueError("CandidateSetCoverage.next_promotion_allowed must be boolean")
        candidate_ids = _string_tuple("candidate_ids", self.candidate_ids)
        selected_ids = _string_tuple("selected_candidate_ids", self.selected_candidate_ids)
        blocker_families = _string_tuple("blocker_families", self.blocker_families)
        next_requires = _string_tuple("next_promotion_requires", self.next_promotion_requires)
        if self.candidate_count < len(candidate_ids):
            raise ValueError("CandidateSetCoverage.candidate_count must cover candidate_ids")
        if not set(selected_ids).issubset(set(candidate_ids)):
            raise ValueError(
                "CandidateSetCoverage.selected_candidate_ids must be a subset of candidate_ids"
            )
        if status == CANDIDATE_SET_COMPLETE and self.missing_candidate_count != 0:
            raise ValueError(
                "CandidateSetCoverage(status='complete') requires missing_candidate_count=0"
            )
        if self.next_promotion_allowed and status != CANDIDATE_SET_COMPLETE:
            raise ValueError(
                "CandidateSetCoverage.next_promotion_allowed requires complete status"
            )
        blocker_counts = _int_mapping("blocker_counts", self.blocker_counts)
        _reject_reserved_detail_keys(self.detail)
        object.__setattr__(self, "candidate_ids", candidate_ids)
        object.__setattr__(self, "selected_candidate_ids", selected_ids)
        object.__setattr__(self, "blocker_counts", blocker_counts)
        object.__setattr__(self, "blocker_families", blocker_families)
        object.__setattr__(self, "next_promotion_requires", next_requires)
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(self.detail, path="CandidateSetCoverage.detail"),
        )

    def to_dict(self) -> dict[str, WireValue]:
        payload: dict[str, WireValue] = {
            "scope_id": self.scope_id,
            "candidate_set_kind": self.candidate_set_kind,
            "phase": self.phase,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "completeness_status": self.completeness_status,
            "candidate_count": self.candidate_count,
            "candidate_ids": list(self.candidate_ids),
            "missing_candidate_count": self.missing_candidate_count,
            "selected_candidate_ids": list(self.selected_candidate_ids),
            "blocker_counts": dict(self.blocker_counts),
            "blocker_families": list(self.blocker_families),
            "next_promotion_allowed": self.next_promotion_allowed,
            "next_promotion_requires": list(self.next_promotion_requires),
        }
        payload.update(_wire_mapping(self.detail, path="CandidateSetCoverage.detail"))
        return payload


def candidate_set_evidence_report(
    certificates: (
        CandidateSetCoverage
        | Mapping[str, JsonValue]
        | tuple[CandidateSetCoverage | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str,
    report_kind: str = "candidate_set_coverage",
) -> EvidenceSurfaceReport:
    """Project candidate-set certificates into a shared passive report."""

    rows = tuple(_candidate_set_mapping(row) for row in _candidate_set_sequence(certificates))
    report_rows = tuple(_candidate_set_report_row(row) for row in rows)
    status_counts = _counts(str(row.get("completeness_status") or "") for row in rows)
    kind_counts = _counts(str(row.get("candidate_set_kind") or "") for row in rows)
    phase_counts = _counts(str(row.get("phase") or "") for row in rows)
    blocker_family_counts = _counts(
        str(family)
        for row in rows
        for family in _sequence(row.get("blocker_families"))
    )
    summary = {
        "candidate_set_coverage_count": len(rows),
        "candidate_set_status_counts": status_counts,
        "candidate_set_kind_counts": kind_counts,
        "phase_counts": phase_counts,
        "blocker_family_counts": blocker_family_counts,
        "complete_count": status_counts.get(CANDIDATE_SET_COMPLETE) or 0,
        "incomplete_count": len(rows) - (status_counts.get(CANDIDATE_SET_COMPLETE) or 0),
        "candidate_count": sum(
            _admit_summary_count(row.get("candidate_count")) for row in rows
        ),
        "missing_candidate_count": sum(
            _admit_summary_count(row.get("missing_candidate_count")) for row in rows
        ),
        "next_promotion_allowed_count": sum(
            1 for row in rows if bool(row.get("next_promotion_allowed"))
        ),
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.candidate_set_report.v1",
        truth_claim="bounded candidate-set completeness projections",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=report_rows,
        detail={
            "safe_default": "treat_candidate_sets_as_completeness_evidence_not_replay_authority",
            "forbidden_shortcuts": _CANDIDATE_SET_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("candidate_set_coverage",),
        },
    )


def _candidate_set_sequence(
    value: (
        CandidateSetCoverage
        | Mapping[str, JsonValue]
        | tuple[CandidateSetCoverage | Mapping[str, JsonValue], ...]
    ),
) -> tuple[CandidateSetCoverage | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="CandidateSetCoverage",
        field_name="certificates",
        row_types=(CandidateSetCoverage,),
        row_description="certificate",
        mapping_key_rule_id=CANDIDATE_SET_DETAIL_RULE_ID,
    )


def _candidate_set_mapping(value: CandidateSetCoverage | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    if isinstance(value, CandidateSetCoverage):
        return value.to_dict()
    # Rehydrate through the dataclass so mapping rows get the same validation.
    return CandidateSetCoverage(
        scope_id=_required_string("scope_id", value.get("scope_id")),
        candidate_set_kind=_required_string(
            "candidate_set_kind", value.get("candidate_set_kind")
        ),
        phase=_required_string("phase", value.get("phase")),
        rule_id=_required_string("rule_id", value.get("rule_id")),
        reason=_required_string("reason", value.get("reason")),
        completeness_status=_mapping_completeness_status(value),
        candidate_count=_required_nonnegative_int_value("candidate_count", value.get("candidate_count")),
        candidate_ids=require_string_sequence(
            value.get("candidate_ids"),
            owner="CandidateSetCoverage",
            field_name="candidate_ids",
        ),
        missing_candidate_count=_required_nonnegative_int_value(
            "missing_candidate_count",
            value.get("missing_candidate_count") or 0,
        ),
        selected_candidate_ids=require_string_sequence(
            value.get("selected_candidate_ids"),
            owner="CandidateSetCoverage",
            field_name="selected_candidate_ids",
        ),
        blocker_counts=_mapping_str_int(value.get("blocker_counts")),
        blocker_families=require_string_sequence(
            value.get("blocker_families"),
            owner="CandidateSetCoverage",
            field_name="blocker_families",
        ),
        next_promotion_allowed=_mapping_bool(
            "next_promotion_allowed",
            value.get("next_promotion_allowed"),
        ),
        next_promotion_requires=require_string_sequence(
            value.get("next_promotion_requires"),
            owner="CandidateSetCoverage",
            field_name="next_promotion_requires",
        ),
        detail=_mapping_detail_without_certificate_keys(value),
    ).to_dict()


def _candidate_set_report_row(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return {
        **dict(row),
        "surface": "candidate_set_coverage",
        "row_id": str(row.get("scope_id") or ""),
        "subject_id": str(row.get("scope_id") or ""),
        "row_status": str(row.get("completeness_status") or ""),
        "proof_ref": str(row.get("rule_id") or ""),
        "forbidden_shortcuts": _CANDIDATE_SET_REPORT_FORBIDDEN_SHORTCUTS,
    }


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"CandidateSetCoverage.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"CandidateSetCoverage.{field_name} is required")
    return text


def _require_nonnegative_int(field_name: str, value: JsonValue | None) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"CandidateSetCoverage.{field_name} must be an integer")
    if value < 0:
        raise ValueError(f"CandidateSetCoverage.{field_name} must be non-negative")


def _string_tuple(field_name: str, values: JsonValue | None) -> tuple[str, ...]:
    return require_string_tuple(
        values,
        subject=f"CandidateSetCoverage.{field_name}",
        rule_id=CANDIDATE_SET_STRING_TUPLE_RULE_ID,
    )


def _int_mapping(field_name: str, value: JsonValue | None) -> Mapping[str, int]:
    if not isinstance(value, Mapping):
        raise ValueError(f"CandidateSetCoverage.{field_name} must be a mapping")
    normalized: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str):
            raise TypeError(f"CandidateSetCoverage.{field_name} keys must be strings")
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError(f"CandidateSetCoverage.{field_name} values must be integers")
        if count < 0:
            raise ValueError(f"CandidateSetCoverage.{field_name} values must be non-negative")
        normalized[key] = count
    return FrozenDict[int](normalized)


def _mapping_str_int(value: JsonValue | None) -> Mapping[str, int]:
    if value is None:
        return {}
    return _int_mapping("blocker_counts", value)


def _mapping_bool(field_name: str, value: JsonValue | None) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ValueError(f"CandidateSetCoverage.{field_name} must be boolean")
    return value


def _mapping_detail_without_certificate_keys(value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    _reject_detail_key_types(value)
    return {
        key: item
        for key, item in value.items()
        if key not in _RESERVED_DETAIL_KEYS
    }


def _required_nonnegative_int_value(field_name: str, value: JsonValue | None) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"CandidateSetCoverage.{field_name} must be an integer")
    if value < 0:
        raise ValueError(f"CandidateSetCoverage.{field_name} must be non-negative")
    return value


def _mapping_completeness_status(
    row: Mapping[str, JsonValue],
) -> CandidateSetCompletenessStatus:
    """Admit the closed status vocabulary at the mapping projection waist."""

    value = row.get("completeness_status")
    if value == CANDIDATE_SET_COMPLETE:
        return CANDIDATE_SET_COMPLETE
    if value == CANDIDATE_SET_PARTIAL:
        return CANDIDATE_SET_PARTIAL
    if value == CANDIDATE_SET_TRUNCATED:
        return CANDIDATE_SET_TRUNCATED
    if value == CANDIDATE_SET_UNAVAILABLE:
        return CANDIDATE_SET_UNAVAILABLE
    if value == CANDIDATE_SET_REJECTED:
        return CANDIDATE_SET_REJECTED
    raise ValueError(
        "CandidateSetCoverage.completeness_status must be one of "
        f"{sorted(_VALID_COMPLETENESS_STATUSES)}"
    )


def _admit_summary_count[T](value: T) -> int:
    """Admit an exact count for report aggregation (``bool`` rejected)."""
    if value is None:
        return 0
    if type(value) is int:
        return value
    raise TypeError(
        "candidate-set summary count requires type(x) is int "
        f"(bool rejected); got {type(value).__name__}"
    )


def _sequence(value: JsonValue | None) -> tuple[JsonValue, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, list | tuple):
        return tuple(value)
    return ()


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _reject_reserved_detail_keys(values: Mapping[str, JsonValue]) -> None:
    if not isinstance(values, Mapping):
        raise ValueError("CandidateSetCoverage.detail must be a mapping")
    _reject_detail_key_types(values)
    overlaps = sorted(_RESERVED_DETAIL_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(f"candidate set detail must not override certificate keys: {joined}")


def _reject_detail_key_types(values: Mapping[str, JsonValue]) -> None:
    if not isinstance(values, Mapping):
        raise ValueError("CandidateSetCoverage.detail must be a mapping")
    keys: list[object] = [*values]
    non_string_keys = tuple(key for key in keys if not isinstance(key, str))
    if non_string_keys:
        raise TypeError(
            "CandidateSetCoverage.detail keys must be strings; "
            f"rule_id={CANDIDATE_SET_DETAIL_RULE_ID}"
        )


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project candidate-set detail through the exact wire boundary."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
