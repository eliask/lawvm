"""Report-facing frontend phase-surface contracts.

These objects describe what a frontend phase produced and what authority that
artifact has. They do not authorize replay and do not replace ``PhaseResult``;
they are the typed proof/report surface for compiler waists such as token
tapes, surface clauses, ClauseAST, compatibility operation projections, and
residual collection.
"""

from dataclasses import dataclass, field
from lawvm.substrate.canonical_json import JsonValue
from typing import TypedDict
from collections.abc import Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import (
    EvidenceSurfaceReport,
    freeze_evidence_surface_detail,
)
from lawvm.core.frozen_values import (
    FrozenDict,
    FrozenDiagnosticValue,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.phase_result import Finding
from lawvm.core.projection_rows import (
    require_mapping_rows,
    require_mapping_string,
    require_string_key_mapping,
    require_string_sequence,
    require_string_tuple,
)
from lawvm.core.quirks_disposition import (
    QuirksDisposition,
    coerce_quirks_disposition,
)

_FRONTEND_PHASE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "frontend_phase_surface_as_replay_authorization",
    "compatibility_output_as_semantic_authority",
    "diagnostic_row_as_mutation_instruction",
    "phase_success_as_canonical_effect_proof",
)
FRONTEND_DIAGNOSTIC_DETAIL_RULE_ID = "frontend_phase_surface.diagnostic_detail_mapping"
FRONTEND_PHASE_ROW_DETAIL_RULE_ID = "frontend_phase_surface.phase_row_detail_mapping"
FRONTEND_SURFACE_DETAIL_RULE_ID = "frontend_phase_surface.surface_detail_mapping"
FRONTEND_PHASE_STRING_SEQUENCE_RULE_ID = "frontend_phase_surface.string_sequence"


class FrontendDiagnosticWire(TypedDict):
    diagnostic_id: str
    jurisdiction: str
    frontend: str
    phase: str
    severity: str
    rule_id: str
    message: str
    blocking: bool
    strict_disposition: str
    quirks_disposition: str
    safe_default: str
    forbidden_shortcuts: list[str]
    detail: dict[str, WireValue]


class FrontendPhaseRowWire(TypedDict):
    phase: str
    phase_status: str
    artifact_kind: str
    authority_role: str
    produced: bool
    input_artifacts: list[str]
    output_artifacts: list[str]
    diagnostic_ids: list[str]
    detail: dict[str, WireValue]


class FrontendPhaseSurfaceWire(TypedDict):
    jurisdiction: str
    frontend: str
    schema: str
    truth_claim: str
    source_hash: str
    source_length: int
    authority_path: list[str]
    compatibility_outputs: list[str]
    phase_rows: list[FrontendPhaseRowWire]
    diagnostics: list[FrontendDiagnosticWire]
    replay_claims: bool
    canonical_effect_claims: bool
    dry_run_claims: bool
    agreement_claims: bool
    detail: dict[str, WireValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrontendDiagnostic:
    """Typed diagnostic emitted by a frontend phase surface."""

    diagnostic_id: str
    jurisdiction: str
    frontend: str
    phase: str
    severity: str
    rule_id: str
    message: str
    blocking: bool = False
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    safe_default: str = "record_without_replay_authority"
    forbidden_shortcuts: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "diagnostic_id",
            _required_string("FrontendDiagnostic.diagnostic_id", self.diagnostic_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("FrontendDiagnostic.jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "frontend",
            _required_string("FrontendDiagnostic.frontend", self.frontend),
        )
        object.__setattr__(self, "phase", _required_string("FrontendDiagnostic.phase", self.phase))
        object.__setattr__(
            self,
            "severity",
            _required_string("FrontendDiagnostic.severity", self.severity),
        )
        object.__setattr__(self, "rule_id", _required_string("FrontendDiagnostic.rule_id", self.rule_id))
        object.__setattr__(self, "message", _required_string("FrontendDiagnostic.message", self.message))
        object.__setattr__(
            self,
            "strict_disposition",
            _required_string("FrontendDiagnostic.strict_disposition", self.strict_disposition),
        )
        object.__setattr__(
            self,
            "quirks_disposition",
            _required_string("FrontendDiagnostic.quirks_disposition", self.quirks_disposition),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("FrontendDiagnostic.safe_default", self.safe_default),
        )
        if not isinstance(self.blocking, bool):
            raise ValueError("FrontendDiagnostic.blocking must be boolean")
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("FrontendDiagnostic.forbidden_shortcuts", self.forbidden_shortcuts),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="FrontendDiagnostic",
            field_name="detail",
            rule_id=FRONTEND_DIAGNOSTIC_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="FrontendDiagnostic.detail"),
        )

    def to_dict(self) -> FrontendDiagnosticWire:
        return {
            "diagnostic_id": self.diagnostic_id,
            "jurisdiction": self.jurisdiction,
            "frontend": self.frontend,
            "phase": self.phase,
            "severity": self.severity,
            "rule_id": self.rule_id,
            "message": self.message,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(self.detail, path="FrontendDiagnostic.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrontendPhaseRow:
    """One frontend compiler phase and its report-facing artifact role."""

    phase: str
    phase_status: str
    artifact_kind: str
    authority_role: str
    produced: bool
    input_artifacts: tuple[str, ...] = ()
    output_artifacts: tuple[str, ...] = ()
    diagnostic_ids: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "phase", _required_string("FrontendPhaseRow.phase", self.phase))
        object.__setattr__(self, "phase_status", _required_string("FrontendPhaseRow.phase_status", self.phase_status))
        object.__setattr__(
            self,
            "artifact_kind",
            _required_string("FrontendPhaseRow.artifact_kind", self.artifact_kind),
        )
        object.__setattr__(
            self,
            "authority_role",
            _required_string("FrontendPhaseRow.authority_role", self.authority_role),
        )
        if not isinstance(self.produced, bool):
            raise ValueError("FrontendPhaseRow.produced must be boolean")
        object.__setattr__(
            self,
            "input_artifacts",
            _string_tuple("FrontendPhaseRow.input_artifacts", self.input_artifacts),
        )
        object.__setattr__(
            self,
            "output_artifacts",
            _string_tuple("FrontendPhaseRow.output_artifacts", self.output_artifacts),
        )
        object.__setattr__(
            self,
            "diagnostic_ids",
            _string_tuple("FrontendPhaseRow.diagnostic_ids", self.diagnostic_ids),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="FrontendPhaseRow",
            field_name="detail",
            rule_id=FRONTEND_PHASE_ROW_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="FrontendPhaseRow.detail"),
        )

    def to_dict(self) -> FrontendPhaseRowWire:
        return {
            "phase": self.phase,
            "phase_status": self.phase_status,
            "artifact_kind": self.artifact_kind,
            "authority_role": self.authority_role,
            "produced": self.produced,
            "input_artifacts": list(self.input_artifacts),
            "output_artifacts": list(self.output_artifacts),
            "diagnostic_ids": list(self.diagnostic_ids),
            "detail": _wire_mapping(self.detail, path="FrontendPhaseRow.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrontendPhaseSurface:
    """Typed phase map for one frontend parse/lower pass.

    The boolean claim fields make the no-hidden-promotion boundary explicit:
    this surface can describe compatibility ops and diagnostics, but it does
    not by itself claim canonical effects, dry-run authority, replay authority,
    or agreement with an external oracle.
    """

    jurisdiction: str
    frontend: str
    schema: str
    truth_claim: str
    source_hash: str
    source_length: int
    authority_path: tuple[str, ...]
    compatibility_outputs: tuple[str, ...] = ()
    phase_rows: tuple[FrontendPhaseRow, ...] = ()
    diagnostics: tuple[FrontendDiagnostic, ...] = ()
    replay_claims: bool = False
    canonical_effect_claims: bool = False
    dry_run_claims: bool = False
    agreement_claims: bool = False
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("FrontendPhaseSurface.jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "frontend",
            _required_string("FrontendPhaseSurface.frontend", self.frontend),
        )
        object.__setattr__(self, "schema", _required_string("FrontendPhaseSurface.schema", self.schema))
        object.__setattr__(
            self,
            "truth_claim",
            _required_string("FrontendPhaseSurface.truth_claim", self.truth_claim),
        )
        object.__setattr__(
            self,
            "source_hash",
            _required_string("FrontendPhaseSurface.source_hash", self.source_hash),
        )
        if isinstance(self.source_length, bool) or not isinstance(self.source_length, int) or self.source_length < 0:
            raise ValueError("FrontendPhaseSurface.source_length must be a non-negative integer")
        object.__setattr__(
            self,
            "authority_path",
            _string_tuple("FrontendPhaseSurface.authority_path", self.authority_path),
        )
        if not self.authority_path:
            raise ValueError("FrontendPhaseSurface.authority_path is required")
        object.__setattr__(
            self,
            "compatibility_outputs",
            _string_tuple("FrontendPhaseSurface.compatibility_outputs", self.compatibility_outputs),
        )
        rows = tuple(self.phase_rows)
        if not all(isinstance(row, FrontendPhaseRow) for row in rows):
            raise ValueError("FrontendPhaseSurface.phase_rows must contain FrontendPhaseRow objects")
        diagnostics = tuple(self.diagnostics)
        if not all(isinstance(row, FrontendDiagnostic) for row in diagnostics):
            raise ValueError("FrontendPhaseSurface.diagnostics must contain FrontendDiagnostic objects")
        object.__setattr__(self, "phase_rows", rows)
        object.__setattr__(self, "diagnostics", diagnostics)
        for field_name, value in (
            ("replay_claims", self.replay_claims),
            ("canonical_effect_claims", self.canonical_effect_claims),
            ("dry_run_claims", self.dry_run_claims),
            ("agreement_claims", self.agreement_claims),
        ):
            if not isinstance(value, bool):
                raise ValueError(f"FrontendPhaseSurface.{field_name} must be boolean")
        detail = require_string_key_mapping(
            self.detail,
            owner="FrontendPhaseSurface",
            field_name="detail",
            rule_id=FRONTEND_SURFACE_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="FrontendPhaseSurface.detail"),
        )

    def to_dict(self) -> FrontendPhaseSurfaceWire:
        return {
            "jurisdiction": self.jurisdiction,
            "frontend": self.frontend,
            "schema": self.schema,
            "truth_claim": self.truth_claim,
            "source_hash": self.source_hash,
            "source_length": self.source_length,
            "authority_path": list(self.authority_path),
            "compatibility_outputs": list(self.compatibility_outputs),
            "phase_rows": [row.to_dict() for row in self.phase_rows],
            "diagnostics": [diagnostic.to_dict() for diagnostic in self.diagnostics],
            "replay_claims": self.replay_claims,
            "canonical_effect_claims": self.canonical_effect_claims,
            "dry_run_claims": self.dry_run_claims,
            "agreement_claims": self.agreement_claims,
            "detail": _wire_mapping(self.detail, path="FrontendPhaseSurface.detail"),
        }


def frontend_phase_surface_evidence_report(
    surface: FrontendPhaseSurface | Mapping[str, JsonValue],
    *,
    report_kind: str = "frontend_phase_surface",
) -> EvidenceSurfaceReport:
    """Project a frontend phase surface into the shared report envelope.

    The projection is read-model evidence only. It lets tooling consume
    frontend phase rows through the same ``EvidenceSurfaceReport`` /
    ``ProofSurface`` path as other proof surfaces, without promoting parser
    outputs, compatibility artifacts, or diagnostics into replay authority.
    """

    data = _surface_mapping(surface)
    jurisdiction = _mapping_required_string(data, "jurisdiction", owner="FrontendPhaseSurface")
    frontend = _mapping_required_string(data, "frontend", owner="FrontendPhaseSurface")
    schema = _mapping_required_string(data, "schema", owner="FrontendPhaseSurface")
    truth_claim = _mapping_required_string(data, "truth_claim", owner="FrontendPhaseSurface")
    source_hash = _mapping_required_string(data, "source_hash", owner="FrontendPhaseSurface")
    source_length = _mapping_nonnegative_int(data, "source_length")
    authority_path = _mapping_string_sequence(
        data,
        "authority_path",
        owner="FrontendPhaseSurface",
    )
    if not authority_path:
        raise ValueError("FrontendPhaseSurface.authority_path is required")
    compatibility_outputs = _mapping_string_sequence(
        data,
        "compatibility_outputs",
        owner="FrontendPhaseSurface",
    )
    replay_claims = _mapping_bool(
        data,
        "replay_claims",
        owner="FrontendPhaseSurface",
        default=False,
    )
    canonical_effect_claims = _mapping_bool(
        data,
        "canonical_effect_claims",
        owner="FrontendPhaseSurface",
        default=False,
    )
    dry_run_claims = _mapping_bool(
        data,
        "dry_run_claims",
        owner="FrontendPhaseSurface",
        default=False,
    )
    agreement_claims = _mapping_bool(
        data,
        "agreement_claims",
        owner="FrontendPhaseSurface",
        default=False,
    )
    phase_rows = require_mapping_rows(
        data.get("phase_rows"),
        owner="FrontendPhaseSurface",
        field_name="phase_rows",
        allow_single_mapping=False,
    )
    diagnostics = require_mapping_rows(
        data.get("diagnostics"),
        owner="FrontendPhaseSurface",
        field_name="diagnostics",
        allow_single_mapping=False,
    )
    typed_phase_rows = tuple(_phase_row_from_mapping(row) for row in phase_rows)
    typed_diagnostics = tuple(_diagnostic_from_mapping(row) for row in diagnostics)
    rows = (
        *(
            _phase_row_report_row(
                row,
                frontend=frontend,
                source_hash=source_hash,
            )
            for row in typed_phase_rows
        ),
        *(
            _diagnostic_report_row(
                row,
                frontend=frontend,
                source_hash=source_hash,
            )
            for row in typed_diagnostics
        ),
    )
    summary = {
        "phase_row_count": len(typed_phase_rows),
        "diagnostic_count": len(typed_diagnostics),
        "blocking_diagnostic_count": sum(
            1 for row in typed_diagnostics if row.blocking
        ),
        "authority_path": authority_path,
        "compatibility_outputs": compatibility_outputs,
        "source_length": source_length,
        "claim_flags": {
            "replay_claims": replay_claims,
            "canonical_effect_claims": canonical_effect_claims,
            "candidate_effect_claims": False,
            "dry_run_claims": dry_run_claims,
            "agreement_claims": agreement_claims,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.frontend_phase_surface_report.v1",
        truth_claim=truth_claim,
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={
            "frontend": frontend,
            "source_hash": source_hash,
            "schema": schema,
        },
        filtered_summary=summary,
        rows=rows,
        rows_truncated=False,
        detail=freeze_evidence_surface_detail({
            "safe_default": "treat_frontend_phase_surface_as_parse_diagnostics_not_replay_authority",
            "forbidden_shortcuts": _FRONTEND_PHASE_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("frontend_phase_row", "frontend_diagnostic"),
            "frontend_surface_detail": _mapping(
                data["detail"] if "detail" in data else {},
                owner="FrontendPhaseSurface",
                rule_id=FRONTEND_SURFACE_DETAIL_RULE_ID,
            ),
        }),
    )


def frontend_diagnostic_findings(
    diagnostics: tuple[FrontendDiagnostic, ...] | tuple[Mapping[str, JsonValue], ...],
) -> tuple[Finding, ...]:
    """Project frontend diagnostics into governed findings.

    Human diagnostic strings may remain as compatibility/rendering fields. This
    projection gives phase-boundary consumers typed findings without treating
    diagnostics as replay authorization.
    """

    return tuple(_frontend_diagnostic_finding(row) for row in diagnostics)


def _frontend_diagnostic_finding(diagnostic: FrontendDiagnostic | Mapping[str, JsonValue]) -> Finding:
    typed_diagnostic = _diagnostic_from_mapping(diagnostic)
    severity = typed_diagnostic.severity
    blocking = typed_diagnostic.blocking
    if severity == "bug":
        kind = "PARSE.FRONTEND_INTERNAL_ERROR"
        role = "violation"
        finding_blocking = True
    elif blocking:
        kind = "PARSE.FRONTEND_BLOCKING_DIAGNOSTIC"
        role = "obligation"
        finding_blocking = True
    else:
        kind = "PARSE.FRONTEND_DIAGNOSTIC"
        role = "observation"
        finding_blocking = False
    return Finding(
        kind=kind,
        role=role,
        stage=typed_diagnostic.phase,
        blocking=finding_blocking,
        detail={
            "diagnostic_id": typed_diagnostic.diagnostic_id,
            "frontend": typed_diagnostic.frontend,
            "jurisdiction": typed_diagnostic.jurisdiction,
            "severity": severity,
            "rule_id": typed_diagnostic.rule_id,
            "message": typed_diagnostic.message,
            "strict_disposition": typed_diagnostic.strict_disposition,
            "quirks_disposition": typed_diagnostic.quirks_disposition,
            "safe_default": typed_diagnostic.safe_default,
            "forbidden_shortcuts": typed_diagnostic.forbidden_shortcuts,
            "diagnostic_detail": typed_diagnostic.detail,
        },
    )


def _phase_row_report_row(
    row: FrontendPhaseRow,
    *,
    frontend: str,
    source_hash: str,
) -> Mapping[str, JsonValue]:
    return {
        "surface": "frontend_phase_row",
        "phase_status": row.phase_status,
        "subject_id": _phase_subject_id(frontend, source_hash, row.phase),
        "source_ref": source_hash,
        "frontend": frontend,
        "phase": row.phase,
        "artifact_kind": row.artifact_kind,
        "authority_role": row.authority_role,
        "produced": row.produced,
        "input_artifacts": row.input_artifacts,
        "output_artifacts": row.output_artifacts,
        "diagnostic_ids": row.diagnostic_ids,
        "detail": row.detail,
        "effect_execution_authorization": False,
        "forbidden_shortcuts": list(_FRONTEND_PHASE_FORBIDDEN_SHORTCUTS),
    }


def _diagnostic_report_row(
    row: FrontendDiagnostic,
    *,
    frontend: str,
    source_hash: str,
) -> Mapping[str, JsonValue]:
    return {
        "surface": "frontend_diagnostic",
        "row_status": "blocking" if row.blocking else row.severity,
        "row_id": row.diagnostic_id,
        "subject_id": _phase_subject_id(frontend, source_hash, row.phase),
        "source_ref": source_hash,
        "frontend": row.frontend,
        "phase": row.phase,
        "severity": row.severity,
        "rule_id": row.rule_id,
        "message": row.message,
        "blocking": row.blocking,
        "strict_disposition": row.strict_disposition,
        "quirks_disposition": row.quirks_disposition,
        "safe_default": row.safe_default,
        "detail": row.detail,
        "effect_execution_authorization": False,
        "forbidden_shortcuts": tuple(
            dict.fromkeys(
                (
                    *row.forbidden_shortcuts,
                    *_FRONTEND_PHASE_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
    }


def _phase_subject_id(frontend: str, source_hash: str, phase: str) -> str:
    phase_slug = phase or "phase"
    return f"{frontend}:{source_hash}:{phase_slug}"


def _surface_mapping(surface: FrontendPhaseSurface | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    if isinstance(surface, FrontendPhaseSurface):
        return surface.to_dict()
    if not isinstance(surface, Mapping):
        raise TypeError("FrontendPhaseSurface must be a surface or mapping")
    return dict(surface)


def _phase_row_from_mapping(value: FrontendPhaseRow | Mapping[str, JsonValue]) -> FrontendPhaseRow:
    if isinstance(value, FrontendPhaseRow):
        return value
    if not isinstance(value, Mapping):
        raise TypeError("FrontendPhaseRow must be a row or mapping")
    return FrontendPhaseRow(
        phase=_mapping_required_string(value, "phase", owner="FrontendPhaseRow"),
        phase_status=_mapping_required_string(
            value,
            "phase_status",
            owner="FrontendPhaseRow",
        ),
        artifact_kind=_mapping_required_string(
            value,
            "artifact_kind",
            owner="FrontendPhaseRow",
        ),
        authority_role=_mapping_required_string(
            value,
            "authority_role",
            owner="FrontendPhaseRow",
        ),
        produced=_mapping_required_bool(value, "produced", owner="FrontendPhaseRow"),
        input_artifacts=_mapping_string_sequence(value, "input_artifacts", owner="FrontendPhaseRow"),
        output_artifacts=_mapping_string_sequence(value, "output_artifacts", owner="FrontendPhaseRow"),
        diagnostic_ids=_mapping_string_sequence(value, "diagnostic_ids", owner="FrontendPhaseRow"),
        detail=_mapping(
            value["detail"] if "detail" in value else {},
            owner="FrontendPhaseRow",
            rule_id=FRONTEND_PHASE_ROW_DETAIL_RULE_ID,
        ),
    )


def _diagnostic_from_mapping(
    value: FrontendDiagnostic | Mapping[str, JsonValue],
) -> FrontendDiagnostic:
    if isinstance(value, FrontendDiagnostic):
        return value
    if not isinstance(value, Mapping):
        raise TypeError("FrontendDiagnostic must be a diagnostic or mapping")
    return FrontendDiagnostic(
        diagnostic_id=_mapping_required_string(
            value,
            "diagnostic_id",
            owner="FrontendDiagnostic",
        ),
        jurisdiction=_mapping_required_string(
            value,
            "jurisdiction",
            owner="FrontendDiagnostic",
        ),
        frontend=_mapping_required_string(
            value,
            "frontend",
            owner="FrontendDiagnostic",
        ),
        phase=_mapping_required_string(value, "phase", owner="FrontendDiagnostic"),
        severity=_mapping_required_string(value, "severity", owner="FrontendDiagnostic"),
        rule_id=_mapping_required_string(value, "rule_id", owner="FrontendDiagnostic"),
        message=_mapping_required_string(value, "message", owner="FrontendDiagnostic"),
        blocking=_mapping_bool(
            value,
            "blocking",
            owner="FrontendDiagnostic",
            default=False,
        ),
        strict_disposition=_mapping_optional_string(
            value,
            "strict_disposition",
            owner="FrontendDiagnostic",
            default="record",
        ),
        quirks_disposition=coerce_quirks_disposition(
            _mapping_optional_string(
                value,
                "quirks_disposition",
                owner="FrontendDiagnostic",
                default=QuirksDisposition.RECORD,
            )
        ),
        safe_default=_mapping_optional_string(
            value,
            "safe_default",
            owner="FrontendDiagnostic",
            default="record_without_replay_authority",
        ),
        forbidden_shortcuts=_mapping_string_sequence(
            value,
            "forbidden_shortcuts",
            owner="FrontendDiagnostic",
        ),
        detail=_mapping(
            value["detail"] if "detail" in value else {},
            owner="FrontendDiagnostic",
            rule_id=FRONTEND_DIAGNOSTIC_DETAIL_RULE_ID,
        ),
    )


def _mapping_required_string(
    row: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
) -> str:
    return require_mapping_string(
        row.get(field_name),
        owner=owner,
        field_name=field_name,
        required=True,
    )


def _mapping_optional_string(
    row: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    default: str,
) -> str:
    if field_name not in row:
        return default
    return require_mapping_string(
        row[field_name],
        owner=owner,
        field_name=field_name,
        required=False,
    )


def _mapping_string_sequence(
    row: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
) -> tuple[str, ...]:
    return require_string_sequence(
        row.get(field_name),
        owner=owner,
        field_name=field_name,
    )


def _mapping_required_bool(
    row: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
) -> bool:
    if field_name not in row:
        raise ValueError(f"{owner}.{field_name} is required")
    value = row[field_name]
    if not isinstance(value, bool):
        raise TypeError(f"{owner}.{field_name} must be a boolean")
    return value


def _mapping_bool(
    row: Mapping[str, JsonValue],
    field_name: str,
    *,
    owner: str,
    default: bool,
) -> bool:
    if field_name not in row:
        return default
    value = row[field_name]
    if not isinstance(value, bool):
        raise TypeError(f"{owner}.{field_name} must be a boolean")
    return value


def _mapping_nonnegative_int(row: Mapping[str, JsonValue], field_name: str) -> int:
    if field_name not in row:
        raise ValueError(f"FrontendPhaseSurface.{field_name} is required")
    value = row[field_name]
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"FrontendPhaseSurface.{field_name} must be a non-negative integer")
    if value < 0:
        raise ValueError(f"FrontendPhaseSurface.{field_name} must be a non-negative integer")
    return value


def _mapping(
    value: JsonValue | None,
    *,
    owner: str,
    rule_id: str,
) -> Mapping[str, FrozenDiagnosticValue]:
    detail = require_string_key_mapping(
        value,
        owner=owner,
        field_name="detail",
        rule_id=rule_id,
    )
    return require_frozen_diagnostic_mapping(detail, path=f"{owner}.detail")


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"{field_name} is required")
    return text


def _string_tuple(field_name: str, values: JsonValue | None) -> tuple[str, ...]:
    return require_string_tuple(
        values,
        subject=field_name,
        rule_id=FRONTEND_PHASE_STRING_SEQUENCE_RULE_ID,
    )


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
