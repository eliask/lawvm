import json
import re
from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import dataclass, replace as dc_replace
from typing import Any, NamedTuple, Protocol

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import with_children
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.addressing import _uk_kind_value
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult
from lawvm.uk_legislation.replay_table_geometry import (
    UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_REPLAY_RULE_ID,
    UK_TABLE_ENTRY_ROW_PREFIX_ANCHOR_RULE_ID,
    UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_REPLAY_RULE_ID,
    UKExpandedTableRow,
    _uk_selector_integer,
    _uk_selector_raw_witness,
    expanded_uk_table_rows_with_physical_index,
    resolve_uk_table_entry_row_replace_span,
    resolve_uk_table_entry_row_insert_index,
    _selected_table_column_indices,
    strip_uk_identity_attrs_recursive,
    uk_table_cell_span,
    uk_table_column_insert_plans,
    uk_table_column_payload_cells,
    uk_table_selector_tables,
)
from lawvm.uk_legislation.source_table_entry_paragraph import (
    SOURCE_TABLE_CELL_PARAGRAPH_SENTINEL_RE as _TABLE_CELL_PARAGRAPH_SENTINEL_RE,
)
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_COLUMN_INSERT_RULE_ID as _UK_TABLE_COLUMN_INSERT_RULE_ID,
    UK_TABLE_ENTRY_ROW_INSERT_RULE_ID as _UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
    UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID as _UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
    UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID as _UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID,
)
from lawvm.uk_legislation.uk_grafter import _clean_num

_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID = (
    "uk_replay_table_entry_row_insert_unresolved"
)
_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID = (
    "uk_replay_table_entry_row_replace_unresolved"
)
_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID = (
    "uk_replay_table_column_insert_unresolved"
)
_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID = (
    "uk_replay_table_cell_child_list_insert_unresolved"
)
_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_RESOLVED_RULE_ID = (
    "uk_replay_table_cell_child_list_insert_resolved"
)
_UNSIGNED_INT_RE = compile_classifier_regex(r"[0-9]+", classifier_id="uk_legislation.replay_table_apply.unsigned_int_re", enable_prefilter=True)
_TABLE_CELL_PARAGRAPH_SPLIT_RE = compile_classifier_regex(r"(\n{6,})", classifier_id="uk_legislation.replay_table_apply.table_cell_paragraph_split_re", enable_prefilter=False)
_TABLE_CELL_FIRST_SUBPARAGRAPH_RE = re.compile(
    r"(?P<prefix>[—-]\s*\n+)(?P<old>.*?)(?=\n{4,}|$)",
    re.S,
)
_TABLE_CELL_SUBPARAGRAPH_SPLIT_RE = compile_classifier_regex(r"(\n{4,})", classifier_id="uk_legislation.replay_table_apply.table_cell_subparagraph_split_re", enable_prefilter=False)


class _TableCellParagraphSubstitutionResult(NamedTuple):
    cell: IRNode
    applied: bool
    reason_code: str
    detail: dict[str, Any]


class _TableCellOrderedListUnitsResult(NamedTuple):
    units: tuple[dict[str, str], ...]
    metadata_status: str
    source_preview: str


class _PendingTableColumnSpanAttrs(NamedTuple):
    spanner: IRNode
    attrs: dict[str, Any]


class _PendingTableColumnCellInsertion(NamedTuple):
    row: IRNode
    insert_index: int
    cell: IRNode


class _TableReplaySelf(Protocol):
    @property
    def adjudications_out(self) -> list[CompileAdjudication]: ...

    def _cached_node_tree_path(
        self,
        node: IRNode,
    ) -> tuple[tuple[str, str], ...] | None: ...

    def _declare_uk_recovery_path(
        self,
        path: tuple[tuple[str, str], ...],
        *,
        rule_id: str,
        address: LegalAddress | None = None,
        root: str | None = None,
    ) -> bool: ...

    def _find_node_by_target(
        self,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult: ...

    def _clear_eid_lookup_index(self) -> None: ...

    def _note_structure_mutation(self) -> None: ...

    def _replace_ancestor_chain(
        self,
        old_node: IRNode,
        new_node: IRNode,
    ) -> bool: ...

    def _replace_node_in_statute(self, old_node: IRNode, new_node: IRNode) -> bool: ...

    def _record_children_splice_mutation_event(
        self,
        *,
        container: IRNode,
        helper: str,
        outcome: str,
        reason_code: str,
    ) -> None: ...


def _record_table_structure_splice(
    self: _TableReplaySelf,
    *,
    container: IRNode,
    helper: str,
    outcome: str,
    reason_code: str,
) -> None:
    self._clear_eid_lookup_index()
    self._note_structure_mutation()
    self._record_children_splice_mutation_event(
        container=container,
        helper=helper,
        outcome=outcome,
        reason_code=reason_code,
    )


@dataclass(frozen=True, slots=True)
class _SourceColumnRowReplacementResult:
    rows: tuple[IRNode, ...]
    reason_code: str
    detail: dict[str, Any]


def _source_column_row_replacement_rows(
    *,
    table: IRNode,
    start_index: int,
    end_index: int,
    replacement_rows: list[IRNode],
    column_index: int,
) -> _SourceColumnRowReplacementResult:
    """Build rows for a source-named column expansion, fail-closed.

    The historical source form replaces one cell while retaining every other
    cell in the physical row.  This helper admits only the simple geometry
    witnessed by the source chain (one physical row, unit spans, and a
    column-only payload); unsupported row/column spans remain a typed replay
    residual rather than being guessed into a new table shape.
    """
    detail: dict[str, Any] = {
        "source_column_index": column_index,
        "source_column_preservation_rule_id": (
            _UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID
        ),
    }
    if end_index - start_index != 1:
        return _SourceColumnRowReplacementResult(
            (),
            "source_column_preimage_geometry_unsupported",
            {**detail, "resolved_row_count": end_index - start_index},
        )
    physical_rows = [
        row
        for index, row in enumerate(table.children)
        if index == start_index and _uk_kind_value(row.kind).lower() == "row"
    ]
    if len(physical_rows) != 1:
        return _SourceColumnRowReplacementResult(
            (),
            "source_column_preimage_row_not_found",
            {**detail, "resolved_row_index": start_index},
        )
    source_row = physical_rows[0]
    source_cells: dict[int, IRNode] = {}
    column = 1
    for cell in source_row.children:
        if _uk_kind_value(cell.kind).lower() not in {"cell", "header_cell"}:
            continue
        rowspan, colspan = uk_table_cell_span(cell)
        if rowspan != 1 or colspan != 1:
            return _SourceColumnRowReplacementResult(
                (),
                "source_column_preimage_geometry_unsupported",
                {
                    **detail,
                    "resolved_row_index": start_index,
                    "cell_span": (rowspan, colspan),
                },
            )
        source_cells[column] = cell
        column += 1
    if (
        not source_cells
        or tuple(sorted(source_cells)) != tuple(range(1, len(source_cells) + 1))
        or column_index not in source_cells
    ):
        return _SourceColumnRowReplacementResult(
            (),
            "source_column_preimage_geometry_unsupported",
            {
                **detail,
                "resolved_row_index": start_index,
                "source_columns": tuple(sorted(source_cells)),
            },
        )
    if not replacement_rows:
        return _SourceColumnRowReplacementResult(
            (), "source_column_payload_invalid", detail
        )
    payload_cells_by_row: list[IRNode] = []
    for row_index, row in enumerate(replacement_rows):
        cells = [
            child
            for child in row.children
            if _uk_kind_value(child.kind).lower() in {"cell", "header_cell"}
        ]
        target_cells = [
            cell
            for cell in cells
            if str(cell.attrs.get("column_index") or "") == str(column_index)
        ]
        if len(target_cells) != 1:
            return _SourceColumnRowReplacementResult(
                (),
                "source_column_payload_invalid",
                {
                    **detail,
                    "payload_row_index": row_index,
                    "payload_columns": tuple(
                        str(cell.attrs.get("column_index") or "") for cell in cells
                    ),
                },
            )
        if any(
            str(cell.text or "").strip()
            and str(cell.attrs.get("column_index") or "") != str(column_index)
            for cell in cells
        ):
            return _SourceColumnRowReplacementResult(
                (),
                "source_column_payload_smuggles_non_target_text",
                {**detail, "payload_row_index": row_index},
            )
        payload_cells_by_row.append(target_cells[0])

    replacement_count = len(payload_cells_by_row)
    preserved_cells = {
        index: strip_uk_identity_attrs_recursive(cell)
        for index, cell in source_cells.items()
        if index != column_index
    }
    if replacement_count > 1:
        preserved_cells = {
            index: dc_replace(
                cell,
                attrs={**dict(cell.attrs), "rowspan": str(replacement_count)},
            )
            for index, cell in preserved_cells.items()
        }
    rows: list[IRNode] = []
    for index, payload_cell in enumerate(payload_cells_by_row):
        target_cell = strip_uk_identity_attrs_recursive(payload_cell)
        target_cell = dc_replace(
            target_cell,
            attrs={
                **dict(target_cell.attrs),
                "column_index": str(column_index),
                "source_column_only": "true",
            },
        )
        cells: list[IRNode] = []
        if index == 0:
            for cell_index in sorted(source_cells):
                if cell_index == column_index:
                    cells.append(target_cell)
                else:
                    cells.append(preserved_cells[cell_index])
        else:
            cells.append(target_cell)
        rows.append(
            dc_replace(
                source_row,
                attrs={
                    **dict(source_row.attrs),
                    "source_column_only": "true",
                    "source_column_index": str(column_index),
                },
                children=tuple(cells),
            )
        )
    return _SourceColumnRowReplacementResult(
        tuple(rows),
        "",
        {
            **detail,
            "preserved_column_indices": tuple(sorted(preserved_cells)),
            "replacement_row_count": replacement_count,
        },
    )


def _table_cell_ordered_list_units(cell: IRNode) -> _TableCellOrderedListUnitsResult:
    raw = cell.attrs.get("source_ordered_list_units_json")
    if raw is None:
        return _TableCellOrderedListUnitsResult((), "missing", "")
    if not isinstance(raw, str) or not raw:
        return _TableCellOrderedListUnitsResult((), "empty", str(raw)[:400])
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return _TableCellOrderedListUnitsResult(
            (), "invalid_json", raw[:400]
        )
    if not isinstance(parsed, list):
        return _TableCellOrderedListUnitsResult(
            (), "not_list", raw[:400]
        )
    if not parsed:
        return _TableCellOrderedListUnitsResult((), "empty", raw[:400])
    units: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            return _TableCellOrderedListUnitsResult(
                (), "item_invalid", raw[:400]
            )
        label = item.get("label")
        text = item.get("text")
        source_list_type = item.get("source_list_type", "")
        source_list_decoration = item.get("source_list_decoration", "")
        if not all(
            isinstance(value, str)
            for value in (
                label,
                text,
                source_list_type,
                source_list_decoration,
            )
        ):
            return _TableCellOrderedListUnitsResult(
                (), "item_invalid", raw[:400]
            )
        label = label.strip()
        text = text.strip()
        if not label or not text:
            return _TableCellOrderedListUnitsResult(
                (), "item_invalid", raw[:400]
            )
        units.append(
            {
                "source_list_type": source_list_type,
                "source_list_decoration": source_list_decoration,
                "label": label,
                "text": text,
            }
        )
    return _TableCellOrderedListUnitsResult(tuple(units), "valid", raw[:400])


def _replace_table_cell_ordered_list_text(
    cell: IRNode,
    old_units: list[dict[str, str]],
    new_units: list[dict[str, str]],
) -> IRNode | None:
    if not old_units:
        return None
    text = str(cell.text or "")
    first_text = old_units[0]["text"]
    last_text = old_units[-1]["text"]
    first_index = text.find(first_text)
    if first_index < 0:
        return None
    last_index = text.rfind(last_text)
    if last_index < first_index:
        return None
    last_end = last_index + len(last_text)
    list_region = text[first_index:last_end]
    separator = "\n\n\n\n" if "\n\n\n\n" in list_region else "\n\n"
    return dc_replace(
        cell,
        text=f"{text[:first_index]}{separator.join(unit['text'] for unit in new_units)}{text[last_end:]}",
        attrs={
            **dict(cell.attrs),
            "source_ordered_list_units_json": json.dumps(
                new_units,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
    )


class UKReplayTableApplyMixin:
    def _insert_table_cell_child_list_item(
        self: _TableReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        node, _, _ = self._find_node_by_target(target)
        if node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve the table-cell child-list containing target.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="target_not_found",
                    family="source_table_elaboration",
                ),
            )
            return False
        table_selection = uk_table_selector_tables(node, selector)
        if len(table_selection.tables) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve a unique table for table-cell child-list insertion.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="table_not_unique",
                    table_count=len(table_selection.tables),
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        raw_source_row_number = selector.get("source_table_row_number")
        raw_source_column_index = selector.get("source_table_column_index")
        source_row_number = _uk_selector_integer(raw_source_row_number)
        source_column_index = _uk_selector_integer(raw_source_column_index)
        if (
            source_row_number is None
            or source_column_index is None
            or source_row_number < 1
            or source_column_index < 1
        ):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay rejected a table-cell child-list insertion with malformed numeric selector witnesses.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="invalid_numeric_selector_witness",
                    source_table_row_number_raw=_uk_selector_raw_witness(
                        raw_source_row_number
                    ),
                    source_table_column_index_raw=_uk_selector_raw_witness(
                        raw_source_column_index
                    ),
                    family="source_table_elaboration",
                ),
            )
            return False
        anchor_label = _clean_num(str(selector.get("table_child_anchor_label") or ""))
        direction = str(selector.get("table_child_insert_direction") or "")
        if (
            _uk_kind_value(new_node.kind).lower() != "item"
            or not anchor_label
            or direction not in {"before", "after"}
        ):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay skipped table-cell child-list insertion with an invalid selector or payload.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="invalid_selector_or_payload",
                    payload_kind=_uk_kind_value(new_node.kind),
                    family="source_table_elaboration",
                ),
            )
            return False
        row_matches: list[UKExpandedTableRow] = []
        for expanded_row in expanded_uk_table_rows_with_physical_index(table_selection.tables[0]):
            first_cell = expanded_row.cells_by_column.get(1)
            if first_cell is None:
                continue
            if _clean_num(str(first_cell.text or "")) == str(source_row_number):
                row_matches.append(expanded_row)
        if len(row_matches) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve a unique source-numbered table row.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="row_number_not_unique",
                    row_match_count=len(row_matches),
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        matched_row = row_matches[0]
        physical_row_index = matched_row.physical_index
        row_cells = matched_row.cells_by_column
        cell = row_cells.get(source_column_index)
        if cell is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve the source-named table column.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="column_not_found",
                    physical_row_index=physical_row_index,
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        payload_label = new_node.label
        payload_text = new_node.text
        source_list_type = new_node.attrs.get("source_list_type", "")
        source_list_decoration = new_node.attrs.get("source_list_decoration", "")
        malformed_payload_field = next(
            (
                field
                for field, value in (
                    ("label", payload_label),
                    ("text", payload_text),
                    ("source_list_type", source_list_type),
                    ("source_list_decoration", source_list_decoration),
                )
                if not isinstance(value, str)
                or (field in {"label", "text"} and not value.strip())
            ),
            None,
        )
        if malformed_payload_field is not None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay rejected a table-cell child-list insertion with malformed typed payload fields.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="invalid_payload_string_witness",
                    payload_field=malformed_payload_field,
                    payload_field_raw=_uk_selector_raw_witness(
                        {
                            "label": payload_label,
                            "text": payload_text,
                            "source_list_type": source_list_type,
                            "source_list_decoration": source_list_decoration,
                        }.get(malformed_payload_field)
                    ),
                    family="source_table_elaboration",
                ),
            )
            return False
        assert isinstance(payload_label, str)
        assert isinstance(payload_text, str)
        assert isinstance(source_list_type, str)
        assert isinstance(source_list_decoration, str)
        old_units_result = _table_cell_ordered_list_units(cell)
        old_units = list(old_units_result.units)
        if old_units_result.metadata_status != "valid":
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not use the table cell's ordered-list metadata carrier.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=(
                        "ordered_list_metadata_"
                        f"{old_units_result.metadata_status}"
                    ),
                    metadata_status=old_units_result.metadata_status,
                    metadata_source_preview=old_units_result.source_preview,
                    physical_row_index=physical_row_index,
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        anchor_indexes = [
            index
            for index, unit in enumerate(old_units)
            if _clean_num(unit["label"]) == anchor_label
        ]
        if len(anchor_indexes) != 1 or any(_clean_num(unit["label"]) == _clean_num(payload_label) for unit in old_units):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve a unique ordered-list child anchor in the table cell.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="ordered_list_child_anchor_not_unique_or_duplicate_payload",
                    anchor_match_count=len(anchor_indexes),
                    ordered_list_unit_count=len(old_units),
                    physical_row_index=physical_row_index,
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        insert_index = anchor_indexes[0] if direction == "before" else anchor_indexes[0] + 1
        new_units = [
            *old_units[:insert_index],
            {
                "source_list_type": source_list_type,
                "source_list_decoration": source_list_decoration,
                "label": payload_label,
                "text": payload_text,
            },
            *old_units[insert_index:],
        ]
        replaced_cell = _replace_table_cell_ordered_list_text(cell, old_units, new_units)
        if replaced_cell is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not splice the ordered-list text region in the selected table cell.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="cell_text_units_not_found",
                    physical_row_index=physical_row_index,
                    **table_selection.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        self._replace_node_in_statute(cell, replaced_cell)
        self._note_structure_mutation()
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_TABLE_CELL_CHILD_LIST_INSERT_RESOLVED_RULE_ID,
            message="UK replay inserted a source-owned ordered-list child into one resolved table cell.",
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                selector=dict(selector),
                reason_code="source_named_row_column_child_anchor_unique",
                physical_row_index=physical_row_index,
                insert_index=insert_index,
                ordered_list_unit_count=len(new_units),
                **table_selection.detail,
                family="source_table_elaboration",
            ),
        )
        return True

    def _insert_table_column(
        self: _TableReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        node, _, _ = self._find_node_by_target(target)
        if node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve the table-column insertion containing target.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="target_not_found",
                    family="source_table_elaboration",
                ),
            )
            return False
        raw_after_column_index = selector.get("after_column_index")
        raw_before_column_index = selector.get("before_column_index")
        after_column_index = _uk_selector_integer(raw_after_column_index)
        before_column_index = _uk_selector_integer(raw_before_column_index)
        if after_column_index is None or before_column_index is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay rejected a table-column insertion with malformed numeric boundary witnesses.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="invalid_numeric_selector_witness",
                    after_column_index_raw=_uk_selector_raw_witness(
                        raw_after_column_index
                    ),
                    before_column_index_raw=_uk_selector_raw_witness(
                        raw_before_column_index
                    ),
                    family="source_table_elaboration",
                ),
            )
            return False
        if after_column_index < 1 or before_column_index != after_column_index + 1:
            reason = "invalid_selector"
            detail: dict[str, Any] = {}
            table = None
        else:
            table_selection = uk_table_selector_tables(node, selector)
            tables = table_selection.tables
            carrier_detail = table_selection.detail
            table = tables[0] if len(tables) == 1 else None
            reason = "" if table is not None else "table_not_unique"
            detail = {"table_count": len(tables), **carrier_detail} if table is None else carrier_detail
        payload_cells_result = uk_table_column_payload_cells(new_node)
        if table is None or payload_cells_result.reason_code:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve a source-owned table column insertion.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=payload_cells_result.reason_code or reason,
                    **detail,
                    **payload_cells_result.detail,
                    family="source_table_elaboration",
                ),
            )
            return False

        payload_index = 0
        adjusted_spans = 0
        inserted_cells = 0
        matched_rows: list[str] = []
        pending_span_attrs: list[_PendingTableColumnSpanAttrs] = []
        pending_cell_insertions: list[_PendingTableColumnCellInsertion] = []
        plans = uk_table_column_insert_plans(table)
        for plan in plans:
            row = plan.row
            row_cells = plan.row_cells
            owned_ranges = plan.owned_ranges
            before_cell = row_cells.get(before_column_index)
            after_cell = row_cells.get(after_column_index)
            owned_spanners = [
                owned_range
                for owned_range in owned_ranges
                if owned_range.start_col <= after_column_index
                and owned_range.end_col >= before_column_index
            ]
            if owned_spanners:
                if len(owned_spanners) != 1:
                    reason = "column_boundary_span_ambiguous"
                    break
                spanner = owned_spanners[0].cell
                old_colspan_raw = str(spanner.attrs.get("colspan") or "1")
                if not _UNSIGNED_INT_RE.fullmatch(old_colspan_raw):
                    reason = "unsupported_colspan_value"
                    break
                old_colspan = int(old_colspan_raw)
                pending_span_attrs.append(
                    _PendingTableColumnSpanAttrs(
                        spanner=spanner,
                        attrs={**spanner.attrs, "colspan": str(old_colspan + 1)},
                    )
                )
                adjusted_spans += 1
                matched_rows.append(str(spanner.text or "")[:160])
                continue
            if before_cell is not None and before_cell is after_cell:
                reason = "column_boundary_carried_span_unsupported"
                break
            if payload_index >= len(payload_cells_result.cells):
                reason = "payload_row_count_too_small"
                break
            insertion_candidates = [
                owned_range.physical_index
                for owned_range in owned_ranges
                if owned_range.start_col >= before_column_index
            ]
            if insertion_candidates:
                insert_index = min(insertion_candidates)
            elif row_cells and max(row_cells) == after_column_index:
                insert_index = len(row.children)
            else:
                reason = "column_boundary_not_found"
                break
            pending_cell_insertions.append(
                _PendingTableColumnCellInsertion(
                    row=row,
                    insert_index=insert_index,
                    cell=payload_cells_result.cells[payload_index],
                )
            )
            inserted_cells += 1
            payload_index += 1
            matched_rows.append(
                " | ".join(
                    str(row_cells[col].text or "")
                    for col in sorted(row_cells)
                    if str(row_cells[col].text or "")
                )[:160]
            )
        else:
            reason = ""
        if reason or payload_index != len(payload_cells_result.cells):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not prove the table-column insertion boundary.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=reason or "payload_row_count_too_large",
                    payload_row_count=len(payload_cells_result.cells),
                    payload_rows_consumed=payload_index,
                    adjusted_spans=0,
                    inserted_cells=0,
                    planned_adjusted_spans=adjusted_spans,
                    planned_inserted_cells=inserted_cells,
                    partial_mutation_applied=False,
                    matched_rows=tuple(matched_rows[:5]),
                    family="source_table_elaboration",
                ),
            )
            return False
        # Sub-PR C+D (audit XJUR-02 / AGENTS.md §2.3): CoW rebuild of the
        # affected rows + table. The pre-CoW shape mutated ``spanner.attrs``
        # in place (valid on the former UKMutableNode) and slice-assigned into
        # ``row.children`` (a list). ``IRNode`` is frozen, so rebuild each
        # affected row via ``dc_replace`` and thread the new rows up through a
        # fresh table via ``tree_ops.with_children`` plus
        # ``_replace_ancestor_chain``. Each row gets EITHER a spanner update OR
        # a cell insertion (the planning loop's ``continue`` enforces this), so
        # ``new_rows_by_index`` accumulates one new row per affected
        # ``plan.row_index`` without overlap.
        new_rows_by_index: dict[int, IRNode] = {}
        for span_attrs in pending_span_attrs:
            spanner = span_attrs.spanner
            new_spanner = dc_replace(
                spanner,
                attrs={**dict(spanner.attrs), **dict(span_attrs.attrs)},
            )
            parent_plan_index = next(
                (
                    plan_index
                    for plan_index, plan in enumerate(plans)
                    for owned_range in plan.owned_ranges
                    if owned_range.cell is spanner
                ),
                None,
            )
            if parent_plan_index is None:
                # ``spanner`` is always a member of some ``owned_ranges`` entry —
                # if this branch fires, the planning loop invariant is wrong.
                reason = "spanner_parent_row_not_found"
                break
            parent_plan = plans[parent_plan_index]
            parent_row_index = parent_plan.row_index
            parent_physical_index = next(
                owned_range.physical_index
                for owned_range in parent_plan.owned_ranges
                if owned_range.cell is spanner
            )
            parent_row = new_rows_by_index.get(
                parent_row_index,
                table.children[parent_row_index],
            )
            new_parent_children = (
                parent_row.children[:parent_physical_index]
                + (new_spanner,)
                + parent_row.children[parent_physical_index + 1 :]
            )
            new_rows_by_index[parent_row_index] = dc_replace(
                parent_row,
                children=new_parent_children,
            )
        if not reason:
            for insertion in pending_cell_insertions:
                target_plan_index = next(
                    plan_index
                    for plan_index, plan in enumerate(plans)
                    if plan.row is insertion.row
                )
                target_row_index = plans[target_plan_index].row_index
                base_row = new_rows_by_index.get(
                    target_row_index,
                    table.children[target_row_index],
                )
                new_children = (
                    base_row.children[: insertion.insert_index]
                    + (insertion.cell,)
                    + base_row.children[insertion.insert_index :]
                )
                new_rows_by_index[target_row_index] = dc_replace(
                    base_row,
                    children=new_children,
                )
        if reason:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_COLUMN_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not apply the planned table-column insert via CoW rebuild.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=reason,
                    payload_row_count=len(payload_cells_result.cells),
                    payload_rows_consumed=payload_index,
                    adjusted_spans=0,
                    inserted_cells=0,
                    planned_adjusted_spans=adjusted_spans,
                    planned_inserted_cells=inserted_cells,
                    partial_mutation_applied=False,
                    matched_rows=tuple(matched_rows[:5]),
                    family="source_table_elaboration",
                ),
            )
            return False
        new_table_children = tuple(
            new_rows_by_index.get(i, original_row)
            for i, original_row in enumerate(table.children)
        )
        new_table = with_children(table, list(new_table_children))
        self._replace_ancestor_chain(table, new_table)
        _record_table_structure_splice(
            self,
            container=new_table,
            helper="_insert_table_column",
            outcome="table_column_inserted",
            reason_code="source_owned_between_columns_selector",
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_TABLE_COLUMN_INSERT_RULE_ID,
            message=(
                "UK replay inserted a table column after resolving a source-owned "
                "between-columns selector."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                selector=dict(selector),
                payload_row_count=len(payload_cells_result.cells),
                adjusted_spans=adjusted_spans,
                inserted_cells=inserted_cells,
                matched_rows=tuple(matched_rows[:5]),
                family="source_table_elaboration",
            ),
        )
        return True

    def _insert_table_entry_row(
        self: _TableReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        node, _, _ = self._find_node_by_target(target)
        if node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve the table-row insertion containing target.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="target_not_found",
                    family="source_table_elaboration",
                ),
            )
            return False
        row_insert = resolve_uk_table_entry_row_insert_index(node, selector)
        if row_insert.table is None or row_insert.insert_index is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay could not resolve a unique source-owned table row "
                    "for table-row insertion."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=row_insert.reason_code,
                    **row_insert.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        payload_kind = _uk_kind_value(new_node.kind).lower()
        if payload_kind not in {"row", "table"}:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay table-row insertion payload was not a table row.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="payload_not_row",
                    payload_kind=_uk_kind_value(new_node.kind),
                    family="source_table_elaboration",
                ),
            )
            return False
        inserted_rows = [new_node] if payload_kind == "row" else [
            child for child in new_node.children if _uk_kind_value(child.kind).lower() == "row"
        ]
        if not inserted_rows:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                message="UK replay table-row insertion payload had no table rows.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="payload_has_no_rows",
                    payload_kind=_uk_kind_value(new_node.kind),
                    family="source_table_elaboration",
                ),
            )
            return False

        def typed_table_column_count() -> int | None:
            """Consume resolver-owned table width without re-decoding detail."""

            value = row_insert.table_column_count
            if type(value) is int:
                return value
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay rejected a table-row expansion without the "
                    "typed table-column count produced by geometry resolution."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="missing_typed_table_column_count",
                    table_column_count_raw=_uk_selector_raw_witness(
                        row_insert.detail.get("table_column_count")
                    ),
                    family="source_table_elaboration",
                ),
            )
            return None

        source_group_rule_id = str(
            selector.get("source_table_entry_group_column_rule_id") or ""
        ).strip()
        source_group_column_index: int | None = None
        if source_group_rule_id:
            raw_source_group_column_index = selector.get(
                "source_table_entry_group_column_index"
            )
            source_group_column_index = _uk_selector_integer(
                raw_source_group_column_index
            )
            if source_group_column_index is None or source_group_column_index < 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay rejected a table-row insertion whose source-named "
                        "column witness was malformed."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="invalid_source_table_entry_group_column_index",
                        source_table_entry_group_column_index_raw=_uk_selector_raw_witness(
                            raw_source_group_column_index
                        ),
                        family="source_table_elaboration",
                    ),
                )
                return False
        selected_column_insertions: tuple[tuple[int, tuple[int, ...]], ...] = ()
        expanded_selected_rows_by_group: list[tuple[int, tuple[IRNode, ...]]] = []
        if str(selector.get("source_payload_mode") or "") == "each_column_entry_text":
            table_column_count = typed_table_column_count()
            if table_column_count is None:
                return False
            if table_column_count < 1 or len(inserted_rows) != 1 or len(inserted_rows[0].children) != 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay could not expand an each-column table-row "
                        "insertion from a single source-owned cell."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="each_column_payload_not_single_cell",
                        table_column_count=table_column_count,
                        payload_row_count=len(inserted_rows),
                        payload_cell_count=len(inserted_rows[0].children) if inserted_rows else 0,
                        family="source_table_elaboration",
                    ),
                )
                return False
            source_cell = inserted_rows[0].children[0]
            if str(selector.get("selector_mode") or "") == "each_column_entry":
                # The source says "in each column", so each column owns its
                # own exact anchor.  The anchors can be on different physical
                # rows because each UK table column is an ordered list.  The
                # resolver has already proved one plan per column; replay only
                # materializes those authorized plans and leaves all other
                # cells blank.
                selected_plans = row_insert.selected_column_plans
                expected_columns = tuple(range(1, table_column_count + 1))
                if tuple(plan.column_index for plan in selected_plans) != expected_columns:
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                        message=(
                            "UK replay each-column table-row insertion had no "
                            "complete independent source-anchor plan."
                        ),
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            selector=dict(selector),
                            reason_code="each_column_anchor_plans_scope_mismatch",
                            selected_column_indices=expected_columns,
                            planned_column_indices=tuple(
                                plan.column_index for plan in selected_plans
                            ),
                            family="source_table_elaboration",
                        ),
                    )
                    return False
                grouped_insertions: dict[int, tuple[int, ...]] = {}
                for plan in selected_plans:
                    grouped_insertions[plan.insert_index] = tuple(
                        sorted(
                            {
                                *grouped_insertions.get(plan.insert_index, ()),
                                plan.column_index,
                            }
                        )
                    )
                selected_column_insertions = tuple(
                    sorted(grouped_insertions.items())
                )
                for insert_index, group_columns in selected_column_insertions:
                    cells: list[IRNode] = []
                    for column_index in range(1, table_column_count + 1):
                        if column_index in group_columns:
                            cells.append(
                                dc_replace(
                                    source_cell,
                                    attrs={
                                        **dict(source_cell.attrs),
                                        "column_index": str(column_index),
                                        "column_scope": "each_column",
                                        "independent_anchor_row": str(insert_index),
                                    },
                                )
                            )
                        else:
                            cells.append(
                                IRNode(
                                    kind=IRNodeKind.CELL,
                                    label=None,
                                    text="",
                                    attrs={
                                        "source_rule_id": (
                                            "uk_table_each_column_entry_insert_blank_cell"
                                        ),
                                        "column_index": str(column_index),
                                        "column_scope": "each_column",
                                        "independent_anchor_row": str(insert_index),
                                    },
                                )
                            )
                    expanded_selected_rows_by_group.append(
                        (
                            insert_index,
                            (
                                IRNode(
                                    kind=inserted_rows[0].kind,
                                    label=inserted_rows[0].label,
                                    text=inserted_rows[0].text,
                                    attrs={
                                        **dict(inserted_rows[0].attrs),
                                        "expanded_column_count": str(table_column_count),
                                        "target_column_scope": "each_column",
                                        "target_column_indices": ",".join(
                                            str(index) for index in group_columns
                                        ),
                                        "independent_anchor_row": str(insert_index),
                                    },
                                    children=tuple(cells),
                                ),
                            ),
                        )
                    )
                inserted_rows = [
                    row
                    for _insert_index, group_rows in expanded_selected_rows_by_group
                    for row in group_rows
                ]
            else:
                expanded_cells: list[IRNode] = []
                for column_index in range(1, table_column_count + 1):
                    # Sub-PR C+D: IRNode is immutable; clone via ``dc_replace``
                    # so each expanded cell is a fresh IRNode with its own attrs.
                    cell = dc_replace(
                        source_cell,
                        attrs={**dict(source_cell.attrs), "column_index": str(column_index)},
                    )
                    expanded_cells.append(cell)
                inserted_rows = [
                    IRNode(
                        kind=inserted_rows[0].kind,
                        label=inserted_rows[0].label,
                        text=inserted_rows[0].text,
                        attrs={**dict(inserted_rows[0].attrs), "expanded_column_count": str(table_column_count)},
                        children=tuple(expanded_cells),
                    )
                ]
        elif (
            str(selector.get("source_payload_mode") or "")
            == "selected_columns_entry_list_rows"
        ):
            selected_columns = _selected_table_column_indices(selector)
            table_column_count = typed_table_column_count()
            if table_column_count is None:
                return False
            max_selected_column = max(selected_columns, default=0)
            if (
                not selected_columns
                or table_column_count < max_selected_column
                or not inserted_rows
                or any(
                    len(row.children) < max_selected_column
                    or any(
                        _uk_kind_value(child.kind).lower()
                        not in {"cell", "header_cell"}
                        for child in row.children
                    )
                    for row in inserted_rows
                )
            ):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay could not expand an explicitly selected-column "
                        "table-row insertion from its source-owned cells."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="selected_columns_payload_shape_invalid",
                        selected_column_indices=selected_columns,
                        table_column_count=table_column_count,
                        payload_row_count=len(inserted_rows),
                        payload_cell_counts=tuple(len(row.children) for row in inserted_rows),
                        family="source_table_elaboration",
                    ),
                )
                return False
            selected_plans = row_insert.selected_column_plans
            if not selected_plans:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay selected-column table-row insertion had no "
                        "independent source anchor plans."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="selected_columns_anchor_plans_missing",
                        selected_column_indices=selected_columns,
                        family="source_table_elaboration",
                    ),
                )
                return False
            if tuple(plan.column_index for plan in selected_plans) != selected_columns:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_INSERT_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay selected-column table-row insertion plans did "
                        "not preserve the source-owned column scope."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="selected_columns_anchor_plans_scope_mismatch",
                        selected_column_indices=selected_columns,
                        planned_column_indices=tuple(
                            plan.column_index for plan in selected_plans
                        ),
                        family="source_table_elaboration",
                    ),
                )
                return False
            # Collapse equal insertion positions deterministically when both
            # selected columns share an anchor row.
            grouped_insertions: dict[int, tuple[int, ...]] = {}
            for plan in selected_plans:
                grouped_insertions[plan.insert_index] = tuple(
                    sorted(
                        {
                            *grouped_insertions.get(plan.insert_index, ()),
                            plan.column_index,
                        }
                    )
                )
            selected_column_insertions = tuple(
                sorted(grouped_insertions.items())
            )
            for insert_index, group_columns in selected_column_insertions:
                group_rows: list[IRNode] = []
                for source_row in inserted_rows:
                    source_cells = tuple(source_row.children)
                    cells: list[IRNode] = []
                    for column_index in range(1, table_column_count + 1):
                        if column_index in group_columns:
                            source_cell = source_cells[column_index - 1]
                            cells.append(
                                dc_replace(
                                    source_cell,
                                    attrs={
                                        **dict(source_cell.attrs),
                                        "column_index": str(column_index),
                                        "column_scope": "selected_columns",
                                    },
                                )
                            )
                        else:
                            cells.append(
                                IRNode(
                                    kind=IRNodeKind.CELL,
                                    label=None,
                                    text="",
                                    attrs={
                                        "source_rule_id": "uk_table_selected_columns_entry_insert_cell",
                                        "column_index": str(column_index),
                                        "column_scope": "selected_columns",
                                    },
                                )
                            )
                    group_rows.append(
                        IRNode(
                            kind=source_row.kind,
                            label=source_row.label,
                            text=source_row.text,
                            attrs={
                                **dict(source_row.attrs),
                                "expanded_column_count": str(table_column_count),
                                "target_column_scope": "selected_columns",
                                "target_column_indices": ",".join(
                                    str(index) for index in group_columns
                                ),
                                "selected_anchor_row": str(insert_index),
                            },
                            children=tuple(cells),
                        )
                    )
                expanded_selected_rows_by_group.append((insert_index, tuple(group_rows)))
            inserted_rows = [
                row
                for _insert_index, group_rows in expanded_selected_rows_by_group
                for row in group_rows
            ]
        # ``IRNode`` is copy-on-write: keep the sanitized clones in the
        # authorized payload rather than discarding the helper's return value.
        inserted_rows = [strip_uk_identity_attrs_recursive(row) for row in inserted_rows]
        physical_table_path = self._cached_node_tree_path(row_insert.table)
        children = list(row_insert.table.children)
        if selected_column_insertions:
            offset = 0
            grouped_rows = {
                insert_index: group_rows
                for (insert_index, _group_columns), (_same_index, group_rows) in zip(
                    selected_column_insertions,
                    expanded_selected_rows_by_group,
                    strict=True,
                )
            }
            for insert_index, _group_columns in selected_column_insertions:
                rows_for_group = grouped_rows[insert_index]
                position = min(len(children), insert_index + offset)
                children[position:position] = list(rows_for_group)
                offset += len(rows_for_group)
        else:
            children[row_insert.insert_index:row_insert.insert_index] = inserted_rows
        # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW rebuild of the table + thread
        # up to the statute root. No in-place mutation of ``row_insert.table.children``.
        new_table = with_children(row_insert.table, children)
        self._replace_ancestor_chain(row_insert.table, new_table)
        if physical_table_path is not None:
            self._declare_uk_recovery_path(
                physical_table_path,
                rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
                address=target,
            )
        _record_table_structure_splice(
            self,
            container=new_table,
            helper="_insert_table_entry_row",
            outcome="table_rows_inserted",
            reason_code="source_owned_table_entry_selector",
        )
        source_anchor_match_mode = str(
            row_insert.detail.get("source_anchor_match_mode") or ""
        ).strip()
        if source_anchor_match_mode:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=UK_TABLE_ENTRY_ROW_PREFIX_ANCHOR_RULE_ID,
                message=(
                    "UK replay preferred one source-owned table-entry cell whose "
                    "surface began with the explicit anchor at a legal delimiter; "
                    "duplicate preferred anchors would remain blocked."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    selector=dict(selector),
                    source_anchor_match_mode=source_anchor_match_mode,
                    insert_index=row_insert.insert_index,
                    family="source_table_elaboration",
                ),
            )
        source_alias_rule_id = str(
            selector.get("source_table_alias_rule_id") or ""
        ).strip()
        if source_alias_rule_id:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=source_alias_rule_id,
                message=(
                    "UK replay resolved a table-row anchor through a source-owned "
                    "citation normalization; the normalized anchor remained exact "
                    "and unique in the replay table."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    selector=dict(selector),
                    source_table_alias_kinds=tuple(
                        selector.get("source_table_alias_kinds") or ()
                    ),
                    source_relating_text=str(
                        selector.get("source_relating_text") or ""
                    ),
                    source_table_alias_normalized_text=str(
                        selector.get("source_table_alias_normalized_text") or ""
                    ),
                    source_table_alias_match_mode=str(
                        selector.get("source_table_alias_match_mode") or ""
                    ),
                    source_table_alias_match_stem=str(
                        selector.get("source_table_alias_match_stem") or ""
                    ),
                    source_table_alias_match_context=str(
                        selector.get("source_table_alias_match_context") or ""
                    ),
                    family="source_table_elaboration",
                ),
            )
        source_live_recovery_rule_id = str(
            selector.get("source_live_column_recovery_rule_id") or ""
        ).strip()
        if source_live_recovery_rule_id:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_REPLAY_RULE_ID,
                message=(
                    "UK replay used the source-owned live-column preimage "
                    "correspondence; destination columns remained the explicit "
                    "source columns and every mapped anchor was unique."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    selector=dict(selector),
                    source_live_column_recovery_rule_id=source_live_recovery_rule_id,
                    selected_column_live_anchor_indices=tuple(
                        selector.get("selected_column_live_anchor_indices") or ()
                    ),
                    family="source_table_elaboration",
                ),
            )
        if source_group_rule_id:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_REPLAY_RULE_ID,
                message=(
                    "UK replay resolved an entry-group payload through the exact "
                    "source-named table column and inserted its whole row payload."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    selector=dict(selector),
                    source_table_entry_group_column_index=source_group_column_index,
                    source_selector_mode=str(
                        selector.get("source_selector_mode") or ""
                    ),
                    insert_index=row_insert.insert_index,
                    family="source_table_elaboration",
                ),
            )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            message=(
                "UK replay inserted a table row after resolving an explicit "
                "table-entry selector."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                selector=dict(selector),
                insert_index=row_insert.insert_index,
                inserted_row_count=len(inserted_rows),
                **row_insert.detail,
                family="source_table_elaboration",
            ),
        )
        return True

    def _replace_table_entry_rows(
        self: _TableReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        node, _, _ = self._find_node_by_target(target)
        if node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID,
                message="UK replay could not resolve the table-row replacement containing target.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="target_not_found",
                    family="source_table_elaboration",
                ),
            )
            return False
        row_span = resolve_uk_table_entry_row_replace_span(node, selector)
        if row_span.table is None or row_span.start_index is None or row_span.end_index is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay could not resolve a unique source-owned table-row "
                    "span for table-entry replacement."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code=row_span.reason_code,
                    **row_span.detail,
                    family="source_table_elaboration",
                ),
            )
            return False
        payload_kind = _uk_kind_value(new_node.kind).lower()
        replacement_rows = [new_node] if payload_kind == "row" else [
            child for child in new_node.children if _uk_kind_value(child.kind).lower() == "row"
        ]
        if payload_kind not in {"row", "table"} or not replacement_rows:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID,
                message="UK replay table-row replacement payload had no table rows.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="payload_has_no_rows",
                    payload_kind=_uk_kind_value(new_node.kind),
                    family="source_table_elaboration",
                ),
            )
            return False
        if str(selector.get("selector_mode") or "") == "relating_entry_column":
            source_column_index = row_span.source_column_index
            if source_column_index is None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay could not carry the authorized source table "
                        "column through the row-replacement resolver."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code="missing_typed_source_column",
                        column_index_raw=_uk_selector_raw_witness(
                            selector.get("column_index")
                        ),
                        family="source_table_elaboration",
                    ),
                )
                return False
            column_result = _source_column_row_replacement_rows(
                table=row_span.table,
                start_index=row_span.start_index,
                end_index=row_span.end_index,
                replacement_rows=replacement_rows,
                column_index=source_column_index,
            )
            if column_result.reason_code or not column_result.rows:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_TABLE_ENTRY_ROW_REPLACE_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay could not preserve non-target table columns "
                        "for a source-owned column row replacement."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(selector),
                        reason_code=column_result.reason_code or "source_column_payload_invalid",
                        **column_result.detail,
                        family="source_table_elaboration",
                    ),
                )
                return False
            children = list(row_span.table.children)
            children[row_span.start_index : row_span.end_index] = list(
                column_result.rows
            )
            new_table = with_children(row_span.table, children)
            self._replace_ancestor_chain(row_span.table, new_table)
            _record_table_structure_splice(
                self,
                container=new_table,
                helper="_replace_table_entry_rows",
                outcome="source_column_table_rows_replaced",
                reason_code="source_owned_table_entry_column_row_replace",
            )
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
                message=(
                    "UK replay replaced only the source-named table column and "
                    "preserved every non-target cell across the expanded rows."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    selector=dict(selector),
                    replaced_row_count=row_span.end_index - row_span.start_index,
                    **column_result.detail,
                    family="source_table_elaboration",
                ),
            )
            return True
        replacement_rows = [
            strip_uk_identity_attrs_recursive(row) for row in replacement_rows
        ]
        children = list(row_span.table.children)
        replaced_row_count = row_span.end_index - row_span.start_index
        children[row_span.start_index:row_span.end_index] = replacement_rows
        # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW rebuild of the table + thread
        # up to the statute root. No in-place mutation of ``row_span.table.children``.
        new_table = with_children(row_span.table, children)
        self._replace_ancestor_chain(row_span.table, new_table)
        _record_table_structure_splice(
            self,
            container=new_table,
            helper="_replace_table_entry_rows",
            outcome="table_rows_replaced",
            reason_code="source_owned_table_entry_selector",
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
            message=(
                "UK replay replaced table rows after resolving explicit "
                "table-entry relating selectors."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                selector=dict(selector),
                replaced_row_count=replaced_row_count,
                replacement_row_count=len(replacement_rows),
                **row_span.detail,
                family="source_table_elaboration",
            ),
        )
        return True

    def _apply_source_carried_table_cell_paragraph_substitution(
        self: _TableReplaySelf,
        cell: IRNode,
        match_text: str,
        replacement: str,
    ) -> _TableCellParagraphSubstitutionResult:
        match = _TABLE_CELL_PARAGRAPH_SENTINEL_RE.match(match_text)
        if match is None:
            return _TableCellParagraphSubstitutionResult(
                cell,
                False,
                "not_source_carried_table_cell_selector",
                {},
            )
        text = cell.text or ""
        paragraph_label = _clean_num(match.group("paragraph"))
        subparagraph_label = _clean_num(match.group("subparagraph") or "")
        try:
            paragraph_index = int(paragraph_label) - 1
        except ValueError:
            return _TableCellParagraphSubstitutionResult(
                cell,
                False,
                "invalid_paragraph_label",
                {"source_paragraph_label": paragraph_label},
            )
        parts = _TABLE_CELL_PARAGRAPH_SPLIT_RE.split(text)
        paragraph_slots = [index for index in range(0, len(parts), 2)]
        if paragraph_index < 0 or paragraph_index >= len(paragraph_slots):
            return _TableCellParagraphSubstitutionResult(
                cell,
                False,
                "paragraph_not_found",
                {
                    "source_paragraph_label": paragraph_label,
                    "paragraph_count": len(paragraph_slots),
                },
            )
        slot = paragraph_slots[paragraph_index]
        old_paragraph = parts[slot]
        if not subparagraph_label:
            parts[slot] = replacement
            old_fragment = old_paragraph
        else:
            if len(subparagraph_label) != 1 or not subparagraph_label.isalpha():
                return _TableCellParagraphSubstitutionResult(
                    cell,
                    False,
                    "unsupported_subparagraph_label",
                    {
                        "source_paragraph_label": paragraph_label,
                        "source_subparagraph_label": subparagraph_label,
                    },
                )
            sub_index = ord(subparagraph_label.lower()) - ord("a")
            if sub_index < 0:
                return _TableCellParagraphSubstitutionResult(
                    cell,
                    False,
                    "invalid_subparagraph_label",
                    {
                        "source_paragraph_label": paragraph_label,
                        "source_subparagraph_label": subparagraph_label,
                    },
                )
            if sub_index == 0:
                sub_match = _TABLE_CELL_FIRST_SUBPARAGRAPH_RE.search(old_paragraph)
                if sub_match is None:
                    return _TableCellParagraphSubstitutionResult(
                        cell,
                        False,
                        "subparagraph_not_found",
                        {
                            "source_paragraph_label": paragraph_label,
                            "source_subparagraph_label": subparagraph_label,
                        },
                    )
                old_fragment = sub_match.group("old")
                parts[slot] = (
                    old_paragraph[: sub_match.start("old")]
                    + replacement
                    + old_paragraph[sub_match.end("old") :]
                )
            else:
                subparts = _TABLE_CELL_SUBPARAGRAPH_SPLIT_RE.split(old_paragraph)
                sub_slots = [index for index in range(2, len(subparts), 2)]
                if sub_index - 1 < 0 or sub_index - 1 >= len(sub_slots):
                    return _TableCellParagraphSubstitutionResult(
                        cell,
                        False,
                        "subparagraph_not_found",
                        {
                            "source_paragraph_label": paragraph_label,
                            "source_subparagraph_label": subparagraph_label,
                            "subparagraph_count": len(sub_slots) + 1,
                        },
                    )
                sub_slot = sub_slots[sub_index - 1]
                old_fragment = subparts[sub_slot]
                subparts[sub_slot] = replacement
                parts[slot] = "".join(subparts)
        new_text = "".join(parts)
        if new_text == text:
            return _TableCellParagraphSubstitutionResult(
                cell,
                False,
                "replacement_noop",
                {
                    "source_paragraph_label": paragraph_label,
                    "source_subparagraph_label": subparagraph_label,
                },
            )
        old_cell = cell
        cell = dc_replace(cell, text=new_text)
        self._replace_node_in_statute(old_cell, cell)
        return _TableCellParagraphSubstitutionResult(
            cell,
            True,
            "",
            {
                "source_paragraph_label": paragraph_label,
                "source_subparagraph_label": subparagraph_label,
                "old_fragment": " ".join(old_fragment.split())[:240],
                "replacement_fragment": " ".join(replacement.split())[:240],
            },
        )
