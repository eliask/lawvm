"""UK replay helpers for source-owned schedule-list entries.

This module owns replay-time application for UK schedule-list-entry effects and
related table-backed schedule entry rows. The methods emit existing replay
adjudications and do not change legal semantics relative to the monolithic
executor implementation.
"""

from dataclasses import dataclass
import re
from lawvm.core.regex_safety import compile_classifier_regex
from typing import Any, NamedTuple, Protocol

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.tree_ops import with_children
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.addressing import _uk_kind_value
from lawvm.uk_legislation.apply_rebuild import uk_with_attr_pop
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult
from lawvm.uk_legislation.replay_table_geometry import (
    expanded_uk_table_rows_with_physical_index,
    strip_uk_identity_attrs_recursive,
)
from lawvm.uk_legislation.replay_text import (
    _compact_normalized_text,
    _compact_numbered_schedule_entry_text,
    _compact_numbered_schedule_entry_text_without_article,
    _compact_schedule_entry_anchor_with_citation_short_title,
    _compact_schedule_entry_anchor_without_article,
    _schedule_entry_parenthetical_paragraph_anchor,
)
from lawvm.uk_legislation.uk_grafter import _clean_num

_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_anchor_unresolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_UNRESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_repeal_unresolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_RESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_repeal_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_replace_unresolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_RESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_replace_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_PREFIX_NORMALIZED_RULE_ID = (
    "uk_replay_schedule_list_entry_anchor_prefix_normalized"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_ARTICLE_NORMALIZED_RULE_ID = (
    "uk_replay_schedule_list_entry_anchor_article_normalized"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_PARENTHETICAL_PARAGRAPH_RULE_ID = (
    "uk_replay_schedule_list_entry_anchor_parenthetical_paragraph_normalized"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_GROUP_ANCHOR_RULE_ID = (
    "uk_replay_schedule_list_entry_group_anchor_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_NESTED_ANCHOR_RULE_ID = (
    "uk_replay_schedule_list_entry_nested_anchor_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_ORDINAL_RULE_ID = (
    "uk_replay_schedule_list_entry_anchor_ordinal_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_OFFENCE_DEFINITION_ANCHOR_RULE_ID = (
    "uk_replay_schedule_list_entry_offence_definition_anchor_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_ALPHABETICAL_POSITION_RULE_ID = (
    "uk_replay_schedule_list_entry_alphabetical_position_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_END_POSITION_RULE_ID = (
    "uk_replay_schedule_list_entry_end_position_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_BEGINNING_POSITION_RULE_ID = (
    "uk_replay_schedule_list_entry_beginning_position_resolved"
)
_UK_REPLAY_CONNECTOR_PRECEDING_CHILD_INSERT_RULE_ID = (
    "uk_replay_connector_preceding_child_list_entry_insert_resolved"
)
_UK_DEFINITION_LIST_END_PLACEMENT_FAMILIES = frozenset(
    {
        "definition_list_end_from_source_range",
        "definition_list_end_from_direct_source_row",
    }
)
_UK_LIST_BEGINNING_PLACEMENT_FAMILY = "list_beginning_from_explicit_source"
_TYPE_LABEL_ANCHOR_RE = compile_classifier_regex(r"\s*Type\s+(?P<label>[0-9A-Z]{1,4})\s*", re.I, classifier_id="uk_legislation.replay_schedule_list_apply.type_label_anchor_re", enable_prefilter=True)
_TYPE_LABEL_ENTRY_START_RE = compile_classifier_regex(
    r"^\s*Type\s+(?P<label>[0-9A-Z]{1,4})(?![0-9A-Z])\b",
    re.I,
    classifier_id="uk_legislation.replay_schedule_list_apply.type_label_entry_start_re",
    enable_prefilter=True,
)


@dataclass(frozen=True)
class _GroupedScheduleEntryRow:
    group_index: int
    group: IRNode
    child_index: int
    child: IRNode


class _ScheduleListEntryRow(NamedTuple):
    parent: IRNode
    index: int
    child: IRNode
    heading_text: str = ""


class _ScheduleListEntryAnchorMatch(NamedTuple):
    rows: list[_ScheduleListEntryRow]
    mode: str


_OFFENCE_DEFINITION_ANCHOR_SOURCE_FORM = (
    "entry_requiring_offence_definitions_section_22"
)
_OFFENCE_DEFINITION_ANCHOR_REQUIRED_TERMS = (
    "offence",
    "above definitions",
    "way or ways",
    "construed without regard",
    "section",
)
_OFFENCE_DEFINITION_ANCHOR_ACT_FORMS = (
    "criminal law act 1977",
    "magistrates courts act 1980",
)
_SCHEDULE_LIST_ENTRY_TRANSPARENT_WRAPPER_KINDS = frozenset(
    {"crossheading", "pgroup", "p1group", "pblock"}
)


def _nested_schedule_list_entry_rows(carrier: IRNode) -> list[_ScheduleListEntryRow]:
    """Return entries below source-transparent schedule heading wrappers.

    UK schedules commonly carry definition entries below one or more
    ``crossheading``/``p1group``/``pblock`` wrappers.  The source instruction
    still names a sibling entry in the schedule list; those presentation
    wrappers are not a new legal target.  Walk only the bounded wrapper family,
    retain each entry's physical parent for copy-on-write mutation, and carry
    the nearest crossheading text so a source-qualified anchor can prove which
    group it names.  Other node kinds are deliberately opaque: a broad
    descendant walk would turn a schedule target into an unowned search.
    """
    rows: list[_ScheduleListEntryRow] = []

    def visit(parent: IRNode, heading_text: str) -> None:
        for index, child in enumerate(parent.children):
            kind = _uk_kind_value(child.kind)
            if kind == "schedule_entry":
                rows.append(
                    _ScheduleListEntryRow(
                        parent=parent,
                        index=index,
                        child=child,
                        heading_text=heading_text,
                    )
                )
                continue
            if kind not in _SCHEDULE_LIST_ENTRY_TRANSPARENT_WRAPPER_KINDS:
                continue
            child_heading = heading_text
            if kind == "crossheading" and _compact_normalized_text(child.text):
                child_heading = child.text
            visit(child, child_heading)

    for child in carrier.children:
        if _uk_kind_value(child.kind) in _SCHEDULE_LIST_ENTRY_TRANSPARENT_WRAPPER_KINDS:
            child_heading = child.text if _uk_kind_value(child.kind) == "crossheading" else ""
            visit(child, child_heading)
    return rows


def _offence_definition_anchor_matches(text: str) -> bool:
    compact = _compact_normalized_text(text)
    if not compact:
        return False
    if any(
        _compact_normalized_text(term) not in compact
        for term in _OFFENCE_DEFINITION_ANCHOR_REQUIRED_TERMS
    ):
        return False
    return any(_compact_normalized_text(form) in compact for form in _OFFENCE_DEFINITION_ANCHOR_ACT_FORMS)


def _offence_definition_anchor_rows(carrier: IRNode) -> list[_ScheduleListEntryRow]:
    """Collect schedule entries under the source-named transparent wrappers.

    The selector owns the construction family; this traversal only follows
    the bounded schedule/crossheading/list wrappers and returns each entry's
    physical parent so a successful insert cannot flatten or retarget a group.
    """
    rows: list[_ScheduleListEntryRow] = []

    def visit(parent: IRNode) -> None:
        for index, child in enumerate(parent.children):
            kind = _uk_kind_value(child.kind)
            if kind == "schedule_entry":
                rows.append(_ScheduleListEntryRow(parent=parent, index=index, child=child))
            elif kind in _SCHEDULE_LIST_ENTRY_TRANSPARENT_WRAPPER_KINDS:
                visit(child)

    visit(carrier)
    return rows


class _ScheduleListEntryParentDeleteGroup(NamedTuple):
    parent: IRNode
    indices: list[int]


class _ScheduleTableAnchorRowMatch(NamedTuple):
    row_index: int
    match_mode: str
    row_preview: str


class _ScheduleListReplaySelf(Protocol):
    @property
    def adjudications_out(self) -> list[CompileAdjudication]: ...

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

    def _record_children_splice_mutation_event(
        self,
        *,
        container: IRNode,
        helper: str,
        outcome: str,
        reason_code: str,
    ) -> None: ...

    def _target_under_repealed_prefix(self, target: LegalAddress) -> bool: ...


def _replace_schedule_list_children_with_event(
    self: _ScheduleListReplaySelf,
    *,
    container: IRNode,
    children: list[IRNode],
    helper: str,
    outcome: str,
    reason_code: str,
    mark_structure_mutation: bool = True,
) -> None:
    # PR3 (audit XJUR-02 / AGENTS.md §2.3): copy-on-write splice. Build a new
    # container with the supplied children, then thread the new container up to
    # the statute root via ``_replace_ancestor_chain``. The chain helper clears
    # the eID lookup index atomically; the structure mutation serial is bumped
    # (and node-reference caches cleared) when ``mark_structure_mutation`` is
    # True, matching the previous in-place semantics. The downstream
    # ``_record_children_splice_mutation_event`` is given the NEW container so
    # its ``_tree_path_for_mutable_node`` lookup resolves against the rebuilt
    # tree rather than the detached OLD container reference.
    new_container = with_children(container, children)
    if not self._replace_ancestor_chain(container, new_container):
        return
    if mark_structure_mutation:
        self._note_structure_mutation()
    self._record_children_splice_mutation_event(
        container=new_container,
        helper=helper,
        outcome=outcome,
        reason_code=reason_code,
    )


_UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ROWS_INSERT_RESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_table_rows_insert_resolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ROWS_INSERT_UNRESOLVED_RULE_ID = (
    "uk_replay_schedule_list_entry_table_rows_insert_unresolved"
)
_UK_REPLAY_SCHEDULE_TABLE_END_ROWS_INSERT_RESOLVED_RULE_ID = (
    "uk_replay_schedule_table_end_rows_insert_resolved"
)
_UK_REPLAY_SCHEDULE_TABLE_END_ROWS_INSERT_UNRESOLVED_RULE_ID = (
    "uk_replay_schedule_table_end_rows_insert_unresolved"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ANCHOR_CITATION_SHORT_TITLE_RULE_ID = (
    "uk_replay_schedule_list_entry_table_anchor_citation_short_title_normalized"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_PARENTHETICAL_PARAGRAPH_RULE_ID = (
    "uk_replay_schedule_list_entry_repeal_parenthetical_paragraph_normalized"
)
_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_NUMBERED_ANCHOR_RULE_ID = (
    "uk_replay_schedule_list_entry_repeal_numbered_anchor_normalized"
)


def _schedule_table_detail(
    op: LegalOperation,
    target: LegalAddress,
    selector: dict[str, Any],
    *,
    blocking: bool,
    **extra: Any,
) -> dict[str, Any]:
    return uk_replay_action_target_detail(
        op,
        target,
        blocking=blocking,
        selector=dict(selector),
        family="source_table_elaboration",
        **extra,
    )


def _schedule_entry_detail(
    op: LegalOperation,
    target: LegalAddress,
    selector: dict[str, Any],
    *,
    blocking: bool,
    **extra: Any,
) -> dict[str, Any]:
    return uk_replay_action_target_detail(
        op,
        target,
        blocking=blocking,
        selector=dict(selector),
        family="source_schedule_list_entry_elaboration",
        **extra,
    )


class UKReplayScheduleListApplyMixin:
    adjudications_out: list[CompileAdjudication]

    def _insert_schedule_list_entry_table_rows(
        self: _ScheduleListReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        direction = str(selector.get("direction") or "")
        is_end_insert = direction == "end"
        unresolved_rule_id = (
            _UK_REPLAY_SCHEDULE_TABLE_END_ROWS_INSERT_UNRESOLVED_RULE_ID
            if is_end_insert
            else _UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ROWS_INSERT_UNRESOLVED_RULE_ID
        )
        resolved_rule_id = (
            _UK_REPLAY_SCHEDULE_TABLE_END_ROWS_INSERT_RESOLVED_RULE_ID
            if is_end_insert
            else _UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ROWS_INSERT_RESOLVED_RULE_ID
        )
        if _uk_kind_value(new_node.kind) != "table":
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=unresolved_rule_id,
                message="UK replay skipped schedule-list table-row insert: payload was not a table.",
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="payload_not_table",
                    payload_kind=_uk_kind_value(new_node.kind),
                ),
            )
            return False
        schedule_node, _, _ = self._find_node_by_target(target)
        if schedule_node is None or _uk_kind_value(schedule_node.kind) != "schedule":
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=unresolved_rule_id,
                message=(
                    "UK replay skipped schedule-list table-row insert: target "
                    "did not resolve to a schedule carrier."
                ),
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="schedule_target_unresolved",
                ),
            )
            return False
        direct_tables = [
            child
            for child in schedule_node.children
            if _uk_kind_value(child.kind) == "table"
        ]
        direct_entries = [
            child
            for child in schedule_node.children
            if _uk_kind_value(child.kind) == "schedule_entry"
        ]
        if len(direct_tables) != 1 or direct_entries:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=unresolved_rule_id,
                message=(
                    "UK replay skipped schedule-list table-row insert: schedule "
                    "was not represented by exactly one direct table and no "
                    "direct schedule-entry children."
                ),
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="schedule_not_single_table_backed",
                    table_count=len(direct_tables),
                    direct_entry_count=len(direct_entries),
                ),
            )
            return False
        anchor_text = str(selector.get("anchor_text") or "")
        anchor_norm = _compact_normalized_text(anchor_text)
        article_anchor_norm = _compact_schedule_entry_anchor_without_article(anchor_text)
        citation_short_anchor_norm = _compact_schedule_entry_anchor_with_citation_short_title(anchor_text)
        if direction not in {"before", "after", "end"} or (not is_end_insert and not anchor_norm):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=unresolved_rule_id,
                message="UK replay skipped schedule-list table-row insert: selector was invalid.",
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="invalid_selector",
                ),
            )
            return False
        table = direct_tables[0]
        payload_rows = [
            child
            for child in new_node.children
            if _uk_kind_value(child.kind) == "row"
        ]
        if is_end_insert:
            if not payload_rows:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=unresolved_rule_id,
                    message=(
                        "UK replay skipped schedule table end-row insert: "
                        "payload rows were absent."
                    ),
                    op=op,
                    detail=_schedule_table_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="payload_empty",
                        payload_row_count=len(payload_rows),
                    ),
                )
                return False
            insert_index = len(table.children)
            # Sub-PR C+D: strip_uk_identity_attrs_recursive is now CoW (returns
            # new IRNode); rebuild ``payload_rows`` with the stripped clones.
            payload_rows = [strip_uk_identity_attrs_recursive(row) for row in payload_rows]
            children = list(table.children)
            children[insert_index:insert_index] = payload_rows
            _replace_schedule_list_children_with_event(
                self,
                container=table,
                children=children,
                helper="_insert_schedule_list_entry_table_rows",
                outcome="schedule_table_rows_inserted",
                reason_code="explicit_schedule_end_unique_table",
            )
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=resolved_rule_id,
                message=(
                    "UK replay inserted source-owned schedule table rows at "
                    "the end of the unique table-backed schedule carrier."
                ),
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="explicit_schedule_end_unique_table",
                    insert_index=insert_index,
                    payload_row_count=len(payload_rows),
                ),
            )
            return True
        matched_rows: list[_ScheduleTableAnchorRowMatch] = []
        last_anchor_cell: IRNode | None = None
        for row_index, row_cells in expanded_uk_table_rows_with_physical_index(table):
            anchor_cell = row_cells.get(1)
            if anchor_cell is None or anchor_cell is last_anchor_cell:
                continue
            last_anchor_cell = anchor_cell
            cell_text = str(anchor_cell.text or "")
            cell_norm = _compact_normalized_text(cell_text)
            cell_article_norm = _compact_schedule_entry_anchor_without_article(cell_text)
            cell_citation_short_norm = _compact_schedule_entry_anchor_with_citation_short_title(cell_text)
            match_mode = ""
            if cell_norm == anchor_norm:
                match_mode = "exact"
            elif cell_norm.startswith(anchor_norm):
                match_mode = "prefix"
            elif article_anchor_norm and cell_article_norm == article_anchor_norm:
                match_mode = "article"
            elif article_anchor_norm and cell_article_norm.startswith(article_anchor_norm):
                match_mode = "article_prefix"
            elif citation_short_anchor_norm and cell_norm == citation_short_anchor_norm:
                match_mode = "citation_short_title"
            elif citation_short_anchor_norm and cell_norm.startswith(citation_short_anchor_norm):
                match_mode = "citation_short_title_prefix"
            elif cell_citation_short_norm and cell_citation_short_norm == anchor_norm:
                match_mode = "cell_citation_short_title"
            elif cell_citation_short_norm and cell_citation_short_norm.startswith(anchor_norm):
                match_mode = "cell_citation_short_title_prefix"
            if match_mode:
                matched_rows.append(_ScheduleTableAnchorRowMatch(row_index, match_mode, cell_text[:240]))
        if len(matched_rows) != 1 or not payload_rows:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=unresolved_rule_id,
                message=(
                    "UK replay skipped schedule-list table-row insert: anchor "
                    "row did not resolve uniquely or payload rows were absent."
                ),
                op=op,
                detail=_schedule_table_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchor_not_unique_or_payload_empty",
                    anchor_match_count=len(matched_rows),
                    payload_row_count=len(payload_rows),
                    matching_rows=tuple(row.row_preview for row in matched_rows[:5]),
                ),
            )
            return False
        match = matched_rows[0]
        insert_index = match.row_index if direction == "before" else match.row_index + 1
        # ``IRNode`` is copy-on-write: keep the sanitized clones in the
        # authorized payload rather than discarding the helper's return value.
        payload_rows = [strip_uk_identity_attrs_recursive(row) for row in payload_rows]
        children = list(table.children)
        children[insert_index:insert_index] = payload_rows
        _replace_schedule_list_children_with_event(
            self,
            container=table,
            children=children,
            helper="_insert_schedule_list_entry_table_rows",
            outcome="schedule_table_rows_inserted",
            reason_code="explicit_entry_anchor_unique_in_schedule_table",
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=resolved_rule_id,
            message=(
                "UK replay inserted source-owned schedule table rows after "
                "resolving an explicit schedule-list entry anchor in the table."
            ),
            op=op,
            detail=_schedule_table_detail(
                op,
                target,
                selector,
                blocking=False,
                reason_code="explicit_entry_anchor_unique_in_schedule_table",
                match_mode=match.match_mode,
                matched_row=match.row_preview,
                anchor_normalization_rule_id=(
                    _UK_REPLAY_SCHEDULE_LIST_ENTRY_TABLE_ANCHOR_CITATION_SHORT_TITLE_RULE_ID
                    if "citation_short_title" in match.match_mode
                    else ""
                ),
                insert_index=insert_index,
                payload_row_count=len(payload_rows),
            ),
        )
        return True

    def _insert_schedule_list_entry(
        self: _ScheduleListReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        source_anchor_form = str(selector.get("source_anchor_form") or "")
        anchor_child_kind = str(selector.get("anchor_child_kind") or "")
        connector_child_insert = source_anchor_form == "connector_preceding_child"
        if _uk_kind_value(new_node.kind) != "schedule_entry" and not (
            connector_child_insert and _uk_kind_value(new_node.kind) == anchor_child_kind
        ):
            return False
        carrier_node, _, _ = self._find_node_by_target(target)
        carrier_kind = _uk_kind_value(carrier_node.kind) if carrier_node is not None else ""
        direction = str(selector.get("direction") or "")
        end_definition_list_carrier = (
            direction == "end"
            and str(selector.get("placement_family") or "")
            in _UK_DEFINITION_LIST_END_PLACEMENT_FAMILIES
        )
        local_list_insert_carrier = (
            str(selector.get("entry_carrier_family") or "") == "non_schedule_local_list"
            and (
                carrier_kind in {"section", "subsection"}
                or (
                    carrier_kind in {"paragraph", "subparagraph"}
                    and str(selector.get("source_anchor_form") or "")
                    == "that_entry_previous_sibling"
                )
            )
        )
        if carrier_node is None or (
            carrier_kind not in {"schedule", "part", "chapter", "division", "paragraph", "subparagraph"}
            and not local_list_insert_carrier
            and not end_definition_list_carrier
        ):
            if self._target_under_repealed_prefix(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_repealed_target_gap",
                    message=(
                        "UK replay skipped schedule-list-entry insert: carrier "
                        "target was already repealed earlier in the chain."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="schedule_target_previously_repealed",
                    ),
                )
                return False
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped list-entry insert: target did not "
                    "resolve to a supported direct list-entry carrier."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="schedule_target_unresolved",
                ),
            )
            return False
        anchor_norm = _compact_normalized_text(str(selector.get("anchor_text") or ""))
        if (
            not anchor_norm
            and direction not in {"alphabetical", "end", "beginning"}
            and not connector_child_insert
        ) or direction not in {"before", "after", "alphabetical", "end", "beginning"}:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry insert: selector was "
                    "missing a valid anchor or direction."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="invalid_selector",
                ),
            )
            return False

        entry_rows: list[_ScheduleListEntryRow] = [
            _ScheduleListEntryRow(parent=carrier_node, index=idx, child=child)
            for idx, child in enumerate(carrier_node.children)
            if _uk_kind_value(child.kind) == "schedule_entry"
        ]
        if source_anchor_form == _OFFENCE_DEFINITION_ANCHOR_SOURCE_FORM:
            semantic_matches = [
                row
                for row in _offence_definition_anchor_rows(carrier_node)
                if _offence_definition_anchor_matches(row.child.text)
            ]
            if len(semantic_matches) != 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped the offence-definition schedule-entry "
                        "insert because its typed semantic anchor did not resolve "
                        "to exactly one live entry."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="offence_definition_semantic_anchor_not_unique",
                        anchor_match_count=len(semantic_matches),
                        entry_count=len(entry_rows),
                    ),
                )
                return False
            semantic_match = semantic_matches[0]
            insert_index = semantic_match.index + 1
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_OFFENCE_DEFINITION_ANCHOR_RULE_ID,
                message=(
                    "UK replay resolved the source-owned offence-definition "
                    "schedule-entry anchor and inserted into its physical parent."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="offence_definition_semantic_anchor_unique",
                    anchor_match_count=1,
                    entry_count=len(entry_rows),
                    matched_entry_preview=(semantic_match.child.text or "")[:240],
                    matched_parent_kind=_uk_kind_value(semantic_match.parent.kind),
                    matched_parent_label=semantic_match.parent.label or "",
                    insert_index=insert_index,
                ),
            )
            new_node = uk_with_attr_pop(new_node, "eId", "id")
            children = list(semantic_match.parent.children)
            children.insert(insert_index, new_node)
            _replace_schedule_list_children_with_event(
                self,
                container=semantic_match.parent,
                children=children,
                helper="_insert_schedule_list_entry",
                outcome="schedule_list_entry_inserted",
                reason_code="offence_definition_semantic_anchor_unique",
            )
            return True
        if connector_child_insert:
            if direction != "before" or anchor_child_kind not in {"paragraph", "subparagraph", "subsection"}:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped connector-before-child list-entry insert: "
                        "selector did not carry a supported child-boundary proof."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="invalid_connector_child_selector",
                        entry_count=len(entry_rows),
                    ),
                )
                return False
            anchor_child_label = str(selector.get("anchor_child_label") or "")
            heading_text = str(selector.get("heading_text") or "")
            heading_norm = _compact_normalized_text(heading_text)
            direct_rows = [
                _ScheduleListEntryRow(parent=carrier_node, index=idx, child=child)
                for idx, child in enumerate(carrier_node.children)
                if _uk_kind_value(child.kind) == anchor_child_kind
                and _clean_num(child.label or "") == _clean_num(anchor_child_label)
            ]
            heading_groups = [
                child
                for child in carrier_node.children
                if _uk_kind_value(child.kind) in {"p1group", "pblock", "crossheading"}
                and heading_norm
                and _compact_normalized_text(child.text) == heading_norm
            ]
            all_heading_groups = [
                child
                for child in carrier_node.children
                if _uk_kind_value(child.kind) in {"p1group", "pblock", "crossheading"}
                and _compact_normalized_text(child.text)
            ]
            group_rows = [
                _ScheduleListEntryRow(parent=group, index=idx, child=child)
                for group in heading_groups
                for idx, child in enumerate(group.children)
                if _uk_kind_value(child.kind) == anchor_child_kind
                and _clean_num(child.label or "") == _clean_num(anchor_child_label)
            ]
            matches = group_rows
            match_scope = "heading_group"
            if not matches and not (heading_norm and all_heading_groups):
                matches = direct_rows
                match_scope = "direct_child"
            if len(matches) != 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped connector-before-child list-entry insert: "
                        "the source-named child boundary did not resolve uniquely."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="connector_child_boundary_not_unique",
                        direct_match_count=len(direct_rows),
                        heading_group_match_count=len(group_rows),
                        heading_group_count=len(heading_groups),
                    ),
                )
                return False
            match = matches[0]
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_CONNECTOR_PRECEDING_CHILD_INSERT_RULE_ID,
                message=(
                    "UK replay placed a connector-before-child list-entry "
                    "substitution at the unique source-named child boundary."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="connector_preceding_child_boundary_unique",
                    match_scope=match_scope,
                    insert_index=match.index,
                ),
            )
            new_node = uk_with_attr_pop(new_node, "eId", "id")
            children = list(match.parent.children)
            children.insert(match.index, new_node)
            _replace_schedule_list_children_with_event(
                self,
                container=match.parent,
                children=children,
                helper="_insert_schedule_list_entry",
                outcome="connector_preceding_child_list_entry_inserted",
                reason_code="connector_preceding_child_boundary_unique",
            )
            return True
        if direction == "beginning":
            raw_insert_index = selector.get("beginning_insert_index")
            insert_entry_index = (
                raw_insert_index
                if isinstance(raw_insert_index, int) and not isinstance(raw_insert_index, bool)
                else -1
            )
            if (
                not local_list_insert_carrier
                or str(selector.get("placement_family") or "") != _UK_LIST_BEGINNING_PLACEMENT_FAMILY
                or insert_entry_index < 0
            ):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped list-beginning schedule-entry insert: "
                        "selector did not carry an owned local-list beginning "
                        "placement proof."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="unsupported_beginning_selector_family",
                        entry_count=len(entry_rows),
                    ),
                )
                return False
            if not entry_rows or insert_entry_index > len(entry_rows):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped list-beginning schedule-entry insert: "
                        "target carrier had no direct entry boundary or the "
                        "source entry index exceeded that boundary."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="beginning_direct_entry_boundary_unproved",
                        entry_count=len(entry_rows),
                        beginning_insert_index=insert_entry_index,
                    ),
                )
                return False
            insert_index = (
                entry_rows[insert_entry_index].index
                if insert_entry_index < len(entry_rows)
                else entry_rows[-1].index + 1
            )
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_BEGINNING_POSITION_RULE_ID,
                message=(
                    "UK replay placed an explicit list-beginning schedule-entry "
                    "insert using the source-owned entry order index."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="explicit_beginning_direct_entry_boundary",
                    entry_count=len(entry_rows),
                    beginning_insert_index=insert_entry_index,
                    insert_index=insert_index,
                ),
            )
            new_node = uk_with_attr_pop(new_node, "eId", "id")
            children = list(carrier_node.children)
            children.insert(insert_index, new_node)
            _replace_schedule_list_children_with_event(
                self,
                container=carrier_node,
                children=children,
                helper="_insert_schedule_list_entry",
                outcome="schedule_list_entry_inserted",
                reason_code="explicit_beginning_direct_entry_boundary",
            )
            return True
        if direction == "end":
            if (
                str(selector.get("placement_family") or "")
                not in _UK_DEFINITION_LIST_END_PLACEMENT_FAMILIES
            ):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped schedule-list-entry end insert: "
                        "selector did not carry an owned definition-list-end "
                        "placement family."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="unsupported_end_selector_family",
                        entry_count=len(entry_rows),
                    ),
                )
                return False
            if not entry_rows:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped definition-list-end schedule-entry "
                        "insert: target carrier has no direct schedule-entry "
                        "children proving a list append boundary."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="definition_list_end_without_direct_entries",
                        entry_count=0,
                    ),
                )
                return False
            insert_index = entry_rows[-1].index + 1
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_END_POSITION_RULE_ID,
                message=(
                    "UK replay placed an owned definition-list-end "
                    "schedule-entry insert after the last direct entry child."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="definition_list_end_direct_entry_boundary",
                    entry_count=len(entry_rows),
                    insert_index=insert_index,
                ),
            )
            new_node = uk_with_attr_pop(new_node, "eId", "id")
            children = list(carrier_node.children)
            children.insert(insert_index, new_node)
            _replace_schedule_list_children_with_event(
                self,
                container=carrier_node,
                children=children,
                helper="_insert_schedule_list_entry",
                outcome="schedule_list_entry_inserted",
                reason_code="definition_list_end_direct_entry_boundary",
            )
            return True
        if direction == "alphabetical":
            inserted_sort_key = _compact_schedule_entry_anchor_without_article(new_node.text)
            duplicate_matches = [
                row
                for row in entry_rows
                if _compact_schedule_entry_anchor_without_article(row.child.text) == inserted_sort_key
            ]
            if not inserted_sort_key or duplicate_matches:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped alphabetical schedule-list-entry insert: "
                        "inserted entry text was missing or already present."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        reason_code="alphabetical_position_duplicate_or_empty",
                        entry_count=len(entry_rows),
                        duplicate_match_count=len(duplicate_matches),
                    ),
                )
                return False
            insert_index = len(carrier_node.children)
            for row in entry_rows:
                child_sort_key = _compact_schedule_entry_anchor_without_article(row.child.text)
                if child_sort_key > inserted_sort_key:
                    insert_index = row.index
                    break
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ALPHABETICAL_POSITION_RULE_ID,
                message=(
                    "UK replay placed a schedule-list-entry insert using the "
                    "source's explicit alphabetical-order instruction."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="explicit_alphabetical_order",
                    entry_count=len(entry_rows),
                    insert_index=insert_index,
                ),
            )
            new_node = uk_with_attr_pop(new_node, "eId", "id")
            children = list(carrier_node.children)
            children.insert(insert_index, new_node)
            _replace_schedule_list_children_with_event(
                self,
                container=carrier_node,
                children=children,
                helper="_insert_schedule_list_entry",
                outcome="schedule_list_entry_inserted",
                reason_code="explicit_alphabetical_order",
            )
            return True

        source_heading_norm = _compact_normalized_text(str(selector.get("heading_text") or ""))

        def _heading_matches(row: _ScheduleListEntryRow) -> bool:
            return not source_heading_norm or (
                bool(row.heading_text)
                and _compact_normalized_text(row.heading_text) == source_heading_norm
            )

        matches = [
            row
            for row in entry_rows
            if _heading_matches(row)
            and _compact_normalized_text(row.child.text) == anchor_norm
        ]
        prefix_normalized = False
        article_normalized = False
        parenthetical_paragraph_normalized = False
        ordinal_resolved = False
        pre_ordinal_anchor_match_count = 0
        grouped_entry_count = 0
        if not matches:
            matches = [
                row
                for row in entry_rows
                if _heading_matches(row)
                and _compact_normalized_text(row.child.text).startswith(anchor_norm)
            ]
            prefix_normalized = len(matches) == 1
        if not matches:
            article_anchor_norm = _compact_schedule_entry_anchor_without_article(
                str(selector.get("anchor_text") or "")
            )
            matches = [
                row
                for row in entry_rows
                if _heading_matches(row)
                and article_anchor_norm
                and (
                    _compact_schedule_entry_anchor_without_article(row.child.text) == article_anchor_norm
                    or _compact_schedule_entry_anchor_without_article(row.child.text).startswith(article_anchor_norm)
                )
            ]
            article_normalized = len(matches) == 1
        if not matches and carrier_kind != "schedule":
            parenthetical_anchor = _schedule_entry_parenthetical_paragraph_anchor(
                str(selector.get("anchor_text") or "")
            )
            if parenthetical_anchor is not None:
                entry_text, paragraph_label = parenthetical_anchor
                entry_article_norm = _compact_schedule_entry_anchor_without_article(entry_text)
                matches = [
                    row
                    for row in entry_rows
                    if _heading_matches(row)
                    and _clean_num(row.child.label or "") == paragraph_label
                    and entry_article_norm
                    and (
                        _compact_schedule_entry_anchor_without_article(row.child.text) == entry_article_norm
                        or _compact_schedule_entry_anchor_without_article(row.child.text).startswith(entry_article_norm)
                    )
                ]
                parenthetical_paragraph_normalized = len(matches) == 1
        raw_anchor_ordinal = selector.get("anchor_ordinal")
        anchor_ordinal = (
            raw_anchor_ordinal
            if isinstance(raw_anchor_ordinal, int)
            and not isinstance(raw_anchor_ordinal, bool)
            else 0
        )
        if len(matches) > 1 and anchor_ordinal > 0:
            pre_ordinal_anchor_match_count = len(matches)
            ordinal_index = anchor_ordinal - 1
            if ordinal_index < len(matches):
                matches = [matches[ordinal_index]]
                ordinal_resolved = True
        if not matches:
            grouped_entry_rows: list[_GroupedScheduleEntryRow] = [
                _GroupedScheduleEntryRow(
                    group_index=group_idx,
                    group=group,
                    child_index=child_idx,
                    child=child,
                )
                for group_idx, group in enumerate(carrier_node.children)
                if _uk_kind_value(group.kind) == "p1group"
                for child_idx, child in enumerate(group.children)
                if _uk_kind_value(child.kind) == "schedule_entry"
            ]
            grouped_entry_count = len(grouped_entry_rows)

            def _matches_in_group(mode: str) -> list[_GroupedScheduleEntryRow]:
                if mode == "exact":
                    return [
                        row
                        for row in grouped_entry_rows
                        if (
                            (
                                not source_heading_norm
                                or _compact_normalized_text(row.group.text) == source_heading_norm
                            )
                            and _compact_normalized_text(row.child.text) == anchor_norm
                        )
                    ]
                if mode == "prefix":
                    return [
                        row
                        for row in grouped_entry_rows
                        if (
                            (
                                not source_heading_norm
                                or _compact_normalized_text(row.group.text) == source_heading_norm
                            )
                            and _compact_normalized_text(row.child.text).startswith(anchor_norm)
                        )
                    ]
                article_anchor_norm = _compact_schedule_entry_anchor_without_article(
                    str(selector.get("anchor_text") or "")
                )
                return [
                    row
                    for row in grouped_entry_rows
                    if (
                        (
                            not source_heading_norm
                            or _compact_normalized_text(row.group.text) == source_heading_norm
                        )
                        and article_anchor_norm
                    )
                    and (
                        _compact_schedule_entry_anchor_without_article(row.child.text) == article_anchor_norm
                        or _compact_schedule_entry_anchor_without_article(row.child.text).startswith(article_anchor_norm)
                    )
                ]

            grouped_matches: list[_GroupedScheduleEntryRow] = []
            grouped_match_mode = ""
            for mode in ("exact", "prefix", "article"):
                grouped_matches = _matches_in_group(mode)
                if grouped_matches:
                    grouped_match_mode = mode
                    break
            if len(grouped_matches) == 1:
                grouped_match = grouped_matches[0]
                insert_index = (
                    grouped_match.child_index
                    if direction == "before"
                    else grouped_match.child_index + 1
                )
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_GROUP_ANCHOR_RULE_ID,
                    message=(
                        "UK replay resolved a schedule-list-entry anchor inside "
                        "a schedule child group and inserted into that same group."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=False,
                        reason_code="anchor_unique_in_schedule_child_group",
                        group_index=grouped_match.group_index,
                        group_kind=_uk_kind_value(grouped_match.group.kind),
                        group_label=grouped_match.group.label or "",
                        group_text=(grouped_match.group.text or "")[:200],
                        group_entry_index=grouped_match.child_index,
                        group_insert_index=insert_index,
                        grouped_entry_count=grouped_entry_count,
                        match_mode=grouped_match_mode,
                    ),
                )
                new_node = uk_with_attr_pop(new_node, "eId", "id")
                group_children = list(grouped_match.group.children)
                group_children.insert(insert_index, new_node)
                _replace_schedule_list_children_with_event(
                    self,
                    container=grouped_match.group,
                    children=group_children,
                    helper="_insert_schedule_list_entry",
                    outcome="schedule_list_entry_inserted",
                    reason_code="anchor_unique_in_schedule_child_group",
                )
                return True
            matches = [
                _ScheduleListEntryRow(
                    parent=grouped_match.group,
                    index=grouped_match.child_index,
                    child=grouped_match.child,
                )
                for grouped_match in grouped_matches
            ]
        nested_entry_count = 0
        if not matches and carrier_kind == "schedule":
            nested_entry_rows = _nested_schedule_list_entry_rows(carrier_node)
            nested_entry_count = len(nested_entry_rows)
            nested_matches = [
                row
                for row in nested_entry_rows
                if _heading_matches(row)
                and _compact_normalized_text(row.child.text) == anchor_norm
            ]
            nested_match_mode = "exact"
            if not nested_matches:
                nested_matches = [
                    row
                    for row in nested_entry_rows
                    if _heading_matches(row)
                    and _compact_normalized_text(row.child.text).startswith(anchor_norm)
                ]
                nested_match_mode = "prefix"
            if not nested_matches:
                article_anchor_norm = _compact_schedule_entry_anchor_without_article(
                    str(selector.get("anchor_text") or "")
                )
                nested_matches = [
                    row
                    for row in nested_entry_rows
                    if _heading_matches(row)
                    and article_anchor_norm
                    and (
                        _compact_schedule_entry_anchor_without_article(row.child.text)
                        == article_anchor_norm
                        or _compact_schedule_entry_anchor_without_article(row.child.text).startswith(
                            article_anchor_norm
                        )
                    )
                ]
                nested_match_mode = "article"
            raw_anchor_ordinal = selector.get("anchor_ordinal")
            anchor_ordinal = (
                raw_anchor_ordinal
                if isinstance(raw_anchor_ordinal, int)
                and not isinstance(raw_anchor_ordinal, bool)
                else 0
            )
            if len(nested_matches) > 1 and anchor_ordinal > 0:
                ordinal_index = anchor_ordinal - 1
                if ordinal_index < len(nested_matches):
                    nested_matches = [nested_matches[ordinal_index]]
                    nested_match_mode = "ordinal"
            if len(nested_matches) == 1:
                nested_match = nested_matches[0]
                insert_index = (
                    nested_match.index if direction == "before" else nested_match.index + 1
                )
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_NESTED_ANCHOR_RULE_ID,
                    message=(
                        "UK replay resolved a schedule-list-entry anchor below "
                        "a bounded transparent schedule wrapper and inserted into "
                        "the matched entry's physical parent."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=False,
                        reason_code="anchor_unique_in_transparent_schedule_wrapper",
                        anchor_match_count=1,
                        nested_entry_count=nested_entry_count,
                        match_mode=nested_match_mode,
                        matched_parent_kind=_uk_kind_value(nested_match.parent.kind),
                        matched_parent_text=(nested_match.parent.text or "")[:240],
                        matched_heading_text=nested_match.heading_text,
                        insert_index=insert_index,
                    ),
                )
                new_node = uk_with_attr_pop(new_node, "eId", "id")
                children = list(nested_match.parent.children)
                children.insert(insert_index, new_node)
                _replace_schedule_list_children_with_event(
                    self,
                    container=nested_match.parent,
                    children=children,
                    helper="_insert_schedule_list_entry",
                    outcome="schedule_list_entry_inserted",
                    reason_code="anchor_unique_in_transparent_schedule_wrapper",
                )
                return True
            if nested_matches:
                matches = nested_matches
        if len(matches) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry insert: anchor entry "
                    "did not resolve uniquely."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchor_not_unique",
                    anchor_match_count=len(matches),
                    entry_count=len(entry_rows),
                    grouped_entry_count=grouped_entry_count,
                    nested_entry_count=nested_entry_count,
                ),
            )
            return False
        if article_normalized:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_ARTICLE_NORMALIZED_RULE_ID,
                message=(
                    "UK replay resolved a schedule-list-entry anchor after "
                    "normalizing a leading article."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="anchor_leading_article_unique",
                    anchor_match_count=len(matches),
                    entry_count=len(entry_rows),
                ),
            )
        if ordinal_resolved:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_ORDINAL_RULE_ID,
                message=(
                    "UK replay resolved a schedule-list-entry anchor using the "
                    "source's explicit ordinal qualifier."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="anchor_ordinal_unique",
                    anchor_ordinal=anchor_ordinal,
                    anchor_match_count=pre_ordinal_anchor_match_count,
                    entry_count=len(entry_rows),
                ),
            )
        if prefix_normalized:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_PREFIX_NORMALIZED_RULE_ID,
                message=(
                    "UK replay resolved a schedule-list-entry anchor as the "
                    "unique prefix of a longer source entry."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="anchor_prefix_unique",
                    anchor_match_count=len(matches),
                    entry_count=len(entry_rows),
                ),
            )
        if parenthetical_paragraph_normalized:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_PARENTHETICAL_PARAGRAPH_RULE_ID,
                message=(
                    "UK replay resolved a schedule-list-entry insert anchor "
                    "after validating its parenthetical paragraph label."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=False,
                    reason_code="anchor_parenthetical_paragraph_unique",
                    anchor_match_count=len(matches),
                    entry_count=len(entry_rows),
                ),
            )

        anchor_index = matches[0].index
        insert_index = anchor_index if direction == "before" else anchor_index + 1
        new_node = uk_with_attr_pop(new_node, "eId", "id")
        children = list(carrier_node.children)
        children.insert(insert_index, new_node)
        _replace_schedule_list_children_with_event(
            self,
            container=carrier_node,
            children=children,
            helper="_insert_schedule_list_entry",
            outcome="schedule_list_entry_inserted",
            reason_code="explicit_entry_anchor_unique",
        )
        return True

    def _repeal_schedule_list_entries(
        self: _ScheduleListReplaySelf,
        target: LegalAddress,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        carrier_node, _, _ = self._find_node_by_target(target)
        carrier_kind = _uk_kind_value(carrier_node.kind) if carrier_node is not None else ""
        local_list_repeal_carrier = (
            str(selector.get("entry_carrier_family") or "") == "non_schedule_local_list"
            and carrier_kind in {"section", "subsection"}
        )
        if (
            carrier_node is None
            or (
                carrier_kind
                not in {
            "schedule",
            "part",
            "chapter",
            "division",
            "paragraph",
            "subparagraph",
                }
                and not local_list_repeal_carrier
            )
        ):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry repeal: target did "
                    "not resolve to a supported direct entry carrier."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="schedule_target_unresolved",
                ),
            )
            return False
        raw_anchors = selector.get("anchors")
        anchors = tuple(str(anchor or "") for anchor in raw_anchors) if isinstance(raw_anchors, list) else ()
        anchors = tuple(anchor for anchor in anchors if _compact_normalized_text(anchor))
        if not anchors:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_UNRESOLVED_RULE_ID,
                message="UK replay skipped schedule-list-entry repeal: selector had no entry anchors.",
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="invalid_selector",
                ),
            )
            return False
        entry_rows: list[_ScheduleListEntryRow] = []
        if carrier_kind in {"schedule", "paragraph", "subparagraph"} or local_list_repeal_carrier:
            entry_rows = [
                _ScheduleListEntryRow(carrier_node, idx, child)
                for idx, child in enumerate(carrier_node.children)
                if _uk_kind_value(child.kind) == "schedule_entry"
            ]
            if carrier_kind == "schedule":
                entry_rows.extend(_nested_schedule_list_entry_rows(carrier_node))
        else:
            def _collect_partition_entry_rows(parent: IRNode) -> None:
                for idx, child in enumerate(parent.children):
                    child_kind = _uk_kind_value(child.kind)
                    if child_kind == "paragraph":
                        entry_rows.append(_ScheduleListEntryRow(parent, idx, child))
                    elif child_kind in {"p1group", "pblock", "part", "chapter", "division"}:
                        _collect_partition_entry_rows(child)

            _collect_partition_entry_rows(carrier_node)

        source_heading_norm = _compact_normalized_text(str(selector.get("heading_text") or ""))
        if source_heading_norm:
            entry_rows = [
                row
                for row in entry_rows
                if row.heading_text
                and _compact_normalized_text(row.heading_text) == source_heading_norm
            ]

        def _entry_text_norm(child: IRNode) -> str:
            if carrier_kind in {"schedule", "paragraph", "subparagraph"} or local_list_repeal_carrier:
                return _compact_normalized_text(child.text)
            return _compact_numbered_schedule_entry_text(child.text)

        def _entry_text_article_norm(child: IRNode) -> str:
            if carrier_kind in {"schedule", "paragraph", "subparagraph"} or local_list_repeal_carrier:
                return _compact_schedule_entry_anchor_without_article(child.text)
            return _compact_numbered_schedule_entry_text_without_article(child.text)

        def _exception_label_matches(anchor: str) -> list[_ScheduleListEntryRow]:
            match = re.fullmatch(r"\s*Exception\s+(?P<label>[0-9A-Z]{1,4})\s*", anchor, re.I)
            if match is None:
                return []
            label = re.escape(match.group("label"))
            label_re = re.compile(rf"^\s*Exception\s+{label}(?![0-9A-Z])\b", re.I)
            return [entry_row for entry_row in entry_rows if label_re.search(entry_row.child.text or "")]

        def _type_label_matches(anchor: str) -> list[_ScheduleListEntryRow]:
            if str(selector.get("source_anchor_form") or "") != "type_label":
                return []
            anchor_match = _TYPE_LABEL_ANCHOR_RE.fullmatch(anchor)
            if anchor_match is None:
                return []
            anchor_label = anchor_match.group("label").casefold()
            matches: list[_ScheduleListEntryRow] = []
            for entry_row in entry_rows:
                entry_match = _TYPE_LABEL_ENTRY_START_RE.match(entry_row.child.text or "")
                if entry_match is not None and entry_match.group("label").casefold() == anchor_label:
                    matches.append(entry_row)
            return matches

        def _matches_for_anchor(anchor: str) -> _ScheduleListEntryAnchorMatch:
            anchor_norm = _compact_normalized_text(anchor)
            matches = [
                entry_row
                for entry_row in entry_rows
                if _entry_text_norm(entry_row.child) == anchor_norm
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "exact")
            matches = _exception_label_matches(anchor)
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "exception_label")
            matches = _type_label_matches(anchor)
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "type_label")
            if str(selector.get("source_anchor_form") or "") == "type_label":
                return _ScheduleListEntryAnchorMatch([], "none")
            matches = [
                entry_row
                for entry_row in entry_rows
                if _entry_text_norm(entry_row.child).startswith(anchor_norm)
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "prefix")
            article_anchor_norm = _compact_schedule_entry_anchor_without_article(anchor)
            matches = [
                entry_row
                for entry_row in entry_rows
                if article_anchor_norm
                and (
                    _entry_text_article_norm(entry_row.child) == article_anchor_norm
                    or _entry_text_article_norm(entry_row.child).startswith(article_anchor_norm)
                )
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "article")
            if carrier_kind != "schedule":
                parenthetical_anchor = _schedule_entry_parenthetical_paragraph_anchor(anchor)
                if parenthetical_anchor is not None:
                    entry_text, paragraph_label = parenthetical_anchor
                    entry_article_norm = _compact_schedule_entry_anchor_without_article(entry_text)
                    matches = [
                        entry_row
                        for entry_row in entry_rows
                        if _clean_num(entry_row.child.label or "") == paragraph_label
                        and entry_article_norm
                        and (
                            _entry_text_article_norm(entry_row.child) == entry_article_norm
                            or _entry_text_article_norm(entry_row.child).startswith(entry_article_norm)
                        )
                    ]
                    if matches:
                        return _ScheduleListEntryAnchorMatch(matches, "parenthetical_paragraph")
                numbered_anchor_norm = _compact_numbered_schedule_entry_text(anchor)
                matches = [
                    entry_row
                    for entry_row in entry_rows
                    if numbered_anchor_norm
                    and (
                        _entry_text_norm(entry_row.child) == numbered_anchor_norm
                        or _entry_text_norm(entry_row.child).startswith(numbered_anchor_norm)
                    )
                ]
                if matches:
                    return _ScheduleListEntryAnchorMatch(matches, "numbered")
                numbered_anchor_article_norm = _compact_numbered_schedule_entry_text_without_article(anchor)
                matches = [
                    entry_row
                    for entry_row in entry_rows
                    if numbered_anchor_article_norm
                    and (
                        _entry_text_article_norm(entry_row.child) == numbered_anchor_article_norm
                        or _entry_text_article_norm(entry_row.child).startswith(numbered_anchor_article_norm)
                    )
                ]
                if matches:
                    return _ScheduleListEntryAnchorMatch(matches, "numbered_article")
            return _ScheduleListEntryAnchorMatch([], "none")

        matched_rows: list[_ScheduleListEntryRow] = []
        match_modes: dict[str, str] = {}
        for anchor in anchors:
            matches, mode = _matches_for_anchor(anchor)
            if len(matches) != 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped schedule-list-entry repeal: entry "
                        "anchor did not resolve uniquely."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        anchor=anchor,
                        reason_code="anchor_not_unique",
                        anchor_match_count=len(matches),
                        entry_count=len(entry_rows),
                        carrier_kind=carrier_kind,
                    ),
                )
                return False
            matched_rows.append(matches[0])
            match_modes[anchor] = mode
        matched_keys = tuple((id(row.parent), row.index) for row in matched_rows)
        if len(set(matched_keys)) != len(matched_keys):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry repeal: multiple "
                    "anchors resolved to the same entry child."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchor_collision",
                    matched_indices=tuple(row.index for row in matched_rows),
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        rows_by_parent: dict[int, _ScheduleListEntryParentDeleteGroup] = {}
        for row in matched_rows:
            key = id(row.parent)
            if key not in rows_by_parent:
                rows_by_parent[key] = _ScheduleListEntryParentDeleteGroup(row.parent, [])
            rows_by_parent[key].indices.append(row.index)
        for delete_group in rows_by_parent.values():
            children = list(delete_group.parent.children)
            for idx in sorted(delete_group.indices, reverse=True):
                children.pop(idx)
            _replace_schedule_list_children_with_event(
                self,
                container=delete_group.parent,
                children=children,
                helper="_repeal_schedule_list_entries",
                outcome="schedule_list_entries_repealed",
                reason_code="explicit_entry_anchors_unique",
                mark_structure_mutation=False,
            )
        self._clear_eid_lookup_index()
        self._note_structure_mutation()
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_RESOLVED_RULE_ID,
            message=(
                "UK replay applied a schedule-list-entry repeal after every "
                "source entry anchor resolved to exactly one direct schedule child."
            ),
            op=op,
            detail=_schedule_entry_detail(
                op,
                target,
                selector,
                blocking=False,
                reason_code="explicit_entry_anchors_unique",
                matched_indices=tuple(row.index for row in matched_rows),
                match_modes=match_modes,
                normalization_rule_ids=tuple(
                    (
                        _UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_PARENTHETICAL_PARAGRAPH_RULE_ID
                        if mode == "parenthetical_paragraph"
                        else _UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_NUMBERED_ANCHOR_RULE_ID
                    )
                    for mode in match_modes.values()
                    if mode in {"parenthetical_paragraph", "numbered", "numbered_article"}
                ),
                entry_count=len(entry_rows),
                deleted_count=len(matched_rows),
                carrier_kind=carrier_kind,
            ),
        )
        return True

    def _replace_schedule_list_entry(
        self: _ScheduleListReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        carrier_node, _, _ = self._find_node_by_target(target)
        carrier_kind = _uk_kind_value(carrier_node.kind) if carrier_node is not None else ""
        if carrier_node is None or carrier_kind not in {
            "schedule",
            "part",
            "chapter",
            "division",
            "section",
            "subsection",
            "paragraph",
            "subparagraph",
        }:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry replacement: target "
                    "did not resolve to a supported list-entry carrier."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="list_entry_carrier_target_unresolved",
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        raw_anchors = selector.get("anchors")
        anchors = (
            tuple(str(anchor or "") for anchor in raw_anchors)
            if isinstance(raw_anchors, list)
            else (str(selector.get("anchor") or ""),)
        )
        anchors = tuple(anchor for anchor in anchors if _compact_normalized_text(anchor))
        if not anchors:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message="UK replay skipped schedule-list-entry replacement: selector had no entry anchor.",
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="invalid_selector",
                ),
            )
            return False
        entry_rows: list[_ScheduleListEntryRow] = [
            _ScheduleListEntryRow(parent=carrier_node, index=idx, child=child)
            for idx, child in enumerate(carrier_node.children)
            if _uk_kind_value(child.kind) == "schedule_entry"
        ]
        if carrier_kind == "schedule":
            entry_rows.extend(_nested_schedule_list_entry_rows(carrier_node))

        source_heading_norm = _compact_normalized_text(str(selector.get("heading_text") or ""))
        if source_heading_norm:
            entry_rows = [
                row
                for row in entry_rows
                if row.heading_text
                and _compact_normalized_text(row.heading_text) == source_heading_norm
            ]

        def _matches_for_replace_anchor(anchor: str) -> _ScheduleListEntryAnchorMatch:
            anchor_norm = _compact_normalized_text(anchor)
            matches = [
                row
                for row in entry_rows
                if _compact_normalized_text(row.child.text) == anchor_norm
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "exact")
            if (
                str(selector.get("source_anchor_form") or "")
                == "plural_quoted_entries_relating_to"
            ):
                matches = [
                    row
                    for row in entry_rows
                    if _compact_normalized_text(row.child.text).startswith(f"{anchor_norm}section")
                ]
                return _ScheduleListEntryAnchorMatch(matches, "index_entry_section_ref")
            matches = [
                row
                for row in entry_rows
                if _compact_normalized_text(row.child.text).startswith(anchor_norm)
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "prefix")
            article_anchor_norm = _compact_schedule_entry_anchor_without_article(anchor)
            matches = [
                row
                for row in entry_rows
                if article_anchor_norm
                and (
                    _compact_schedule_entry_anchor_without_article(row.child.text) == article_anchor_norm
                    or _compact_schedule_entry_anchor_without_article(row.child.text).startswith(article_anchor_norm)
                )
            ]
            if matches:
                return _ScheduleListEntryAnchorMatch(matches, "article")
            return _ScheduleListEntryAnchorMatch([], "none")

        source_replacement_texts = selector.get("replacement_texts")
        replacement_texts = (
            tuple(str(text) for text in source_replacement_texts)
            if isinstance(source_replacement_texts, (list, tuple))
            else ()
        )
        if len(anchors) > 1 and len(replacement_texts) != len(anchors):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry replacement: plural "
                    "entry replacement did not carry a one-for-one payload."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="plural_replacement_arity_mismatch",
                    anchor_count=len(anchors),
                    replacement_count=len(replacement_texts),
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        matched_rows: list[_ScheduleListEntryRow] = []
        match_modes: dict[str, str] = {}
        for anchor in anchors:
            matches, match_mode = _matches_for_replace_anchor(anchor)
            if len(matches) != 1:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped schedule-list-entry replacement: entry "
                        "anchor did not resolve uniquely."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=True,
                        anchor=anchor,
                        reason_code="anchor_not_unique",
                        anchor_match_count=len(matches),
                        entry_count=len(entry_rows),
                        carrier_kind=carrier_kind,
                    ),
                )
                return False
            matched_rows.append(matches[0])
            match_modes[anchor] = match_mode
        matched_indices = tuple(row.index for row in matched_rows)
        matched_locations = tuple((id(row.parent), row.index) for row in matched_rows)
        if len(set(matched_locations)) != len(matched_locations):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry replacement: multiple "
                    "anchors resolved to the same entry child."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchor_collision",
                    matched_indices=matched_indices,
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        matched_parent_ids = {id(row.parent) for row in matched_rows}
        if len(matched_parent_ids) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry replacement: plural "
                    "entry anchors crossed transparent wrapper boundaries."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchors_cross_transparent_wrapper_boundary",
                    matched_indices=matched_indices,
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        replace_start = min(matched_indices)
        replace_end = max(matched_indices)
        expected_indices = tuple(range(replace_start, replace_end + 1))
        if len(anchors) > 1 and matched_indices != expected_indices:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay skipped schedule-list-entry replacement: plural "
                    "entry anchors were not contiguous in source order."
                ),
                op=op,
                detail=_schedule_entry_detail(
                    op,
                    target,
                    selector,
                    blocking=True,
                    reason_code="anchors_not_contiguous_in_source_order",
                    matched_indices=matched_indices,
                    expected_indices=expected_indices,
                    carrier_kind=carrier_kind,
                ),
            )
            return False
        for anchor, match_mode in match_modes.items():
            if match_mode == "prefix":
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_PREFIX_NORMALIZED_RULE_ID,
                    message=(
                        "UK replay resolved a schedule-list-entry anchor as the "
                        "unique prefix of a longer source entry."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=False,
                        anchor=anchor,
                        reason_code="anchor_prefix_unique",
                        anchor_match_count=1,
                        entry_count=len(entry_rows),
                    ),
                )
            elif match_mode == "article":
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_ANCHOR_ARTICLE_NORMALIZED_RULE_ID,
                    message=(
                        "UK replay resolved a schedule-list-entry anchor after "
                        "normalizing a leading article."
                    ),
                    op=op,
                    detail=_schedule_entry_detail(
                        op,
                        target,
                        selector,
                        blocking=False,
                        anchor=anchor,
                        reason_code="anchor_leading_article_unique",
                        anchor_match_count=1,
                        entry_count=len(entry_rows),
                    ),
                )
        replacement_nodes = (
            tuple(
                IRNode(
                    kind=new_node.kind,
                    label=new_node.label,
                    text=text,
                    attrs=dict(new_node.attrs),
                    children=(),
                )
                for text in replacement_texts
                if text
            )
            if len(replacement_texts) > 1
            else (new_node,)
        )
        # Sub-PR C+D: IRNode.attrs is a FrozenDict; rebuild via CoW comprehension
        # rather than the in-place ``.pop`` loop.
        replacement_nodes = [
            uk_with_attr_pop(replacement_node, "eId", "id")
            for replacement_node in replacement_nodes
        ]
        replacement_parent = matched_rows[0].parent
        children = list(replacement_parent.children)
        children[replace_start : replace_end + 1] = list(replacement_nodes)
        if len(anchors) > 1:
            reason_code = "explicit_entry_anchors_unique_multi_replacement"
        elif len(replacement_nodes) > 1:
            reason_code = "explicit_entry_anchor_unique_multi_replacement"
        else:
            reason_code = "explicit_entry_anchor_unique"
        _replace_schedule_list_children_with_event(
            self,
            container=replacement_parent,
            children=children,
            helper="_replace_schedule_list_entry",
            outcome="schedule_list_entry_replaced",
            reason_code=reason_code,
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_RESOLVED_RULE_ID,
            message=(
                "UK replay applied a schedule-list-entry replacement after the "
                "source entry anchor resolved to exactly one direct schedule child."
            ),
            op=op,
            detail=_schedule_entry_detail(
                op,
                target,
                selector,
                blocking=False,
                reason_code=reason_code,
                matched_index=matched_indices[0],
                matched_indices=matched_indices,
                match_mode=next(iter(match_modes.values()), ""),
                match_modes=match_modes,
                entry_count=len(entry_rows),
                replacement_count=len(replacement_nodes),
                carrier_kind=carrier_kind,
                matched_parent_kind=_uk_kind_value(replacement_parent.kind),
                matched_parent_text=(replacement_parent.text or "")[:240],
                matched_heading_text=matched_rows[0].heading_text,
            ),
        )
        return True
