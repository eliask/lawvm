"""Independent checker for UK normative-table geometry observations."""

from __future__ import annotations

from dataclasses import dataclass
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.roots import leaf_hash, seq_root
from lawvm.uk_legislation.normative_table_geometry import (
    UKCoordinateOwnership,
    UKNormativeTableGeometry,
    UKNormativeTableGeometryResult,
    UKTableCoordinate,
    UKTableGeometryIssue,
    UKTableGeometryUnavailable,
    UK_NORMATIVE_TABLE_MAX_DIMENSION,
)


@dataclass(frozen=True, slots=True)
class UKNormativeTableGeometryCheck:
    subject: str
    complete: bool
    expected_root: str | None
    recomputed_root: str | None
    issues: tuple[UKTableGeometryIssue, ...]


@dataclass(frozen=True, slots=True)
class UKNormativeTableGeometryTransition:
    """A complete or unresolved before/after geometry observation."""

    subject: str
    before_root: str | None
    after_root: str | None
    before_coordinate_count: int
    after_coordinate_count: int
    before_check: UKNormativeTableGeometryCheck
    after_check: UKNormativeTableGeometryCheck
    rule_id: str
    operation_id: str = ""
    operation_sequence: int | None = None
    effective: str = ""
    snapshot_id: str | None = None
    before_state_witness: str = ""
    replay_authorized: bool = False
    authorizes_mutation: bool = False

    def __post_init__(self) -> None:
        if self.replay_authorized or self.authorizes_mutation:
            raise ValueError("geometry transitions cannot authorize replay")


def _checker_root(geometry: UKNormativeTableGeometry) -> str:
    """Recompute a root without calling the candidate builder."""

    cell_hashes = [
        leaf_hash(
            "uk-normative-table-cell",
            [
                cell.cell_id.value,
                cell.role,
                nfc(cell.text),
                cell.origin.coordinate.row_key.value,
                cell.origin.coordinate.column_key.value,
                cell.row_span,
                cell.column_span,
            ],
        )
        for cell in geometry.cells
    ]
    empty_hashes = [
        leaf_hash(
            "uk-normative-table-empty-slot",
            [slot.slot_id.value, slot.coordinate.row_key.value, slot.coordinate.column_key.value],
        )
        for slot in geometry.empty_slots
    ]
    ownership_hashes = [
        leaf_hash(
            "uk-normative-table-ownership",
            [
                item.coordinate.row_key.value,
                item.coordinate.column_key.value,
                item.owner_kind,
                item.owner_id,
            ],
        )
        for item in geometry.coordinate_ownership
    ]
    association_hashes = [
        leaf_hash(
            "uk-normative-table-header-association",
            [item.header_cell_id.value, item.governed_cell_id.value, item.axis],
        )
        for item in geometry.header_associations
    ]
    return leaf_hash(
        "uk-normative-table-geometry",
        [
            geometry.table_id.value,
            [item.value for item in geometry.ordered_row_domain],
            [item.value for item in geometry.ordered_column_domain],
            seq_root("uk-normative-table-cells", cell_hashes),
            seq_root("uk-normative-table-empty-slots", empty_hashes),
            seq_root("uk-normative-table-ownership", ownership_hashes),
            seq_root("uk-normative-table-header-associations", association_hashes),
        ],
    )


def _issue(reason_code: str, detail: str) -> UKTableGeometryIssue:
    return UKTableGeometryIssue(reason_code, detail)


def check_uk_normative_table_geometry(
    geometry: UKNormativeTableGeometry,
) -> UKNormativeTableGeometryCheck:
    """Independently expand every cell rectangle and verify total ownership."""

    subject = geometry.table_id.value
    issues: list[UKTableGeometryIssue] = []
    rows = tuple(geometry.ordered_row_domain)
    columns = tuple(geometry.ordered_column_domain)
    if len(rows) > UK_NORMATIVE_TABLE_MAX_DIMENSION or len(columns) > UK_NORMATIVE_TABLE_MAX_DIMENSION:
        return UKNormativeTableGeometryCheck(
            subject=subject,
            complete=False,
            expected_root=geometry.geometry_root,
            recomputed_root=None,
            issues=(
                _issue(
                    "domain_resource_bound",
                    "row or column domain exceeds the bounded geometry dimension",
                ),
            ),
        )
    coordinate_budget = len(rows) * len(columns)
    bounded_collections = (
        ("cells", len(geometry.cells), "cell_seed_resource_bound"),
        ("empty slots", len(geometry.empty_slots), "empty_slot_resource_bound"),
        (
            "coordinate ownership",
            len(geometry.coordinate_ownership),
            "ownership_resource_bound",
        ),
        (
            "header associations",
            len(geometry.header_associations),
            "header_association_resource_bound",
        ),
    )
    for label, count, reason_code in bounded_collections:
        if count > coordinate_budget:
            return UKNormativeTableGeometryCheck(
                subject=subject,
                complete=False,
                expected_root=geometry.geometry_root,
                recomputed_root=None,
                issues=(
                    _issue(
                        reason_code,
                        f"{label} count exceeds the bounded coordinate budget",
                    ),
                ),
            )
    row_index = {item.value: index for index, item in enumerate(rows)}
    column_index = {item.value: index for index, item in enumerate(columns)}
    if not rows or not columns:
        issues.append(_issue("empty_domain", "row and column domains must be non-empty"))
    if len(row_index) != len(rows):
        issues.append(_issue("duplicate_row_identity", "row domain contains duplicate intrinsic keys"))
    if len(column_index) != len(columns):
        issues.append(_issue("duplicate_column_identity", "column domain contains duplicate intrinsic keys"))

    expected: dict[tuple[int, int], UKCoordinateOwnership] = {}
    cell_ids: set[str] = set()
    for cell in geometry.cells:
        if cell.cell_id.value in cell_ids:
            issues.append(_issue("duplicate_cell_identity", f"duplicate cell id {cell.cell_id.value!r}"))
            continue
        cell_ids.add(cell.cell_id.value)
        row_start = row_index.get(cell.origin.coordinate.row_key.value)
        column_start = column_index.get(cell.origin.coordinate.column_key.value)
        if row_start is None or column_start is None:
            issues.append(_issue("origin_out_of_bounds", f"cell {cell.cell_id.value!r} origin is outside the declared domain"))
            continue
        if cell.row_span < 1 or cell.column_span < 1:
            issues.append(_issue("invalid_span", f"cell {cell.cell_id.value!r} has a non-positive span"))
            continue
        if cell.row_span > len(rows) - row_start or cell.column_span > len(columns) - column_start:
            issues.append(_issue("span_out_of_bounds", f"cell {cell.cell_id.value!r} rectangle exceeds the domain"))
            continue
        if cell.row_span > UK_NORMATIVE_TABLE_MAX_DIMENSION or cell.column_span > UK_NORMATIVE_TABLE_MAX_DIMENSION:
            issues.append(_issue("span_resource_bound", f"cell {cell.cell_id.value!r} span exceeds the bounded geometry dimension"))
            continue
        for row_offset in range(cell.row_span):
            for column_offset in range(cell.column_span):
                coordinate = (row_start + row_offset, column_start + column_offset)
                if coordinate in expected:
                    issues.append(_issue("overlapping_span", f"cell {cell.cell_id.value!r} overlaps another cell"))
                    continue
                expected[coordinate] = UKCoordinateOwnership(
                    UKTableCoordinate(rows[coordinate[0]], columns[coordinate[1]]),
                    "cell",
                    cell.cell_id.value,
                )

    slot_ids: set[str] = set()
    for slot in geometry.empty_slots:
        if slot.slot_id.value in slot_ids:
            issues.append(_issue("duplicate_empty_slot_identity", f"duplicate empty-slot id {slot.slot_id.value!r}"))
            continue
        slot_ids.add(slot.slot_id.value)
        coordinate = (
            row_index.get(slot.coordinate.row_key.value),
            column_index.get(slot.coordinate.column_key.value),
        )
        if coordinate[0] is None or coordinate[1] is None:
            issues.append(_issue("empty_slot_out_of_bounds", f"empty slot {slot.slot_id.value!r} is outside the declared domain"))
            continue
        if (coordinate[0], coordinate[1]) in expected:
            issues.append(_issue("empty_slot_overlaps_cell", f"empty slot {slot.slot_id.value!r} overlaps a cell"))
            continue
        expected[(coordinate[0], coordinate[1])] = UKCoordinateOwnership(
            slot.coordinate,
            "empty_slot",
            slot.slot_id.value,
        )

    for row_position, row in enumerate(rows):
        for column_position, column in enumerate(columns):
            if (row_position, column_position) not in expected:
                issues.append(_issue("unowned_coordinate", f"coordinate {row.value!r}/{column.value!r} is unowned"))

    actual = tuple(geometry.coordinate_ownership)
    expected_order = tuple(
        expected[(row_position, column_position)]
        for row_position in range(len(rows))
        for column_position in range(len(columns))
        if (row_position, column_position) in expected
    )
    if actual != expected_order:
        issues.append(_issue("ownership_mismatch", "stored coordinate ownership differs from independent rectangle expansion"))

    association_keys: set[tuple[str, str, str]] = set()
    for association in geometry.header_associations:
        if association.header_cell_id.value not in cell_ids or association.governed_cell_id.value not in cell_ids:
            issues.append(_issue("header_association_unresolved", "header association references an unknown cell"))
        if association.header_cell_id == association.governed_cell_id:
            issues.append(_issue("header_self_association", "header association cannot govern itself"))
        association_key = (
            association.header_cell_id.value,
            association.governed_cell_id.value,
            association.axis,
        )
        if association_key in association_keys:
            issues.append(_issue("duplicate_header_association", "header association is duplicated"))
        association_keys.add(association_key)

    recomputed = _checker_root(geometry) if not any(item.reason_code == "empty_domain" for item in issues) else None
    if recomputed is not None and recomputed != geometry.geometry_root:
        issues.append(_issue("geometry_root_mismatch", "stored geometry root does not match independently recomputed semantic root"))
    return UKNormativeTableGeometryCheck(
        subject=subject,
        complete=not issues,
        expected_root=geometry.geometry_root,
        recomputed_root=recomputed,
        issues=tuple(issues),
    )


def unavailable_geometry_check(
    unavailable: UKTableGeometryUnavailable,
) -> UKNormativeTableGeometryCheck:
    """Lift a typed unavailable result into the checker result vocabulary."""

    return UKNormativeTableGeometryCheck(
        subject=unavailable.subject,
        complete=False,
        expected_root=None,
        recomputed_root=None,
        issues=unavailable.issues,
    )


def observe_uk_normative_table_transition(
    subject: str,
    before: UKNormativeTableGeometryResult,
    after: UKNormativeTableGeometryResult,
    *,
    rule_id: str,
    operation_id: str = "",
    operation_sequence: int | None = None,
    effective: str = "",
    snapshot_id: str | None = None,
    before_state_witness: str = "",
) -> UKNormativeTableGeometryTransition:
    """Check both sides and retain unavailable residuals without promotion."""

    before_check = (
        check_uk_normative_table_geometry(before)
        if isinstance(before, UKNormativeTableGeometry)
        else unavailable_geometry_check(before)
    )
    after_check = (
        check_uk_normative_table_geometry(after)
        if isinstance(after, UKNormativeTableGeometry)
        else unavailable_geometry_check(after)
    )
    return UKNormativeTableGeometryTransition(
        subject=subject,
        before_root=before.geometry_root if isinstance(before, UKNormativeTableGeometry) else None,
        after_root=after.geometry_root if isinstance(after, UKNormativeTableGeometry) else None,
        before_coordinate_count=len(before.coordinate_ownership) if isinstance(before, UKNormativeTableGeometry) else 0,
        after_coordinate_count=len(after.coordinate_ownership) if isinstance(after, UKNormativeTableGeometry) else 0,
        before_check=before_check,
        after_check=after_check,
        rule_id=rule_id,
        operation_id=operation_id,
        operation_sequence=operation_sequence,
        effective=effective,
        snapshot_id=snapshot_id,
        before_state_witness=before_state_witness,
    )


__all__ = [
    "UKNormativeTableGeometryCheck",
    "UKNormativeTableGeometryTransition",
    "check_uk_normative_table_geometry",
    "unavailable_geometry_check",
    "observe_uk_normative_table_transition",
]
