"""Shared passive source-unit coverage accounting surface."""

from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
    require_string_sequence,
    require_string_tuple,
    require_typed_rows,
)

SourceUnitCoverageStatus = Literal[
    "enumerated",
    "lineage_witnessed",
    "frontier_witnessed",
    "unclassified",
    "blocked",
]

SOURCE_UNIT_ENUMERATED: SourceUnitCoverageStatus = "enumerated"
SOURCE_UNIT_LINEAGE_WITNESSED: SourceUnitCoverageStatus = "lineage_witnessed"
SOURCE_UNIT_FRONTIER_WITNESSED: SourceUnitCoverageStatus = "frontier_witnessed"
SOURCE_UNIT_UNCLASSIFIED: SourceUnitCoverageStatus = "unclassified"
SOURCE_UNIT_BLOCKED: SourceUnitCoverageStatus = "blocked"

_VALID_STATUSES = frozenset(
    {
        SOURCE_UNIT_ENUMERATED,
        SOURCE_UNIT_LINEAGE_WITNESSED,
        SOURCE_UNIT_FRONTIER_WITNESSED,
        SOURCE_UNIT_UNCLASSIFIED,
        SOURCE_UNIT_BLOCKED,
    }
)
_STATUS_BY_VALUE: dict[str, SourceUnitCoverageStatus] = {
    SOURCE_UNIT_ENUMERATED: SOURCE_UNIT_ENUMERATED,
    SOURCE_UNIT_LINEAGE_WITNESSED: SOURCE_UNIT_LINEAGE_WITNESSED,
    SOURCE_UNIT_FRONTIER_WITNESSED: SOURCE_UNIT_FRONTIER_WITNESSED,
    SOURCE_UNIT_UNCLASSIFIED: SOURCE_UNIT_UNCLASSIFIED,
    SOURCE_UNIT_BLOCKED: SOURCE_UNIT_BLOCKED,
}


def _coverage_status(value: str) -> SourceUnitCoverageStatus:
    try:
        return _STATUS_BY_VALUE[value]
    except KeyError as exc:
        raise ValueError(
            "SourceUnitCoverage.coverage_status must be one of "
            f"{sorted(_VALID_STATUSES)}"
        ) from exc
_SOURCE_UNIT_COVERAGE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "source_unit_coverage_as_replay_authorization",
    "source_unit_coverage_as_complete_source_enumeration",
    "lineage_witness_as_source_unit_exhaustiveness_proof",
)
SOURCE_UNIT_DETAIL_RULE_ID = "source_unit_coverage.typed_detail_mapping"
SOURCE_UNIT_STRING_TUPLE_RULE_ID = "source_unit_coverage.string_tuple"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceUnitCoverage:
    """Passive row for one source unit in a declared coverage scope."""

    coverage_id: str
    jurisdiction: str
    source_artifact_id: str
    source_unit_id: str
    owner_phase: str
    coverage_status: SourceUnitCoverageStatus
    unit_family: str
    source_role: str = ""
    source_lane: str = ""
    refs: tuple[str, ...] = ()
    required_proofs: tuple[str, ...] = ()
    safe_default: str = ""
    forbidden_shortcuts: tuple[str, ...] = _SOURCE_UNIT_COVERAGE_FORBIDDEN_SHORTCUTS
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "coverage_id",
            _required_string("coverage_id", self.coverage_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "source_artifact_id",
            _required_string("source_artifact_id", self.source_artifact_id),
        )
        object.__setattr__(
            self,
            "source_unit_id",
            _required_string("source_unit_id", self.source_unit_id),
        )
        object.__setattr__(
            self,
            "owner_phase",
            _required_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(
            self,
            "coverage_status",
            _required_string("coverage_status", self.coverage_status),
        )
        object.__setattr__(
            self,
            "unit_family",
            _required_string("unit_family", self.unit_family),
        )
        if self.coverage_status not in _VALID_STATUSES:
            raise ValueError(
                "SourceUnitCoverage.coverage_status must be one of "
                f"{sorted(_VALID_STATUSES)}"
            )
        object.__setattr__(
            self,
            "source_role",
            _optional_string("source_role", self.source_role),
        )
        object.__setattr__(
            self,
            "source_lane",
            _optional_string("source_lane", self.source_lane),
        )
        object.__setattr__(self, "refs", _string_tuple("refs", self.refs))
        object.__setattr__(
            self,
            "required_proofs",
            _string_tuple("required_proofs", self.required_proofs),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("safe_default", self.safe_default),
        )
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        if not self.forbidden_shortcuts:
            raise ValueError("SourceUnitCoverage.forbidden_shortcuts is required")
        detail = require_string_key_mapping(
            self.detail,
            owner="SourceUnitCoverage",
            field_name="detail",
            rule_id=SOURCE_UNIT_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="SourceUnitCoverage.detail",
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "coverage_id": self.coverage_id,
            "jurisdiction": self.jurisdiction,
            "source_artifact_id": self.source_artifact_id,
            "source_unit_id": self.source_unit_id,
            "owner_phase": self.owner_phase,
            "coverage_status": self.coverage_status,
            "unit_family": self.unit_family,
            "source_role": self.source_role,
            "source_lane": self.source_lane,
            "refs": list(self.refs),
            "required_proofs": list(self.required_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(self.detail, path="SourceUnitCoverage.detail"),
        }


def source_unit_coverage_evidence_report(
    coverage_rows: (
        SourceUnitCoverage
        | Mapping[str, JsonValue]
        | tuple[SourceUnitCoverage | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str,
    report_kind: str = "source_unit_coverage",
) -> EvidenceSurfaceReport:
    """Project source-unit coverage rows into a passive evidence report."""

    rows = tuple(
        _source_unit_coverage_mapping(row)
        for row in _coverage_sequence(coverage_rows)
    )
    status_counts = _counts(str(row.get("coverage_status") or "") for row in rows)
    family_counts = _counts(str(row.get("unit_family") or "") for row in rows)
    phase_counts = _counts(str(row.get("owner_phase") or "") for row in rows)
    summary = {
        "source_unit_coverage_count": len(rows),
        "coverage_status_counts": status_counts,
        "unit_family_counts": family_counts,
        "owner_phase_counts": phase_counts,
        "enumerated_count": status_counts.get(SOURCE_UNIT_ENUMERATED) or 0,
        "lineage_witnessed_count": status_counts.get(SOURCE_UNIT_LINEAGE_WITNESSED) or 0,
        "frontier_witnessed_count": status_counts.get(SOURCE_UNIT_FRONTIER_WITNESSED) or 0,
        "unclassified_count": status_counts.get(SOURCE_UNIT_UNCLASSIFIED) or 0,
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
        schema="lawvm.source_unit_coverage.v1",
        truth_claim="declared source-unit coverage rows",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=tuple(_source_unit_coverage_report_row(row) for row in rows),
        detail={
            "safe_default": "treat_source_unit_coverage_as_accounting_not_replay_authority",
            "forbidden_shortcuts": _SOURCE_UNIT_COVERAGE_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("source_unit_coverage",),
        },
    )


def _coverage_sequence(
    value: (
        SourceUnitCoverage
        | Mapping[str, JsonValue]
        | tuple[SourceUnitCoverage | Mapping[str, JsonValue], ...]
    ),
) -> tuple[SourceUnitCoverage | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="SourceUnitCoverage",
        field_name="coverage_rows",
        row_types=(SourceUnitCoverage,),
        row_description="coverage row",
    )


def _source_unit_coverage_mapping(
    value: SourceUnitCoverage | Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    if isinstance(value, SourceUnitCoverage):
        return value.to_dict()
    return SourceUnitCoverage(
        coverage_id=require_mapping_string(
            value.get("coverage_id"), owner="SourceUnitCoverage", field_name="coverage_id", required=True
        ),
        jurisdiction=require_mapping_string(
            value.get("jurisdiction"), owner="SourceUnitCoverage", field_name="jurisdiction", required=True
        ),
        source_artifact_id=require_mapping_string(
            value.get("source_artifact_id"),
            owner="SourceUnitCoverage",
            field_name="source_artifact_id",
            required=True,
        ),
        source_unit_id=require_mapping_string(
            value.get("source_unit_id"), owner="SourceUnitCoverage", field_name="source_unit_id", required=True
        ),
        owner_phase=require_mapping_string(
            value.get("owner_phase"), owner="SourceUnitCoverage", field_name="owner_phase", required=True
        ),
        coverage_status=_coverage_status(
            require_mapping_string(
                value.get("coverage_status"),
                owner="SourceUnitCoverage",
                field_name="coverage_status",
                required=True,
            )
        ),
        unit_family=require_mapping_string(
            value.get("unit_family"), owner="SourceUnitCoverage", field_name="unit_family", required=True
        ),
        source_role=require_mapping_string(
            value.get("source_role"), owner="SourceUnitCoverage", field_name="source_role", required=False
        ),
        source_lane=require_mapping_string(
            value.get("source_lane"), owner="SourceUnitCoverage", field_name="source_lane", required=False
        ),
        refs=require_string_sequence(
            value["refs"] if "refs" in value else (),
            owner="SourceUnitCoverage",
            field_name="refs",
        ),
        required_proofs=require_string_sequence(
            value["required_proofs"] if "required_proofs" in value else (),
            owner="SourceUnitCoverage",
            field_name="required_proofs",
        ),
        safe_default=require_mapping_string(
            value.get("safe_default"), owner="SourceUnitCoverage", field_name="safe_default", required=True
        ),
        forbidden_shortcuts=require_string_sequence(
            value.get("forbidden_shortcuts", _SOURCE_UNIT_COVERAGE_FORBIDDEN_SHORTCUTS),
            owner="SourceUnitCoverage",
            field_name="forbidden_shortcuts",
        ),
        detail=require_frozen_diagnostic_mapping(
            require_string_key_mapping(
                value["detail"] if "detail" in value else {},
                owner="SourceUnitCoverage",
                field_name="detail",
                rule_id=SOURCE_UNIT_DETAIL_RULE_ID,
            ),
            path="SourceUnitCoverage.detail",
        ),
    ).to_dict()


def _source_unit_coverage_report_row(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    coverage_id = str(row.get("coverage_id") or "")
    return {
        **dict(row),
        "surface": "source_unit_coverage",
        "row_id": coverage_id,
        "subject_id": str(row.get("source_unit_id") or coverage_id),
        "row_status": str(row.get("coverage_status") or ""),
        "forbidden_shortcuts": list(row.get("forbidden_shortcuts") or ()),
    }


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceUnitCoverage.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"SourceUnitCoverage.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceUnitCoverage.{field_name} must be a string")
    return value


def _string_tuple(field_name: str, value: JsonValue) -> tuple[str, ...]:
    return require_string_tuple(
        value,
        subject=f"SourceUnitCoverage.{field_name}",
        rule_id=SOURCE_UNIT_STRING_TUPLE_RULE_ID,
    )


def _counts(values: JsonValue) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return dict(sorted(counts.items()))


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project source-unit detail through the exact wire boundary."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
