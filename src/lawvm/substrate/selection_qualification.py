"""Side-by-side finite-selection qualification evidence.

The finite selector and the legacy selection rows have different internal
identities.  This module owns only their explicit, testable crosswalk and
parity report.  It never chooses which selector is correct and never promotes
the report to selection/replay authority.  Every missing, surplus, or changed
row remains a typed issue until an owner classifies it.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar
from collections.abc import Mapping, Sequence

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.selection import (
    FINITE_BLOCKER_DISPLAY_RULE_ID,
    FiniteSelectionIndex,
    FiniteSelectionRow,
    FiniteSelectionStatus,
    SelectionRow,
)

class SelectionQualificationError(ValueError):
    """Malformed side-by-side selection qualification input."""


class SelectionParityStatus(StrEnum):
    EXACT = "exact"
    CLASSIFIED = "classified"
    INCOMPLETE_CROSSWALK = "incomplete_crosswalk"


class SelectionParityIssueCode(StrEnum):
    DUPLICATE_LEGACY_ROW = "selection_parity_duplicate_legacy_row"
    DUPLICATE_CROSSWALK = "selection_parity_duplicate_crosswalk"
    MISSING_LEGACY_ROW = "selection_parity_missing_legacy_row"
    MISSING_FINITE_ROW = "selection_parity_missing_finite_row"
    COORDINATE_MISMATCH = "selection_parity_coordinate_mismatch"
    STATUS_MISMATCH = "selection_parity_status_mismatch"
    SELECTED_NODE_MISMATCH = "selection_parity_selected_node_mismatch"
    SCOPE_MISMATCH = "selection_parity_scope_mismatch"
    BLOCK_REASON_MISMATCH = "selection_parity_block_reason_mismatch"
    UNCLASSIFIED_DELTA = "selection_parity_unclassified_delta"


class SelectionParityClassification(StrEnum):
    CURRENT_SELECTOR_DEFECT = "current_selector_defect"
    FINITE_SELECTOR_DEFECT = "finite_selector_defect"
    SCHEMA_CROSSWALK_DISCREPANCY = "schema_crosswalk_discrepancy"
    SOURCE_MANUAL_FRONTIER = "source_manual_frontier"
    INTENTIONAL_PROFILE_DIFFERENCE = "intentional_profile_difference"


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionParityCoordinate:
    """The shared query coordinate carried by both parity populations.

    ``FiniteSelectionCell`` also carries ``profile_content_id`` and the
    legacy row carries outcome fields, but neither has a counterpart in the
    other population.  This carrier intentionally contains only the fields
    that can be compared without inventing a crosswalk for either model.
    """

    work_id: str
    profile: str
    branch: str
    address: str
    scope_query: str
    effect_interval: tuple[str, str | None]
    account_interval: tuple[str, str | None]
    source_policy: str

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "work_id": self.work_id,
            "profile": self.profile,
            "branch": self.branch,
            "address": self.address,
            "scope_query": self.scope_query,
            "effect_interval": list(self.effect_interval),
            "account_interval": list(self.account_interval),
            "source_policy": self.source_policy,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCellCrosswalk:
    """One explicit legacy ``selection_key`` to finite ``cell_id`` mapping."""

    legacy_selection_key: str
    finite_cell_id: str
    rule_id: str = "lawvm.selection.crosswalk.finite.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.legacy_selection_key) is not str
            or not self.legacy_selection_key.strip()
            or self.legacy_selection_key != self.legacy_selection_key.strip()
        ):
            raise SelectionQualificationError(
                "crosswalk.legacy_selection_key must be non-empty stripped text"
            )
        if (
            type(self.finite_cell_id) is not str
            or not self.finite_cell_id.strip()
            or self.finite_cell_id != self.finite_cell_id.strip()
        ):
            raise SelectionQualificationError(
                "crosswalk.finite_cell_id must be non-empty stripped text"
            )
        if (
            type(self.rule_id) is not str
            or not self.rule_id.strip()
            or self.rule_id != self.rule_id.strip()
        ):
            raise SelectionQualificationError(
                "crosswalk.rule_id must be non-empty stripped text"
            )

    @property
    def crosswalk_id(self) -> str:
        return leaf_hash("selection_cell_crosswalk", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_cell_crosswalk.internal.v1",
            "rule_id": self.rule_id,
            "legacy_selection_key": self.legacy_selection_key,
            "finite_cell_id": self.finite_cell_id,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionParityIssue:
    code: SelectionParityIssueCode
    subject: str
    detail: str
    classification: SelectionParityClassification | None = None
    expected: str | None = None
    actual: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, SelectionParityIssueCode):
            raise TypeError("selection parity issue code must be the exact enum")
        if type(self.subject) is not str or not self.subject.strip():
            raise SelectionQualificationError(
                "selection parity issue subject must be non-empty text"
            )
        if type(self.detail) is not str or not self.detail.strip():
            raise SelectionQualificationError(
                "selection parity issue detail must be non-empty text"
            )

    @property
    def issue_id(self) -> str:
        body = self.to_canonical_dict()
        body["classification"] = None
        return leaf_hash("selection_parity_issue", body)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "classification": self.classification.value if self.classification else None,
            "expected": self.expected,
            "actual": self.actual,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionParityReport:
    status: SelectionParityStatus
    crosswalk_root: str
    legacy_root: str
    finite_root: str
    issues: tuple[SelectionParityIssue, ...] = ()
    compared_cells: int = 0

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def qualified(self) -> bool:
        return self.status is SelectionParityStatus.EXACT and not self.issues

    @property
    def report_id(self) -> str:
        return leaf_hash("selection_parity_report", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_parity_report.internal.v1",
            "status": self.status.value,
            "crosswalk_root": self.crosswalk_root,
            "legacy_root": self.legacy_root,
            "finite_root": self.finite_root,
            "compared_cells": self.compared_cells,
            "issues": [item.to_canonical_dict() for item in self.issues],
            "replay_authorized": False,
        }


def _legacy_status(row: SelectionRow) -> FiniteSelectionStatus | None:
    mapping = {
        "selected": FiniteSelectionStatus.SELECTED,
        "absent": FiniteSelectionStatus.ABSENT,
        "out_of_scope": FiniteSelectionStatus.OUT_OF_SCOPE,
        "blocked": FiniteSelectionStatus.BLOCKED,
        "ambiguous_missing_scope": FiniteSelectionStatus.AMBIGUOUS_MISSING_SCOPE,
    }
    return mapping.get(row.selection_status)


def _root_rows(rows: Sequence[SelectionRow]) -> str:
    ordered = tuple(
        sorted(
            ((row.selection_key, row.to_canonical_dict()) for row in rows),
            key=lambda item: (item[0], canonical_json_bytes(item[1])),
        )
    )
    keys = tuple(item[0] for item in ordered)
    if len(keys) != len(set(keys)):
        # A map root cannot represent duplicate keys without dropping one.
        # Preserve the malformed population under a distinct evidence domain;
        # the qualification report also emits a typed duplicate issue.
        return leaf_hash(
            "selection_legacy_rows_qualification.duplicate",
            {"rows": [dict(item[1], selection_key=item[0]) for item in ordered]},
        )
    return leaf_hash(
        "selection_legacy_rows_qualification",
        {key: body for key, body in ordered},
    )


def _root_finite(index: FiniteSelectionIndex) -> str:
    return index.finite_index_root


def qualify_selection_parity(
    legacy_rows: Sequence[SelectionRow],
    finite_index: FiniteSelectionIndex,
    crosswalk: Sequence[SelectionCellCrosswalk],
    *,
    classifications: Mapping[str, SelectionParityClassification] | None = None,
) -> SelectionParityReport:
    """Compare current rows and finite rows under an explicit crosswalk.

    ``classifications`` is keyed by the resulting issue id.  Omitting one is
    intentionally an unresolved delta, not an implicit approval.
    """

    if not isinstance(finite_index, FiniteSelectionIndex):
        raise TypeError("finite_index must be exactly FiniteSelectionIndex")
    if classifications is not None:
        for issue_id, classification in classifications.items():
            if type(issue_id) is not str or not isinstance(
                classification, SelectionParityClassification
            ):
                raise TypeError("classifications must map strings to SelectionParityClassification")
    legacy_values = tuple(legacy_rows)
    if any(type(row) is not SelectionRow for row in legacy_values):
        raise TypeError("legacy_rows must contain SelectionRow values")
    legacy_by_key: dict[str, SelectionRow] = {}
    issues: list[SelectionParityIssue] = []
    for row in legacy_values:
        previous = legacy_by_key.get(row.selection_key)
        if previous is not None:
            issues.append(
                SelectionParityIssue(
                    SelectionParityIssueCode.DUPLICATE_LEGACY_ROW,
                    row.selection_key,
                    "legacy selection population repeats a selection key",
                )
            )
            continue
        legacy_by_key[row.selection_key] = row
    crosswalk_values = tuple(crosswalk)
    if any(type(item) is not SelectionCellCrosswalk for item in crosswalk_values):
        raise TypeError("crosswalk must contain SelectionCellCrosswalk values")
    seen_legacy: set[str] = set()
    seen_finite: set[str] = set()
    for item in crosswalk_values:
        if item.legacy_selection_key in seen_legacy or item.finite_cell_id in seen_finite:
            issues.append(
                SelectionParityIssue(
                    SelectionParityIssueCode.DUPLICATE_CROSSWALK,
                    item.crosswalk_id,
                    "crosswalk keys must be one-to-one",
                )
            )
        seen_legacy.add(item.legacy_selection_key)
        seen_finite.add(item.finite_cell_id)
        legacy = legacy_by_key.get(item.legacy_selection_key)
        finite = finite_index.rows.get(item.finite_cell_id)
        if legacy is None:
            issues.append(
                SelectionParityIssue(
                    SelectionParityIssueCode.MISSING_LEGACY_ROW,
                    item.crosswalk_id,
                    "crosswalk names a legacy row that is absent",
                    expected=item.legacy_selection_key,
                )
            )
            continue
        if finite is None:
            issues.append(
                SelectionParityIssue(
                    SelectionParityIssueCode.MISSING_FINITE_ROW,
                    item.crosswalk_id,
                    "crosswalk names a finite cell that is absent",
                    expected=item.finite_cell_id,
                )
            )
            continue
        _compare_rows(legacy, finite, item.crosswalk_id, issues)

    mapped_legacy = set(seen_legacy)
    mapped_finite = set(seen_finite)
    for key in sorted(set(legacy_by_key) - mapped_legacy):
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.MISSING_FINITE_ROW,
                key,
                "legacy row has no explicit finite-cell crosswalk",
                expected=key,
            )
        )
    for cell_id in sorted(set(finite_index.rows) - mapped_finite):
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.MISSING_LEGACY_ROW,
                cell_id,
                "finite cell has no explicit legacy-row crosswalk",
                expected=cell_id,
            )
        )

    issue_values: list[SelectionParityIssue] = []
    for issue in issues:
        classification = (classifications or {}).get(issue.issue_id)
        if classification is None:
            classification = (classifications or {}).get(issue.subject)
        issue_values.append(
            SelectionParityIssue(
                code=issue.code,
                subject=issue.subject,
                detail=issue.detail,
                classification=classification,
                expected=issue.expected,
                actual=issue.actual,
            )
        )
    ordered = tuple(sorted(issue_values, key=lambda item: item.issue_id))
    if not ordered:
        status = SelectionParityStatus.EXACT
    elif any(item.classification is None for item in ordered):
        status = SelectionParityStatus.INCOMPLETE_CROSSWALK
    else:
        status = SelectionParityStatus.CLASSIFIED
    return SelectionParityReport(
        status=status,
        crosswalk_root=leaf_hash(
            "selection_crosswalk",
            [item.to_canonical_dict() for item in sorted(crosswalk_values, key=lambda value: value.crosswalk_id)],
        ),
        legacy_root=_root_rows(legacy_values),
        finite_root=_root_finite(finite_index),
        issues=ordered,
        compared_cells=len(crosswalk_values),
    )


def _compare_rows(
    legacy: SelectionRow,
    finite: FiniteSelectionRow,
    subject: str,
    issues: list[SelectionParityIssue],
) -> None:
    legacy_coordinate = SelectionParityCoordinate(
        work_id=legacy.work_id,
        profile=legacy.query_profile_id,
        branch=legacy.branch_id,
        address=legacy.address_id,
        scope_query=legacy.scope_query_id,
        effect_interval=(legacy.effect_interval[0], legacy.effect_interval[1]),
        account_interval=(legacy.account_interval[0], legacy.account_interval[1]),
        source_policy=legacy.source_policy_id,
    )
    finite_coordinate = SelectionParityCoordinate(
        work_id=finite.cell.work_id,
        profile=finite.cell.profile_id,
        branch=finite.cell.branch_id,
        address=finite.cell.address_id,
        scope_query=finite.cell.scope_query_id,
        effect_interval=(finite.cell.effect_interval.start, finite.cell.effect_interval.end),
        account_interval=(finite.cell.account_interval.start, finite.cell.account_interval.end),
        source_policy=finite.cell.source_policy_id,
    )
    if legacy_coordinate != finite_coordinate:
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.COORDINATE_MISMATCH,
                subject,
                "legacy and finite selectors produced different typed query coordinates",
                expected=canonical_json_bytes(
                    legacy_coordinate.to_canonical_dict()
                ).decode("ascii"),
                actual=canonical_json_bytes(
                    finite_coordinate.to_canonical_dict()
                ).decode("ascii"),
            )
        )
    legacy_status = _legacy_status(legacy)
    if legacy_status is None or legacy_status is not finite.status:
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.STATUS_MISMATCH,
                subject,
                "legacy and finite selectors produced different typed status",
                expected=legacy_status.value if legacy_status else legacy.selection_status,
                actual=finite.status.value,
            )
        )
    if legacy.selected_node_version_id != finite.selected_node_version_id:
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.SELECTED_NODE_MISMATCH,
                subject,
                "selected node identity differs under the crosswalk",
                expected=legacy.selected_node_version_id,
                actual=finite.selected_node_version_id,
            )
        )
    if tuple(sorted(legacy.required_scope_dimensions)) != tuple(
        sorted(finite.required_scope_dimensions)
    ):
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.SCOPE_MISMATCH,
                subject,
                "required scope dimensions differ under the crosswalk",
                expected=repr(sorted(legacy.required_scope_dimensions)),
                actual=repr(sorted(finite.required_scope_dimensions)),
            )
        )
    finite_display_reason = finite.blocker_set.display_reason
    if legacy.block_reason != finite_display_reason:
        issues.append(
            SelectionParityIssue(
                SelectionParityIssueCode.BLOCK_REASON_MISMATCH,
                subject,
                "legacy block_reason differs from the finite blocker-set display projection "
                f"under {FINITE_BLOCKER_DISPLAY_RULE_ID}",
                expected=legacy.block_reason,
                actual=finite_display_reason,
            )
        )


__all__ = [
    "SelectionCellCrosswalk",
    "SelectionParityCoordinate",
    "SelectionParityClassification",
    "SelectionParityIssue",
    "SelectionParityIssueCode",
    "SelectionParityReport",
    "SelectionParityStatus",
    "SelectionQualificationError",
    "qualify_selection_parity",
]
