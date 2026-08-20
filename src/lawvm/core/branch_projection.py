"""Shared projection contracts for branch/proposal impact views."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from collections.abc import Mapping, Sequence

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.branch_authority import BranchGraphEdge, LegalBranch, branch_graph_edges_from_operations
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import require_string_key_mapping

if TYPE_CHECKING:
    from lawvm.core.ir import LegalOperation


BRANCH_IMPACT_ROW_DETAIL_RULE_ID = "branch_projection.row_detail_mapping"
BRANCH_IMPACT_PROJECTION_DETAIL_RULE_ID = "branch_projection.projection_detail_mapping"
BRANCH_IMPACT_ROW_ID_RULE_ID = "branch_projection.row_identity"


@dataclass(frozen=True, slots=True)
class BranchImpactRow:
    """One branch-local effect projected for UI/API consumers."""

    row_id: str
    branch_id: str
    edge_kind: str
    target_statute_id: str
    scenario_id: str = ""
    target_address: str = ""
    operation_id: str = ""
    source_artifact_id: str = ""
    source_unit_id: str = ""
    current_text: str = ""
    branch_text: str = ""
    projection_status: str = "projected"
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("row_id", self.row_id),
            ("branch_id", self.branch_id),
            ("edge_kind", self.edge_kind),
            ("target_statute_id", self.target_statute_id),
            ("projection_status", self.projection_status),
        ):
            _require_text(value, f"BranchImpactRow.{field_name}")
        for field_name, value in (
            ("scenario_id", self.scenario_id),
            ("target_address", self.target_address),
            ("operation_id", self.operation_id),
            ("source_artifact_id", self.source_artifact_id),
            ("source_unit_id", self.source_unit_id),
            ("current_text", self.current_text),
            ("branch_text", self.branch_text),
        ):
            _require_text(value, f"BranchImpactRow.{field_name}", allow_empty=True)
        detail = require_string_key_mapping(
            self.detail,
            owner="BranchImpactRow",
            field_name="detail",
            rule_id=BRANCH_IMPACT_ROW_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="BranchImpactRow.detail",
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "row_id": self.row_id,
            "branch_id": self.branch_id,
            "edge_kind": self.edge_kind,
            "target_statute_id": self.target_statute_id,
            "scenario_id": self.scenario_id,
            "target_address": self.target_address,
            "operation_id": self.operation_id,
            "source_artifact_id": self.source_artifact_id,
            "source_unit_id": self.source_unit_id,
            "current_text": self.current_text,
            "branch_text": self.branch_text,
            "projection_status": self.projection_status,
            "detail": _wire_mapping(self.detail, path="BranchImpactRow.detail"),
        }


@dataclass(frozen=True, slots=True)
class BranchImpactProjection:
    """Branch/proposal impact projection without enacted-state mutation claims."""

    branch: LegalBranch
    rows: tuple[BranchImpactRow, ...] = ()
    projection_status: str = "ok"
    message: str = ""
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.branch, LegalBranch):
            raise ValueError("BranchImpactProjection.branch must be a LegalBranch")
        _require_text(self.projection_status, "BranchImpactProjection.projection_status")
        _require_text(self.message, "BranchImpactProjection.message", allow_empty=True)
        rows = tuple(self.rows)
        if not all(isinstance(row, BranchImpactRow) for row in rows):
            raise ValueError("BranchImpactProjection.rows must contain BranchImpactRow records")
        seen_row_ids: set[str] = set()
        duplicate_row_ids: list[str] = []
        for row in rows:
            if row.row_id in seen_row_ids and row.row_id not in duplicate_row_ids:
                duplicate_row_ids.append(row.row_id)
            seen_row_ids.add(row.row_id)
        if duplicate_row_ids:
            raise ValueError(
                "BranchImpactProjection.rows must have unique row_id values: "
                f"{', '.join(duplicate_row_ids)}; rule_id={BRANCH_IMPACT_ROW_ID_RULE_ID}"
            )
        mismatched_rows = tuple(
            row.row_id
            for row in rows
            if row.branch_id != self.branch.branch_id
            or ((row.scenario_id or self.branch.scenario_id) and row.scenario_id != self.branch.scenario_id)
        )
        if mismatched_rows:
            raise ValueError(
                "BranchImpactProjection.rows must match the projection branch_id and scenario_id: "
                f"{', '.join(mismatched_rows)}"
            )
        object.__setattr__(self, "rows", rows)
        detail = require_string_key_mapping(
            self.detail,
            owner="BranchImpactProjection",
            field_name="detail",
            rule_id=BRANCH_IMPACT_PROJECTION_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="BranchImpactProjection.detail",
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "branch": to_wire_jsonable(self.branch.to_dict(), path="BranchImpactProjection.branch"),
            "rows": [row.to_dict() for row in self.rows],
            "projection_status": self.projection_status,
            "message": self.message,
            "detail": _wire_mapping(self.detail, path="BranchImpactProjection.detail"),
        }


def branch_impact_projection_from_edges(
    branch: LegalBranch,
    edges: Sequence[BranchGraphEdge],
    *,
    projection_status: str = "ok",
    message: str = "",
) -> BranchImpactProjection:
    """Build a branch impact projection from graph edges for one branch."""

    rows = tuple(
        BranchImpactRow(
            row_id=_branch_impact_row_id(edge),
            branch_id=edge.branch_id,
            edge_kind=edge.edge_kind,
            scenario_id=edge.scenario_id,
            target_statute_id=edge.target_statute_id,
            target_address=edge.target_address,
            operation_id=edge.operation_id,
            source_artifact_id=edge.source_artifact_id,
            source_unit_id=edge.source_unit_id,
        )
        for index, edge in enumerate(_selected_branch_edges(branch, edges))
    )
    return BranchImpactProjection(
        branch=branch,
        rows=rows,
        projection_status=projection_status,
        message=message,
    )


def branch_impact_projection_from_operations(
    branch: LegalBranch,
    ops: Sequence["LegalOperation"],
    *,
    target_statute_id: str,
    projection_status: str = "ok",
    message: str = "",
) -> BranchImpactProjection:
    """Build a branch impact projection from typed non-enacted operations."""

    return branch_impact_projection_from_edges(
        branch,
        branch_graph_edges_from_operations(ops, target_statute_id=target_statute_id),
        projection_status=projection_status,
        message=message,
    )


def enrich_branch_impact_projection_texts(
    projection: BranchImpactProjection,
    *,
    current_text_by_target: Mapping[str, str],
    branch_text_by_target: Mapping[str, str],
) -> BranchImpactProjection:
    """Attach frontend-supplied current/branch text to projection rows.

    Keys are ``target_statute_id + "#" + target_address``. Missing entries are
    left empty; this helper performs no source lookup and makes no enacted-state
    claim.
    """

    rows = tuple(
        BranchImpactRow(
            row_id=row.row_id,
            branch_id=row.branch_id,
            edge_kind=row.edge_kind,
            scenario_id=row.scenario_id,
            target_statute_id=row.target_statute_id,
            target_address=row.target_address,
            operation_id=row.operation_id,
            source_artifact_id=row.source_artifact_id,
            source_unit_id=row.source_unit_id,
            current_text=current_text_by_target.get(_target_key(row), row.current_text),
            branch_text=branch_text_by_target.get(_target_key(row), row.branch_text),
            projection_status=row.projection_status,
            detail=row.detail,
        )
        for row in projection.rows
    )
    return BranchImpactProjection(
        branch=projection.branch,
        rows=rows,
        projection_status=projection.projection_status,
        message=projection.message,
        detail=projection.detail,
    )


def _selected_branch_edges(
    branch: LegalBranch,
    edges: Sequence[BranchGraphEdge],
) -> tuple[BranchGraphEdge, ...]:
    return tuple(
        sorted(
            (
                edge
                for edge in edges
                if edge.branch_id == branch.branch_id
                and edge.scenario_id == branch.scenario_id
            ),
            key=lambda edge: (
                edge.target_statute_id,
                edge.target_address,
                edge.edge_kind,
                edge.scenario_id,
                edge.source_artifact_id,
                edge.source_unit_id,
                edge.operation_id,
            ),
        )
    )


def _branch_impact_row_id(edge: BranchGraphEdge) -> str:
    """Return a stable row key without using collection position as identity.

    Operation and source-unit identifiers are the preferred intrinsic
    discriminators.  An edge without either still needs a deterministic key;
    hash its complete stable carrier instead of assigning an ordinal.  Exact
    duplicate id-less edges therefore produce the same key and are rejected by
    :class:`BranchImpactProjection`, rather than being silently separated by
    their input order.
    """

    suffix = edge.operation_id or edge.source_unit_id
    if not suffix:
        stable_fields = (
            edge.branch_id,
            edge.edge_kind,
            edge.scenario_id,
            edge.source_artifact_id,
            edge.source_statute_id,
            edge.source_unit_id,
            edge.target_statute_id,
            edge.target_address,
            edge.operation_id,
            edge.authority_layer,
            edge.legal_status,
        )
        canonical = "\x1f".join(stable_fields).encode("utf-8")
        suffix = f"edge-{hashlib.sha256(canonical).hexdigest()[:20]}"
    if edge.scenario_id:
        return f"{edge.branch_id}:{edge.scenario_id}:{edge.edge_kind}:{suffix}"
    return f"{edge.branch_id}:{edge.edge_kind}:{suffix}"


def _target_key(row: BranchImpactRow) -> str:
    return f"{row.target_statute_id}#{row.target_address}"


def _require_text(value: object, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    """Project branch detail through the exact public/storage wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
