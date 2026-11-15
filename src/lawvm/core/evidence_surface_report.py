"""Shared report envelope for evidence surfaces."""

from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import (
    FrozenDict,
    FrozenDiagnosticValue,
    freeze_mapping,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import (
    require_string_key_mapping,
    require_string_sequence,
)

EVIDENCE_SURFACE_SUMMARY_RULE_ID = "evidence_surface_report.summary_mapping"
EVIDENCE_SURFACE_FILTERS_RULE_ID = "evidence_surface_report.filters_mapping"
EVIDENCE_SURFACE_FILTERED_SUMMARY_RULE_ID = (
    "evidence_surface_report.filtered_summary_mapping"
)
EVIDENCE_SURFACE_JSONL_RULE_ID = "evidence_surface_report.evidence_jsonl_mapping"
EVIDENCE_SURFACE_ROW_RULE_ID = "evidence_surface_report.row_mapping"
EVIDENCE_SURFACE_DETAIL_RULE_ID = "evidence_surface_report.detail_mapping"


def freeze_evidence_surface_detail(
    value: Mapping[str, JsonValue],
) -> Mapping[str, FrozenDiagnosticValue]:
    """Admit a legacy report-detail mapping at the frozen evidence waist.

    Producers may still assemble JSON/projection-shaped dictionaries locally;
    this named adapter owns their conversion before the report carrier is
    constructed.  Unsupported nested values remain rejectable and never
    become a late wire-projection surprise.
    """

    detail_mapping = require_string_key_mapping(
        value,
        owner="EvidenceSurfaceReport",
        field_name="detail",
        rule_id=EVIDENCE_SURFACE_DETAIL_RULE_ID,
    )
    return require_frozen_diagnostic_mapping(
        detail_mapping,
        path="EvidenceSurfaceReport.detail",
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EvidenceSurfaceReport:
    """Envelope that states what an evidence report does and does not claim."""

    jurisdiction: str
    report_kind: str
    schema: str
    truth_claim: str
    replay_claims: bool
    canonical_effect_claims: bool
    candidate_effect_claims: bool
    dry_run_claims: bool
    agreement_claims: bool
    summary: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    filters: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    filtered_summary: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    rows: tuple[Mapping[str, JsonValue], ...] = ()
    rows_truncated: bool = False
    evidence_jsonl: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    written_paths: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        jurisdiction = _required_string("jurisdiction", self.jurisdiction)
        report_kind = _required_string("report_kind", self.report_kind)
        schema = _required_string("schema", self.schema)
        truth_claim = _required_string("truth_claim", self.truth_claim)
        object.__setattr__(self, "jurisdiction", jurisdiction)
        object.__setattr__(self, "report_kind", report_kind)
        object.__setattr__(self, "schema", schema)
        object.__setattr__(self, "truth_claim", truth_claim)
        _require_bool("replay_claims", self.replay_claims)
        _require_bool("canonical_effect_claims", self.canonical_effect_claims)
        _require_bool("candidate_effect_claims", self.candidate_effect_claims)
        _require_bool("dry_run_claims", self.dry_run_claims)
        _require_bool("agreement_claims", self.agreement_claims)
        _require_bool("rows_truncated", self.rows_truncated)
        summary = require_string_key_mapping(
            self.summary,
            owner="EvidenceSurfaceReport",
            field_name="summary",
            rule_id=EVIDENCE_SURFACE_SUMMARY_RULE_ID,
        )
        filters = require_string_key_mapping(
            self.filters,
            owner="EvidenceSurfaceReport",
            field_name="filters",
            rule_id=EVIDENCE_SURFACE_FILTERS_RULE_ID,
        )
        filtered_summary = require_string_key_mapping(
            self.filtered_summary,
            owner="EvidenceSurfaceReport",
            field_name="filtered_summary",
            rule_id=EVIDENCE_SURFACE_FILTERED_SUMMARY_RULE_ID,
        )
        evidence_jsonl = require_string_key_mapping(
            self.evidence_jsonl,
            owner="EvidenceSurfaceReport",
            field_name="evidence_jsonl",
            rule_id=EVIDENCE_SURFACE_JSONL_RULE_ID,
        )
        detail = freeze_evidence_surface_detail(self.detail)
        rows = tuple(self.rows)
        if not all(isinstance(row, Mapping) for row in rows):
            raise ValueError("EvidenceSurfaceReport.rows must contain mappings")
        typed_rows = tuple(
            require_string_key_mapping(
                row,
                owner="EvidenceSurfaceReport",
                field_name=f"rows[{index}]",
                rule_id=EVIDENCE_SURFACE_ROW_RULE_ID,
            )
            for index, row in enumerate(rows)
        )
        # Rows are evidence owned by this report, not a live view over a
        # frontend's working dictionaries. Snapshot each row at the typed
        # waist so a caller cannot rewrite a committed report (including
        # nested lists/dicts) after construction and silently change a later
        # projection or digest.
        object.__setattr__(self, "rows", tuple(freeze_mapping(row) for row in typed_rows))
        object.__setattr__(self, "summary", freeze_mapping(summary))
        object.__setattr__(self, "filters", freeze_mapping(filters))
        object.__setattr__(
            self,
            "filtered_summary",
            freeze_mapping(filtered_summary),
        )
        object.__setattr__(self, "evidence_jsonl", freeze_mapping(evidence_jsonl))
        object.__setattr__(self, "detail", detail)
        object.__setattr__(
            self,
            "written_paths",
            require_string_sequence(
                self.written_paths,
                owner="EvidenceSurfaceReport",
                field_name="written_paths",
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        payload = _wire_mapping(self.detail, path="EvidenceSurfaceReport.detail")
        payload.update(
            {
                "jurisdiction": self.jurisdiction,
                "report_kind": self.report_kind,
                "schema": self.schema,
                "truth_claim": self.truth_claim,
                "replay_claims": self.replay_claims,
                "canonical_effect_claims": self.canonical_effect_claims,
                "candidate_effect_claims": self.candidate_effect_claims,
                "dry_run_claims": self.dry_run_claims,
                "agreement_claims": self.agreement_claims,
                "summary": _wire_mapping(self.summary, path="EvidenceSurfaceReport.summary"),
                "filters": _wire_mapping(self.filters, path="EvidenceSurfaceReport.filters"),
                "filtered_summary": _wire_mapping(
                    self.filtered_summary,
                    path="EvidenceSurfaceReport.filtered_summary",
                ),
                "rows": [
                    _wire_mapping(row, path=f"EvidenceSurfaceReport.rows[{index}]")
                    for index, row in enumerate(self.rows)
                ],
                "rows_truncated": self.rows_truncated,
                "evidence_jsonl": _wire_mapping(
                    self.evidence_jsonl,
                    path="EvidenceSurfaceReport.evidence_jsonl",
                ),
                "written_paths": list(self.written_paths),
            }
        )
        return payload


def _required_string(field_name: str, value) -> str:
    if not isinstance(value, str):
        raise TypeError(f"EvidenceSurfaceReport.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"EvidenceSurfaceReport.{field_name} is required")
    return text


def _require_bool(field_name: str, value) -> None:
    if not isinstance(value, bool):
        raise ValueError(f"EvidenceSurfaceReport.{field_name} must be boolean")


def _wire_mapping(value, *, path: str) -> dict[str, WireValue]:
    """Project report mappings through the exact public/storage wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
