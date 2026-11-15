"""Shared agreement residual projection contract."""

from dataclasses import dataclass, field
from typing import Literal
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import (
    EvidenceSurfaceReport,
    freeze_evidence_surface_detail,
)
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
)

AgreementResidualFamily = Literal[
    "agreement",
    "accepted_non_executable_frontier",
    "error",
    "extent_branch_mismatch",
    "non_commensurable_surface",
    "oracle_editorial_pathology",
    "replay_bug",
    "source_footing_gap",
    "source_pathology",
    "target_recovery_mismatch",
    "temporal_mismatch",
    "topology_granularity_mismatch",
    "unknown",
]

AgreementResidualStatus = Literal[
    "agrees",
    "blocked",
    "frontier",
    "residual",
    "error",
]

MaterializationKind = Literal[
    "legal_text_state",
    "official_consolidation_view",
    "editorial_display_view",
    "proposed_future_branch",
    "source_as_enacted",
    "unknown",
]

_VALID_FAMILIES = frozenset(AgreementResidualFamily.__args__)
_VALID_STATUSES = frozenset(AgreementResidualStatus.__args__)
_VALID_MATERIALIZATION_KINDS = frozenset(MaterializationKind.__args__)
_FAMILY_BY_VALUE: dict[str, AgreementResidualFamily] = {
    "agreement": "agreement",
    "accepted_non_executable_frontier": "accepted_non_executable_frontier",
    "error": "error",
    "extent_branch_mismatch": "extent_branch_mismatch",
    "non_commensurable_surface": "non_commensurable_surface",
    "oracle_editorial_pathology": "oracle_editorial_pathology",
    "replay_bug": "replay_bug",
    "source_footing_gap": "source_footing_gap",
    "source_pathology": "source_pathology",
    "target_recovery_mismatch": "target_recovery_mismatch",
    "temporal_mismatch": "temporal_mismatch",
    "topology_granularity_mismatch": "topology_granularity_mismatch",
    "unknown": "unknown",
}
_STATUS_BY_VALUE: dict[str, AgreementResidualStatus] = {
    "agrees": "agrees",
    "blocked": "blocked",
    "frontier": "frontier",
    "residual": "residual",
    "error": "error",
}
_MATERIALIZATION_KIND_BY_VALUE: dict[str, MaterializationKind] = {
    "legal_text_state": "legal_text_state",
    "official_consolidation_view": "official_consolidation_view",
    "editorial_display_view": "editorial_display_view",
    "proposed_future_branch": "proposed_future_branch",
    "source_as_enacted": "source_as_enacted",
    "unknown": "unknown",
}
AGREEMENT_RESIDUAL_DETAIL_RULE_ID = "agreement_residual.typed_detail_mapping"
AGREEMENT_RESIDUAL_STRING_TUPLE_RULE_ID = "agreement_residual.string_tuple"


def freeze_agreement_residual_detail(
    detail: Mapping[str, JsonValue],
) -> Mapping[str, FrozenDiagnosticValue]:
    """Validate and freeze a producer detail map at the residual waist."""

    detail_mapping = require_string_key_mapping(
        detail,
        owner="AgreementResidual",
        field_name="detail",
        rule_id=AGREEMENT_RESIDUAL_DETAIL_RULE_ID,
    )
    return require_frozen_diagnostic_mapping(
        detail_mapping,
        path="AgreementResidual.detail",
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AgreementResidual:
    """Classify replay/materialization disagreement with an agreement surface.

    This is an adjudication/reporting object. It never authorizes replay and
    never turns an oracle surface into source truth.
    """

    residual_id: str
    jurisdiction: str
    agreement_surface: str
    family: AgreementResidualFamily
    agreement_residual_status: AgreementResidualStatus
    owner_phase: str
    rule_id: str
    source_artifact_id: str = ""
    replay_count: int = 0
    oracle_count: int = 0
    missing_proofs: tuple[str, ...] = ()
    safe_default: str = ""
    forbidden_shortcuts: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "residual_id",
            _required_string("residual_id", self.residual_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "agreement_surface",
            _required_string("agreement_surface", self.agreement_surface),
        )
        family = _required_family(_required_string("family", self.family))
        agreement_residual_status = _required_status(
            _required_string("agreement_residual_status", self.agreement_residual_status)
        )
        object.__setattr__(self, "family", family)
        object.__setattr__(self, "agreement_residual_status", agreement_residual_status)
        object.__setattr__(
            self,
            "owner_phase",
            _required_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(self, "rule_id", _required_string("rule_id", self.rule_id))
        object.__setattr__(
            self,
            "source_artifact_id",
            _optional_string("source_artifact_id", self.source_artifact_id),
        )
        _require_nonnegative_int("replay_count", self.replay_count)
        _require_nonnegative_int("oracle_count", self.oracle_count)
        object.__setattr__(
            self,
            "missing_proofs",
            _string_tuple("missing_proofs", self.missing_proofs),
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
            raise ValueError("AgreementResidual.forbidden_shortcuts is required")
        object.__setattr__(self, "detail", freeze_agreement_residual_detail(self.detail))

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "residual_id": self.residual_id,
            "jurisdiction": self.jurisdiction,
            "agreement_surface": self.agreement_surface,
            "family": self.family,
            "agreement_residual_status": self.agreement_residual_status,
            "owner_phase": self.owner_phase,
            "rule_id": self.rule_id,
            "source_artifact_id": self.source_artifact_id,
            "replay_count": self.replay_count,
            "oracle_count": self.oracle_count,
            "missing_proofs": list(self.missing_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(self.detail, path="AgreementResidual.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AgreementSurface:
    """Comparison surface over replay/materialization and an external witness."""

    surface_id: str
    jurisdiction: str
    agreement_surface: str
    materialization_id: str
    comparison_target_id: str
    comparison_kind: str
    materialization_kind: MaterializationKind = "legal_text_state"
    comparison_materialization_kind: MaterializationKind = "unknown"
    profile_id: str = ""
    exact_ratio: float | None = None
    residuals: tuple[AgreementResidual, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "surface_id",
            _required_string("surface_id", self.surface_id, owner="AgreementSurface"),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction, owner="AgreementSurface"),
        )
        object.__setattr__(
            self,
            "agreement_surface",
            _required_string(
                "agreement_surface",
                self.agreement_surface,
                owner="AgreementSurface",
            ),
        )
        object.__setattr__(
            self,
            "materialization_id",
            _required_string(
                "materialization_id",
                self.materialization_id,
                owner="AgreementSurface",
            ),
        )
        object.__setattr__(
            self,
            "comparison_target_id",
            _required_string(
                "comparison_target_id",
                self.comparison_target_id,
                owner="AgreementSurface",
            ),
        )
        object.__setattr__(
            self,
            "comparison_kind",
            _required_string(
                "comparison_kind",
                self.comparison_kind,
                owner="AgreementSurface",
            ),
        )
        materialization_kind = _materialization_kind(
            "materialization_kind",
            self.materialization_kind,
        )
        comparison_materialization_kind = _materialization_kind(
            "comparison_materialization_kind",
            self.comparison_materialization_kind,
        )
        object.__setattr__(self, "materialization_kind", materialization_kind)
        object.__setattr__(
            self,
            "comparison_materialization_kind",
            comparison_materialization_kind,
        )
        object.__setattr__(
            self,
            "profile_id",
            _optional_string("profile_id", self.profile_id, owner="AgreementSurface"),
        )
        if self.exact_ratio is not None:
            ratio = self.exact_ratio
            if type(ratio) is float:
                admitted = ratio
            elif type(ratio) is int:
                admitted = ratio + 0.0
            else:
                raise ValueError(
                    "AgreementSurface.exact_ratio must be an exact int or float when present"
                )
            if admitted < 0 or admitted > 1:
                raise ValueError("AgreementSurface.exact_ratio must be between 0 and 1")
            object.__setattr__(self, "exact_ratio", admitted)
        if not isinstance(self.residuals, tuple):
            raise TypeError("AgreementSurface.residuals must be a tuple")
        residuals = self.residuals
        if not all(isinstance(residual, AgreementResidual) for residual in residuals):
            raise ValueError("AgreementSurface.residuals must contain AgreementResidual objects")
        object.__setattr__(self, "residuals", residuals)

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "surface_id": self.surface_id,
            "jurisdiction": self.jurisdiction,
            "agreement_surface": self.agreement_surface,
            "materialization_id": self.materialization_id,
            "comparison_target_id": self.comparison_target_id,
            "comparison_kind": self.comparison_kind,
            "materialization_kind": self.materialization_kind,
            "comparison_materialization_kind": self.comparison_materialization_kind,
            "profile_id": self.profile_id,
            "exact_ratio": self.exact_ratio,
            "residuals": [
                residual.to_dict() for residual in self.residuals
            ],
        }


def agreement_surface_from_residuals(
    residuals: tuple[AgreementResidual | Mapping[str, JsonValue], ...],
    *,
    jurisdiction: str,
    agreement_surface: str,
    materialization_id: str,
    comparison_target_id: str,
    comparison_kind: str,
    materialization_kind: MaterializationKind = "legal_text_state",
    comparison_materialization_kind: MaterializationKind = "unknown",
    surface_id: str = "",
    profile_id: str = "",
    exact_ratio: float | None = None,
) -> AgreementSurface:
    """Build a typed agreement surface from already-classified residual rows."""

    typed_residuals = tuple(_residual(row) for row in residuals)
    default_surface_id = (
        f"{jurisdiction}:agreement:{agreement_surface}:"
        f"{materialization_id}:{comparison_target_id}"
    )
    return AgreementSurface(
        surface_id=surface_id or default_surface_id,
        jurisdiction=jurisdiction,
        agreement_surface=agreement_surface,
        materialization_id=materialization_id,
        comparison_target_id=comparison_target_id,
        comparison_kind=comparison_kind,
        materialization_kind=materialization_kind,
        comparison_materialization_kind=comparison_materialization_kind,
        profile_id=profile_id,
        exact_ratio=exact_ratio,
        residuals=typed_residuals,
    )


def agreement_surface_evidence_report(
    surface: AgreementSurface | Mapping[str, JsonValue],
    *,
    report_kind: str = "agreement_surface",
) -> EvidenceSurfaceReport:
    """Project an agreement surface into the shared evidence-report envelope."""

    typed_surface = _agreement_surface(surface)
    rows = tuple(_agreement_residual_report_row(residual) for residual in typed_surface.residuals)
    summary = {
        "agreement_surface_count": 1,
        "agreement_residual_count": len(typed_surface.residuals),
        "residual_family_counts": _counts(residual.family for residual in typed_surface.residuals),
        "residual_status_counts": _counts(residual.agreement_residual_status for residual in typed_surface.residuals),
        "agreement_surface": typed_surface.agreement_surface,
        "comparison_kind": typed_surface.comparison_kind,
        "materialization_kind": typed_surface.materialization_kind,
        "comparison_materialization_kind": typed_surface.comparison_materialization_kind,
        "exact_ratio": typed_surface.exact_ratio,
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": True,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=typed_surface.jurisdiction,
        report_kind=report_kind,
        schema="lawvm.agreement_surface_report.v1",
        truth_claim="agreement residual classification",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=True,
        summary=summary,
        filters={
            "agreement_surface": typed_surface.agreement_surface,
            "comparison_kind": typed_surface.comparison_kind,
            "materialization_kind": typed_surface.materialization_kind,
            "comparison_materialization_kind": typed_surface.comparison_materialization_kind,
            "profile": typed_surface.profile_id,
        },
        filtered_summary=summary,
        rows=rows,
        rows_truncated=False,
        detail=freeze_evidence_surface_detail({
            "safe_default": "classify_agreement_without_rewriting_materialization_or_oracle",
            "forbidden_shortcuts": (
                "agreement_surface_as_replay_authorization",
                "agreement_residual_as_mutation_instruction",
                "oracle_score_as_source_truth",
            ),
            "agreement_surface": typed_surface.to_dict(),
        }),
    )


def _agreement_surface(surface: AgreementSurface | Mapping[str, JsonValue]) -> AgreementSurface:
    if isinstance(surface, AgreementSurface):
        return surface
    residual_rows = _agreement_residual_rows(
        surface["residuals"] if "residuals" in surface else ()
    )
    return agreement_surface_from_residuals(
        residual_rows,
        jurisdiction=require_mapping_string(
            surface.get("jurisdiction"),
            owner="AgreementSurface",
            field_name="jurisdiction",
            required=True,
        ),
        agreement_surface=require_mapping_string(
            surface.get("agreement_surface"),
            owner="AgreementSurface",
            field_name="agreement_surface",
            required=True,
        ),
        materialization_id=require_mapping_string(
            surface.get("materialization_id"),
            owner="AgreementSurface",
            field_name="materialization_id",
            required=True,
        ),
        comparison_target_id=require_mapping_string(
            surface.get("comparison_target_id"),
            owner="AgreementSurface",
            field_name="comparison_target_id",
            required=True,
        ),
        comparison_kind=require_mapping_string(
            surface.get("comparison_kind"),
            owner="AgreementSurface",
            field_name="comparison_kind",
            required=True,
        ),
        materialization_kind=_materialization_kind(
                "materialization_kind",
                require_mapping_string(
                    surface.get("materialization_kind"),
                    owner="AgreementSurface",
                    field_name="materialization_kind",
                    required=False,
                )
                or "legal_text_state",
            ),
        comparison_materialization_kind=_materialization_kind(
                "comparison_materialization_kind",
                require_mapping_string(
                    surface.get("comparison_materialization_kind"),
                    owner="AgreementSurface",
                    field_name="comparison_materialization_kind",
                    required=False,
                )
                or "unknown",
            ),
        surface_id=require_mapping_string(
            surface.get("surface_id"),
            owner="AgreementSurface",
            field_name="surface_id",
            required=False,
        ),
        profile_id=require_mapping_string(
            surface.get("profile_id"),
            owner="AgreementSurface",
            field_name="profile_id",
            required=False,
        ),
        exact_ratio=surface.get("exact_ratio") if surface.get("exact_ratio") is not None else None,
    )


def _agreement_residual_rows(
    value,
) -> tuple[AgreementResidual | Mapping[str, JsonValue], ...]:
    """Validate mapping-backed residual rows without silently dropping them."""

    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise TypeError(
            "AgreementSurface.residuals must be a list/tuple of "
            "AgreementResidual or mappings"
        )
    rows: list[AgreementResidual | Mapping[str, JsonValue]] = []
    for index, row in enumerate(value):
        if not isinstance(row, (AgreementResidual, Mapping)):
            raise TypeError(
                "AgreementSurface.residuals["
                f"{index}] must be an AgreementResidual or mapping"
            )
        rows.append(row)
    return tuple(rows)


def _residual(row: AgreementResidual | Mapping[str, JsonValue]) -> AgreementResidual:
    if isinstance(row, AgreementResidual):
        return row
    detail_mapping = require_string_key_mapping(
        row["detail"] if "detail" in row else {},
        owner="AgreementResidual",
        field_name="detail",
        rule_id=AGREEMENT_RESIDUAL_DETAIL_RULE_ID,
    )
    return AgreementResidual(
        residual_id=require_mapping_string(
            row.get("residual_id"),
            owner="AgreementResidual",
            field_name="residual_id",
            required=True,
        ),
        jurisdiction=require_mapping_string(
            row.get("jurisdiction"),
            owner="AgreementResidual",
            field_name="jurisdiction",
            required=True,
        ),
        agreement_surface=require_mapping_string(
            row.get("agreement_surface"),
            owner="AgreementResidual",
            field_name="agreement_surface",
            required=True,
        ),
        family=_required_family(
            require_mapping_string(
                row.get("family"),
                owner="AgreementResidual",
                field_name="family",
                required=True,
            )
        ),
        agreement_residual_status=_required_status(
            require_mapping_string(
                row.get("agreement_residual_status"),
                owner="AgreementResidual",
                field_name="agreement_residual_status",
                required=True,
            )
        ),
        owner_phase=require_mapping_string(
            row.get("owner_phase"),
            owner="AgreementResidual",
            field_name="owner_phase",
            required=True,
        ),
        rule_id=require_mapping_string(
            row.get("rule_id"),
            owner="AgreementResidual",
            field_name="rule_id",
            required=True,
        ),
        source_artifact_id=require_mapping_string(
            row.get("source_artifact_id"),
            owner="AgreementResidual",
            field_name="source_artifact_id",
            required=False,
        ),
        replay_count=_mapping_int(row, "replay_count"),
        oracle_count=_mapping_int(row, "oracle_count"),
        missing_proofs=require_string_sequence(
            row.get("missing_proofs"),
            owner="AgreementResidual",
            field_name="missing_proofs",
        ),
        safe_default=require_mapping_string(
            row.get("safe_default"),
            owner="AgreementResidual",
            field_name="safe_default",
            required=True,
        ),
        forbidden_shortcuts=require_string_sequence(
            row.get("forbidden_shortcuts"),
            owner="AgreementResidual",
            field_name="forbidden_shortcuts",
        ),
        detail=dict(detail_mapping),
    )


def _agreement_residual_report_row(residual: AgreementResidual) -> Mapping[str, JsonValue]:
    data = residual.to_dict()
    return {
        "surface": "agreement_residual",
        "row_id": residual.residual_id,
        "subject_id": residual.source_artifact_id or residual.residual_id,
        "agreement_residual_status": residual.agreement_residual_status,
        "effect_execution_authorization": False,
        **data,
    }


def _required_string(
    field_name: str,
    value,
    *,
    owner: str = "AgreementResidual",
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{owner}.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"{owner}.{field_name} is required")
    return text


def _required_family(value: str) -> AgreementResidualFamily:
    try:
        return _FAMILY_BY_VALUE[value]
    except KeyError as exc:
        raise ValueError(
            "AgreementResidual.family must be one of "
            f"{sorted(_VALID_FAMILIES)}"
        ) from exc


def _required_status(value: str) -> AgreementResidualStatus:
    try:
        return _STATUS_BY_VALUE[value]
    except KeyError as exc:
        raise ValueError(
            "AgreementResidual.agreement_residual_status must be one of "
            f"{sorted(_VALID_STATUSES)}"
        ) from exc


def _optional_string(
    field_name: str,
    value,
    *,
    owner: str = "AgreementResidual",
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{owner}.{field_name} must be a string")
    return value


def _materialization_kind(field_name: str, value) -> MaterializationKind:
    text = _required_string(field_name, value, owner="AgreementSurface")
    try:
        return _MATERIALIZATION_KIND_BY_VALUE[text]
    except KeyError as exc:
        raise ValueError(
            "AgreementSurface.materialization kind must be one of "
            f"{sorted(_VALID_MATERIALIZATION_KINDS)}"
        ) from exc


def _require_nonnegative_int(field_name: str, value) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"AgreementResidual.{field_name} must be an integer")
    if value < 0:
        raise ValueError(f"AgreementResidual.{field_name} must be non-negative")


def _string_tuple(field_name: str, values) -> tuple[str, ...]:
    return require_string_tuple(
        values,
        subject=f"AgreementResidual.{field_name}",
        rule_id=AGREEMENT_RESIDUAL_STRING_TUPLE_RULE_ID,
    )


def _mapping_int(row: Mapping[str, JsonValue], field_name: str) -> int:
    value = row.get(field_name)
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"AgreementResidual.{field_name} must be an integer")
    return value


def _counts(values) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _wire_mapping(value, *, path: str) -> dict[str, WireValue]:
    """Project adjudication detail through the exact wire boundary."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
