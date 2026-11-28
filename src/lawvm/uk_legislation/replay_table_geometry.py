"""UK replay table geometry helpers."""
from dataclasses import dataclass, replace as dc_replace
from functools import lru_cache
import re
from lawvm.core.regex_safety import compile_classifier_regex
from typing import Any, NamedTuple

from lawvm.core.ir import IRNode
from lawvm.core.mutation_boundary import TreePath
from lawvm.uk_legislation.addressing import _uk_kind_value
from lawvm.uk_legislation.replay_text import _compact_normalized_text
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_PARENT_RULE_ID,
    UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID,
    UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID,
)
from lawvm.uk_legislation.uk_grafter import _clean_num

UK_REPLAY_TABLE_CELL_STATUTORY_ALIAS_PREIMAGE_RULE_ID = (
    "uk_replay_table_cell_statutory_alias_preimage_resolved"
)
UK_TABLE_ENTRY_ROW_SOURCE_ALIAS_RULE_ID = (
    "uk_replay_table_entry_row_source_alias_resolved"
)
UK_TABLE_CELL_SOURCE_ALIAS_RULE_ID = (
    "uk_replay_table_cell_statutory_alias_preimage_resolved"
)
UK_TABLE_ENTRY_ROW_PREFIX_ANCHOR_RULE_ID = (
    "uk_replay_table_entry_row_anchor_prefix_exact_resolved"
)
UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_REPLAY_RULE_ID = (
    "uk_replay_table_entry_group_source_column_resolved"
)
UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_REPLAY_RULE_ID = (
    "uk_replay_table_source_live_column_recovery"
)
UK_REPLAY_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID = (
    "uk_replay_table_relating_anchor_exact_patch_preimage_resolved"
)

_UNSIGNED_INT_RE = compile_classifier_regex(r"[0-9]+", classifier_id="uk_legislation.replay_table_geometry.unsigned_int_re", enable_prefilter=True)


@dataclass(frozen=True, slots=True)
class UKTableGeometryIssue:
    """One malformed source-owned table geometry attribute.

    The issue is an evidence carrier, not a geometry repair.  Replay must not
    let an invalid source value acquire the unit-span defaults used by the
    historical helper, so the offending cell path and bounded raw value stay
    available to the blocking adjudication.
    """

    path: TreePath
    attribute: str
    raw_value: str
    reason_code: str = "malformed_table_geometry_attribute"


_TABLE_GEOMETRY_ATTRIBUTES = ("rowspan", "morerows", "colspan")


def _table_geometry_attribute_issue(
    *,
    path: TreePath,
    attribute: str,
    raw_value: object,
) -> UKTableGeometryIssue | None:
    """Validate one explicit table geometry attribute without coercion."""

    if type(raw_value) is str:
        value = raw_value.strip()
        if _UNSIGNED_INT_RE.fullmatch(value) is not None:
            if attribute == "morerows" or value.lstrip("0"):
                return None
    return UKTableGeometryIssue(
        path=path,
        attribute=attribute,
        raw_value=("<null>" if raw_value is None else str(raw_value)[:120]),
    )


def uk_table_geometry_issues(node: IRNode) -> tuple[UKTableGeometryIssue, ...]:
    """Return explicit malformed cell-span attributes in an IR subtree.

    Missing attributes retain the publisher's established defaults.  An
    attribute that is present but empty, boolean, fractional, negative, or
    otherwise non-numeric is a source-pathology witness and is never silently
    normalized here.  The caller decides whether the operation's typed table
    lane must block on the issue.
    """

    issues: list[UKTableGeometryIssue] = []

    def walk(current: IRNode, parent_path: TreePath) -> None:
        path = (*parent_path, (_uk_kind_value(current.kind), str(current.label or "")))
        if _uk_kind_value(current.kind).lower() in {"cell", "header_cell"}:
            for attribute in _TABLE_GEOMETRY_ATTRIBUTES:
                if attribute not in current.attrs:
                    continue
                issue = _table_geometry_attribute_issue(
                    path=path,
                    attribute=attribute,
                    raw_value=current.attrs[attribute],
                )
                if issue is not None:
                    issues.append(issue)
        for child in current.children:
            walk(child, path)

    walk(node, ())
    return tuple(issues)


def _uk_selector_integer(raw: object) -> int | None:
    """Decode a table selector integer without Python's coercive defaults.

    Selector values cross the JSON/provenance boundary.  ``bool`` is an
    ``int`` subclass, and ``int(1.5)`` silently truncates, so neither may
    acquire table geometry authority.  Legacy JSON carriers may still use
    digit strings, which remain accepted for compatibility.
    """

    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if not isinstance(raw, str):
        return None
    normalized = raw.strip()
    if not normalized or _UNSIGNED_INT_RE.fullmatch(normalized) is None:
        return None
    try:
        return int(normalized)
    except ValueError:
        return None


def _uk_selector_raw_witness(raw: object) -> str:
    """Return a bounded raw selector witness for an invalid field."""

    return "<missing>" if raw is None else str(raw)[:120]


@dataclass(frozen=True, slots=True)
class UKTableOwnedColumnRange:
    start_col: int
    end_col: int
    cell: IRNode
    physical_index: int


@dataclass(frozen=True, slots=True)
class UKTableColumnInsertPlan:
    row_index: int
    row: IRNode
    row_cells: dict[int, IRNode]
    owned_ranges: list[UKTableOwnedColumnRange]


@dataclass(frozen=True, slots=True)
class UKTableCellMatches:
    cells: list[IRNode]
    row_previews: list[str]


@dataclass(frozen=True, slots=True)
class UKTableColumnPayloadCells:
    cells: list[IRNode]
    reason_code: str
    detail: dict[str, object]


@dataclass(frozen=True, slots=True)
class UKTableRowInsertResolution:
    table: IRNode | None
    insert_index: int | None
    reason_code: str
    detail: dict[str, Any]
    selected_column_plans: tuple["UKTableSelectedColumnInsertPlan", ...] = ()
    # The expanded table width is a resolver-owned semantic carrier.  Replay
    # must consume this typed value for the source payload expansion lanes;
    # re-decoding ``detail["table_column_count"]`` after authorization would
    # reopen a dynamic dict boundary and allow a malformed direct caller to
    # choose a different expansion scope.
    table_column_count: int | None = None


@dataclass(frozen=True, slots=True)
class UKTableSelectedColumnInsertPlan:
    """One independently resolved anchor for a selected-column row insert."""

    column_index: int
    insert_index: int
    row_preview: str
    anchor_match_rank: int = 0
    anchor_match_mode: str = ""


@dataclass(frozen=True, slots=True)
class UKTableRowReplaceSpanResolution:
    table: IRNode | None
    start_index: int | None
    end_index: int | None
    reason_code: str
    detail: dict[str, Any]
    # ``relating_entry_column`` carries the source-owned column through the
    # resolver waist.  Replay must consume this typed result rather than
    # decoding the raw selector a second time after the span is authorized.
    source_column_index: int | None = None


@dataclass(frozen=True, slots=True)
class UKTableSelectorTables:
    tables: list[IRNode]
    detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class UKTableCellResolution:
    cell: IRNode | None
    reason_code: str
    detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class UKTableCellsResolution:
    cells: list[IRNode]
    reason_code: str
    detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _UKTableAnchorRowMatch:
    insert_index: int
    row_preview: str


@dataclass(frozen=True, slots=True)
class _UKTableAnchorTableMatch:
    table: IRNode
    matches: tuple[_UKTableAnchorRowMatch, ...]
    anchor_match_rank: int = 0
    anchor_match_mode: str = ""


@dataclass(frozen=True, slots=True)
class _UKTableEntryCellMatch:
    cell: IRNode
    row_preview: str


@dataclass(frozen=True, slots=True)
class _UKTableInsertRowMatch:
    insert_index: int
    row_preview: str
    anchor_match_rank: int = 0
    anchor_match_mode: str = ""


@dataclass(frozen=True, slots=True)
class _UKTablePhysicalRowMatch:
    row_index: int
    row_preview: str


@dataclass(frozen=True, slots=True)
class _UKTableRelatingAnchorMatches:
    anchor: str
    matches: list[_UKTablePhysicalRowMatch]


@dataclass(frozen=True, slots=True)
class _UKDescendantTableMatch:
    table: IRNode
    path: tuple[str, ...]


type ExpandedTableRows = list[dict[int, IRNode]]


def _selected_table_column_indices(selector: dict[str, Any]) -> tuple[int, ...]:
    """Decode the source-owned explicit column scope carried by a selector."""
    raw = selector.get("column_indices")
    if isinstance(raw, str):
        values: tuple[object, ...] = tuple(
            part.strip() for part in raw.split(",") if part.strip()
        )
    elif isinstance(raw, (list, tuple)):
        values = tuple(raw)
    else:
        return ()
    parsed: list[int] = []
    for value in values:
        parsed_value = _uk_selector_integer(value)
        if parsed_value is None:
            return ()
        parsed.append(parsed_value)
    result = tuple(parsed)
    if not result or any(index < 1 for index in result):
        return ()
    if result != tuple(sorted(set(result))):
        return ()
    return result


def _selected_column_anchor_texts(
    selector: dict[str, Any],
    *,
    field_name: str,
) -> tuple[tuple[int, str], ...]:
    """Decode a source-owned explicit column→anchor carrier.

    The carrier is serialized through the operation provenance JSON, so the
    replay seam accepts the JSON list shape as well as the in-memory tuple
    shape.  Any malformed, duplicated, or empty pair is rejected rather than
    silently falling back to the legacy one-anchor selector.
    """
    raw = selector.get(field_name)
    if not isinstance(raw, (list, tuple)):
        return ()
    parsed: list[tuple[int, str]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return ()
        column_index = _uk_selector_integer(item[0])
        if column_index is None:
            return ()
        anchor = " ".join(str(item[1] or "").split()).strip(" ,;.")
        if column_index < 1 or not anchor:
            return ()
        parsed.append((column_index, anchor))
    result = tuple(parsed)
    if not result or tuple(index for index, _anchor in result) != tuple(
        sorted({index for index, _anchor in result})
    ):
        return ()
    return result


def _selected_column_live_anchor_indices(
    selector: dict[str, Any],
) -> tuple[tuple[int, int], ...]:
    """Decode a typed source-column → live-column anchor correspondence."""

    raw = selector.get("selected_column_live_anchor_indices")
    if not isinstance(raw, (list, tuple)):
        return ()
    parsed: list[tuple[int, int]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return ()
        source_column = _uk_selector_integer(item[0])
        live_column = _uk_selector_integer(item[1])
        if source_column is None or live_column is None:
            return ()
        if source_column < 1 or live_column < 1:
            return ()
        parsed.append((source_column, live_column))
    result = tuple(parsed)
    if tuple(source for source, _live in result) != tuple(
        sorted({source for source, _live in result})
    ):
        return ()
    return result


def _selected_column_anchor_plans(
    table: IRNode,
    *,
    selector: dict[str, Any],
    relating_norm: str,
    direction: str,
    selected_columns: tuple[int, ...] | None = None,
) -> tuple[
    tuple[UKTableSelectedColumnInsertPlan, ...],
    str,
    dict[str, Any],
]:
    """Resolve one source-owned anchor independently in every selected column.

    UK table columns are ordered lists, not a shared row-wise record.  A source
    phrase such as ``in the first and second columns, after the entry`` can
    therefore name two anchors that occupy different physical rows.  Resolve
    each named column separately, then let replay combine equal insertion
    positions or insert one blank-carried row per distinct position.  Failure
    in any column is all-or-nothing.
    """
    selected_columns = (
        _selected_table_column_indices(selector)
        if selected_columns is None
        else selected_columns
    )
    expanded_rows = expanded_uk_table_rows_with_physical_index(table)
    explicit_anchor_texts = _selected_column_anchor_texts(
        selector,
        field_name="selected_column_anchor_match_texts",
    )
    explicit_source_anchor_texts = _selected_column_anchor_texts(
        selector,
        field_name="selected_column_anchor_texts",
    )
    live_anchor_indices = _selected_column_live_anchor_indices(selector)
    recovery_rule_id = str(
        selector.get("source_live_column_recovery_rule_id") or ""
    ).strip()
    if selector.get("source_live_column_recovery_invalid") or (
        recovery_rule_id
        and (
            recovery_rule_id != UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
            or not live_anchor_indices
        )
    ):
        return (
            (),
            "invalid_selector",
            {
                "selected_column_indices": selected_columns,
                "source_live_column_recovery_rule_id": recovery_rule_id,
                "selected_column_live_anchor_indices": live_anchor_indices,
            },
        )
    if recovery_rule_id and tuple(
        source for source, _live in live_anchor_indices
    ) != selected_columns:
        return (
            (),
            "invalid_selector",
            {
                "selected_column_indices": selected_columns,
                "source_live_column_recovery_rule_id": recovery_rule_id,
                "selected_column_live_anchor_indices": live_anchor_indices,
            },
        )
    live_column_by_source = dict(live_anchor_indices)
    if "selected_column_anchor_match_texts" in selector and (
        not explicit_anchor_texts
        or tuple(index for index, _anchor in explicit_anchor_texts) != selected_columns
    ):
        return (
            (),
            "invalid_selector",
            {
                "selected_column_indices": selected_columns,
                "selected_column_anchor_match_texts": explicit_anchor_texts,
            },
        )
    if "selected_column_anchor_texts" in selector and (
        not explicit_source_anchor_texts
        or tuple(index for index, _anchor in explicit_source_anchor_texts) != selected_columns
    ):
        return (
            (),
            "invalid_selector",
            {
                "selected_column_indices": selected_columns,
                "selected_column_anchor_texts": explicit_source_anchor_texts,
            },
        )
    anchor_by_column = dict(explicit_anchor_texts)
    source_anchor_by_column = dict(explicit_source_anchor_texts)
    row_previews = {
        row_index: " | ".join(
            str(row_cells[col].text or "")
            for col in sorted(row_cells)
            if str(row_cells[col].text or "")
        )[:240]
        for row_index, row_cells in expanded_rows
    }
    plans: list[UKTableSelectedColumnInsertPlan] = []
    per_column: list[dict[str, Any]] = []
    for column_index in selected_columns:
        column_relating_norm = anchor_by_column.get(column_index, relating_norm)
        live_column_index = live_column_by_source.get(column_index, column_index)
        matches: list[tuple[int, IRNode, int, str]] = []
        seen_cells: set[int] = set()
        for row_index, row_cells in expanded_rows:
            cell = row_cells.get(live_column_index)
            if cell is None or id(cell) in seen_cells:
                continue
            if explicit_anchor_texts:
                # A qualified source citation (``section 42 of ...``) is
                # carried as a typed citation stem (``section 42``).  Match
                # only at legal delimiters; this prevents section 42A from
                # being accepted as section 42 and keeps the source witness
                # distinct from live-table text.
                anchor_matches = _uk_table_cell_citation_prefix_matches(
                    str(cell.text or ""), column_relating_norm
                )
            else:
                anchor_matches = _uk_table_row_anchor_matches(
                    cell.text or "", column_relating_norm, selector
                )
            if not anchor_matches:
                continue
            seen_cells.add(id(cell))
            anchor_rank, anchor_mode = _uk_table_source_owned_anchor_rank(
                cell.text or "", selector
            )
            matches.append((row_index, cell, anchor_rank, anchor_mode))
        per_column.append(
            {
                "column_index": column_index,
                **(
                    {"live_column_index": live_column_index}
                    if recovery_rule_id
                    else {}
                ),
                "matching_entry_count": len(matches),
                "matching_rows": tuple(
                    row_previews[item[0]] for item in matches
                ),
                **(
                    {
                        "source_anchor_text": source_anchor_by_column.get(
                            column_index, ""
                        ),
                        "anchor_match_text": column_relating_norm,
                        **(
                            {"live_column_index": live_column_index}
                            if recovery_rule_id
                            else {}
                        ),
                    }
                    if explicit_anchor_texts
                    else {}
                ),
            }
        )
        if not matches:
            return (
                (),
                "entry_not_found",
                {
                    "selected_column_indices": selected_columns,
                    **(
                        {
                            "source_live_column_recovery_rule_id": recovery_rule_id,
                            "selected_column_live_anchor_indices": live_anchor_indices,
                        }
                        if recovery_rule_id
                        else {}
                    ),
                    "selected_column_anchor_matches": tuple(per_column),
                },
            )
        if len(matches) > 1:
            return (
                (),
                "entry_not_unique",
                {
                    "selected_column_indices": selected_columns,
                    **(
                        {
                            "source_live_column_recovery_rule_id": recovery_rule_id,
                            "selected_column_live_anchor_indices": live_anchor_indices,
                        }
                        if recovery_rule_id
                        else {}
                    ),
                    "selected_column_anchor_matches": tuple(per_column),
                },
            )
        row_index, cell, anchor_rank, anchor_mode = matches[0]
        plans.append(
            UKTableSelectedColumnInsertPlan(
                column_index=column_index,
                insert_index=row_index if direction == "before" else row_index + 1,
                row_preview=row_previews.get(row_index, str(cell.text or "")[:240]),
                anchor_match_rank=anchor_rank,
                anchor_match_mode=anchor_mode,
            )
        )
    return (
        tuple(plans),
        "",
        {
            "selected_column_indices": selected_columns,
            **(
                {
                    "source_live_column_recovery_rule_id": recovery_rule_id,
                    "selected_column_live_anchor_indices": live_anchor_indices,
                }
                if recovery_rule_id
                else {}
            ),
            "selected_column_anchor_matches": tuple(per_column),
        },
    )


@lru_cache(maxsize=4)
def _uk_table_deictic_that_pattern(token: str) -> re.Pattern[str]:
    """Compile the source-local ``that Act``/``that Schedule`` matcher once per token."""
    return compile_classifier_regex(
        rf"\bthat\s+{token}\b",
        flags=re.I,
        classifier_id="uk_legislation.replay_table_geometry.uk_table_deictic_that_pattern",
        enable_prefilter=False,
    )


@lru_cache(maxsize=128)
def _uk_table_citation_prefix_pattern(stem: str) -> re.Pattern[str]:
    """Compile one bounded citation-prefix matcher per typed source stem."""
    return compile_classifier_regex(
        rf"(?<![A-Za-z0-9]){re.escape(stem)}(?=$|[\s().,;:])",
        flags=re.I,
        classifier_id="uk_legislation.replay_table_geometry.uk_table_citation_prefix_pattern",
        enable_prefilter=False,
    )


def _uk_table_cell_citation_prefix_matches(
    cell_text: str,
    stem: str,
    required_context: str = "",
) -> bool:
    """Match a typed citation stem only at a legal citation delimiter."""
    surface = " ".join(str(cell_text or "").split())
    if not surface or stem.casefold() not in surface.casefold():
        return False
    if required_context and required_context.casefold() not in surface.casefold():
        return False
    return bool(_uk_table_citation_prefix_pattern(stem).search(surface))


@lru_cache(maxsize=128)
def _uk_table_source_anchor_prefix_pattern(relating: str) -> re.Pattern[str]:
    """Compile the bounded source anchor once for repeated table rows."""
    return compile_classifier_regex(
        rf"{re.escape(relating)}(?=$|[\s,.;:])",
        flags=re.I,
        classifier_id="uk_legislation.replay_table_geometry.uk_table_source_anchor_prefix_pattern",
        enable_prefilter=False,
    )


def _uk_table_row_anchor_matches(
    cell_text: str,
    relating_norm: str,
    selector: dict[str, Any],
) -> bool:
    """Match a source-owned row anchor, including one qualified citation.

    The ordinary path remains compact exact-substring matching.  The only
    recovery path is a typed selector emitted by
    ``bind_uk_table_row_selector_source_witness``: its statutory stem must be
    followed by a legal delimiter, and the resulting physical row is still
    required to be unique by the caller.  This prevents a raw-text prefix from
    authorizing a mutation or treating ``section 234A`` as ``section 234``.
    """
    compact_cell = _compact_normalized_text(cell_text or "")
    if relating_norm and compact_cell.find(relating_norm) >= 0:
        return True
    if str(selector.get("source_table_alias_rule_id") or "") != (
        UK_TABLE_ENTRY_ROW_SOURCE_ALIAS_RULE_ID
    ):
        return False
    if str(selector.get("source_table_alias_match_mode") or "") != (
        "statutory_citation_prefix"
    ):
        return False
    stem = " ".join(
        str(selector.get("source_table_alias_match_stem") or "").split()
    ).strip()
    if not stem:
        return False
    surface = " ".join(str(cell_text or "").split())
    context = " ".join(
        str(selector.get("source_table_alias_match_context") or "").split()
    ).strip()
    if context and not _uk_table_citation_prefix_pattern(context).search(surface):
        return False
    pattern = rf"(?<![A-Za-z0-9]){re.escape(stem)}(?=$|[\s().,;:])"
    return bool(re.search(pattern, surface, flags=re.I))


def _uk_table_source_owned_anchor_rank(
    cell_text: str,
    selector: dict[str, Any],
) -> tuple[int, str]:
    """Rank a source-owned column-entry anchor without widening its scope.

    A UK instruction that names an entry in a table column is stronger than a
    bare substring search.  In particular, a live explanatory cell can contain
    the same citation as the actual entry cell.  When elaboration preserved the
    explicit table/column payload shape, prefer one cell whose surface starts
    with the source anchor at a legal delimiter.  The preference is only a
    tie-breaker: two preferred cells remain ambiguous and fall through to the
    ordinary blocking path.
    """
    if (
        str(selector.get("selector_mode") or "") != "column_entry"
        or str(selector.get("source_payload_mode") or "") != "column_entry_text"
        or not bool(selector.get("source_names_table"))
    ):
        return 0, ""
    relating = " ".join(str(selector.get("relating_text") or "").split()).strip(
        " ,;."
    )
    surface = " ".join(str(cell_text or "").split()).strip()
    if not relating or not surface:
        return 0, ""
    if surface.casefold() == relating.casefold():
        return 2, "source_exact"
    if _uk_table_source_anchor_prefix_pattern(relating).match(surface):
        return 2, "source_prefix"
    return 0, ""


class UKExpandedTableRow(NamedTuple):
    physical_index: int
    cells_by_column: dict[int, IRNode]


type ExpandedTableRowsWithPhysicalIndex = list[UKExpandedTableRow]


def strip_uk_identity_attrs_recursive(node: IRNode) -> IRNode:
    """Sub-PR C+D (audit XJUR-02 / AGENTS.md §2.3): CoW variant — was an
    in-place mutator that popped ``eId``/``id`` from ``node.attrs`` and
    recursed. ``IRNode.attrs`` is now an immutable ``FrozenDict`` so the
    function returns a freshly-rebuilt ``IRNode`` (with the identity keys
    filtered) instead of mutating in place."""
    new_attrs = {k: v for k, v in node.attrs.items() if k not in ("eId", "id")}
    new_children = tuple(strip_uk_identity_attrs_recursive(c) for c in node.children)
    return dc_replace(node, attrs=new_attrs, children=new_children)


def uk_table_cell_span(cell: IRNode) -> tuple[int, int]:
    try:
        rowspan = int(str(cell.attrs.get("rowspan") or "1"))
    except ValueError:
        rowspan = 1
    try:
        morerows = int(str(cell.attrs.get("morerows") or "0"))
    except ValueError:
        morerows = 0
    if morerows:
        rowspan = max(rowspan, morerows + 1)
    try:
        colspan = int(str(cell.attrs.get("colspan") or "1"))
    except ValueError:
        colspan = 1
    return max(rowspan, 1), max(colspan, 1)


def expanded_uk_table_rows(table: IRNode) -> ExpandedTableRows:
    return [row_cells for _, row_cells in expanded_uk_table_rows_with_physical_index(table)]


def expanded_uk_table_rows_with_physical_index(
    table: IRNode,
) -> ExpandedTableRowsWithPhysicalIndex:
    rows: list[UKExpandedTableRow] = []
    active_rowspans: dict[int, tuple[int, IRNode]] = {}
    for row_index, row in enumerate(table.children):
        if _uk_kind_value(row.kind).lower() != "row":
            continue
        row_cells: dict[int, IRNode] = {
            col: cell for col, (_, cell) in active_rowspans.items()
        }
        next_rowspans: dict[int, tuple[int, IRNode]] = {
            col: (remaining - 1, cell)
            for col, (remaining, cell) in active_rowspans.items()
            if remaining > 1
        }
        col = 1
        for cell in row.children:
            cell_kind = _uk_kind_value(cell.kind).lower()
            if cell_kind not in {"cell", "header_cell"}:
                continue
            while col in row_cells:
                col += 1
            rowspan, colspan = uk_table_cell_span(cell)
            for offset in range(colspan):
                current_col = col + offset
                row_cells[current_col] = cell
                if rowspan > 1:
                    next_rowspans[current_col] = (rowspan - 1, cell)
            col += colspan
        if row_cells:
            rows.append(UKExpandedTableRow(physical_index=row_index, cells_by_column=row_cells))
        active_rowspans = next_rowspans
    return rows


def uk_table_column_payload_cells(
    new_node: IRNode,
) -> UKTableColumnPayloadCells:
    if _uk_kind_value(new_node.kind).lower() != "table":
        return UKTableColumnPayloadCells(
            cells=[],
            reason_code="payload_not_table",
            detail={"payload_kind": _uk_kind_value(new_node.kind)},
        )
    payload_rows = [
        row for row in new_node.children if _uk_kind_value(row.kind).lower() == "row"
    ]
    if not payload_rows:
        return UKTableColumnPayloadCells(
            cells=[],
            reason_code="payload_has_no_rows",
            detail={"payload_row_count": 0},
        )
    payload_cells: list[IRNode] = []
    for row_index, row in enumerate(payload_rows):
        row_cells = [
            child
            for child in row.children
            if _uk_kind_value(child.kind).lower() in {"cell", "header_cell"}
        ]
        if len(row_cells) != 1:
            return UKTableColumnPayloadCells(
                cells=[],
                reason_code="payload_not_single_column",
                detail={
                    "payload_row_index": row_index,
                    "payload_cell_count": len(row_cells),
                    "payload_row_count": len(payload_rows),
                },
            )
        cloned = strip_uk_identity_attrs_recursive(row_cells[0])
        payload_cells.append(cloned)
    return UKTableColumnPayloadCells(
        cells=payload_cells,
        reason_code="",
        detail={"payload_row_count": len(payload_rows)},
    )


def uk_table_column_insert_plans(
    table: IRNode,
) -> list[UKTableColumnInsertPlan]:
    plans: list[UKTableColumnInsertPlan] = []
    active_rowspans: dict[int, tuple[int, IRNode]] = {}
    for row_index, row in enumerate(table.children):
        if _uk_kind_value(row.kind).lower() != "row":
            continue
        row_cells: dict[int, IRNode] = {
            col: cell for col, (_, cell) in active_rowspans.items()
        }
        next_rowspans: dict[int, tuple[int, IRNode]] = {
            col: (remaining - 1, cell)
            for col, (remaining, cell) in active_rowspans.items()
            if remaining > 1
        }
        col = 1
        owned_ranges: list[UKTableOwnedColumnRange] = []
        for physical_index, cell in enumerate(row.children):
            cell_kind = _uk_kind_value(cell.kind).lower()
            if cell_kind not in {"cell", "header_cell"}:
                continue
            while col in row_cells:
                col += 1
            rowspan, colspan = uk_table_cell_span(cell)
            start_col = col
            end_col = col + colspan - 1
            owned_ranges.append(
                UKTableOwnedColumnRange(
                    start_col=start_col,
                    end_col=end_col,
                    cell=cell,
                    physical_index=physical_index,
                )
            )
            for offset in range(colspan):
                current_col = col + offset
                row_cells[current_col] = cell
                if rowspan > 1:
                    next_rowspans[current_col] = (rowspan - 1, cell)
            col += colspan
        if row_cells:
            plans.append(
                UKTableColumnInsertPlan(
                    row_index=row_index,
                    row=row,
                    row_cells=row_cells,
                    owned_ranges=owned_ranges,
                )
            )
        active_rowspans = next_rowspans
    return plans


def uk_table_selector_tables(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableSelectorTables:
    tables = [
        child
        for child in node.children
        if _uk_kind_value(child.kind).lower() == "table"
    ]
    if tables:
        return UKTableSelectorTables(tables=tables, detail={"table_carrier": "target"})
    if bool(selector.get("allow_unique_descendant_table")):
        descendant_result = _unique_descendant_uk_tables(node)
        if descendant_result.tables:
            return descendant_result
    if not bool(selector.get("allow_implicit_subsection_one_table")):
        return UKTableSelectorTables(tables=[], detail={"table_carrier": "target"})
    subsection_ones = [
        child
        for child in node.children
        if _uk_kind_value(child.kind).lower() == "subsection" and _clean_num(child.label or "") == "1"
    ]
    if len(subsection_ones) != 1:
        return UKTableSelectorTables(
            tables=[],
            detail={
                "table_carrier": "implicit_subsection_one",
                "subsection_one_count": len(subsection_ones),
            },
        )
    tables = [
        child
        for child in subsection_ones[0].children
        if _uk_kind_value(child.kind).lower() == "table"
    ]
    return UKTableSelectorTables(
        tables=tables,
        detail={"table_carrier": "implicit_subsection_one", "subsection_one_count": 1},
    )


def _unique_row_cells(row_cells: dict[int, IRNode]) -> list[IRNode]:
    cells: list[IRNode] = []
    seen: set[int] = set()
    for _col, cell in sorted(row_cells.items()):
        cell_id = id(cell)
        if cell_id in seen:
            continue
        seen.add(cell_id)
        cells.append(cell)
    return cells


def _is_entry_group_heading(row_cells: dict[int, IRNode]) -> bool:
    cells = _unique_row_cells(row_cells)
    texts = [str(cell.text or "").strip() for cell in cells]
    if len(cells) == 1 and texts[0]:
        return True
    return bool(texts and texts[0] and all(not text for text in texts[1:]))


def _table_entry_article_tolerant_anchor_variants(text: str) -> tuple[str, ...]:
    raw = " ".join(str(text or "").split())
    norm = _compact_normalized_text(raw)
    if not norm:
        return ()
    variants = [norm]
    if raw.lower().startswith("the "):
        variants.append(_compact_normalized_text(raw[4:]))
    else:
        variants.append(f"the{norm}")
    return tuple(dict.fromkeys(variant for variant in variants if variant))


def _unique_descendant_uk_tables(
    node: IRNode,
) -> UKTableSelectorTables:
    matches: list[_UKDescendantTableMatch] = []

    def _walk(candidate: IRNode, path: tuple[str, ...]) -> None:
        for child_index, child in enumerate(candidate.children):
            child_kind = _uk_kind_value(child.kind).lower()
            child_label = str(child.label or "")
            child_token = (
                f"{child_kind}:{child_label}"
                if child_label
                else f"{child_kind}[{child_index}]"
            )
            child_path = (*path, child_token)
            if child_kind == "table":
                matches.append(_UKDescendantTableMatch(child, child_path))
                continue
            _walk(child, child_path)

    _walk(node, ())
    return UKTableSelectorTables(
        tables=[match.table for match in matches],
        detail={
            "table_carrier": "unique_descendant_table",
            "descendant_table_paths": tuple("/".join(match.path) for match in matches[:5]),
        },
    )


def resolve_uk_table_entry_row_insert_index(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableRowInsertResolution:
    def result(
        table: IRNode | None,
        insert_index: int | None,
        reason_code: str,
        detail: dict[str, Any],
        *,
        selected_column_plans: tuple[UKTableSelectedColumnInsertPlan, ...] = (),
        table_column_count: int | None = None,
    ) -> UKTableRowInsertResolution:
        return UKTableRowInsertResolution(
            table=table,
            insert_index=insert_index,
            reason_code=reason_code,
            detail=detail,
            selected_column_plans=selected_column_plans,
            table_column_count=table_column_count,
        )

    raw_column_index = selector.get("column_index")
    raw_entry_index = selector.get("entry_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    entry_index = (
        _uk_selector_integer(raw_entry_index)
        if raw_entry_index is not None
        else 0
    )
    if column_index is None or entry_index is None:
        return result(
            None,
            None,
            "invalid_selector",
            {
                "column_index_raw": _uk_selector_raw_witness(raw_column_index),
                "entry_index_raw": _uk_selector_raw_witness(raw_entry_index),
            },
        )
    relating_norm = _compact_normalized_text(str(selector.get("relating_text") or ""))
    row_anchor_norms = tuple(
        anchor_norm
        for anchor in selector.get("row_anchor_texts") or ()
        for anchor_norm in (_compact_normalized_text(str(anchor or "")),)
        if anchor_norm
    )
    anchor_entry_label = _clean_num(str(selector.get("anchor_entry_label") or ""))
    direction = str(selector.get("direction") or "")
    selector_mode = str(selector.get("selector_mode") or "ordinal_column")
    if direction not in {"after", "before"}:
        return result(None, None, "invalid_selector", {})
    if selector_mode in {"column_final_entry", "each_column_final_entry", "table_final_entry"} and direction != "after":
        return result(None, None, "invalid_selector", {})
    if selector_mode == "entry_label":
        if not anchor_entry_label:
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "row_number":
        raw_row_number = selector.get("row_number")
        row_number = (
            _uk_selector_integer(raw_row_number)
            if raw_row_number is not None
            else 0
        )
        if row_number is None:
            return result(
                None,
                None,
                "invalid_selector",
                {"row_number_raw": _uk_selector_raw_witness(raw_row_number)},
            )
        if row_number < 1:
            return result(
                None,
                None,
                "invalid_selector",
                {"row_number": row_number},
            )
    elif selector_mode == "entry_group_heading":
        if not relating_norm:
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "column_entry":
        if column_index < 1 or not relating_norm:
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "each_column_entry":
        if not relating_norm:
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "selected_columns_entry":
        if not relating_norm or not _selected_table_column_indices(selector):
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "column_final_entry":
        if column_index < 1:
            return result(None, None, "invalid_selector", {})
    elif selector_mode == "each_column_final_entry":
        pass
    elif selector_mode == "table_final_entry":
        pass
    elif entry_index < 1 or not relating_norm:
        return result(None, None, "invalid_selector", {})
    if selector_mode == "ordinal_column" and column_index < 2:
        return result(None, None, "invalid_selector", {})
    if selector_mode == "relating_entry" and column_index != 1:
        return result(None, None, "invalid_selector", {})
    if selector_mode not in {
        "ordinal_column",
        "relating_entry",
        "entry_label",
        "row_number",
        "entry_group_heading",
        "column_entry",
        "each_column_entry",
        "selected_columns_entry",
        "column_final_entry",
        "each_column_final_entry",
        "table_final_entry",
    }:
        return result(None, None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    if len(tables) != 1:
        if selector_mode == "selected_columns_entry":
            selected_anchor_tables: list[
                tuple[IRNode, tuple[UKTableSelectedColumnInsertPlan, ...], dict[str, Any]]
            ] = []
            for candidate_table in tables:
                plans, reason_code, detail = _selected_column_anchor_plans(
                    candidate_table,
                    selector=selector,
                    relating_norm=relating_norm,
                    direction=direction,
                )
                if not reason_code:
                    selected_anchor_tables.append((candidate_table, plans, detail))
            if len(selected_anchor_tables) == 1:
                table, selected_plans, selected_detail = selected_anchor_tables[0]
                carrier_detail = {
                    **carrier_detail,
                    "table_carrier": "anchor_filtered_descendant_table",
                    "candidate_table_count": len(tables),
                    "anchor_filtered_table_count": 1,
                    **selected_detail,
                }
            else:
                return result(
                    None,
                    None,
                    "table_not_unique",
                    {
                        "table_count": len(tables),
                        "anchor_filtered_table_count": len(selected_anchor_tables),
                        "anchor_filtered_matches": tuple(
                            {
                                "selected_column_indices": detail.get(
                                    "selected_column_indices", ()
                                ),
                                "selected_column_anchor_matches": detail.get(
                                    "selected_column_anchor_matches", ()
                                ),
                            }
                            for _candidate, _plans, detail in selected_anchor_tables[:5]
                        ),
                        **carrier_detail,
                    },
                )
        elif selector_mode == "column_entry":
            anchor_table_matches: list[_UKTableAnchorTableMatch] = []
            for candidate_table in tables:
                candidate_rows = expanded_uk_table_rows_with_physical_index(candidate_table)
                ranked_candidate_matches: list[tuple[int, str, _UKTableAnchorRowMatch]] = []
                last_candidate_cell: IRNode | None = None
                for row_index, row_cells in candidate_rows:
                    candidate_columns = (
                        (column_index,)
                        if selector_mode == "column_entry"
                        else _selected_table_column_indices(selector)
                    )
                    target_cells = [row_cells.get(index) for index in candidate_columns]
                    if any(cell is None for cell in target_cells):
                        continue
                    if not all(
                        _uk_table_row_anchor_matches(
                            str(cell.text or ""), relating_norm, selector
                        )
                        for cell in target_cells
                        if cell is not None
                    ):
                        continue
                    target_cell = target_cells[0]
                    if target_cell is None:
                        continue
                    if target_cell is last_candidate_cell:
                        continue
                    last_candidate_cell = target_cell
                    anchor_rank, anchor_mode = _uk_table_source_owned_anchor_rank(
                        target_cell.text or "", selector
                    )
                    ranked_candidate_matches.append(
                        (
                            anchor_rank,
                            anchor_mode,
                            _UKTableAnchorRowMatch(
                                insert_index=row_index if direction == "before" else row_index + 1,
                                row_preview=" | ".join(
                                    str(row_cells[col].text or "")
                                    for col in sorted(row_cells)
                                    if str(row_cells[col].text or "")
                                )[:240],
                            ),
                        )
                    )
                if ranked_candidate_matches:
                    preferred_rank = max(rank for rank, _mode, _match in ranked_candidate_matches)
                    preferred = (
                        [item for item in ranked_candidate_matches if item[0] == preferred_rank]
                        if preferred_rank > 0
                        else ranked_candidate_matches
                    )
                    anchor_table_matches.append(
                        _UKTableAnchorTableMatch(
                            candidate_table,
                            tuple(item[2] for item in preferred),
                            preferred_rank,
                            next((item[1] for item in preferred if item[1]), ""),
                        )
                    )
            if len(anchor_table_matches) == 1 and len(anchor_table_matches[0].matches) == 1:
                table = anchor_table_matches[0].table
                carrier_detail = {
                    **carrier_detail,
                    "table_carrier": "anchor_filtered_descendant_table",
                    "candidate_table_count": len(tables),
                    "anchor_filtered_table_count": 1,
                    **(
                        {
                            "source_anchor_match_mode": anchor_table_matches[0].anchor_match_mode
                        }
                        if anchor_table_matches[0].anchor_match_mode
                        else {}
                    ),
                }
            else:
                return result(
                    None,
                    None,
                    "table_not_unique",
                    {
                        "table_count": len(tables),
                        "anchor_filtered_table_count": len(anchor_table_matches),
                        "anchor_filtered_matches": tuple(
                            {
                                "matching_entry_count": len(table_match.matches),
                                "matching_rows": tuple(match.row_preview for match in table_match.matches[:5]),
                                **(
                                    {"source_anchor_match_mode": table_match.anchor_match_mode}
                                    if table_match.anchor_match_mode
                                    else {}
                                ),
                            }
                            for table_match in anchor_table_matches[:5]
                        ),
                        **carrier_detail,
                    },
                )
        else:
            return result(
                None,
                None,
                "table_not_unique",
                {"table_count": len(tables), **carrier_detail},
            )
    else:
        table = tables[0]
    expanded_rows = expanded_uk_table_rows_with_physical_index(table)
    table_column_count = max(
        (max(row_cells) for _row_index, row_cells in expanded_rows if row_cells),
        default=0,
    )
    if selector_mode == "selected_columns_entry":
        selected_plans, selected_reason, selected_detail = _selected_column_anchor_plans(
            table,
            selector=selector,
            relating_norm=relating_norm,
            direction=direction,
        )
        if selected_reason:
            return result(
                None,
                None,
                selected_reason,
                {
                    "matching_entry_count": 0,
                    **selected_detail,
                    **carrier_detail,
                },
            )
        return result(
            table,
            min(plan.insert_index for plan in selected_plans),
            "",
            {
                "matching_entry_count": len(selected_plans),
                "matching_rows": tuple(plan.row_preview for plan in selected_plans),
                "table_column_count": table_column_count,
                "selected_column_indices": _selected_table_column_indices(selector),
                "selected_column_insert_indices": tuple(
                    (plan.column_index, plan.insert_index) for plan in selected_plans
                ),
                "selected_column_anchor_match_modes": tuple(
                    (plan.column_index, plan.anchor_match_mode)
                    for plan in selected_plans
                    if plan.anchor_match_mode
                ),
                **selected_detail,
                **carrier_detail,
            },
            selected_column_plans=selected_plans,
            table_column_count=table_column_count,
        )
    if selector_mode == "row_number":
        row_number = _uk_selector_integer(selector.get("row_number"))
        if row_number is None:
            return result(
                None,
                None,
                "invalid_selector",
                {
                    "row_number_raw": _uk_selector_raw_witness(
                        selector.get("row_number")
                    )
                },
            )
        if row_number > len(table.children):
            return result(
                None,
                None,
                "row_number_not_found",
                {
                    "row_number": row_number,
                    "table_row_count": len(table.children),
                    **carrier_detail,
                },
            )
        physical_index = row_number - 1
        row = table.children[physical_index]
        insert_index = physical_index if direction == "before" else physical_index + 1
        return result(
            table,
            insert_index,
            "",
            {
                "row_number": row_number,
                "table_row_count": len(table.children),
                "matched_row": " | ".join(
                    str(cell.text or "")
                    for cell in row.children
                    if str(cell.text or "")
                )[:240],
                **carrier_detail,
            },
        )
    if selector_mode == "each_column_final_entry":
        column_count = table_column_count
        if column_count < 1:
            return result(
                None,
                None,
                "entry_not_found",
                {
                    "matching_entry_count": 0,
                    "table_column_count": column_count,
                    **carrier_detail,
                },
            )
        return result(
            table,
            len(table.children),
            "",
            {
                "matching_entry_count": len(expanded_rows),
                "table_column_count": column_count,
                "matching_rows": tuple(
                    " | ".join(
                        str(row_cells[col].text or "")
                        for col in sorted(row_cells)
                        if str(row_cells[col].text or "")
                    )[:240]
                    for _row_index, row_cells in expanded_rows[-5:]
                ),
                **carrier_detail,
            },
            table_column_count=column_count,
        )
    if selector_mode == "table_final_entry":
        return result(
            table,
            len(table.children),
            "",
            {
                "matching_entry_count": len(expanded_rows),
                "table_row_count": len(table.children),
                "source_anchor": "table_end",
                **carrier_detail,
            },
        )
    if selector_mode == "each_column_entry":
        column_count = table_column_count
        if column_count < 1:
            return result(
                None,
                None,
                "entry_not_found",
                {
                    "matching_entry_count": 0,
                    "table_column_count": column_count,
                    **carrier_detail,
                },
            )
        # "in each column" names one entry in every column, not one physical
        # row shared by all columns.  UK tables commonly carry the two column
        # lists at different row offsets.  Resolve each named column through
        # the same exact/unique helper used by the explicit selected-column
        # lane, then let replay group equal insertion positions while keeping
        # independent positions as separate blank-carried rows.
        independent_plans, independent_reason, independent_detail = (
            _selected_column_anchor_plans(
                table,
                selector=selector,
                relating_norm=relating_norm,
                direction=direction,
                selected_columns=tuple(range(1, column_count + 1)),
            )
        )
        if independent_reason:
            return result(
                None,
                None,
                independent_reason,
                {
                    "matching_entry_count": 0,
                    "table_column_count": column_count,
                    "selected_column_indices": tuple(range(1, column_count + 1)),
                    **independent_detail,
                    **carrier_detail,
                },
            )
        if len(independent_plans) != column_count:
            return result(
                None,
                None,
                "selected_columns_anchor_plans_scope_mismatch",
                {
                    "matching_entry_count": len(independent_plans),
                    "table_column_count": column_count,
                    "selected_column_indices": tuple(range(1, column_count + 1)),
                    **independent_detail,
                    **carrier_detail,
                },
            )
        return result(
            table,
            min(plan.insert_index for plan in independent_plans),
            "",
            {
                "matching_entry_count": len(independent_plans),
                "table_column_count": column_count,
                "selected_column_indices": tuple(range(1, column_count + 1)),
                "selected_column_insert_indices": tuple(
                    (plan.column_index, plan.insert_index)
                    for plan in independent_plans
                ),
                "selected_column_anchor_match_modes": tuple(
                    (plan.column_index, plan.anchor_match_mode)
                    for plan in independent_plans
                    if plan.anchor_match_mode
                ),
                "independent_column_anchors": True,
                **independent_detail,
                **carrier_detail,
            },
            selected_column_plans=independent_plans,
            table_column_count=column_count,
        )
    if selector_mode == "entry_group_heading":
        matching_groups: list[_UKTableInsertRowMatch] = []
        for row_position, (row_index, row_cells) in enumerate(expanded_rows):
            if not _is_entry_group_heading(row_cells):
                continue
            row_preview = " | ".join(
                str(cell.text or "")
                for cell in _unique_row_cells(row_cells)
                if str(cell.text or "")
            )[:240]
            if not _uk_table_row_anchor_matches(row_preview, relating_norm, selector):
                continue
            insert_index = len(table.children)
            for next_row_index, next_row_cells in expanded_rows[row_position + 1 :]:
                if _is_entry_group_heading(next_row_cells):
                    insert_index = next_row_index
                    break
            matching_groups.append(_UKTableInsertRowMatch(insert_index, row_preview))
        if len(matching_groups) != 1:
            return result(
                None,
                None,
                "entry_group_heading_not_unique",
                {
                    "matching_entry_count": len(matching_groups),
                    "matching_rows": tuple(row.row_preview for row in matching_groups[:5]),
                    **carrier_detail,
                },
            )
        match = matching_groups[0]
        return result(
            table,
            match.insert_index,
            "",
            {
                "matching_entry_count": 1,
                "matched_row": match.row_preview,
                **carrier_detail,
            },
        )

    matching_rows: list[_UKTableInsertRowMatch] = []
    last_target_cell: IRNode | None = None
    for row_index, row_cells in expanded_rows:
        anchor_match_rank = 0
        anchor_match_mode = ""
        if selector_mode == "relating_entry":
            row_match_cells = [
                cell
                for _col, cell in sorted(row_cells.items())
                if _uk_table_row_anchor_matches(cell.text or "", relating_norm, selector)
                or any(
                    _compact_normalized_text(cell.text or "").find(anchor_norm) >= 0
                    for anchor_norm in row_anchor_norms
                )
            ]
            if not row_match_cells:
                continue
            target_cell = row_match_cells[0]
        elif selector_mode == "entry_label":
            target_cell = row_cells.get(1)
            if target_cell is None:
                continue
            if _clean_num(target_cell.text or "") != anchor_entry_label:
                continue
        elif selector_mode == "column_entry":
            target_cell = row_cells.get(column_index)
            if target_cell is None:
                continue
            if not _uk_table_row_anchor_matches(
                target_cell.text or "", relating_norm, selector
            ):
                continue
            anchor_match_rank, anchor_match_mode = _uk_table_source_owned_anchor_rank(
                target_cell.text or "", selector
            )
        elif selector_mode == "selected_columns_entry":
            selected_columns = _selected_table_column_indices(selector)
            selected_cells = [row_cells.get(index) for index in selected_columns]
            if any(cell is None for cell in selected_cells):
                continue
            if not all(
                _uk_table_row_anchor_matches(
                    str(cell.text or ""), relating_norm, selector
                )
                for cell in selected_cells
                if cell is not None
            ):
                continue
            target_cell = selected_cells[0]
            if target_cell is None:
                continue
            anchor_match_rank, anchor_match_mode = _uk_table_source_owned_anchor_rank(
                target_cell.text or "", selector
            )
        elif selector_mode == "column_final_entry":
            target_cell = row_cells.get(column_index)
            if target_cell is None:
                continue
        else:
            target_cell = row_cells.get(column_index)
            if target_cell is None:
                continue
            relation_cells = [
                cell
                for col, cell in sorted(row_cells.items())
                if col < column_index
                and _uk_table_row_anchor_matches(cell.text or "", relating_norm, selector)
            ]
            if not relation_cells:
                continue
        if target_cell is last_target_cell:
            continue
        last_target_cell = target_cell
        insert_index = row_index if direction == "before" else row_index + 1
        if (
            selector_mode == "relating_entry"
            and str(selector.get("source_payload_mode") or "") == "logical_table_entry_group"
        ):
            rowspan, _colspan = uk_table_cell_span(target_cell)
            insert_index = min(len(table.children), row_index + max(rowspan, 1))
        matching_rows.append(
            _UKTableInsertRowMatch(
                insert_index=insert_index,
                row_preview=" | ".join(
                    str(row_cells[col].text or "") for col in sorted(row_cells) if str(row_cells[col].text or "")
                )[:240],
                anchor_match_rank=anchor_match_rank,
                anchor_match_mode=anchor_match_mode,
            )
        )
    if selector_mode == "column_entry":
        preferred_anchor_rank = max(
            (row.anchor_match_rank for row in matching_rows),
            default=0,
        )
        if preferred_anchor_rank > 0:
            matching_rows = [
                row
                for row in matching_rows
                if row.anchor_match_rank == preferred_anchor_rank
            ]
    source_anchor_match_mode = next(
        (row.anchor_match_mode for row in matching_rows if row.anchor_match_mode),
        "",
    )
    if selector_mode == "column_final_entry":
        match = matching_rows[-1] if matching_rows else None
        if match is None:
            return result(
                None,
                None,
                "entry_not_found",
                {
                    "matching_entry_count": 0,
                    **carrier_detail,
                },
            )
        insert_index = min(match.insert_index, len(table.children))
        return result(
            table,
            insert_index,
            "",
            {
                "matching_entry_count": len(matching_rows),
                "matching_rows": tuple(row.row_preview for row in matching_rows[-5:]),
                **(
                    {"source_anchor_match_mode": source_anchor_match_mode}
                    if source_anchor_match_mode
                    else {}
                ),
                **carrier_detail,
            },
        )
    required_entry_index = (
        1
        if selector_mode in {"entry_label", "column_entry", "selected_columns_entry"}
        else entry_index
    )
    if len(matching_rows) < required_entry_index:
        return result(
            None,
            None,
            "entry_not_found",
            {
                "matching_entry_count": len(matching_rows),
                "matching_rows": tuple(row.row_preview for row in matching_rows[:5]),
                **(
                    {"source_anchor_match_mode": source_anchor_match_mode}
                    if source_anchor_match_mode
                    else {}
                ),
                **carrier_detail,
            },
        )
    if selector_mode in {
        "entry_label",
        "column_entry",
        "selected_columns_entry",
    } and len(matching_rows) > 1:
        return result(
            None,
            None,
            "entry_not_unique",
            {
                "matching_entry_count": len(matching_rows),
                "matching_rows": tuple(row.row_preview for row in matching_rows[:5]),
                **(
                    {"source_anchor_match_mode": source_anchor_match_mode}
                    if source_anchor_match_mode
                    else {}
                ),
                **carrier_detail,
            },
        )
    match = matching_rows[required_entry_index - 1]
    return result(
        table,
        match.insert_index,
        "",
        {
            "matching_entry_count": len(matching_rows),
            "matched_row": match.row_preview,
            **(
                {
                    "table_column_count": max(
                        (
                            max(row_cells)
                            for _row_index, row_cells in expanded_rows
                            if row_cells
                        ),
                        default=0,
                    ),
                    "selected_column_indices": _selected_table_column_indices(selector),
                }
                if selector_mode == "selected_columns_entry"
                else {}
            ),
            **(
                {"source_anchor_match_mode": source_anchor_match_mode}
                if source_anchor_match_mode
                else {}
            ),
            **carrier_detail,
        },
    )


def resolve_uk_table_entry_row_replace_span(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableRowReplaceSpanResolution:
    """Resolve rows named by a table-entry replacement selector.

    Replacement is intentionally stricter than insertion: every named relating
    entry must resolve to exactly one physical row, and the resolved rows must
    form a contiguous span.
    """
    def result(
        table: IRNode | None,
        start_index: int | None,
        end_index: int | None,
        reason_code: str,
        detail: dict[str, Any],
        *,
        source_column_index: int | None = None,
    ) -> UKTableRowReplaceSpanResolution:
        return UKTableRowReplaceSpanResolution(
            table=table,
            start_index=start_index,
            end_index=end_index,
            reason_code=reason_code,
            detail=detail,
            source_column_index=source_column_index,
        )

    selector_mode = str(selector.get("selector_mode") or "")
    if selector_mode not in {"relating_entries", "relating_entry_column"}:
        return result(None, None, None, "invalid_selector", {})
    relating_anchor_variants: list[tuple[str, tuple[str, ...]]] = []
    for text in selector.get("relating_texts") or ():
        primary_norm = _compact_normalized_text(str(text or ""))
        variants = _table_entry_article_tolerant_anchor_variants(str(text or ""))
        if primary_norm and variants:
            relating_anchor_variants.append((primary_norm, variants))
    if len(relating_anchor_variants) < 2 and not (
        selector_mode == "relating_entry_column"
        and str(selector.get("source_parent_rule_id") or "")
        == UK_TABLE_ENTRY_ROW_REPLACE_SOURCE_PARENT_RULE_ID
    ):
        return result(None, None, None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    if len(tables) != 1:
        return result(
            None,
            None,
            None,
            "table_not_unique",
            {"table_count": len(tables), **carrier_detail},
        )

    table = tables[0]
    expanded_rows = expanded_uk_table_rows_with_physical_index(table)
    matches_by_anchor: list[_UKTableRelatingAnchorMatches] = []
    raw_source_column_index = selector.get("column_index")
    source_column_index = (
        _uk_selector_integer(raw_source_column_index)
        if raw_source_column_index is not None
        else 0
    )
    if source_column_index is None:
        return result(
            None,
            None,
            None,
            "invalid_selector",
            {
                "column_index_raw": _uk_selector_raw_witness(
                    raw_source_column_index
                )
            },
        )
    if selector_mode == "relating_entry_column" and source_column_index < 1:
        return result(None, None, None, "invalid_selector", {"column_index": source_column_index})
    for relating_norm, relating_variants in relating_anchor_variants:
        anchor_matches: list[_UKTablePhysicalRowMatch] = []
        for row_index, row_cells in expanded_rows:
            row_preview = " | ".join(
                str(row_cells[col].text or "")
                for col in sorted(row_cells)
                if str(row_cells[col].text or "")
            )[:240]
            if not row_preview:
                continue
            candidate_cells = (
                [row_cells[source_column_index]]
                if selector_mode == "relating_entry_column"
                and source_column_index >= 1
                and source_column_index in row_cells
                else list(_unique_row_cells(row_cells))
            )
            if any(
                any(
                    variant and _compact_normalized_text(cell.text or "").find(variant) >= 0
                    for variant in relating_variants
                )
                for cell in candidate_cells
            ):
                anchor_matches.append(_UKTablePhysicalRowMatch(row_index, row_preview))
        matches_by_anchor.append(_UKTableRelatingAnchorMatches(relating_norm, anchor_matches))

    non_unique = [
        {
            "anchor": anchor_match.anchor,
            "matching_entry_count": len(anchor_match.matches),
            "matching_rows": tuple(match.row_preview for match in anchor_match.matches[:5]),
        }
        for anchor_match in matches_by_anchor
        if len(anchor_match.matches) != 1
    ]
    if non_unique:
        missing_anchor = any(
            len(anchor_match.matches) == 0
            for anchor_match in matches_by_anchor
            if len(anchor_match.matches) != 1
        )
        reason = "entry_not_found" if missing_anchor else "entry_not_unique"
        return result(
            None,
            None,
            None,
            reason,
            {
                "anchor_matches": tuple(non_unique),
                **carrier_detail,
            },
        )

    matched_rows = tuple(anchor_match.matches[0] for anchor_match in matches_by_anchor)
    row_indices = sorted({match.row_index for match in matched_rows})
    if len(row_indices) != len(matched_rows):
        return result(
            None,
            None,
            None,
            "entries_share_row",
            {
                "matched_rows": tuple(match.row_preview for match in matched_rows),
                **carrier_detail,
            },
        )
    start = row_indices[0]
    end_exclusive = row_indices[-1] + 1
    if row_indices != list(range(start, end_exclusive)):
        return result(
            None,
            None,
            None,
            "entry_span_not_contiguous",
            {
                "row_indices": tuple(row_indices),
                "matched_rows": tuple(match.row_preview for match in matched_rows),
                **carrier_detail,
            },
        )
    return result(
        table,
        start,
        end_exclusive,
        "",
        {
            "matching_entry_count": len(matched_rows),
            "matched_rows": tuple(match.row_preview for match in matched_rows),
            "replace_start_index": start,
            "replace_end_index": end_exclusive,
            **carrier_detail,
        },
        source_column_index=(
            source_column_index if selector_mode == "relating_entry_column" else None
        ),
    )


def resolve_unique_uk_table_relating_cell(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellResolution:
    def result(
        cell: IRNode | None,
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(cell=cell, reason_code=reason_code, detail=detail)

    raw_column_index = selector.get("column_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    if column_index is None:
        return result(
            None,
            "invalid_selector",
            {"column_index_raw": _uk_selector_raw_witness(raw_column_index)},
        )
    relating_norm = _compact_normalized_text(str(selector.get("relating_text") or ""))
    if column_index < 1 or not relating_norm:
        return result(None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    candidate_tables = tables
    if len(candidate_tables) != 1:
        filtered_tables: list[IRNode] = []
        filtered_rows: list[str] = []
        for candidate_table in candidate_tables:
            candidate_matches = _matching_uk_table_relating_cells(
                candidate_table,
                column_index=column_index,
                relating_norm=relating_norm,
            )
            if len(candidate_matches.cells) == 1:
                filtered_tables.append(candidate_table)
                filtered_rows.extend(candidate_matches.row_previews[:1])
        if len(filtered_tables) != 1:
            # A source-owned inline substitution can carry an exact patch
            # preimage even when the relation label is abbreviated in the
            # live table.  The source marker is emitted only by the typed
            # ``for the words X ... entry relating to Y`` parser.  Filter by
            # that exact patch text, still requiring one candidate table; do
            # not use this lane for ordinary relation selectors or duplicate
            # anchors.
            if (
                str(selector.get("source_relating_anchor_preimage_rule_id") or "")
                == UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
                and str(selector.get("match_text") or "").strip()
                and str(selector.get("source_parent_mode") or "").strip() == ""
            ):
                patch_filtered_tables: list[IRNode] = []
                patch_filtered_rows: list[str] = []
                patch_selector = dict(selector)
                patch_selector["selector_mode"] = "unique_column_text"
                patch_selector.pop("relating_text", None)
                patch_selector.pop("source_relating_anchor_preimage_rule_id", None)
                patch_selector.pop("match_scope", None)
                for candidate_table in candidate_tables:
                    patch_matches = _matching_uk_table_column_text_cells(
                        candidate_table,
                        column_index=column_index,
                        match_norm=_compact_normalized_text(
                            str(patch_selector.get("match_text") or "")
                        ),
                    )
                    if len(patch_matches.cells) == 1:
                        patch_filtered_tables.append(candidate_table)
                        patch_filtered_rows.extend(patch_matches.row_previews[:1])
                if len(patch_filtered_tables) == 1:
                    candidate_tables = patch_filtered_tables
                    carrier_detail = {
                        **carrier_detail,
                        "table_carrier": "anchor_filtered_descendant_table",
                        "candidate_table_count": len(tables),
                        "anchor_filtered_table_count": 1,
                        "preimage_alias_table_filter": "exact_patch_text",
                        "preimage_alias_filtered_rows": tuple(
                            patch_filtered_rows[:5]
                        ),
                    }
                else:
                    return result(
                        None,
                        "table_not_unique",
                        {
                            "table_count": len(candidate_tables),
                            "anchor_filtered_table_count": len(filtered_tables),
                            "patch_anchor_filtered_table_count": len(
                                patch_filtered_tables
                            ),
                            "anchor_filtered_rows": tuple(filtered_rows[:5]),
                            "patch_anchor_filtered_rows": tuple(
                                patch_filtered_rows[:5]
                            ),
                            **carrier_detail,
                        },
                    )
            else:
                return result(
                    None,
                    "table_not_unique",
                    {
                        "table_count": len(candidate_tables),
                        "anchor_filtered_table_count": len(filtered_tables),
                        "anchor_filtered_rows": tuple(filtered_rows[:5]),
                        **carrier_detail,
                    },
                )
        else:
            candidate_tables = filtered_tables
            carrier_detail = {
                **carrier_detail,
                "table_carrier": "anchor_filtered_descendant_table",
                "candidate_table_count": len(tables),
                "anchor_filtered_table_count": 1,
            }

    matches = _matching_uk_table_relating_cells(
        candidate_tables[0],
        column_index=column_index,
        relating_norm=relating_norm,
    )
    if len(matches.cells) == 1:
        return result(
            matches.cells[0],
            "",
            {
                "matching_cell_count": 1,
                "matched_row": matches.row_previews[0] if matches.row_previews else "",
                **carrier_detail,
            },
        )
    reason = "relating_cell_not_found" if not matches.cells else "relating_cell_ambiguous"
    if (
        reason == "relating_cell_not_found"
        and str(selector.get("source_relating_anchor_preimage_rule_id") or "")
        == UK_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID
        and str(selector.get("match_text") or "").strip()
        and str(selector.get("source_parent_mode") or "").strip() == ""
    ):
        patch_selector = dict(selector)
        patch_selector["selector_mode"] = "unique_column_text"
        patch_selector.pop("relating_text", None)
        patch_selector.pop("source_relating_anchor_preimage_rule_id", None)
        patch_selector.pop("match_scope", None)
        patch_matches = _matching_uk_table_column_text_cells(
            candidate_tables[0],
            column_index=column_index,
            match_norm=_compact_normalized_text(
                str(patch_selector.get("match_text") or "")
            ),
        )
        if len(patch_matches.cells) == 1:
            patch_cell = patch_matches.cells[0]
            return result(
                patch_cell,
                "",
                {
                    "matching_cell_count": 1,
                    "matched_row": patch_matches.row_previews[0]
                    if patch_matches.row_previews
                    else "",
                    **carrier_detail,
                    "preimage_alias_rule_id": UK_REPLAY_TABLE_RELATING_ANCHOR_PREIMAGE_RULE_ID,
                    "preimage_alias_source_text": str(
                        selector.get("match_text") or ""
                    ),
                    "preimage_alias_live_text": str(patch_cell.text or ""),
                    "preimage_alias_kind": "uk_source_relating_anchor_exact_patch",
                    "preimage_alias_relating_text": str(
                        selector.get("relating_text") or ""
                    ),
                    "preimage_alias_candidate_count": 1,
                    # The source patch still replaces only ``match_text``;
                    # unlike a full-cell omission alias, the live cell text
                    # is evidence, not the replacement span.
                    "resolved_match_text": str(
                        selector.get("match_text") or ""
                    ),
                },
            )
    return result(
        None,
        reason,
        {
            "matching_cell_count": len(matches.cells),
            "matching_rows": tuple(matches.row_previews[:5]),
            **carrier_detail,
        },
    )


def _matching_uk_table_relating_cells(
    table: IRNode,
    *,
    column_index: int,
    relating_norm: str,
) -> UKTableCellMatches:
    matching_cells: list[IRNode] = []
    matching_rows: list[str] = []
    for row_cells in expanded_uk_table_rows(table):
        row_texts = [
            str(row_cells[col].text or "")
            for col in sorted(row_cells)
            if str(row_cells[col].text or "")
        ]
        if not any(_compact_normalized_text(text).find(relating_norm) >= 0 for text in row_texts):
            continue
        target_cell = row_cells.get(column_index)
        if target_cell is None:
            continue
        if not matching_cells or matching_cells[-1] is not target_cell:
            matching_cells.append(target_cell)
            matching_rows.append(" | ".join(row_texts)[:240])
    return UKTableCellMatches(cells=matching_cells, row_previews=matching_rows)


def resolve_unique_uk_table_entry_cells(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellsResolution:
    def result(
        cells: list[IRNode],
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellsResolution:
        return UKTableCellsResolution(cells=cells, reason_code=reason_code, detail=detail)

    raw_column_index = selector.get("column_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    if column_index is None:
        return result(
            [],
            "invalid_selector",
            {"column_index_raw": _uk_selector_raw_witness(raw_column_index)},
        )
    raw_labels = selector.get("entry_labels")
    if not isinstance(raw_labels, (list, tuple)) or not raw_labels:
        return result([], "invalid_selector", {})
    entry_labels = tuple(_compact_normalized_text(str(label or "")) for label in raw_labels)
    if column_index < 1 or not entry_labels or any(not label for label in entry_labels):
        return result([], "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    if len(tables) != 1:
        return result([], "table_not_unique", {"table_count": len(tables), **carrier_detail})

    matches_by_label: dict[str, list[_UKTableEntryCellMatch]] = {label: [] for label in entry_labels}
    for row_cells in expanded_uk_table_rows(tables[0]):
        row_texts = [
            str(row_cells[col].text or "")
            for col in sorted(row_cells)
            if str(row_cells[col].text or "")
        ]
        target_cell = row_cells.get(column_index)
        if target_cell is None:
            continue
        for label in entry_labels:
            if not any(_compact_normalized_text(text) == label for text in row_texts):
                continue
            row_preview = " | ".join(row_texts)[:240]
            if not matches_by_label[label] or matches_by_label[label][-1].cell is not target_cell:
                matches_by_label[label].append(_UKTableEntryCellMatch(target_cell, row_preview))

    missing = tuple(label for label, matches in matches_by_label.items() if not matches)
    ambiguous = tuple(label for label, matches in matches_by_label.items() if len(matches) > 1)
    if missing or ambiguous:
        return result(
            [],
            "entry_cells_not_unique",
            {
                "missing_entry_labels": missing,
                "ambiguous_entry_labels": ambiguous,
                "matching_rows": tuple(
                    match.row_preview
                    for matches in matches_by_label.values()
                    for match in matches[:2]
                )[:5],
                **carrier_detail,
            },
        )
    return result(
        [matches_by_label[label][0].cell for label in entry_labels],
        "",
        {
            "matching_cell_count": len(entry_labels),
            "matched_rows": tuple(matches_by_label[label][0].row_preview for label in entry_labels),
            **carrier_detail,
        },
    )


def resolve_unique_uk_table_relating_cells(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellsResolution:
    """Resolve every source-named relation row to one target-column cell.

    The source grammar carries a list of row anchors and a target column, but
    no replacement-row payload.  Resolution is therefore conservative: the
    selector declares either a relation-column scope or the source idiom's
    typed ``row_any_cell`` scope, each anchor must match exactly one physical
    row, and two anchors may not collapse onto one live cell (including
    through a rowspan).  The returned cells are still only a resolution
    witness; replay performs a complete preimage check before any cell is
    replaced.
    """
    def result(
        cells: list[IRNode],
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellsResolution:
        return UKTableCellsResolution(cells=cells, reason_code=reason_code, detail=detail)

    raw_column_index = selector.get("column_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    if column_index is None:
        return result(
            [],
            "invalid_selector",
            {"column_index_raw": _uk_selector_raw_witness(raw_column_index)},
        )
    relation_scope = str(selector.get("relation_scope") or "").strip()
    if relation_scope == "row_any_cell":
        relation_column_index = 0
    else:
        raw_relation_column_index = selector.get("relation_column_index")
        relation_column_index = (
            _uk_selector_integer(raw_relation_column_index)
            if raw_relation_column_index is not None
            else 0
        )
        if relation_column_index is None:
            return result(
                [],
                "invalid_selector",
                {
                    "relation_column_index_raw": _uk_selector_raw_witness(
                        raw_relation_column_index
                    )
                },
            )
    raw_anchors = selector.get("relating_texts")
    if (
        column_index < 1
        or (relation_column_index < 1 and relation_scope != "row_any_cell")
        or not isinstance(raw_anchors, (list, tuple))
        or len(raw_anchors) < 2
    ):
        return result([], "invalid_selector", {})

    anchor_variants: list[tuple[str, tuple[str, ...]]] = []
    for raw_anchor in raw_anchors:
        anchor = " ".join(str(raw_anchor or "").split()).strip()
        primary = _compact_normalized_text(anchor)
        if not primary:
            return result([], "invalid_selector", {})
        variants = list(_table_entry_article_tolerant_anchor_variants(anchor))
        # A source list may use the plural ``sections N`` while the live table
        # carries the singular ``section N`` (and vice versa).  Keep both as
        # typed selector variants; do not broaden to arbitrary substring
        # matching outside the selector's declared row/column scope.
        if primary.startswith("section"):
            remainder = anchor[len("section") :].lstrip()
            variants.extend(
                _table_entry_article_tolerant_anchor_variants(
                    f"sections {remainder}"
                )
            )
        anchor_variants.append(
            (anchor, tuple(dict.fromkeys(v for v in variants if v)))
        )

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail

    def resolve_table(table: IRNode) -> tuple[list[IRNode], list[str], str]:
        rows = expanded_uk_table_rows_with_physical_index(table)
        resolved_cells: list[IRNode] = []
        resolved_previews: list[str] = []
        for anchor, variants in anchor_variants:
            row_matches: list[tuple[int, IRNode, str]] = []
            for physical_index, row_cells in rows:
                target_cell = row_cells.get(column_index)
                if target_cell is None:
                    continue
                relation_cells = (
                    _unique_row_cells(row_cells)
                    if relation_scope == "row_any_cell"
                    else (
                        [row_cells[relation_column_index]]
                        if relation_column_index in row_cells
                        else []
                    )
                )
                if not any(
                    variant
                    and any(
                        _compact_normalized_text(cell.text or "").find(variant) >= 0
                        for cell in relation_cells
                    )
                    for variant in variants
                ):
                    continue
                preview = " | ".join(
                    str(row_cells[col].text or "")
                    for col in sorted(row_cells)
                    if str(row_cells[col].text or "")
                )[:240]
                row_matches.append((physical_index, target_cell, preview))
            if len(row_matches) != 1:
                return [], [], f"anchor_{'not_found' if not row_matches else 'not_unique'}:{anchor}"
            _physical_index, target_cell, preview = row_matches[0]
            if any(target_cell is existing for existing in resolved_cells):
                return [], [], f"anchors_share_cell:{anchor}"
            resolved_cells.append(target_cell)
            resolved_previews.append(preview)
        return resolved_cells, resolved_previews, ""

    if len(tables) != 1:
        candidate_tables: list[IRNode] = []
        candidate_details: list[tuple[str, ...]] = []
        for table in tables:
            cells, previews, reason = resolve_table(table)
            if cells and not reason:
                candidate_tables.append(table)
                candidate_details.append(tuple(previews))
        if len(candidate_tables) != 1:
            return result(
                [],
                "table_not_unique",
                {
                    "table_count": len(tables),
                    "anchor_filtered_table_count": len(candidate_tables),
                    "anchor_filtered_rows": candidate_details[:3],
                    **carrier_detail,
                },
            )
        tables = candidate_tables
        carrier_detail = {
            **carrier_detail,
            "table_carrier": "anchor_filtered_descendant_table",
            "candidate_table_count": len(table_selection.tables),
            "anchor_filtered_table_count": 1,
        }

    cells, previews, reason = resolve_table(tables[0])
    if reason:
        reason_code, _, anchor = reason.partition(":")
        return result(
            [],
            reason_code,
            {
                "failed_anchor": anchor,
                "relating_anchor_count": len(anchor_variants),
                "matched_rows": tuple(previews),
                **carrier_detail,
            },
        )
    return result(
        cells,
        "",
        {
            "matching_cell_count": len(cells),
            "matched_rows": tuple(previews),
            "relation_scope": relation_scope or "column",
            **(
                {"relation_column_index": relation_column_index}
                if relation_scope != "row_any_cell"
                else {}
            ),
            "target_column_index": column_index,
            "preimage_texts": tuple(str(cell.text or "") for cell in cells),
            **carrier_detail,
        },
    )


def resolve_unique_uk_table_entry_text_cell(
    node: IRNode,
    selector: dict[str, Any],
    *,
    _full_cell_prefix_stem: str = "",
    _full_cell_prefix_context: str = "",
) -> UKTableCellResolution:
    def result(
        cell: IRNode | None,
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(cell=cell, reason_code=reason_code, detail=detail)

    match_norm = _compact_normalized_text(str(selector.get("match_text") or ""))
    selector_mode = str(selector.get("selector_mode") or "")
    relating_norm = _compact_normalized_text(str(selector.get("relating_text") or ""))
    entry_label_norm = _compact_normalized_text(str(selector.get("entry_label") or ""))
    if not match_norm or (
        selector_mode == "unique_relating_text" and not relating_norm
    ) or (selector_mode == "unique_entry_text" and not entry_label_norm):
        return result(None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    candidate_tables = tables
    if len(candidate_tables) != 1:
        filtered_tables: list[IRNode] = []
        filtered_rows: list[str] = []
        for candidate_table in candidate_tables:
            candidate_matches = _matching_uk_table_entry_text_cells(
                candidate_table,
                selector_mode=selector_mode,
                match_norm=match_norm,
                relating_norm=relating_norm,
                entry_label_norm=entry_label_norm,
                full_cell_prefix_stem=_full_cell_prefix_stem,
                full_cell_prefix_context=_full_cell_prefix_context,
            )
            if len(candidate_matches.cells) == 1:
                filtered_tables.append(candidate_table)
                filtered_rows.extend(candidate_matches.row_previews[:1])
        if len(filtered_tables) != 1:
            return result(
                None,
                "table_not_unique",
                {
                    "table_count": len(candidate_tables),
                    "anchor_filtered_table_count": len(filtered_tables),
                    "anchor_filtered_rows": tuple(filtered_rows[:5]),
                    **carrier_detail,
                },
            )
        candidate_tables = filtered_tables
        carrier_detail = {
            **carrier_detail,
            "table_carrier": "anchor_filtered_descendant_table",
            "candidate_table_count": len(tables),
            "anchor_filtered_table_count": 1,
        }

    matches = _matching_uk_table_entry_text_cells(
        candidate_tables[0],
        selector_mode=selector_mode,
        match_norm=match_norm,
        relating_norm=relating_norm,
        entry_label_norm=entry_label_norm,
        full_cell_prefix_stem=_full_cell_prefix_stem,
        full_cell_prefix_context=_full_cell_prefix_context,
    )
    if len(matches.cells) == 1:
        return result(
            matches.cells[0],
            "",
            {
                "matching_cell_count": 1,
                "matched_row": matches.row_previews[0] if matches.row_previews else "",
                **carrier_detail,
            },
        )
    reason = "cell_text_not_found" if not matches.cells else "cell_text_ambiguous"
    return result(
        None,
        reason,
        {
            "matching_cell_count": len(matches.cells),
            "matching_rows": tuple(matches.row_previews[:5]),
            **carrier_detail,
        },
    )


def _matching_uk_table_entry_text_cells(
    table: IRNode,
    *,
    selector_mode: str,
    match_norm: str,
    relating_norm: str,
    entry_label_norm: str,
    full_cell_prefix_stem: str = "",
    full_cell_prefix_context: str = "",
) -> UKTableCellMatches:
    matching_cells: list[IRNode] = []
    matching_rows: list[str] = []
    for row_cells in expanded_uk_table_rows(table):
        row_texts = [
            str(row_cells[col].text or "")
            for col in sorted(row_cells)
            if str(row_cells[col].text or "")
        ]
        if selector_mode == "unique_relating_text" and not any(
            _compact_normalized_text(text).find(relating_norm) >= 0
            or _compact_normalized_text(text).find(match_norm) >= 0
            for text in row_texts
        ):
            continue
        if selector_mode == "unique_entry_text" and not any(
            _compact_normalized_text(text) == entry_label_norm for text in row_texts
        ):
            continue
        for cell in row_cells.values():
            cell_norm = _compact_normalized_text(cell.text or "")
            if selector_mode == "unique_table_text":
                if full_cell_prefix_stem:
                    if not _uk_table_cell_citation_prefix_matches(
                        str(cell.text or ""),
                        full_cell_prefix_stem,
                        full_cell_prefix_context,
                    ):
                        continue
                elif cell_norm != match_norm:
                    continue
            elif cell_norm.find(match_norm) < 0:
                continue
            if not matching_cells or matching_cells[-1] is not cell:
                matching_cells.append(cell)
                matching_rows.append(" | ".join(row_texts)[:240])
    return UKTableCellMatches(cells=matching_cells, row_previews=matching_rows)


def resolve_unique_uk_table_entry_cell(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellResolution:
    def result(
        cell: IRNode | None,
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(cell=cell, reason_code=reason_code, detail=detail)

    raw_column_index = selector.get("column_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    if column_index is None:
        return result(
            None,
            "invalid_selector",
            {"column_index_raw": _uk_selector_raw_witness(raw_column_index)},
        )
    entry_label_norm = _compact_normalized_text(str(selector.get("entry_label") or ""))
    if column_index < 1 or not entry_label_norm:
        return result(None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    if len(tables) != 1:
        return result(None, "table_not_unique", {"table_count": len(tables), **carrier_detail})

    matching_cells: list[IRNode] = []
    matching_rows: list[str] = []
    for row_cells in expanded_uk_table_rows(tables[0]):
        if not any(
            _compact_normalized_text(cell.text or "") == entry_label_norm
            for cell in row_cells.values()
        ):
            continue
        target_cell = row_cells.get(column_index)
        if target_cell is None:
            continue
        if not matching_cells or matching_cells[-1] is not target_cell:
            matching_cells.append(target_cell)
            matching_rows.append(
                " | ".join(
                    str(row_cells[col].text or "")
                    for col in sorted(row_cells)
                    if str(row_cells[col].text or "")
                )[:240]
            )
    if len(matching_cells) == 1:
        return result(
            matching_cells[0],
            "",
            {
                "matching_cell_count": 1,
                "matched_row": matching_rows[0] if matching_rows else "",
                **carrier_detail,
            },
        )
    reason = "entry_cell_not_found" if not matching_cells else "entry_cell_ambiguous"
    return result(
        None,
        reason,
        {
            "matching_cell_count": len(matching_cells),
            "matching_rows": tuple(matching_rows[:5]),
            **carrier_detail,
        },
    )


def resolve_unique_uk_table_column_text_cell(
    node: IRNode,
    selector: dict[str, Any],
    *,
    _full_cell_prefix_stem: str = "",
    _full_cell_prefix_context: str = "",
) -> UKTableCellResolution:
    def result(
        cell: IRNode | None,
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(cell=cell, reason_code=reason_code, detail=detail)

    raw_column_index = selector.get("column_index")
    raw_row_index = selector.get("row_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    row_index = (
        _uk_selector_integer(raw_row_index)
        if raw_row_index is not None
        else 0
    )
    if column_index is None or row_index is None:
        return result(
            None,
            "invalid_selector",
            {
                "column_index_raw": _uk_selector_raw_witness(raw_column_index),
                "row_index_raw": _uk_selector_raw_witness(raw_row_index),
            },
        )
    row_index_mode = str(selector.get("row_index_mode") or "")
    match_norm = _compact_normalized_text(str(selector.get("match_text") or ""))
    full_cell_match = str(selector.get("match_scope") or "") == "full_cell"
    if column_index < 1 or not match_norm:
        return result(None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    candidate_tables = tables
    if len(candidate_tables) != 1:
        filtered_tables: list[IRNode] = []
        filtered_rows: list[str] = []
        for candidate_table in candidate_tables:
            candidate_matches = _matching_uk_table_column_text_cells(
                candidate_table,
                column_index=column_index,
                row_index=row_index,
                row_index_mode=row_index_mode,
                match_norm=match_norm,
                full_cell_match=full_cell_match,
                full_cell_prefix_stem=_full_cell_prefix_stem,
                full_cell_prefix_context=_full_cell_prefix_context,
            )
            if len(candidate_matches.cells) == 1:
                filtered_tables.append(candidate_table)
                filtered_rows.extend(candidate_matches.row_previews[:1])
        if len(filtered_tables) != 1:
            return result(
                None,
                "table_not_unique",
                {
                    "table_count": len(candidate_tables),
                    "anchor_filtered_table_count": len(filtered_tables),
                    "anchor_filtered_rows": tuple(filtered_rows[:5]),
                    **carrier_detail,
                },
            )
        candidate_tables = filtered_tables
        carrier_detail = {
            **carrier_detail,
            "table_carrier": "anchor_filtered_descendant_table",
            "candidate_table_count": len(tables),
            "anchor_filtered_table_count": 1,
        }

    matches = _matching_uk_table_column_text_cells(
        candidate_tables[0],
        column_index=column_index,
        row_index=row_index,
        row_index_mode=row_index_mode,
        match_norm=match_norm,
        full_cell_match=full_cell_match,
        full_cell_prefix_stem=_full_cell_prefix_stem,
        full_cell_prefix_context=_full_cell_prefix_context,
    )
    if len(matches.cells) == 1:
        return result(
            matches.cells[0],
            "",
            {
                "matching_cell_count": 1,
                "matched_row": matches.row_previews[0] if matches.row_previews else "",
                **carrier_detail,
            },
        )
    reason = "cell_text_not_found" if not matches.cells else "cell_text_ambiguous"
    return result(
        None,
        reason,
        {
            "matching_cell_count": len(matches.cells),
            "matching_rows": tuple(matches.row_previews[:5]),
            **carrier_detail,
        },
    )


def _matching_uk_table_column_text_cells(
    table: IRNode,
    *,
    column_index: int,
    row_index: int = 0,
    row_index_mode: str = "",
    match_norm: str,
    full_cell_match: bool = False,
    full_cell_prefix_stem: str = "",
    full_cell_prefix_context: str = "",
) -> UKTableCellMatches:
    matching_cells: list[IRNode] = []
    matching_rows: list[str] = []
    for physical_row_index, row_cells in expanded_uk_table_rows_with_physical_index(table):
        if row_index >= 1:
            if row_index_mode == "first_column_label":
                first_cell = row_cells.get(1)
                if first_cell is None or _compact_normalized_text(first_cell.text or "") != str(row_index):
                    continue
            elif physical_row_index + 1 != row_index:
                continue
        target_cell = row_cells.get(column_index)
        if target_cell is None:
            continue
        cell_norm = _compact_normalized_text(target_cell.text or "")
        if full_cell_prefix_stem:
            if not full_cell_match or not _uk_table_cell_citation_prefix_matches(
                str(target_cell.text or ""),
                full_cell_prefix_stem,
                full_cell_prefix_context,
            ):
                continue
        elif full_cell_match and cell_norm != match_norm:
            continue
        if not full_cell_match and cell_norm.find(match_norm) < 0:
            continue
        if not matching_cells or matching_cells[-1] is not target_cell:
            matching_cells.append(target_cell)
            matching_rows.append(
                " | ".join(
                    str(row_cells[col].text or "")
                    for col in sorted(row_cells)
                    if str(row_cells[col].text or "")
                )[:240]
            )
    return UKTableCellMatches(cells=matching_cells, row_previews=matching_rows)


def _resolve_uk_table_entry_inline_cell_exact(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellResolution:
    """Resolve a source-owned "nth entry in column N relating to X" table cell."""
    def result(
        cell: IRNode | None,
        reason_code: str,
        detail: dict[str, Any],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(cell=cell, reason_code=reason_code, detail=detail)

    selector_mode = str(selector.get("selector_mode") or "")
    if selector_mode == "unique_column_text":
        return resolve_unique_uk_table_column_text_cell(node, selector)
    if selector_mode == "unique_relating_cell":
        return resolve_unique_uk_table_relating_cell(node, selector)
    if selector_mode in {"unique_relating_text", "unique_entry_text"}:
        return resolve_unique_uk_table_entry_text_cell(node, selector)
    if selector_mode == "unique_table_text":
        return resolve_unique_uk_table_entry_text_cell(node, selector)
    if selector_mode == "unique_entry_cell":
        return resolve_unique_uk_table_entry_cell(node, selector)

    raw_column_index = selector.get("column_index")
    raw_entry_index = selector.get("entry_index")
    column_index = (
        _uk_selector_integer(raw_column_index)
        if raw_column_index is not None
        else 0
    )
    entry_index = (
        _uk_selector_integer(raw_entry_index)
        if raw_entry_index is not None
        else 0
    )
    if column_index is None or entry_index is None:
        return result(
            None,
            "invalid_selector",
            {
                "column_index_raw": _uk_selector_raw_witness(raw_column_index),
                "entry_index_raw": _uk_selector_raw_witness(raw_entry_index),
            },
        )
    relating_norm = _compact_normalized_text(str(selector.get("relating_text") or ""))
    if column_index < 1 or entry_index < 1 or not relating_norm:
        return result(None, "invalid_selector", {})

    table_selection = uk_table_selector_tables(node, selector)
    tables = table_selection.tables
    carrier_detail = table_selection.detail
    if len(tables) != 1:
        return result(None, "table_not_unique", {"table_count": len(tables), **carrier_detail})

    matching_cells: list[IRNode] = []
    matching_rows: list[str] = []
    for row_cells in expanded_uk_table_rows(tables[0]):
        target_cell = row_cells.get(column_index)
        if target_cell is None:
            continue
        relation_cells = [
            cell
            for col, cell in sorted(row_cells.items())
            if col < column_index and _compact_normalized_text(cell.text or "").find(relating_norm) >= 0
        ]
        if not relation_cells:
            continue
        if not matching_cells or matching_cells[-1] is not target_cell:
            matching_cells.append(target_cell)
            matching_rows.append(
                " | ".join(
                    str(row_cells[col].text or "")
                    for col in sorted(row_cells)
                    if str(row_cells[col].text or "")
                )[:240]
            )
    if len(matching_cells) < entry_index:
        return result(
            None,
            "entry_not_found",
            {
                "matching_entry_count": len(matching_cells),
                "matching_rows": tuple(matching_rows[:5]),
                **carrier_detail,
            },
        )
    return result(
        matching_cells[entry_index - 1],
        "",
        {
            "matching_entry_count": len(matching_cells),
            "matched_row": matching_rows[entry_index - 1] if entry_index - 1 < len(matching_rows) else "",
            **carrier_detail,
        },
    )


def _uk_table_cell_statutory_alias_candidates(
    selector: dict[str, Any],
) -> tuple[tuple[str, str], ...]:
    """Return exact, source-witnessed statutory citation aliases.

    A few UK source tables cite a Finance Act by its drafting abbreviation while
    the earlier live table row spells out the same title.  This helper operates
    only on the already-typed full-cell selector; it never scans source prose or
    authorizes a mutation.  The caller still requires one unique live cell for
    each candidate and records the chosen preimage as evidence.
    """
    if str(selector.get("selector_mode") or "") not in {
        "unique_column_text",
        "unique_table_text",
    }:
        return ()
    if str(selector.get("match_scope") or "") != "full_cell":
        return ()
    if not bool(selector.get("source_names_containing_target")):
        return ()
    if not str(selector.get("source_parent_mode") or "").strip():
        return ()
    if str(selector.get("table_column_entry_action") or "") not in {
        "delete_entry_text",
        "replace_entry_text",
        "substitute_entry_text",
    }:
        return ()

    source_text = " ".join(str(selector.get("match_text") or "").split()).strip()
    if not source_text:
        return ()
    source_folded = source_text.casefold()
    candidates: list[tuple[str, str]] = []
    # Longest form first so ``FA (No. 2) YYYY`` cannot be consumed as ``FA YYYY``.
    for abbreviation, title_prefix in (
        ("FA (No. 2)", "the Finance (No. 2) Act"),
        ("FA", "the Finance Act"),
    ):
        abbreviation_folded = abbreviation.casefold()
        start = source_folded.find(abbreviation_folded)
        if start < 0:
            continue
        if source_folded.find(abbreviation_folded, start + 1) >= 0:
            # More than one abbreviation would require a structured citation
            # list parser; do not rewrite only one occurrence.
            return ()
        before = source_text[start - 1] if start else " "
        after_abbreviation = start + len(abbreviation)
        if before.isalnum() or after_abbreviation >= len(source_text):
            continue
        year_start = after_abbreviation
        while year_start < len(source_text) and source_text[year_start].isspace():
            year_start += 1
        year = source_text[year_start : year_start + 4]
        if len(year) != 4 or not year.isdecimal():
            continue
        year_end = year_start + 4
        if year_end < len(source_text) and source_text[year_end].isalnum():
            continue
        full_title = f"{title_prefix} {year}"
        replacement = source_text[:start] + full_title + source_text[year_end:]
        if replacement != source_text:
            candidates.append((replacement, abbreviation))

    # A source-local ``that Act``/``that Schedule`` is already a typed witness
    # on the selector.  Offer only the exact witnessed citation and the two
    # stable UK abbreviations used by the same table family; replay still
    # requires one unique live cell for exactly one candidate.
    deictic_reference = " ".join(
        str(selector.get("source_deictic_reference") or "").split()
    ).strip(" ,;.")
    deictic_kind = str(selector.get("source_deictic_antecedent_kind") or "").strip()
    if deictic_reference and deictic_kind in {"act", "schedule"}:
        deictic_token = "Act" if deictic_kind == "act" else "Schedule"
        deictic_pattern = _uk_table_deictic_that_pattern(deictic_token)
        if deictic_pattern.search(source_text):
            direct = deictic_pattern.sub(deictic_reference, source_text)
            if direct != source_text:
                candidates.append((direct, f"source_deictic_{deictic_kind}"))
            if deictic_kind == "act":
                if re.search(
                    r"\bIncome\s+and\s+Corporation\s+Taxes\s+Act\s+1988\b",
                    deictic_reference,
                    flags=re.I,
                ):
                    candidates.append(
                        (
                            deictic_pattern.sub("ICTA", source_text),
                            "source_deictic_icta_abbreviation",
                        )
                    )
                elif re.search(
                    r"\bTaxation\s+of\s+Chargeable\s+Gains\s+Act\s+1992\b",
                    deictic_reference,
                    flags=re.I,
                ):
                    candidates.extend(
                        [
                            (
                                deictic_pattern.sub("the 1992 Act", source_text),
                                "source_deictic_1992_act_abbreviation",
                            ),
                        (
                            deictic_pattern.sub("TCGA 1992", source_text),
                            "source_deictic_tcga_abbreviation",
                        ),
                        ]
                    )
    # Preserve deterministic order while avoiding a duplicate direct candidate
    # when the source already uses a form also emitted by the alias family.
    candidates = list(dict.fromkeys(candidates))
    return tuple(candidates)


def _uk_table_cell_statutory_prefix_stem(selector: dict[str, Any]) -> str:
    """Return a source-owned singular citation stem, if one was carried."""
    if str(selector.get("source_table_alias_rule_id") or "") != (
        UK_TABLE_CELL_SOURCE_ALIAS_RULE_ID
    ):
        return ""
    if str(selector.get("source_table_alias_match_mode") or "") != (
        "statutory_citation_prefix"
    ):
        return ""
    return " ".join(
        str(selector.get("source_table_alias_match_stem") or "").split()
    ).strip()


def resolve_uk_table_entry_inline_cell(
    node: IRNode,
    selector: dict[str, Any],
) -> UKTableCellResolution:
    """Resolve a typed table-cell selector, with one exact alias recovery lane."""
    primary = _resolve_uk_table_entry_inline_cell_exact(node, selector)
    if primary.cell is not None:
        return primary

    aliases = _uk_table_cell_statutory_alias_candidates(selector)
    prefix_stem = _uk_table_cell_statutory_prefix_stem(selector)
    prefix_context = " ".join(
        str(selector.get("source_table_alias_match_context") or "").split()
    ).strip()
    if not aliases and not prefix_stem:
        return primary
    alias_texts = tuple(alias_text for alias_text, _abbreviation in aliases)

    def unresolved_with_alias_attempt(
        resolutions: tuple[dict[str, Any], ...],
    ) -> UKTableCellResolution:
        return UKTableCellResolution(
            cell=None,
            reason_code=primary.reason_code,
            detail={
                **primary.detail,
                "preimage_alias_candidates": alias_texts,
                "preimage_alias_candidate_resolutions": resolutions,
                "preimage_alias_status": "not_unique",
            },
        )

    # An exact source spelling that is already ambiguous must stay ambiguous;
    # an alias may not hide duplicate native cells or pick one by iteration order.
    if primary.reason_code == "cell_text_ambiguous":
        return unresolved_with_alias_attempt(
            tuple(
                {
                    "match_text": alias_text,
                    "abbreviation": abbreviation,
                    "reason_code": "native_match_ambiguous",
                }
                for alias_text, abbreviation in aliases
            )
        )

    matches: list[tuple[str, str, UKTableCellResolution]] = []
    resolutions: list[dict[str, Any]] = []
    for alias_text, abbreviation in aliases:
        alias_selector = dict(selector)
        alias_selector["match_text"] = alias_text
        alias_result = _resolve_uk_table_entry_inline_cell_exact(node, alias_selector)
        resolutions.append(
            {
                "match_text": alias_text,
                "abbreviation": abbreviation,
                "reason_code": alias_result.reason_code,
                "matching_cell_count": alias_result.detail.get("matching_cell_count", 0),
            }
        )
        if alias_result.cell is not None:
            matches.append((alias_text, abbreviation, alias_result))
    if len(matches) != 1:
        # A typed citation-prefix lane is considered only after the exact
        # source aliases had no unique result.  It cannot override a duplicate
        # exact alias or a native ambiguity.
        if len(matches) == 0 and prefix_stem:
            prefix_result: UKTableCellResolution
            selector_mode = str(selector.get("selector_mode") or "")
            if selector_mode == "unique_column_text":
                prefix_result = resolve_unique_uk_table_column_text_cell(
                    node,
                    selector,
                    _full_cell_prefix_stem=prefix_stem,
                    _full_cell_prefix_context=prefix_context,
                )
            elif selector_mode == "unique_table_text":
                prefix_result = resolve_unique_uk_table_entry_text_cell(
                    node,
                    selector,
                    _full_cell_prefix_stem=prefix_stem,
                    _full_cell_prefix_context=prefix_context,
                )
            else:
                prefix_result = UKTableCellResolution(
                    cell=None,
                    reason_code="unsupported_prefix_selector",
                    detail={},
                )
            if prefix_result.cell is not None:
                live_text = str(prefix_result.cell.text or "")
                return UKTableCellResolution(
                    cell=prefix_result.cell,
                    reason_code="",
                    detail={
                        **prefix_result.detail,
                        "preimage_alias_rule_id": UK_REPLAY_TABLE_CELL_STATUTORY_ALIAS_PREIMAGE_RULE_ID,
                        "preimage_alias_source_text": str(
                            selector.get("match_text") or ""
                        ),
                        "preimage_alias_live_text": live_text,
                        "preimage_alias_kind": "uk_source_statutory_citation_prefix",
                        "preimage_alias_match_stem": prefix_stem,
                        "preimage_alias_match_context": prefix_context,
                        "preimage_alias_candidate_count": 1,
                        "resolved_match_text": live_text,
                    },
                )
            resolutions.append(
                {
                    "match_text": prefix_stem,
                    "abbreviation": "uk_source_statutory_citation_prefix",
                    "reason_code": prefix_result.reason_code,
                    "matching_cell_count": prefix_result.detail.get(
                        "matching_cell_count", 0
                    ),
                }
            )
        return unresolved_with_alias_attempt(tuple(resolutions))
    alias_text, abbreviation, alias_result = matches[0]
    alias_kind = (
        "uk_finance_act_abbreviation"
        if abbreviation.startswith("FA")
        else "uk_source_deictic_statutory_reference"
    )
    return UKTableCellResolution(
        cell=alias_result.cell,
        reason_code="",
        detail={
            **alias_result.detail,
            "preimage_alias_rule_id": UK_REPLAY_TABLE_CELL_STATUTORY_ALIAS_PREIMAGE_RULE_ID,
            "preimage_alias_source_text": str(selector.get("match_text") or ""),
            "preimage_alias_live_text": alias_text,
            "preimage_alias_kind": alias_kind,
            "preimage_alias_abbreviation": abbreviation,
            "preimage_alias_candidate_count": len(matches),
            "resolved_match_text": alias_text,
        },
    )
