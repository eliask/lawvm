"""Shared potential-operation coverage surface.

``PotentialOperation`` is an accounting row for a source-derived operation cue
or a visible compiled/failed operation candidate. It is passive evidence: it
does not authorize replay and does not prove source-text cue exhaustiveness.
"""

from dataclasses import dataclass, field
from typing import Literal, TypedDict
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
    require_string_sequence,
    require_typed_rows,
)

PotentialOperationClassification = Literal[
    "compiled",
    "failed",
    "suppressed",
    "unclassified",
    "blocked",
]

POTENTIAL_OPERATION_COMPILED: PotentialOperationClassification = "compiled"
POTENTIAL_OPERATION_FAILED: PotentialOperationClassification = "failed"
POTENTIAL_OPERATION_SUPPRESSED: PotentialOperationClassification = "suppressed"
POTENTIAL_OPERATION_UNCLASSIFIED: PotentialOperationClassification = "unclassified"
POTENTIAL_OPERATION_BLOCKED: PotentialOperationClassification = "blocked"

_VALID_CLASSIFICATIONS = frozenset(
    {
        POTENTIAL_OPERATION_COMPILED,
        POTENTIAL_OPERATION_FAILED,
        POTENTIAL_OPERATION_SUPPRESSED,
        POTENTIAL_OPERATION_UNCLASSIFIED,
        POTENTIAL_OPERATION_BLOCKED,
    }
)


def _require_classification(value: str) -> PotentialOperationClassification:
    """Close a wire string into the declared classification vocabulary."""

    if value == POTENTIAL_OPERATION_COMPILED:
        return POTENTIAL_OPERATION_COMPILED
    if value == POTENTIAL_OPERATION_FAILED:
        return POTENTIAL_OPERATION_FAILED
    if value == POTENTIAL_OPERATION_SUPPRESSED:
        return POTENTIAL_OPERATION_SUPPRESSED
    if value == POTENTIAL_OPERATION_UNCLASSIFIED:
        return POTENTIAL_OPERATION_UNCLASSIFIED
    if value == POTENTIAL_OPERATION_BLOCKED:
        return POTENTIAL_OPERATION_BLOCKED
    raise ValueError(
        "PotentialOperation.classification must be one of "
        f"{sorted(_VALID_CLASSIFICATIONS)}"
    )


_POTENTIAL_OPERATION_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "potential_operation_as_replay_authorization",
    "potential_operation_as_canonical_operation",
    "visible_potential_operations_as_source_cue_exhaustiveness_proof",
)
POTENTIAL_OPERATION_SOURCE_ANCHOR_RULE_ID = (
    "potential_operation.typed_source_anchor_mapping"
)
POTENTIAL_OPERATION_DETAIL_RULE_ID = "potential_operation.typed_detail_mapping"


class PotentialOperationWire(TypedDict):
    """Stable wire shape for one passive potential-operation row.

    The source-anchor and detail maps are recognizer-owned witness payloads.
    Their keys vary by frontend, but ``to_dict`` closes every nested value
    through the exact wire codec before returning this named row carrier.
    """

    potential_operation_id: str
    jurisdiction: str
    source_artifact_id: str
    source_unit_id: str
    source_anchor: dict[str, JsonValue]
    owner_phase: str
    classification: PotentialOperationClassification
    operation_family: str
    action: str
    target: str
    refs: list[str]
    required_proofs: list[str]
    safe_default: str
    forbidden_shortcuts: list[str]
    detail: dict[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PotentialOperation:
    """Passive row for an operation cue/candidate in a declared coverage scope."""

    potential_operation_id: str
    jurisdiction: str
    source_artifact_id: str
    source_unit_id: str
    owner_phase: str
    classification: PotentialOperationClassification
    operation_family: str
    action: str = ""
    target: str = ""
    source_anchor: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    refs: tuple[str, ...] = ()
    required_proofs: tuple[str, ...] = ()
    safe_default: str = ""
    forbidden_shortcuts: tuple[str, ...] = _POTENTIAL_OPERATION_REPORT_FORBIDDEN_SHORTCUTS
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "potential_operation_id",
            _required_string("potential_operation_id", self.potential_operation_id),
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
            "classification",
            _required_string("classification", self.classification),
        )
        object.__setattr__(
            self,
            "operation_family",
            _required_string("operation_family", self.operation_family),
        )
        if self.classification not in _VALID_CLASSIFICATIONS:
            raise ValueError(
                "PotentialOperation.classification must be one of "
                f"{sorted(_VALID_CLASSIFICATIONS)}"
            )
        object.__setattr__(
            self,
            "action",
            _optional_string("action", self.action),
        )
        object.__setattr__(
            self,
            "target",
            _optional_string("target", self.target),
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
            raise ValueError("PotentialOperation.forbidden_shortcuts is required")
        object.__setattr__(
            self,
            "source_anchor",
            freeze_mapping(
                require_string_key_mapping(
                    self.source_anchor,
                    owner="PotentialOperation",
                    field_name="source_anchor",
                    rule_id=POTENTIAL_OPERATION_SOURCE_ANCHOR_RULE_ID,
                )
            ),
        )
        object.__setattr__(
            self,
            "detail",
            freeze_mapping(
                require_string_key_mapping(
                    self.detail,
                    owner="PotentialOperation",
                    field_name="detail",
                    rule_id=POTENTIAL_OPERATION_DETAIL_RULE_ID,
                )
            ),
        )

    def to_dict(self) -> PotentialOperationWire:
        return {
            "potential_operation_id": self.potential_operation_id,
            "jurisdiction": self.jurisdiction,
            "source_artifact_id": self.source_artifact_id,
            "source_unit_id": self.source_unit_id,
            "source_anchor": _wire_mapping(
                self.source_anchor,
                path="PotentialOperation.source_anchor",
            ),
            "owner_phase": self.owner_phase,
            "classification": self.classification,
            "operation_family": self.operation_family,
            "action": self.action,
            "target": self.target,
            "refs": list(self.refs),
            "required_proofs": list(self.required_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(
                self.detail,
                path="PotentialOperation.detail",
            ),
        }


def potential_operation_evidence_report(
    operations: (
        PotentialOperation
        | Mapping[str, JsonValue]
        | tuple[PotentialOperation | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str,
    report_kind: str = "potential_operation_coverage",
) -> EvidenceSurfaceReport:
    """Project potential-operation rows into a passive evidence report."""

    rows = tuple(_potential_operation_mapping(row) for row in _operation_sequence(operations))
    class_counts = _counts(str(row.get("classification") or "") for row in rows)
    family_counts = _counts(str(row.get("operation_family") or "") for row in rows)
    phase_counts = _counts(str(row.get("owner_phase") or "") for row in rows)
    summary = {
        "potential_operation_count": len(rows),
        "classification_counts": class_counts,
        "operation_family_counts": family_counts,
        "owner_phase_counts": phase_counts,
        "compiled_count": class_counts.get(POTENTIAL_OPERATION_COMPILED) or 0,
        "failed_count": class_counts.get(POTENTIAL_OPERATION_FAILED) or 0,
        "unclassified_count": class_counts.get(POTENTIAL_OPERATION_UNCLASSIFIED) or 0,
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
        schema="lawvm.potential_operation_coverage.v1",
        truth_claim="declared potential-operation coverage rows",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=tuple(_potential_operation_report_row(row) for row in rows),
        detail={
            "safe_default": "treat_potential_operations_as_coverage_evidence_not_replay_authority",
            "forbidden_shortcuts": _POTENTIAL_OPERATION_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("potential_operation",),
        },
    )


def _operation_sequence(
    value: (
        PotentialOperation
        | Mapping[str, JsonValue]
        | tuple[PotentialOperation | Mapping[str, JsonValue], ...]
    ),
) -> tuple[PotentialOperation | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="PotentialOperation",
        field_name="operations",
        row_types=(PotentialOperation,),
        row_description="potential operation",
    )


def _potential_operation_mapping(
    value: PotentialOperation | Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    if isinstance(value, PotentialOperation):
        return value.to_dict()
    return PotentialOperation(
        potential_operation_id=require_mapping_string(
            value.get("potential_operation_id"),
            owner="PotentialOperation",
            field_name="potential_operation_id",
            required=True,
        ),
        jurisdiction=require_mapping_string(
            value.get("jurisdiction"), owner="PotentialOperation", field_name="jurisdiction", required=True
        ),
        source_artifact_id=require_mapping_string(
            value.get("source_artifact_id"),
            owner="PotentialOperation",
            field_name="source_artifact_id",
            required=True,
        ),
        source_unit_id=require_mapping_string(
            value.get("source_unit_id"), owner="PotentialOperation", field_name="source_unit_id", required=True
        ),
        source_anchor=require_string_key_mapping(
            value["source_anchor"] if "source_anchor" in value else {},
            owner="PotentialOperation",
            field_name="source_anchor",
            rule_id=POTENTIAL_OPERATION_SOURCE_ANCHOR_RULE_ID,
        ),
        owner_phase=require_mapping_string(
            value.get("owner_phase"), owner="PotentialOperation", field_name="owner_phase", required=True
        ),
        classification=_require_classification(
            require_mapping_string(
                value.get("classification"),
                owner="PotentialOperation",
                field_name="classification",
                required=True,
            )
        ),
        operation_family=require_mapping_string(
            value.get("operation_family"),
            owner="PotentialOperation",
            field_name="operation_family",
            required=True,
        ),
        action=require_mapping_string(
            value.get("action"), owner="PotentialOperation", field_name="action", required=False
        ),
        target=require_mapping_string(
            value.get("target"), owner="PotentialOperation", field_name="target", required=False
        ),
        refs=require_string_sequence(
            value["refs"] if "refs" in value else (),
            owner="PotentialOperation",
            field_name="refs",
        ),
        required_proofs=require_string_sequence(
            value["required_proofs"] if "required_proofs" in value else (),
            owner="PotentialOperation",
            field_name="required_proofs",
        ),
        safe_default=require_mapping_string(
            value.get("safe_default"), owner="PotentialOperation", field_name="safe_default", required=True
        ),
        forbidden_shortcuts=require_string_sequence(
            value.get("forbidden_shortcuts", _POTENTIAL_OPERATION_REPORT_FORBIDDEN_SHORTCUTS),
            owner="PotentialOperation",
            field_name="forbidden_shortcuts",
        ),
        detail=require_string_key_mapping(
            value["detail"] if "detail" in value else {},
            owner="PotentialOperation",
            field_name="detail",
            rule_id=POTENTIAL_OPERATION_DETAIL_RULE_ID,
        ),
    ).to_dict()


def _potential_operation_report_row(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    operation_id = str(row.get("potential_operation_id") or "")
    return {
        **dict(row),
        "surface": "potential_operation",
        "row_id": operation_id,
        "subject_id": str(row.get("source_unit_id") or operation_id),
        "row_status": str(row.get("classification") or ""),
        "forbidden_shortcuts": list(row.get("forbidden_shortcuts") or ()),
    }


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"PotentialOperation.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"PotentialOperation.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"PotentialOperation.{field_name} must be a string")
    return value


def _string_tuple(field_name: str, values: JsonValue) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(f"PotentialOperation.{field_name} must be a tuple of strings")
    if not all(isinstance(value, str) for value in values):
        raise TypeError(f"PotentialOperation.{field_name} must contain strings")
    return values


def _counts(values: JsonValue) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value)
        if key:
            counts[key] = (counts[key] if key in counts else 0) + 1
    return dict(sorted(counts.items()))


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project potential-operation witness metadata through the wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
