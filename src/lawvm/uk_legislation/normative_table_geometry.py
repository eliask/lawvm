"""Bounded, observation-only geometry for one UK normative-table family.

The replay table helpers pre-date a durable geometry identity and intentionally
remain the replay owner.  This module is a separate typed observation waist:
it names rows, columns, cells, spans, and explicit holes, then lets an
independent checker prove that the resulting rectangle is complete.  Nothing
in this module authorizes replay or publishes a table schema.
"""

from dataclasses import dataclass
from typing import Literal
from collections.abc import Mapping, Sequence

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import nfc

UK_NORMATIVE_TABLE_GEOMETRY_RULE_ID = "uk_normative_table_geometry.v1"
UK_NORMATIVE_TABLE_GEOMETRY_UNAVAILABLE_RULE_ID = (
    "uk_normative_table_geometry.unavailable"
)
UK_NORMATIVE_TABLE_SPAN_NORMALIZATION_RULE_ID = (
    "uk_normative_table_geometry.span_defaults_v1"
)
# The adapter is an observation lane, not an unbounded XML expansion service.
# This bound is deliberately well above the witnessed table dimensions while
# keeping malformed source attributes from allocating an attacker-sized
# rectangle before a typed residual can be emitted.
UK_NORMATIVE_TABLE_MAX_DIMENSION = 256


@dataclass(frozen=True, slots=True)
class UKTableGeometryIssue:
    """A bounded reason why a table geometry candidate cannot be served."""

    reason_code: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.reason_code) is not str or not self.reason_code.strip():
            raise TypeError("UKTableGeometryIssue.reason_code must be non-blank str")
        if type(self.detail) is not str or not self.detail.strip():
            raise TypeError("UKTableGeometryIssue.detail must be non-blank str")


def _key(value: str, owner: str) -> str:
    if type(value) is not str or not value.strip():
        raise TypeError(f"{owner} must be a non-blank str")
    return nfc(value.strip())


@dataclass(frozen=True, slots=True)
class UKTableIncarnationId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _key(self.value, "UKTableIncarnationId.value"))


@dataclass(frozen=True, slots=True)
class UKTableRowKey:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _key(self.value, "UKTableRowKey.value"))


@dataclass(frozen=True, slots=True)
class UKTableColumnKey:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _key(self.value, "UKTableColumnKey.value"))


@dataclass(frozen=True, slots=True)
class UKTableCellId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _key(self.value, "UKTableCellId.value"))


@dataclass(frozen=True, slots=True)
class UKExplicitEmptySlotId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "value", _key(self.value, "UKExplicitEmptySlotId.value")
        )


@dataclass(frozen=True, slots=True)
class UKTableCoordinate:
    row_key: UKTableRowKey
    column_key: UKTableColumnKey


@dataclass(frozen=True, slots=True)
class UKTableCellOrigin:
    coordinate: UKTableCoordinate


@dataclass(frozen=True, slots=True)
class UKTableSpanSourceEvidence:
    """Raw span spelling carried as evidence, never as identity."""

    locator: str
    raw_rowspan: str | None
    raw_morerows: str | None
    raw_colspan: str | None
    normalization_rule: str = UK_NORMATIVE_TABLE_SPAN_NORMALIZATION_RULE_ID

    def __post_init__(self) -> None:
        object.__setattr__(self, "locator", _key(self.locator, "locator"))
        object.__setattr__(
            self, "normalization_rule", _key(self.normalization_rule, "normalization_rule")
        )
        for name in ("raw_rowspan", "raw_morerows", "raw_colspan"):
            value = getattr(self, name)
            if value is not None and type(value) is not str:
                raise TypeError(f"{name} must be str or None")


@dataclass(frozen=True, slots=True)
class UKNormativeTableCell:
    cell_id: UKTableCellId
    role: str
    text: str
    origin: UKTableCellOrigin
    row_span: int
    column_span: int
    source_evidence: UKTableSpanSourceEvidence | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", _key(self.role, "UKNormativeTableCell.role"))
        if type(self.text) is not str:
            raise TypeError("UKNormativeTableCell.text must be str")
        if type(self.row_span) is not int or self.row_span < 1:
            raise TypeError("UKNormativeTableCell.row_span must be a positive int")
        if type(self.column_span) is not int or self.column_span < 1:
            raise TypeError("UKNormativeTableCell.column_span must be a positive int")


@dataclass(frozen=True, slots=True)
class UKExplicitEmptySlot:
    slot_id: UKExplicitEmptySlotId
    coordinate: UKTableCoordinate
    rule_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _key(self.rule_id, "rule_id"))


OwnerKind = Literal["cell", "empty_slot"]


@dataclass(frozen=True, slots=True)
class UKCoordinateOwnership:
    coordinate: UKTableCoordinate
    owner_kind: OwnerKind
    owner_id: str

    def __post_init__(self) -> None:
        if self.owner_kind not in ("cell", "empty_slot"):
            raise TypeError("owner_kind must be 'cell' or 'empty_slot'")
        object.__setattr__(self, "owner_id", _key(self.owner_id, "owner_id"))


HeaderAxis = Literal["row", "column"]


@dataclass(frozen=True, slots=True)
class UKHeaderAssociation:
    header_cell_id: UKTableCellId
    governed_cell_id: UKTableCellId
    axis: HeaderAxis

    def __post_init__(self) -> None:
        if self.axis not in ("row", "column"):
            raise TypeError("UKHeaderAssociation.axis must be 'row' or 'column'")


@dataclass(frozen=True, slots=True)
class UKNormativeTableGeometry:
    table_id: UKTableIncarnationId
    ordered_row_domain: tuple[UKTableRowKey, ...]
    ordered_column_domain: tuple[UKTableColumnKey, ...]
    cells: tuple[UKNormativeTableCell, ...]
    empty_slots: tuple[UKExplicitEmptySlot, ...]
    coordinate_ownership: tuple[UKCoordinateOwnership, ...]
    header_associations: tuple[UKHeaderAssociation, ...]
    geometry_root: str
    replay_authorized: bool = False
    authorizes_mutation: bool = False

    def __post_init__(self) -> None:
        if type(self.geometry_root) is not str or not self.geometry_root.strip():
            raise TypeError("geometry_root must be a non-blank str")
        if self.replay_authorized or self.authorizes_mutation:
            raise ValueError("normative geometry observations cannot authorize replay")


@dataclass(frozen=True, slots=True)
class UKTableGeometryUnavailable:
    subject: str
    reason_code: str
    issues: tuple[UKTableGeometryIssue, ...]
    replay_authorized: bool = False
    authorizes_mutation: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "subject", _key(self.subject, "subject"))
        object.__setattr__(self, "reason_code", _key(self.reason_code, "reason_code"))
        object.__setattr__(self, "issues", tuple(self.issues))
        if not self.issues:
            raise ValueError("unavailable geometry must carry at least one issue")
        if self.replay_authorized or self.authorizes_mutation:
            raise ValueError("unavailable geometry cannot authorize replay")


@dataclass(frozen=True, slots=True)
class UKNormativeTableCellSeed:
    """Semantic input to the builder; integer ordinals never cross the waist."""

    cell_id: UKTableCellId
    role: str
    text: str
    origin: UKTableCoordinate
    row_span: int = 1
    column_span: int = 1
    source_evidence: UKTableSpanSourceEvidence | None = None


@dataclass(frozen=True, slots=True)
class UKExplicitEmptySlotSeed:
    slot_id: UKExplicitEmptySlotId
    coordinate: UKTableCoordinate
    rule_id: str


@dataclass(frozen=True, slots=True)
class UKNormativeTableInput:
    table_id: UKTableIncarnationId
    ordered_row_domain: tuple[UKTableRowKey, ...]
    ordered_column_domain: tuple[UKTableColumnKey, ...]
    cells: tuple[UKNormativeTableCellSeed, ...]
    empty_slots: tuple[UKExplicitEmptySlotSeed, ...] = ()
    header_associations: tuple[UKHeaderAssociation, ...] = ()


UKNormativeTableGeometryResult = UKNormativeTableGeometry | UKTableGeometryUnavailable


def _unavailable(subject: str, *issues: UKTableGeometryIssue) -> UKTableGeometryUnavailable:
    return UKTableGeometryUnavailable(
        subject=subject,
        reason_code=issues[0].reason_code,
        issues=tuple(issues),
    )


def _geometry_root(
    table_id: UKTableIncarnationId,
    rows: Sequence[UKTableRowKey],
    columns: Sequence[UKTableColumnKey],
    cells: Sequence[UKNormativeTableCell],
    empty_slots: Sequence[UKExplicitEmptySlot],
    ownership: Sequence[UKCoordinateOwnership],
    associations: Sequence[UKHeaderAssociation],
) -> str:
    """Build the semantic root; source spelling/evidence is intentionally absent."""

    from lawvm.substrate.roots import leaf_hash, seq_root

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
        for cell in cells
    ]
    empty_hashes = [
        leaf_hash(
            "uk-normative-table-empty-slot",
            [slot.slot_id.value, slot.coordinate.row_key.value, slot.coordinate.column_key.value],
        )
        for slot in empty_slots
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
        for item in ownership
    ]
    association_hashes = [
        leaf_hash(
            "uk-normative-table-header-association",
            [item.header_cell_id.value, item.governed_cell_id.value, item.axis],
        )
        for item in associations
    ]
    return leaf_hash(
        "uk-normative-table-geometry",
        [
            table_id.value,
            [row.value for row in rows],
            [column.value for column in columns],
            seq_root("uk-normative-table-cells", cell_hashes),
            seq_root("uk-normative-table-empty-slots", empty_hashes),
            seq_root("uk-normative-table-ownership", ownership_hashes),
            seq_root("uk-normative-table-header-associations", association_hashes),
        ],
    )


def build_uk_normative_table_geometry(
    table_input: UKNormativeTableInput,
) -> UKNormativeTableGeometryResult:
    """Build a complete geometry candidate from typed semantic cell seeds.

    This builder proposes a rectangle.  The checker in
    :mod:`normative_table_geometry_checker` independently expands every span
    before the observation is considered complete.
    """

    subject = table_input.table_id.value
    rows = tuple(table_input.ordered_row_domain)
    columns = tuple(table_input.ordered_column_domain)
    if not rows or not columns:
        return _unavailable(subject, UKTableGeometryIssue("empty_domain", "row and column domains must be non-empty"))
    if len(rows) > UK_NORMATIVE_TABLE_MAX_DIMENSION or len(columns) > UK_NORMATIVE_TABLE_MAX_DIMENSION:
        return _unavailable(subject, UKTableGeometryIssue("domain_resource_bound", "row or column domain exceeds the bounded geometry dimension"))
    if len({item.value for item in rows}) != len(rows):
        return _unavailable(subject, UKTableGeometryIssue("duplicate_row_identity", "row domain contains duplicate intrinsic keys"))
    if len({item.value for item in columns}) != len(columns):
        return _unavailable(subject, UKTableGeometryIssue("duplicate_column_identity", "column domain contains duplicate intrinsic keys"))

    # Every accepted cell/slot occupies at least one coordinate, and this
    # observation lane has no higher-order association model.  Bound each
    # seed family by the finite rectangle before allocating/iterating over
    # source-provided collections.
    coordinate_budget = len(rows) * len(columns)
    if len(table_input.cells) > coordinate_budget:
        return _unavailable(
            subject,
            UKTableGeometryIssue(
                "cell_seed_resource_bound",
                "cell seed count exceeds the bounded coordinate budget",
            ),
        )
    if len(table_input.empty_slots) > coordinate_budget:
        return _unavailable(
            subject,
            UKTableGeometryIssue(
                "empty_slot_resource_bound",
                "empty-slot seed count exceeds the bounded coordinate budget",
            ),
        )
    if len(table_input.header_associations) > coordinate_budget:
        return _unavailable(
            subject,
            UKTableGeometryIssue(
                "header_association_resource_bound",
                "header-association count exceeds the bounded coordinate budget",
            ),
        )

    row_index = {item.value: index for index, item in enumerate(rows)}
    column_index = {item.value: index for index, item in enumerate(columns)}
    occupied: dict[tuple[int, int], tuple[str, int]] = {}
    materialized: list[UKNormativeTableCell] = []
    cell_ids: set[str] = set()
    for seed_index, seed in enumerate(table_input.cells):
        if seed.cell_id.value in cell_ids:
            return _unavailable(
                subject,
                UKTableGeometryIssue("duplicate_cell_identity", f"duplicate cell id {seed.cell_id.value!r}"),
            )
        cell_ids.add(seed.cell_id.value)
        row_start = row_index.get(seed.origin.row_key.value)
        column_start = column_index.get(seed.origin.column_key.value)
        if row_start is None or column_start is None:
            return _unavailable(subject, UKTableGeometryIssue("origin_out_of_bounds", f"cell {seed.cell_id.value!r} origin is outside the declared domain"))
        if type(seed.row_span) is not int or seed.row_span < 1 or type(seed.column_span) is not int or seed.column_span < 1:
            return _unavailable(subject, UKTableGeometryIssue("invalid_span", f"cell {seed.cell_id.value!r} has a non-positive span"))
        if seed.row_span > len(rows) - row_start or seed.column_span > len(columns) - column_start:
            return _unavailable(subject, UKTableGeometryIssue("span_out_of_bounds", f"cell {seed.cell_id.value!r} rectangle exceeds the domain"))
        if seed.row_span > UK_NORMATIVE_TABLE_MAX_DIMENSION or seed.column_span > UK_NORMATIVE_TABLE_MAX_DIMENSION:
            return _unavailable(subject, UKTableGeometryIssue("span_resource_bound", f"cell {seed.cell_id.value!r} span exceeds the bounded geometry dimension"))
        for row_offset in range(seed.row_span):
            for column_offset in range(seed.column_span):
                coordinate = (row_start + row_offset, column_start + column_offset)
                prior = occupied.get(coordinate)
                if prior is not None:
                    return _unavailable(subject, UKTableGeometryIssue("overlapping_span", f"cell {seed.cell_id.value!r} overlaps {prior[0]!r}"))
                occupied[coordinate] = (seed.cell_id.value, seed_index)
        materialized.append(
            UKNormativeTableCell(
                cell_id=seed.cell_id,
                role=seed.role,
                text=nfc(seed.text),
                origin=UKTableCellOrigin(seed.origin),
                row_span=seed.row_span,
                column_span=seed.column_span,
                source_evidence=seed.source_evidence,
            )
        )

    slot_ids: set[str] = set()
    slots_by_coordinate: dict[tuple[str, str], UKExplicitEmptySlot] = {}
    materialized_slots: list[UKExplicitEmptySlot] = []
    for seed in table_input.empty_slots:
        if seed.slot_id.value in slot_ids:
            return _unavailable(subject, UKTableGeometryIssue("duplicate_empty_slot_identity", f"duplicate empty-slot id {seed.slot_id.value!r}"))
        slot_ids.add(seed.slot_id.value)
        coordinate = (
            row_index.get(seed.coordinate.row_key.value),
            column_index.get(seed.coordinate.column_key.value),
        )
        if coordinate[0] is None or coordinate[1] is None:
            return _unavailable(subject, UKTableGeometryIssue("empty_slot_out_of_bounds", f"empty slot {seed.slot_id.value!r} is outside the domain"))
        if (coordinate[0], coordinate[1]) in occupied:
            return _unavailable(subject, UKTableGeometryIssue("empty_slot_overlaps_cell", f"empty slot {seed.slot_id.value!r} overlaps a cell"))
        materialized_slot = UKExplicitEmptySlot(seed.slot_id, seed.coordinate, seed.rule_id)
        coordinate_key = (seed.coordinate.row_key.value, seed.coordinate.column_key.value)
        if coordinate_key in slots_by_coordinate:
            return _unavailable(
                subject,
                UKTableGeometryIssue(
                    "duplicate_empty_slot_coordinate",
                    f"empty slot {seed.slot_id.value!r} shares a coordinate with another empty slot",
                ),
            )
        slots_by_coordinate[coordinate_key] = materialized_slot
        materialized_slots.append(materialized_slot)

    ownership: list[UKCoordinateOwnership] = []
    for row_position, row in enumerate(rows):
        for column_position, column in enumerate(columns):
            owner = occupied.get((row_position, column_position))
            if owner is not None:
                ownership.append(
                    UKCoordinateOwnership(
                        UKTableCoordinate(row, column), "cell", owner[0]
                    )
                )
                continue
            slot = slots_by_coordinate.get((row.value, column.value))
            if slot is None:
                return _unavailable(subject, UKTableGeometryIssue("unowned_coordinate", f"coordinate {row.value!r}/{column.value!r} has no cell or explicit empty slot"))
            ownership.append(
                UKCoordinateOwnership(
                    UKTableCoordinate(row, column), "empty_slot", slot.slot_id.value
                )
            )

    association_keys: set[tuple[str, str, str]] = set()
    for association in table_input.header_associations:
        if association.header_cell_id.value not in cell_ids or association.governed_cell_id.value not in cell_ids:
            return _unavailable(subject, UKTableGeometryIssue("header_association_unresolved", "header association references an unknown cell"))
        if association.header_cell_id == association.governed_cell_id:
            return _unavailable(subject, UKTableGeometryIssue("header_self_association", "header association cannot govern itself"))
        association_key = (
            association.header_cell_id.value,
            association.governed_cell_id.value,
            association.axis,
        )
        if association_key in association_keys:
            return _unavailable(subject, UKTableGeometryIssue("duplicate_header_association", "header association is duplicated"))
        association_keys.add(association_key)

    root = _geometry_root(
        table_input.table_id,
        rows,
        columns,
        materialized,
        materialized_slots,
        ownership,
        table_input.header_associations,
    )
    return UKNormativeTableGeometry(
        table_id=table_input.table_id,
        ordered_row_domain=rows,
        ordered_column_domain=columns,
        cells=tuple(materialized),
        empty_slots=tuple(materialized_slots),
        coordinate_ownership=tuple(ownership),
        header_associations=tuple(table_input.header_associations),
        geometry_root=root,
    )


_SPACE_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="uk.normative_table_geometry.space_re",
)


def _normalized_table_text(node: IRNode) -> str:
    return nfc(_SPACE_RE.sub(" ", irnode_to_text(node)).strip())


def _span_attribute(
    attrs: Mapping[str, object],
    name: str,
    *,
    default: int,
    allow_zero: bool = False,
) -> tuple[int | None, str | None, UKTableGeometryIssue | None]:
    raw = attrs.get(name)
    if raw is None:
        return default, None, None
    if type(raw) is not str:
        return None, None, UKTableGeometryIssue("malformed_span", f"{name} must be a digit string, got {type(raw).__name__}")
    value = raw.strip()
    if not value or any(char < "0" or char > "9" for char in value):
        return None, value, UKTableGeometryIssue("malformed_span", f"{name}={value!r} is not an unsigned integer")
    if len(value) > 4:
        return None, value[:64], UKTableGeometryIssue(
            "span_resource_bound",
            f"{name} has more than four digits; bounded geometry refuses unbounded expansion",
        )
    parsed = int(value)
    if parsed > UK_NORMATIVE_TABLE_MAX_DIMENSION:
        return None, value, UKTableGeometryIssue(
            "span_resource_bound",
            f"{name}={value!r} exceeds the bounded geometry dimension",
        )
    if parsed == 0 and not allow_zero:
        return None, value, UKTableGeometryIssue("invalid_span", f"{name}=0 is not a valid span")
    return parsed, value, None


@dataclass(frozen=True, slots=True)
class _ExpandedIRCell:
    row_index: int
    physical_index: int
    column_index: int
    row_span: int
    column_span: int
    cell: IRNode


def _expand_ir_table(table: IRNode) -> tuple[tuple[_ExpandedIRCell, ...], int, tuple[UKTableGeometryIssue, ...]]:
    rows = tuple(child for child in table.children if child.kind is IRNodeKind.ROW)
    if not rows:
        return (), 0, (UKTableGeometryIssue("missing_rows", "table has no row children"),)
    if len(rows) > UK_NORMATIVE_TABLE_MAX_DIMENSION:
        return (), 0, (UKTableGeometryIssue("domain_resource_bound", "row domain exceeds the bounded geometry dimension"),)
    occupied: dict[tuple[int, int], int] = {}
    expanded: list[_ExpandedIRCell] = []
    issues: list[UKTableGeometryIssue] = []
    for row_index, row in enumerate(rows):
        cursor = 0
        cells = tuple(child for child in row.children if child.kind in (IRNodeKind.CELL, IRNodeKind.HEADER_CELL))
        if not cells:
            issues.append(UKTableGeometryIssue("missing_cells", f"row {row_index} has no cell children"))
            continue
        row_width_bound_hit = False
        for physical_index, cell in enumerate(cells):
            if row_width_bound_hit:
                break
            while (row_index, cursor) in occupied:
                cursor += 1
            rowspan, raw_rowspan, rowspan_issue = _span_attribute(cell.attrs, "rowspan", default=1)
            morerows, raw_morerows, morerows_issue = _span_attribute(cell.attrs, "morerows", default=0, allow_zero=True)
            colspan, raw_colspan, colspan_issue = _span_attribute(cell.attrs, "colspan", default=1)
            for issue in (rowspan_issue, morerows_issue, colspan_issue):
                if issue is not None:
                    issues.append(issue)
            if rowspan is None or morerows is None or colspan is None:
                continue
            if "rowspan" in cell.attrs and "morerows" in cell.attrs and rowspan != morerows + 1:
                issues.append(UKTableGeometryIssue("conflicting_span", f"cell {physical_index} declares rowspan and morerows with different extents"))
                continue
            effective_rowspan = rowspan if "rowspan" in cell.attrs else morerows + 1
            if effective_rowspan > len(rows) - row_index:
                issues.append(UKTableGeometryIssue("span_out_of_bounds", f"cell {physical_index} rowspan extends beyond the table row domain"))
                continue
            if effective_rowspan > UK_NORMATIVE_TABLE_MAX_DIMENSION or colspan > UK_NORMATIVE_TABLE_MAX_DIMENSION:
                issues.append(UKTableGeometryIssue("span_resource_bound", f"cell {physical_index} span exceeds the bounded geometry dimension"))
                continue
            if cursor >= UK_NORMATIVE_TABLE_MAX_DIMENSION or colspan > UK_NORMATIVE_TABLE_MAX_DIMENSION - cursor:
                issues.append(UKTableGeometryIssue("domain_resource_bound", f"row {row_index} exceeds the bounded geometry column dimension"))
                row_width_bound_hit = True
                break
            for row_offset in range(effective_rowspan):
                for column_offset in range(colspan):
                    coordinate = (row_index + row_offset, cursor + column_offset)
                    if coordinate in occupied:
                        issues.append(UKTableGeometryIssue("overlapping_span", f"cell {physical_index} overlaps another cell at {coordinate!r}"))
                    else:
                        occupied[coordinate] = len(expanded)
            expanded.append(_ExpandedIRCell(row_index, physical_index, cursor, effective_rowspan, colspan, cell))
            cursor += colspan
    width = max((item.column_index + item.column_span for item in expanded), default=0)
    if any(item.row_index + item.row_span > len(rows) for item in expanded):
        issues.append(UKTableGeometryIssue("span_out_of_bounds", "a rowspan extends beyond the table row domain"))
    for row_index in range(len(rows)):
        for column_index in range(width):
            if (row_index, column_index) not in occupied:
                issues.append(UKTableGeometryIssue("unowned_coordinate", f"coordinate ({row_index}, {column_index}) is not covered by a cell"))
    return tuple(expanded), width, tuple(issues)


def _fine_column_key(text: str) -> str:
    pieces: list[str] = []
    for char in text.casefold():
        if char.isalnum():
            pieces.append(char)
        elif pieces and pieces[-1] != "_":
            pieces.append("_")
    return "fine:" + "".join(pieces).strip("_")


def build_uk_fine_scale_table_geometry(
    table: IRNode,
    *,
    table_id: UKTableIncarnationId,
) -> UKNormativeTableGeometryResult:
    """Adapt the exact ``s.122(1)`` fine-scale table family into typed geometry.

    The adapter is intentionally conservative.  A table with different
    headings, duplicate row labels, or a missing intrinsic heading is returned
    as a typed unavailable observation rather than receiving ordinal identities.
    """

    subject = table_id.value
    if table.kind is not IRNodeKind.TABLE:
        return _unavailable(subject, UKTableGeometryIssue("not_a_table", "candidate node is not a table"))
    expanded, width, expansion_issues = _expand_ir_table(table)
    if expansion_issues:
        return UKTableGeometryUnavailable(subject, expansion_issues[0].reason_code, expansion_issues)
    rows = max((item.row_index + 1 for item in expanded), default=0)
    if rows < 2 or width < 3:
        return _unavailable(subject, UKTableGeometryIssue("unsupported_shape", "fine-scale table requires at least two header rows and three logical columns"))
    first_row = tuple(item for item in expanded if item.row_index == 0)
    second_row = tuple(item for item in expanded if item.row_index == 1)
    if not first_row or not second_row:
        return _unavailable(subject, UKTableGeometryIssue("missing_header", "fine-scale table has no two-row header"))
    first_text = _normalized_table_text(first_row[0].cell)
    amount_cells = tuple(item for item in first_row if _normalized_table_text(item.cell).casefold() == "amount of fine")
    if first_text.casefold() != "level on the scale" or len(amount_cells) != 1:
        return _unavailable(subject, UKTableGeometryIssue("header_family_mismatch", "table is not the bounded 'Level on the scale'/'Amount of fine' family"))

    expanded_by_coordinate = {
        (row_index, column): item
        for item in expanded
        for row_index in range(item.row_index, item.row_index + item.row_span)
        for column in range(item.column_index, item.column_index + item.column_span)
    }
    column_values: list[UKTableColumnKey] = []
    for column_index in range(width):
        owner = expanded_by_coordinate.get((1, column_index))
        if owner is None:
            return _unavailable(subject, UKTableGeometryIssue("missing_header_association", f"logical column {column_index} has no second-row heading"))
        if owner.row_index == 0:
            if column_index != 0 or _normalized_table_text(owner.cell).casefold() != "level on the scale":
                return _unavailable(subject, UKTableGeometryIssue("ambiguous_header_association", "a non-level column is governed only by a top-row spanner"))
            key = UKTableColumnKey("level")
        else:
            heading = _normalized_table_text(owner.cell)
            if not heading:
                return _unavailable(subject, UKTableGeometryIssue("unresolved_column_identity", "second-row heading is empty"))
            key = UKTableColumnKey(_fine_column_key(heading))
        if key in column_values:
            return _unavailable(subject, UKTableGeometryIssue("duplicate_column_identity", f"duplicate semantic column key {key.value!r}"))
        column_values.append(key)

    row_values: list[UKTableRowKey] = [UKTableRowKey("header:top"), UKTableRowKey("header:period")]
    data_items = tuple(item for item in expanded if item.row_index >= 2 and item.column_index == 0)
    if len(data_items) != rows - 2:
        return _unavailable(subject, UKTableGeometryIssue("missing_row_identity", "each data row must expose one intrinsic level label"))
    for item in data_items:
        label = _normalized_table_text(item.cell)
        if not label:
            return _unavailable(subject, UKTableGeometryIssue("unresolved_row_identity", "data row label is empty"))
        key = UKTableRowKey("level:" + label)
        if key in row_values:
            return _unavailable(subject, UKTableGeometryIssue("duplicate_row_identity", f"duplicate semantic row key {key.value!r}"))
        row_values.append(key)

    seeds: list[UKNormativeTableCellSeed] = []
    ids_by_physical: dict[tuple[int, int], UKTableCellId] = {}
    for item in expanded:
        row_key = row_values[item.row_index]
        column_key = column_values[item.column_index]
        text = _normalized_table_text(item.cell)
        if item.row_index == 0:
            role = "header_spanner" if item.column_span > 1 or item.row_span > 1 else "header_top"
            cell_token = "header:top:" + _fine_column_key(text)
        elif item.row_index == 1:
            role = "header_column"
            cell_token = "header:period:" + column_key.value
        else:
            role = "data"
            cell_token = "row:" + row_key.value + ":column:" + column_key.value
        cell_id = UKTableCellId(table_id.value + ":cell:" + cell_token)
        if cell_id in ids_by_physical.values():
            return _unavailable(subject, UKTableGeometryIssue("duplicate_cell_identity", f"duplicate semantic cell id {cell_id.value!r}"))
        evidence = UKTableSpanSourceEvidence(
            locator=f"{table_id.value}:row={item.row_index}:cell={item.physical_index}",
            raw_rowspan=(str(item.cell.attrs["rowspan"]) if "rowspan" in item.cell.attrs else None),
            raw_morerows=(str(item.cell.attrs["morerows"]) if "morerows" in item.cell.attrs else None),
            raw_colspan=(str(item.cell.attrs["colspan"]) if "colspan" in item.cell.attrs else None),
        )
        seeds.append(UKNormativeTableCellSeed(cell_id, role, text, UKTableCoordinate(row_key, column_key), item.row_span, item.column_span, evidence))
        for row_offset in range(item.row_span):
            for column_offset in range(item.column_span):
                ids_by_physical[(item.row_index + row_offset, item.column_index + column_offset)] = cell_id

    header_associations: list[UKHeaderAssociation] = []
    for item in expanded:
        if item.row_index < 2:
            continue
        data_id = ids_by_physical.get((item.row_index, item.column_index))
        header_id = ids_by_physical.get((1, item.column_index)) or ids_by_physical.get((0, item.column_index))
        if data_id is None or header_id is None or data_id == header_id:
            return _unavailable(subject, UKTableGeometryIssue("header_association_unresolved", "data cell has no unique governing header"))
        association = UKHeaderAssociation(header_id, data_id, "column")
        if association not in header_associations:
            header_associations.append(association)
    table_input = UKNormativeTableInput(
        table_id=table_id,
        ordered_row_domain=tuple(row_values),
        ordered_column_domain=tuple(column_values),
        cells=tuple(seeds),
        header_associations=tuple(header_associations),
    )
    return build_uk_normative_table_geometry(table_input)


__all__ = [
    "UK_NORMATIVE_TABLE_GEOMETRY_RULE_ID",
    "UK_NORMATIVE_TABLE_GEOMETRY_UNAVAILABLE_RULE_ID",
    "UK_NORMATIVE_TABLE_SPAN_NORMALIZATION_RULE_ID",
    "UK_NORMATIVE_TABLE_MAX_DIMENSION",
    "UKTableGeometryIssue",
    "UKTableIncarnationId",
    "UKTableRowKey",
    "UKTableColumnKey",
    "UKTableCellId",
    "UKExplicitEmptySlotId",
    "UKTableCoordinate",
    "UKTableCellOrigin",
    "UKTableSpanSourceEvidence",
    "UKNormativeTableCell",
    "UKExplicitEmptySlot",
    "UKCoordinateOwnership",
    "UKHeaderAssociation",
    "UKNormativeTableGeometry",
    "UKTableGeometryUnavailable",
    "UKNormativeTableCellSeed",
    "UKExplicitEmptySlotSeed",
    "UKNormativeTableInput",
    "UKNormativeTableGeometryResult",
    "build_uk_normative_table_geometry",
    "build_uk_fine_scale_table_geometry",
]
