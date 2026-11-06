"""UK replay insertion routing and EID lookup helpers."""

from typing import Any, Protocol, cast

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import (
    _addr_container,
    _addr_field,
    _addr_leaf_kind,
    _addr_leaf_label,
    _canonicalize_eid_tail_label,
    _canonicalize_schedule_paragraph_eid_label,
    _schedule_target_levels,
)
from lawvm.uk_legislation.apply_rebuild import uk_with_attr_set
from lawvm.uk_legislation.authority_filter import _following_eid, _preceding_eid
from lawvm.uk_legislation.canonicalize import uk_find_body_predecessor_parent
from lawvm.uk_legislation.label_algebra import uk_label_sort_key
from lawvm.uk_legislation.provenance_notes import (
    _schedule_list_entry_selector,
    _schedule_list_entry_table_rows_selector,
    _schedule_table_end_rows_selector,
    _table_cell_child_list_insert_selector,
    _table_column_insert_selector,
    _table_row_insert_selector,
)
from lawvm.uk_legislation.provision_extractor import _get_id_sequence
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult, _MISSING_NODE_LOOKUP
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_target_gaps import (
    uk_crossheading_insert_target_gap,
    uk_existing_target_insert_already_materialized,
    uk_existing_target_insert_conflict_detail,
    uk_existing_target_insert_gap,
)
from lawvm.uk_legislation.replay_target_lookup import (
    _uk_node_in_target_root,
    _uk_statute_is_eur_metadata,
    uk_target_lookup_root,
)
from lawvm.uk_legislation.target_anchors import _body_target_eid_suffixes, uk_match_kind_label
from lawvm.uk_legislation.source_definition_structural_insert import (
    UK_DEFINITION_CHILD_STRUCTURAL_INSERT_BEFORE_TAIL_CONNECTOR_RULE_ID,
    UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_RULE_ID,
)
from lawvm.uk_legislation.heading_facets import (
    UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
)
from lawvm.uk_legislation.uk_grafter import _clean_num

_TOP_SCOPED_EID_PREFIXES = frozenset(
    {"annex", "article", "chapter", "division", "part", "schedule", "section"}
)

UK_REPLAY_BODY_ROOT_FALLBACK_INSERT_RULE_ID = (
    "uk_replay_body_root_fallback_insert_resolved"
)

# A structural cross-heading is a sibling of the section-bearing wrapper, not
# a child of the transparent ``p1group``/``crossheading`` chain that often
# carries the named section in the live UK IR.  The recovery is deliberately
# narrow: only this source-owned cross-heading lane may climb that chain, and
# only to the nearest ancestor whose children admit a cross-heading.
UK_CROSSHEADING_STRUCTURAL_WRAPPER_PARENT_RECOVERY_RULE_ID = (
    "uk_replay_crossheading_structural_wrapper_parent_recovered"
)
UK_REPLAY_TOP_LEVEL_SCHEDULE_INSERT_RECOVERY_RULE_ID = (
    "uk_replay_top_level_schedule_insert_recovered"
)
UK_REPLAY_INSERTION_ANCHOR_ROOT_MISMATCH_RULE_ID = (
    "uk_replay_insertion_anchor_root_mismatch"
)
_UK_CROSSHEADING_PARENT_KINDS = frozenset(
    {
        "body",
        "part",
        "chapter",
        "division",
        "subdivision",
        "section",
        "subsection",
        "schedule",
        "appendix",
        "pblock",
    }
)

class _InsertReplaySelf(Protocol):
    @property
    def statute(self) -> IRStatute: ...
    @property
    def eid_map(self) -> dict[str, str]: ...
    @property
    def adjudications_out(self) -> list[CompileAdjudication]: ...

    def _record_invariant_violations(self, op: LegalOperation) -> None: ...

    def _emit_top_section_snapshot(self, op: LegalOperation) -> None: ...

    def _malformed_target_gap(self, target: LegalAddress) -> bool: ...

    def _malformed_target_gap_kind(self, target: LegalAddress) -> str: ...

    def _missing_parent_shape_gap(self, target: LegalAddress) -> bool: ...

    def _missing_parent_shape_gap_kind(self, target: LegalAddress) -> str: ...

    def _schedule_paragraph_carrier_gap(self, target: LegalAddress) -> bool: ...

    def _schedule_paragraph_carrier_gap_kind(self, target: LegalAddress) -> str: ...

    def _leading_blank_subparagraph_gap(self, target: LegalAddress) -> bool: ...

    def _missing_sibling_range_gap(self, target: LegalAddress) -> bool: ...

    def _empty_descendant_shape_gap(self, target: LegalAddress) -> bool: ...

    def _insert_schedule_list_entry_table_rows(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _insert_schedule_list_entry(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _insert_table_cell_child_list_item(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _insert_table_column(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _insert_table_entry_row(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _insert_table_note_after_final_paragraph(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool: ...

    def _insert_crossheading_before_named_target(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool: ...

    def _find_node_by_target(
        self,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult: ...

    def _declare_uk_insert_parent_boundary(
        self,
        op: LegalOperation,
        target: LegalAddress,
        parent: IRNode | None,
    ) -> None: ...

    def _declare_uk_recovery_path(
        self,
        path: tuple[tuple[str, str], ...],
        *,
        rule_id: str,
        address: LegalAddress | None = None,
        root: str | None = None,
    ) -> bool: ...

    def _find_node_and_parent_statute(
        self,
        eid: str,
        *,
        allow_sequence_match: bool = True,
        root: str | None = None,
    ) -> NodeLookupResult: ...

    def _cached_exact_eid_lookup(self, eid: str) -> NodeLookupResult: ...

    def _cached_suffix_eid_lookup(self, eid: str) -> NodeLookupResult: ...

    def _cached_eid_search_lookup(
        self,
        eid: str,
        *,
        allow_sequence_match: bool,
    ) -> NodeLookupResult | None: ...

    def _node_root_for_lookup(self, node: IRNode) -> str | None: ...

    def _log(self, message: str) -> None: ...

    def _record_child_inserted(self, parent: IRNode, node: IRNode) -> None: ...

    def _record_supplement_inserted(self, node: IRNode) -> None: ...

    def _insert_supplement_sorted(self, new_node: IRNode) -> bool: ...

    def _cow_insert_child_sorted_and_record(
        self,
        parent: IRNode,
        new_node: IRNode,
    ) -> bool: ...

    def _cow_insert_child_at_index_and_record(
        self,
        parent: IRNode,
        idx: int,
        new_node: IRNode,
    ) -> bool: ...

    def _cow_replace_children_and_record(
        self,
        parent: IRNode,
        new_children: list[IRNode],
        *,
        new_node: IRNode,
    ) -> bool: ...

    def _cached_exact_eid_lookup(self, eid: str) -> NodeLookupResult: ...

    def _cached_suffix_eid_lookup(self, eid: str) -> NodeLookupResult: ...

    def _cached_eid_search_lookup(
        self,
        eid: str,
        *,
        allow_sequence_match: bool,
    ) -> NodeLookupResult | None: ...

    def _store_eid_search_cache(
        self,
        eid: str,
        *,
        allow_sequence_match: bool,
        result: NodeLookupResult,
    ) -> None: ...


def _insert_replay_self(replay: object) -> _InsertReplaySelf:
    return cast(_InsertReplaySelf, replay)


def _normalized_definition_text(text: object) -> str:
    return " ".join(str(text or "").split()).strip().lower()


def _definition_child_identity(node: IRNode) -> tuple[str, str]:
    return (
        _normalized_definition_text(node.attrs.get("definition_term")),
        _clean_num(str(node.attrs.get("definition_child_label") or "")),
    )


def _find_parent_by_identity(
    root: IRNode,
    target: IRNode,
) -> tuple[IRNode | None, int | None]:
    """Find the direct parent/index of *target* without label re-resolution.

    Cross-heading placement recovery runs after a target may have been found by
    recursive descent.  Labels are therefore not a safe way to recover the
    wrapper chain: duplicate/empty UK wrapper labels are common and a second
    label lookup would violate the target-binding proof.  The replay IR is
    immutable, so identity is stable for this one fold and is the exact node
    returned by the typed resolver.
    """
    for index, child in enumerate(root.children):
        if child is target:
            return root, index
        if child.children:
            parent, child_index = _find_parent_by_identity(child, target)
            if parent is not None:
                return parent, child_index
    return None, None


class UKReplayInsertApplyMixin:
    statute: IRStatute
    eid_map: dict[str, str]

    def _skip_insert_if_parent_already_has_target_child(
        self,
        *,
        parent_node: IRNode,
        target: LegalAddress,
        op: LegalOperation,
        target_resolution_recovery: str,
    ) -> bool:
        replay = _insert_replay_self(self)
        leaf_kind = _addr_leaf_kind(target)
        leaf_label = _addr_leaf_label(target)
        if not leaf_kind or not leaf_label:
            return False
        if op.payload is None:
            return False
        payload_label = _clean_num(str(op.payload.label or ""))
        if payload_label != _clean_num(str(leaf_label)):
            return False
        payload_kind = str(getattr(op.payload.kind, "value", op.payload.kind) or "").lower()
        if payload_kind and payload_kind != str(leaf_kind).lower():
            return False
        existing_child = next(
            (
                child
                for child in parent_node.children
                if uk_match_kind_label(child, str(leaf_kind), str(leaf_label))
            ),
            None,
        )
        if existing_child is None:
            return False
        if uk_existing_target_insert_already_materialized(existing_child, op):
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_existing_target_already_materialized",
                message=(
                    "UK replay skipped insert: target child already exists under "
                    "the resolved parent with the same normalized payload text."
                ),
                op=op,
                detail=uk_replay_action_target_detail(
                    op,
                    target,
                    blocking=False,
                    payload_kind=str(op.payload.kind),
                    payload_label=op.payload.label or "",
                    target_resolution_recovery=target_resolution_recovery,
                ),
            )
            return True
        conflict_detail = uk_existing_target_insert_conflict_detail(existing_child, op)
        _append_uk_replay_adjudication(
            replay.adjudications_out,
            kind="uk_replay_existing_target_conflict_gap" if conflict_detail else "uk_replay_existing_target_gap",
            message=(
                "UK replay skipped insert: resolved parent already contains "
                "the target child before applying the op."
            ),
            op=op,
            detail=uk_replay_blocking_action_target_detail(
                op,
                target,
                payload_kind=str(op.payload.kind),
                payload_label=op.payload.label or "",
                target_resolution_recovery=target_resolution_recovery,
                **(conflict_detail or {}),
            ),
        )
        return True

    def _apply_insert_op(
        self,
        op: LegalOperation,
        target: LegalAddress,
        node: IRNode | None,
        insert_existing_target_resolution: str,
    ) -> None:
        replay = _insert_replay_self(self)
        if op.payload is not None:
            if uk_crossheading_insert_target_gap(target, op):
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_crossheading_target_gap",
                    message=(
                        "UK replay skipped crossheading insert: target has no explicit "
                        "crossheading identity or placement anchor."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        payload_kind=str(op.payload.kind),
                        payload_text=(op.payload.text or "")[:200],
                    ),
                )
                return
            if uk_existing_target_insert_gap(target, node, op):
                if uk_existing_target_insert_already_materialized(node, op):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind="uk_replay_existing_target_already_materialized",
                        message=(
                            "UK replay skipped insert: target already exists with the same "
                            "normalized payload text."
                        ),
                        op=op,
                        detail=uk_replay_action_target_detail(
                            op,
                            target,
                            blocking=False,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                            target_resolution_recovery=insert_existing_target_resolution,
                        ),
                    )
                    return
                if conflict_detail := uk_existing_target_insert_conflict_detail(node, op):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind="uk_replay_existing_target_conflict_gap",
                        message=(
                            "UK replay skipped insert: target path already exists with "
                            "different normalized payload text."
                        ),
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                            target_resolution_recovery=insert_existing_target_resolution,
                            **conflict_detail,
                        ),
                    )
                    return
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_existing_target_gap",
                    message="UK replay skipped insert: target path already exists before applying the op.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        payload_kind=str(op.payload.kind),
                        payload_label=op.payload.label or "",
                        target_resolution_recovery=insert_existing_target_resolution,
                    ),
                )
                return
            # Clone payload so repeated ops (same source for multiple targets) don't share nodes
            inserted = self._insert_node_v2(
                target,
                op.payload,
                op,
            )
            if inserted:
                replay._record_invariant_violations(op)
                replay._emit_top_section_snapshot(op)
            else:
                if _schedule_list_entry_table_rows_selector(op) is not None:
                    return
                if _schedule_table_end_rows_selector(op) is not None:
                    return
                if _schedule_list_entry_selector(op) is not None:
                    return
                if _table_cell_child_list_insert_selector(op) is not None:
                    return
                if _table_column_insert_selector(op) is not None:
                    return
                if _table_row_insert_selector(op) is not None:
                    return
                if replay._malformed_target_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind=replay._malformed_target_gap_kind(target),
                        message="UK replay skipped insert: lowered target path is malformed.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                if replay._missing_parent_shape_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind=replay._missing_parent_shape_gap_kind(target),
                        message="UK replay skipped insert: immediate parent target path is structurally absent.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                if replay._schedule_paragraph_carrier_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind=replay._schedule_paragraph_carrier_gap_kind(target),
                        message="UK replay skipped insert: schedule target expects a paragraph carrier that is absent or wrapped by legacy p1group structure.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                if replay._leading_blank_subparagraph_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind="uk_replay_absent_sibling_range_gap",
                        message="UK replay skipped insert: target falls inside an absent leading numeric subparagraph gap under blank schedule placeholders.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                if replay._missing_sibling_range_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind="uk_replay_absent_sibling_range_gap",
                        message="UK replay skipped insert: target falls inside an absent sibling range under the parent path.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                if replay._empty_descendant_shape_gap(target):
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind="uk_replay_empty_descendant_shape_gap",
                        message="UK replay skipped insert: parent target exists but has no descendant structural shape.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(op.payload.kind),
                            payload_label=op.payload.label or "",
                        ),
                    )
                    return
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_payload_mismatch",
                    message="UK replay skipped insert: payload could not be inserted by target path.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        payload_kind=str(op.payload.kind),
                        payload_label=op.payload.label or "",
                    ),
                )
        else:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_payload_missing",
                message="UK replay skipped insert: payload missing.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(op, target),
            )

    def _insert_table_note_after_final_paragraph(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool:
        """Insert a source-owned prose note after one final descendant table.

        The lowering rule is deliberately narrow: replay must find exactly one
        table below the affected provision, that table must be the final child
        of its actual parent, and the next sibling must not already contain a
        conflicting note.  Failure is handled here as a typed adjudication so
        the generic structural inserter cannot append the note to the section
        or silently choose a different table.
        """
        replay = _insert_replay_self(self)
        parent_node, _, _ = replay._find_node_by_target(target)
        if parent_node is None:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_table_note_parent_gap",
                message=(
                    "UK replay skipped table note insertion: affected provision "
                    "was absent."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    rule_id="uk_replay_table_note_parent_gap",
                    family="source_table_elaboration",
                    reason="affected_provision_absent",
                    payload_text=(new_node.text or "")[:400],
                ),
            )
            return True

        table_matches: list[tuple[IRNode, IRNode, int]] = []

        def _walk(node: IRNode) -> None:
            for index, child in enumerate(node.children):
                child_kind = getattr(child.kind, "value", child.kind)
                if str(child_kind).lower() == "table":
                    table_matches.append((child, node, index))
                _walk(child)

        _walk(parent_node)
        if len(table_matches) != 1:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_table_note_table_not_unique",
                message=(
                    "UK replay skipped table note insertion: source-owned note "
                    "requires exactly one descendant table."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    rule_id="uk_replay_table_note_table_not_unique",
                    family="source_table_elaboration",
                    reason="table_descendant_count_not_one",
                    descendant_table_count=len(table_matches),
                    payload_text=(new_node.text or "")[:400],
                ),
            )
            return True

        table_node, table_parent, table_index = table_matches[0]
        if table_index != len(table_parent.children) - 1:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_table_note_table_not_final",
                message=(
                    "UK replay skipped table note insertion: the unique table "
                    "was not the final child of its actual parent."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    rule_id="uk_replay_table_note_table_not_final",
                    family="source_table_elaboration",
                    reason="table_not_final_child",
                    table_parent_kind=str(
                        getattr(table_parent.kind, "value", table_parent.kind)
                    ),
                    table_parent_label=str(table_parent.label or ""),
                    table_index=table_index,
                    table_parent_child_count=len(table_parent.children),
                    payload_text=(new_node.text or "")[:400],
                ),
            )
            return True

        if table_node is None:  # defensive; the uniqueness check above owns this
            return True
        if table_parent.children and len(table_parent.children) > table_index + 1:
            following = table_parent.children[table_index + 1]
            if " ".join(str(following.text or "").split()) == " ".join(
                str(new_node.text or "").split()
            ):
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_table_note_already_materialized",
                    message=(
                        "UK replay skipped table note insertion: matching note "
                        "already follows the unique final table."
                    ),
                    op=op,
                    detail=uk_replay_action_target_detail(
                        op,
                        target,
                        blocking=False,
                        rule_id="uk_replay_table_note_already_materialized",
                        family="source_table_elaboration",
                        reason="matching_note_already_follows_table",
                        table_parent_kind=str(
                            getattr(table_parent.kind, "value", table_parent.kind)
                        ),
                        table_parent_label=str(table_parent.label or ""),
                        payload_text=(new_node.text or "")[:400],
                    ),
                )
                return True

        inserted = replay._cow_insert_child_at_index_and_record(
            table_parent,
            table_index + 1,
            new_node,
        )
        if not inserted:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_table_note_insert_failed",
                message=(
                    "UK replay could not rebuild the unique table parent for a "
                    "source-owned note insertion."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    rule_id="uk_replay_table_note_insert_failed",
                    family="source_table_elaboration",
                    reason="copy_on_write_parent_rebuild_failed",
                    table_parent_kind=str(
                        getattr(table_parent.kind, "value", table_parent.kind)
                    ),
                    table_parent_label=str(table_parent.label or ""),
                    payload_text=(new_node.text or "")[:400],
                ),
            )
            return True
        _append_uk_replay_adjudication(
            replay.adjudications_out,
            kind="uk_replay_table_note_after_final_paragraph_insert_resolved",
            message=(
                "UK replay inserted a source-owned prose note immediately after "
                "the unique final table in its actual parent."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                rule_id="uk_replay_table_note_after_final_paragraph_insert_resolved",
                family="source_table_elaboration",
                reason="unique_final_table_parent_sibling_insert",
                table_parent_kind=str(
                    getattr(table_parent.kind, "value", table_parent.kind)
                ),
                table_parent_label=str(table_parent.label or ""),
                table_index=table_index,
                payload_text=(new_node.text or "")[:400],
            ),
        )
        return True

    def _insert_crossheading_before_named_target(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool:
        """Insert one source-owned cross-heading immediately before its target.

        The operation targets the existing provision rather than a synthetic
        empty ``crossheading`` address.  That makes the source's placement
        anchor explicit and lets replay resolve the actual parent/slot without
        re-deriving semantics from rendered text.  The existing target node is
        never reparented or rekeyed: the wrapper is a new sibling, and the
        adjudication records that identity crosswalk and the resulting
        no-migration proof.
        """
        replay = _insert_replay_self(self)
        attrs = dict(new_node.attrs)
        if str(attrs.get("source_rule_id") or "") != UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID:
            return False
        target_kind = _addr_leaf_kind(target) or ""
        target_label = _clean_num(_addr_leaf_label(target) or "")
        if target_kind not in {"section", "article"} or not target_label:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_target_shape_gap",
                message=(
                    "UK replay refused a structural cross-heading insert whose "
                    "typed target is not a labelled section/article."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                    source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                    target_kind=target_kind,
                    target_label=target_label,
                ),
            )
            return True
        fragment_target_kind = str(attrs.get("target_kind") or "").casefold()
        fragment_target_label = _clean_num(str(attrs.get("target_label") or ""))
        if fragment_target_kind != target_kind or fragment_target_label != target_label:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_source_target_mismatch",
                message=(
                    "UK replay refused a structural cross-heading insert because "
                    "the source fragment target and operation target differ."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                    source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                    fragment_target_kind=fragment_target_kind,
                    fragment_target_label=fragment_target_label,
                    target_kind=target_kind,
                    target_label=target_label,
                ),
            )
            return True

        target_node, parent, target_index = replay._find_node_by_target(
            target,
            allow_recursive_match=True,
            target_resolution_op=op,
        )
        if target_node is None or parent is None or target_index is None:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_anchor_unresolved",
                message=(
                    "UK replay could not resolve the unique named provision "
                    "before which the cross-heading must be inserted."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                    source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                    target_resolution="missing_or_ambiguous_named_target",
                ),
            )
            return True
        actual_target_kind = str(target_node.kind.value).casefold()
        actual_target_label = _clean_num(str(target_node.label or ""))
        if actual_target_kind != target_kind or actual_target_label != target_label:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_anchor_mismatch",
                message=(
                    "UK replay resolved a node at the named path, but its kind "
                    "or label does not match the source-owned anchor."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                    source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                    resolved_kind=actual_target_kind,
                    resolved_label=actual_target_label,
                    target_kind=target_kind,
                    target_label=target_label,
                ),
            )
            return True

        # ``_find_node_by_target`` returns the physical parent of the named
        # section.  UK CLML commonly puts that section below a transparent
        # ``p1group`` and, for amendment payloads, below an additional empty
        # ``crossheading`` wrapper.  A crossheading cannot legally be inserted
        # below either wrapper (the shared nesting invariant rejects it), so
        # recover the nearest legal ancestor and insert before the wrapper that
        # actually contains the named section.  This is a placement recovery,
        # not a second target search: the target object and its identity stay
        # exactly those proved above.
        placement_parent = parent
        placement_index = target_index
        placement_recovery: dict[str, str] | None = None
        if str(parent.kind.value).casefold() == "p1group":
            wrapper = parent
            wrapper_parent, wrapper_index = _find_parent_by_identity(
                replay.statute.body,
                wrapper,
            )
            if wrapper_parent is None:
                for supplement in replay.statute.supplements:
                    wrapper_parent, wrapper_index = _find_parent_by_identity(
                        supplement,
                        wrapper,
                    )
                    if wrapper_parent is not None:
                        break
            while (
                wrapper_parent is not None
                and wrapper_index is not None
                and str(wrapper_parent.kind.value).casefold()
                not in _UK_CROSSHEADING_PARENT_KINDS
            ):
                wrapper = wrapper_parent
                wrapper_parent, wrapper_index = _find_parent_by_identity(
                    replay.statute.body,
                    wrapper,
                )
                if wrapper_parent is None:
                    for supplement in replay.statute.supplements:
                        wrapper_parent, wrapper_index = _find_parent_by_identity(
                            supplement,
                            wrapper,
                        )
                        if wrapper_parent is not None:
                            break
            if wrapper_parent is not None and wrapper_index is not None:
                placement_parent = wrapper_parent
                placement_index = wrapper_index
                placement_recovery = {
                    "rule_id": UK_CROSSHEADING_STRUCTURAL_WRAPPER_PARENT_RECOVERY_RULE_ID,
                    "source_parent_kind": str(parent.kind.value),
                    "source_parent_label": str(parent.label or ""),
                    "wrapper_kind": str(wrapper.kind.value),
                    "wrapper_label": str(wrapper.label or ""),
                    "placement_parent_kind": str(wrapper_parent.kind.value),
                    "placement_parent_label": str(wrapper_parent.label or ""),
                }

        existing = (
            placement_parent.children[placement_index - 1]
            if placement_index > 0
            else None
        )
        if existing is not None and str(existing.kind.value).casefold() == "crossheading":
            existing_text = " ".join((existing.text or "").split()).strip().casefold()
            payload_text = " ".join((new_node.text or "").split()).strip().casefold()
            if existing_text == payload_text:
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_crossheading_structural_insert_already_materialized",
                    message=(
                        "UK replay found the exact source-owned cross-heading already "
                        "immediately before the named target."
                    ),
                    op=op,
                    detail=uk_replay_action_target_detail(
                        op,
                        target,
                        blocking=False,
                        source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                        identity_key=str(attrs.get("identity_key") or ""),
                        target_resolution="direct_preceding_crossheading_exact_text",
                        migration_status="no_migration_required_target_identity_preserved",
                    ),
                )
                return True
            # In the wrapper-parent recovery lane ``existing`` is the sibling
            # immediately before the *wrapper*, not a node occupying the
            # before-target slot.  A different heading there is lawful (for
            # example the preceding ``Chargeable gains`` cross-heading); only
            # an exact-text match is an idempotence witness.  The direct-parent
            # lane retains its original conflict guard.
            if placement_recovery is None:
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_crossheading_structural_insert_conflict",
                    message=(
                        "UK replay refused to overwrite a different cross-heading "
                        "already occupying the exact before-target slot."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        payload_kind=str(new_node.kind),
                        payload_text=(new_node.text or "")[:240],
                        source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                        existing_text=(existing.text or "")[:240],
                        identity_key=str(attrs.get("identity_key") or ""),
                    ),
                )
                return True

        identity_key = str(attrs.get("identity_key") or "").strip()
        if not identity_key:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_identity_gap",
                message=(
                    "UK replay refused a structural cross-heading insert without "
                    "the source-owned stable identity crosswalk."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                    source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                ),
            )
            return True
        inserted = replay._cow_insert_child_at_index_and_record(
            placement_parent,
            placement_index,
            new_node,
        )
        if not inserted:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_crossheading_structural_insert_failed",
                message=(
                    "UK replay could not commit the copy-on-write sibling insert "
                    "for the source-owned cross-heading."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_text=(new_node.text or "")[:240],
                source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                identity_key=identity_key,
                placement_recovery=placement_recovery,
            ),
        )
            return True
        _append_uk_replay_adjudication(
            replay.adjudications_out,
            kind="uk_replay_crossheading_structural_insert_resolved",
            message=(
                "UK replay inserted the source-owned cross-heading immediately "
                "before the unique named target without changing the target's "
                "identity or reparenting its body."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                identity_key=identity_key,
                target_parent_kind=str(placement_parent.kind.value),
                target_parent_label=str(placement_parent.label or ""),
                target_index=placement_index,
                source_target_parent_kind=str(parent.kind.value),
                source_target_parent_label=str(parent.label or ""),
                placement_recovery=placement_recovery,
                target_eid=str(
                    target_node.attrs.get("eId") or target_node.attrs.get("id") or ""
                ),
                inserted_crossheading_identity=identity_key,
                identity_crosswalk={
                    "source_target_ref": str(attrs.get("target_ref") or ""),
                    "target_address": legal_address_identity_token(target),
                    "target_eid": str(
                        target_node.attrs.get("eId") or target_node.attrs.get("id") or ""
                    ),
                    "crossheading_identity": identity_key,
                },
                migration_evidence={
                    "status": "no_migration_required_target_identity_preserved",
                    "reason_code": "new_sibling_does_not_reparent_or_rekey_target",
                },
            ),
        )
        return True

    def _insert_node_v2(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool:
        replay = _insert_replay_self(self)
        from lawvm.uk_legislation.canonicalize import uk_resolve_insertion_parent

        schedule_list_entry_table_rows_selector = _schedule_list_entry_table_rows_selector(op)
        if schedule_list_entry_table_rows_selector is not None:
            return replay._insert_schedule_list_entry_table_rows(
                target,
                new_node,
                op,
                schedule_list_entry_table_rows_selector,
            )
        schedule_table_end_rows_selector = _schedule_table_end_rows_selector(op)
        if schedule_table_end_rows_selector is not None:
            return replay._insert_schedule_list_entry_table_rows(
                target,
                new_node,
                op,
                schedule_table_end_rows_selector,
            )
        schedule_list_entry_selector = _schedule_list_entry_selector(op)
        if schedule_list_entry_selector is not None:
            return replay._insert_schedule_list_entry(target, new_node, op, schedule_list_entry_selector)
        table_cell_child_list_insert_selector = _table_cell_child_list_insert_selector(op)
        if table_cell_child_list_insert_selector is not None:
            return replay._insert_table_cell_child_list_item(
                target,
                new_node,
                op,
                table_cell_child_list_insert_selector,
            )
        table_column_insert_selector = _table_column_insert_selector(op)
        if table_column_insert_selector is not None:
            return replay._insert_table_column(target, new_node, op, table_column_insert_selector)
        table_row_insert_selector = _table_row_insert_selector(op)
        if table_row_insert_selector is not None:
            return replay._insert_table_entry_row(target, new_node, op, table_row_insert_selector)
        if str(new_node.attrs.get("source_rule_id") or "") == (
            "uk_effect_table_note_after_final_paragraph_insert"
        ):
            return replay._insert_table_note_after_final_paragraph(target, new_node, op)
        if str(new_node.attrs.get("source_rule_id") or "") == (
            UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID
        ):
            return replay._insert_crossheading_before_named_target(target, new_node, op)
        if self._insert_definition_child_structural_sibling(target, new_node, op):
            return True

        prec_eid = _preceding_eid(op)
        following_eid = _following_eid(op)

        anchor_root_mismatch_reported = False

        def _find_root_scoped_anchor(eid: str) -> NodeLookupResult:
            """Resolve an insertion anchor only inside the target compartment.

            Anchor EIDs are historical side-channel hints and are not globally
            unique across the UK body/supplements forest.  A body anchor with
            the same EID shape as a schedule operation must never win before
            the explicit target root is consulted.  Keep the mismatch visible
            as a typed adjudication, then let the explicit target/path resolver
            choose the parent or fail closed.
            """

            nonlocal anchor_root_mismatch_reported
            result = self._find_node_and_parent_statute(
                eid,
                root=uk_target_lookup_root(target),
            )
            if result.node is not None and _uk_node_in_target_root(
                self.statute,
                target,
                result.node,
            ):
                return result
            if result.node is None:
                # The unscoped probe is observation-only: it can explain why
                # an anchor was withheld, but its node is never returned as a
                # replay parent.  This keeps the mismatch visible without
                # reintroducing a cross-compartment authority path.
                global_result = self._find_node_and_parent_statute(eid)
                if global_result.node is None or _uk_node_in_target_root(
                    self.statute,
                    target,
                    global_result.node,
                ):
                    return result
                result = global_result
            if not anchor_root_mismatch_reported:
                anchor_root_mismatch_reported = True
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind=UK_REPLAY_INSERTION_ANCHOR_ROOT_MISMATCH_RULE_ID,
                    message=(
                        "UK replay ignored an insertion anchor resolved outside "
                        "the operation's explicit compartment root; the anchor "
                        "cannot reroute the target into another forest root."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        family="target_resolution_recovery",
                        reason_code="insertion_anchor_root_mismatch",
                        anchor_eid=eid,
                        anchor_target=legal_address_identity_token(target),
                        target_root=target.root,
                        strict_disposition="record",
                    ),
                )
            return NodeLookupResult(node=None, parent=None, index=None)

        parent_node, insert_idx = uk_resolve_insertion_parent(
            target=target,
            body_root=self.statute.body,
            node_kind=str(new_node.kind),
            node_label=new_node.label,
            preceding_eid=prec_eid,
            following_eid=following_eid,
            find_node_by_target=replay._find_node_by_target,
            find_node_and_parent_statute=_find_root_scoped_anchor,
            label_sort_key=uk_label_sort_key,
        )
        replay._declare_uk_insert_parent_boundary(op, target, parent_node)
        target_eid = self._derive_target_eid(target)
        if target_eid and "eId" not in new_node.attrs and "id" not in new_node.attrs:
            new_node = uk_with_attr_set(new_node, "eId", target_eid)

        def _inherit_parent_local_eid(parent_node: IRNode, candidate: IRNode) -> IRNode:
            parent_eid = str(parent_node.attrs.get("eId") or parent_node.attrs.get("id") or "")
            current_eid = str(candidate.attrs.get("eId") or candidate.attrs.get("id") or "")
            label = str(candidate.label or _addr_leaf_label(target) or "").strip()
            if not parent_eid or not label:
                return candidate
            candidate_kind = str(candidate.kind or "").lower()
            is_body_structural_container = (
                _addr_container(target) != "schedule"
                and candidate_kind in {"part", "chapter"}
            )
            if current_eid and (
                (
                    target_eid
                    and current_eid.lower() == target_eid.lower()
                    and (
                        _addr_container(target) == "schedule"
                        or is_body_structural_container
                    )
                )
                or current_eid in self.eid_map.values()
            ):
                # The candidate already carries its source-derived canonical eId
                # (a schedule descendant matching the target, or a body part/
                # chapter container whose hierarchical eId was synthesized from
                # the target). It is authoritative; do not overwrite it with a
                # parent-local label suffix.
                return candidate
            if target_eid and (
                _addr_container(target) == "schedule" or is_body_structural_container
            ):
                candidate = uk_with_attr_set(candidate, "eId", target_eid)
                return candidate
            candidate = uk_with_attr_set(candidate, "eId", f"{parent_eid}-{label}")
            return candidate

        if parent_node and insert_idx is not None:
            if self._skip_insert_if_parent_already_has_target_child(
                parent_node=parent_node,
                target=target,
                op=op,
                target_resolution_recovery="resolved_parent_child_duplicate_guard",
            ):
                return True
            new_node = _inherit_parent_local_eid(parent_node, new_node)
            replay._log(f"  EXECUTOR: inserting {new_node.kind} {new_node.label} at routed index {insert_idx}")
            # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW insert at routed index
            # + thread the rebuilt parent up to the statute root, replacing the
            # in-place ``uk_insert_node_at_index + uk_replace_children`` mutation.
            return replay._cow_insert_child_at_index_and_record(
                parent_node, insert_idx, new_node
            )
        if parent_node:
            if self._skip_insert_if_parent_already_has_target_child(
                parent_node=parent_node,
                target=target,
                op=op,
                target_resolution_recovery="resolved_parent_child_duplicate_guard",
            ):
                return True
            new_node = _inherit_parent_local_eid(parent_node, new_node)
            replay._log(
                f"  EXECUTOR: inserting {new_node.kind} {new_node.label} into {parent_node.kind} {parent_node.label}"
            )
            # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW sorted-insert variant;
            # rebuilds parent + threads up via ``_replace_ancestor_chain``.
            return replay._cow_insert_child_sorted_and_record(parent_node, new_node)

        # Build parent address by dropping the last path segment.
        # Single-segment paths (e.g. section:2a) get parent = body/schedules directly,
        # matching the old IRTargetRef behaviour where parent_target.section=None caused
        # _find_node_by_target to return the body node for non-schedule containers.
        container = _addr_container(target)
        parent_addr = target.parent() if len(target.path) > 1 else None

        if parent_addr is not None:
            p_node, _, _ = replay._find_node_by_target(parent_addr)
            if p_node is not None and ("definition_term" in p_node.attrs or "definition_child_label" in p_node.attrs):
                p_node = None

            if p_node:
                if self._skip_insert_if_parent_already_has_target_child(
                    parent_node=p_node,
                    target=target,
                    op=op,
                    target_resolution_recovery="explicit_parent_child_duplicate_guard",
                ):
                    return True
                new_node = _inherit_parent_local_eid(p_node, new_node)
                replay._log(
                    f"  EXECUTOR: inserting {new_node.kind} {new_node.label} into {p_node.kind} {p_node.label}"
                )
                # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW sorted-insert
                # variant; rebuilds parent + threads up to the statute root.
                return replay._cow_insert_child_sorted_and_record(p_node, new_node)
        elif container == "schedule":
            # Single-segment schedule target: the target IS the schedule — insert payload into it,
            # but only when the payload is a part, chapter, or section (structural containers
            # that appear as direct children of schedules).  Paragraph/subsection payloads
            # targeted at a whole schedule are likely table-row inserts (e.g. concordat
            # schedules) whose EIDs don't match oracle EIDs — fall through to the EID-derived
            # logic in those cases.
            #
            # A schedule payload targeted at a whole schedule path (for example
            # ``schedule:7a`` with payload kind ``schedule``) is a top-level
            # schedule insertion and must be added to ``statute.supplements``.
            # Falling through to the EID-derived parent lookup turns
            # ``schedule-7a`` into parent ``schedule`` and can incorrectly nest
            # the new schedule under an existing schedule branch like
            # ``schedule-7``.
            _sch_structural = {"part", "chapter", "section", "article", "p1group", "crossheading"}
            new_kind = str(new_node.kind).lower()
            if new_kind == "schedule":
                replay._log(f"  EXECUTOR: inserting schedule {new_node.label} at top-level")
                replay._declare_uk_recovery_path(
                    (),
                    rule_id=UK_REPLAY_TOP_LEVEL_SCHEDULE_INSERT_RECOVERY_RULE_ID,
                    root="supplements",
                )
                inserted = replay._insert_supplement_sorted(new_node)
                if inserted:
                    _append_uk_replay_adjudication(
                        replay.adjudications_out,
                        kind=UK_REPLAY_TOP_LEVEL_SCHEDULE_INSERT_RECOVERY_RULE_ID,
                        message=(
                            "UK replay recovered a top-level schedule insertion "
                            "into the supplements compartment."
                        ),
                        op=op,
                        detail=uk_replay_recovery_action_target_detail(
                            op,
                            target,
                            family="target_resolution_recovery",
                            recovery_target="supplements_root",
                            source_shape="top_level_schedule_payload",
                        ),
                    )
                return inserted
            if new_kind in _sch_structural:
                sch_node, _, _ = replay._find_node_by_target(target)
                if sch_node:
                    sch_node = cast(IRNode, sch_node)
                    if self._skip_insert_if_parent_already_has_target_child(
                        parent_node=sch_node,
                        target=target,
                        op=op,
                        target_resolution_recovery="schedule_root_child_duplicate_guard",
                    ):
                        return True
                    new_node = _inherit_parent_local_eid(sch_node, new_node)
                    replay._log(
                        f"  EXECUTOR: inserting {new_node.kind} {new_node.label} into schedule {sch_node.label}"
                    )
                    # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW sorted-insert
                    # variant; rebuilds sch_node + threads up to the statute root.
                    return replay._cow_insert_child_sorted_and_record(sch_node, new_node)
                return False
        else:
            # Single-segment non-schedule target: prefer inserting after the
            # nearest existing same-kind predecessor in its actual parent,
            # because UK body sections/articles often live under wrappers like
            # crossheading -> p1group rather than directly under body.
            pred_parent, pred_idx, pred_label = uk_find_body_predecessor_parent(
                self.statute.body,
                str(new_node.kind),
                new_node.label,
                label_sort_key=uk_label_sort_key,
            )
            if pred_parent is not None and pred_idx is not None:
                if self._skip_insert_if_parent_already_has_target_child(
                    parent_node=pred_parent,
                    target=target,
                    op=op,
                    target_resolution_recovery="body_predecessor_parent_child_duplicate_guard",
                ):
                    return True
                replay._log(
                    f"  EXECUTOR: inserting {new_node.kind} {new_node.label} after body predecessor {pred_label}"
                )
                # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW insert-after-predecessor
                # variant; rebuilds pred_parent + threads up to the statute root.
                return replay._cow_insert_child_at_index_and_record(
                    pred_parent, pred_idx + 1, new_node
                )

            # No suitable predecessor exists in the body tree: fall back to a
            # true body-root insertion.
            replay._log(f"  EXECUTOR: inserting {new_node.kind} {new_node.label} into body (top-level)")
            # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW sorted-insert variant
            # against the body root; no in-place mutation of body.children.
            return replay._cow_insert_child_sorted_and_record(self.statute.body, new_node)

        if "-" in target_eid:
            parent_eid = "-".join(target_eid.split("-")[:-1])
            p_node, _, _ = self._find_node_and_parent_statute(
                parent_eid,
                root=uk_target_lookup_root(parent_addr or target),
            )
            # Defense-in-depth against a §1.1 silent target hijack: the
            # EID-derived parent lookup uses sequence-token matching, which
            # collapses a section-level eId like ``section-75b`` onto a
            # paragraph-level node like ``section-75-b`` (both flatten to the
            # token sequence ``section/75/b``).  Binding the insert there would
            # silently absorb a section-level target into a paragraph sibling
            # with no failed-op signal.  Refuse the bind when the resolved node
            # is not kind-compatible with the named parent leaf, so the caller
            # falls through to a fail-loud ``uk_replay_missing_..._parent_shape_gap``.
            if p_node is not None and parent_addr is not None and not self._eid_candidate_matches_target_leaf(
                p_node,
                parent_addr,
            ):
                p_node = None
            if p_node:
                if self._skip_insert_if_parent_already_has_target_child(
                    parent_node=p_node,
                    target=target,
                    op=op,
                    target_resolution_recovery="eid_parent_child_duplicate_guard",
                ):
                    return True
                new_node = _inherit_parent_local_eid(p_node, new_node)
                replay._log(f"  EXECUTOR: inserting {new_node.kind} {new_node.label} into parent {parent_eid}")
                parent_node = cast(IRNode, p_node)
                # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW sorted-insert
                # variant; rebuilds parent_node + threads up to the statute root.
                return replay._cow_insert_child_sorted_and_record(parent_node, new_node)

        if container == "schedule" and len(target.path) > 1:
            replay._log(
                "  EXECUTOR: refusing body-root fallback for schedule descendant "
                f"{new_node.kind} {new_node.label} target {target}"
            )
            return False

        body_root_kinds = {
            "part",
            "chapter",
            "crossheading",
            "pblock",
            "division",
            "section",
            "article",
            "rule",
            "regulation",
            "p1group",
            "schedule",
        }
        new_kind = str(new_node.kind).lower()
        if new_kind not in body_root_kinds:
            replay._log(
                "  EXECUTOR: WARN refusing impossible body-root fallback for "
                f"{new_node.kind} {new_node.label} target {target}"
            )
            return False
        replay._log(f"  EXECUTOR: fallback inserting {new_node.kind} {new_node.label} into body")
        # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW insertion at the body root
        # or via the supplement-sorted path; both rebuild the parent (body or
        # supplements list) without in-place mutation.
        if new_kind == "schedule":
            inserted = replay._insert_supplement_sorted(new_node)
        else:
            inserted = replay._cow_insert_child_sorted_and_record(
                self.statute.body, new_node
            )
            if not inserted:
                return False
        # A sorted supplement insert can reject an occupied label.  Do not
        # claim a body/supplement-root recovery (or return success) when the
        # write did not land; the normal missing-parent classifier owns the
        # rejected lane and preserves the duplicate witness.
        if not inserted:
            return False
        replay._declare_uk_recovery_path(
            (),
            rule_id=UK_REPLAY_BODY_ROOT_FALLBACK_INSERT_RULE_ID,
            address=target,
        )
        _append_uk_replay_adjudication(
            replay.adjudications_out,
            kind=UK_REPLAY_BODY_ROOT_FALLBACK_INSERT_RULE_ID,
            message=(
                "UK replay inserted a payload at body/supplement root after "
                "target parent resolution failed."
            ),
            op=op,
            detail=uk_replay_recovery_action_target_detail(
                op,
                target,
                family="target_resolution_recovery",
                recovery_target="supplement_root" if new_kind == "schedule" else "body_root",
                payload_kind=str(new_node.kind),
                payload_label=new_node.label or "",
                derived_target_eid=target_eid,
            ),
        )
        return True

    def _insert_definition_child_structural_sibling(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool:
        replay = _insert_replay_self(self)
        if new_node.attrs.get("source_rule_id") not in {
            UK_DEFINITION_CHILD_STRUCTURAL_SIBLING_INSERT_RULE_ID,
            UK_DEFINITION_CHILD_STRUCTURAL_INSERT_BEFORE_TAIL_CONNECTOR_RULE_ID,
        }:
            return False
        parent_addr = target.parent() if len(target.path) > 1 else None
        if parent_addr is None:
            return False
        parent_node, _, _ = replay._find_node_by_target(parent_addr)
        if parent_node is None:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_definition_child_structural_sibling_parent_gap",
                message="UK replay skipped definition-child sibling insert: definition section parent was absent.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_label=new_node.label or "",
                    strict_disposition="block",
                ),
            )
            return True
        definition_term, inserted_label = _definition_child_identity(new_node)
        anchor_label = _clean_num(str(new_node.attrs.get("source_anchor_child_label") or ""))
        if not definition_term or not inserted_label or not anchor_label:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_definition_child_structural_sibling_anchor_gap",
                message="UK replay skipped definition-child sibling insert: payload lacks scoped definition-child identity.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_label=new_node.label or "",
                    strict_disposition="block",
                ),
            )
            return True

        existing_indexes = [
            index
            for index, child in enumerate(parent_node.children)
            if _definition_child_identity(child) == (definition_term, inserted_label)
        ]
        if existing_indexes:
            existing = parent_node.children[existing_indexes[0]]
            if _normalized_definition_text(existing.text) == _normalized_definition_text(new_node.text):
                _append_uk_replay_adjudication(
                    replay.adjudications_out,
                    kind="uk_replay_definition_child_structural_sibling_already_materialized",
                    message=(
                        "UK replay skipped definition-child sibling insert: target definition child "
                        "already exists with the same normalized payload text."
                    ),
                    op=op,
                    detail=uk_replay_action_target_detail(
                        op,
                        target,
                        blocking=False,
                        payload_kind=str(new_node.kind),
                        payload_label=new_node.label or "",
                    ),
                )
                return True
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_definition_child_structural_sibling_conflict_gap",
                message=(
                    "UK replay skipped definition-child sibling insert: target definition child "
                    "already exists with different normalized payload text."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_label=new_node.label or "",
                    existing_text=str(existing.text or "")[:200],
                    payload_text=str(new_node.text or "")[:200],
                    strict_disposition="block",
                ),
            )
            return True

        anchor_indexes = [
            index
            for index, child in enumerate(parent_node.children)
            if _definition_child_identity(child) == (definition_term, anchor_label)
        ]
        if len(anchor_indexes) != 1:
            _append_uk_replay_adjudication(
                replay.adjudications_out,
                kind="uk_replay_definition_child_structural_sibling_anchor_gap",
                message=(
                    "UK replay skipped definition-child sibling insert: source-named "
                    "definition child anchor did not resolve uniquely."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    payload_kind=str(new_node.kind),
                    payload_label=new_node.label or "",
                    definition_term=definition_term,
                    anchor_label=anchor_label,
                    anchor_match_count=len(anchor_indexes),
                    strict_disposition="block",
                ),
            )
            return True
        # PR3 (audit XJUR-02 / AGENTS.md §2.3): CoW insert-after-anchor;
        # rebuilds parent_node + threads up to the statute root. No in-place
        # mutation of ``parent_node.children`` or ``uk_replace_children``.
        if not replay._cow_insert_child_at_index_and_record(
            parent_node, anchor_indexes[0] + 1, new_node
        ):
            return False
        _append_uk_replay_adjudication(
            replay.adjudications_out,
            kind="uk_replay_definition_child_structural_sibling_insert_applied",
            message=(
                "UK replay inserted a source-owned definition child after the "
                "source-named sibling anchor."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                payload_kind=str(new_node.kind),
                payload_label=new_node.label or "",
                definition_term=definition_term,
                anchor_label=anchor_label,
            ),
        )
        return True

    def _eid_candidate_matches_target_leaf(self, node: IRNode, target: LegalAddress) -> bool:
        leaf_kind = _addr_leaf_kind(target)
        if not leaf_kind:
            return True
        return uk_match_kind_label(node, str(leaf_kind), _addr_leaf_label(target))

    def _derive_target_eid(self, addr: LegalAddress) -> str:
        is_eur = _uk_statute_is_eur_metadata(self.statute)
        container = _addr_container(addr)
        section = _addr_field(addr, "schedule") or _addr_field(addr, "section")
        part = _addr_field(addr, "part")
        chapter = _addr_field(addr, "chapter")
        if container == "schedule":
            schedule_levels = _schedule_target_levels(addr)
            paragraph = schedule_levels.paragraph
            subsection = schedule_levels.subparagraph
            item_labels = schedule_levels.item_labels
        else:
            paragraph = None
            subsection = None
            item_labels = []

        def _get_candidates():
            parts: list[str] = []
            if container == "schedule":
                sch_prefix = "annex" if is_eur else "schedule"
                if section:
                    parts.append(f"{sch_prefix}-{_clean_num(section)}")
                else:
                    parts.append(sch_prefix)

                # EU specific: very flat scheme for Annexes
                if is_eur:
                    eu_parts = list(parts)
                    if paragraph:
                        eu_parts.append(f"paragraph-{_clean_num(paragraph)}")
                    if subsection:
                        eu_parts.append(_clean_num(subsection))
                    for item_label in item_labels:
                        eu_parts.append(_canonicalize_eid_tail_label(item_label))
                    yield "-".join(eu_parts)
                    # Reset parts for hierarchical try
                    parts = [f"{sch_prefix}-{_clean_num(section)}"] if section else [sch_prefix]

                if part:
                    parts.append(f"part-{_clean_num(part)}")
                if chapter:
                    parts.append(f"chapter-{_clean_num(chapter)}")
                if paragraph:
                    if is_eur:
                        parts.append(f"paragraph-{_clean_num(paragraph)}")
                    else:
                        parts.append(f"paragraph-{_canonicalize_schedule_paragraph_eid_label(paragraph)}")
                if subsection:
                    parts.append(_clean_num(subsection))
                for item_label in item_labels:
                    parts.append(_canonicalize_eid_tail_label(item_label))
                yield "-".join(parts)
            else:
                # Try section and article prefixes
                for prefix in ["article", "section"] if is_eur else ["section", "article"]:
                    if not section:
                        continue
                    parts = [f"{prefix}-{_clean_num(section)}"]
                    for suffix_label in _body_target_eid_suffixes(addr):
                        parts.append(_canonicalize_eid_tail_label(suffix_label))
                    yield "-".join(parts)
                # Body structural container without a section leaf (a whole part
                # or chapter insert target, e.g. ``part:4/chapter:7A``). These
                # carry hierarchical container eIds; nested sections keep their
                # own flat ``section-NNN`` eId and are not derived from here.
                if not section:
                    container_parts: list[str] = []
                    if part:
                        container_parts.append(f"part-{_clean_num(part)}")
                    if chapter:
                        container_parts.append(f"chapter-{_clean_num(chapter)}")
                    if container_parts:
                        yield "-".join(container_parts)

        for full_key in _get_candidates():
            if not full_key:
                continue
            if full_key.lower() in self.eid_map:
                return self.eid_map[full_key.lower()]

        # Fallback to the first best guess
        return next(_get_candidates(), "")

    def _eid_top_scope_lookup(
        self,
        eid: str,
    ) -> NodeLookupResult:
        replay = _insert_replay_self(self)
        parts = str(eid or "").split("-")
        if len(parts) < 3:
            return NodeLookupResult(node=None, parent=None, index=None)
        prefix = parts[0]
        if prefix not in _TOP_SCOPED_EID_PREFIXES:
            return NodeLookupResult(node=None, parent=None, index=None)
        top_eid = f"{prefix}-{parts[1]}"
        return replay._cached_exact_eid_lookup(top_eid)

    def _eid_has_strict_top_scope(self, eid: str) -> bool:
        parts = str(eid or "").split("-")
        return len(parts) >= 3 and parts[0] in _TOP_SCOPED_EID_PREFIXES and bool(parts[1])

    def _find_node_and_parent_statute(
        self,
        eid: str,
        *,
        allow_sequence_match: bool = True,
        root: str | None = None,
    ) -> NodeLookupResult:
        replay = _insert_replay_self(self)
        if root is not None:
            def _candidate_in_root(node: IRNode) -> bool:
                return replay._node_root_for_lookup(node) == root

            # Keep the warm global indexes on the common path.  A global EID
            # hit is only a candidate: its physical path must prove the
            # requested compartment before it can be returned.  Ambiguous or
            # cross-root hits fall through to a root-local walk below.
            cached_node, cached_parent, cached_idx = replay._cached_exact_eid_lookup(eid)
            if cached_node is not None and _candidate_in_root(cached_node):
                return NodeLookupResult(node=cached_node, parent=cached_parent, index=cached_idx)
            suffix_node, suffix_parent, suffix_idx = replay._cached_suffix_eid_lookup(eid)
            if suffix_node is not None and _candidate_in_root(suffix_node):
                return NodeLookupResult(node=suffix_node, parent=suffix_parent, index=suffix_idx)
            cached_search = replay._cached_eid_search_lookup(
                eid,
                allow_sequence_match=allow_sequence_match,
            )
            if cached_search is not None and cached_search.node is not None and _candidate_in_root(cached_search.node):
                return cached_search
            if root == "body":
                if self.statute.body.attrs.get("eId") == eid or self.statute.body.attrs.get("id") == eid:
                    return NodeLookupResult(node=self.statute.body, parent=None, index=None)
                node, parent, idx = self._find_node_and_parent(
                    self.statute.body,
                    eid,
                    allow_sequence_match=allow_sequence_match,
                )
                return NodeLookupResult(node=node, parent=parent, index=idx)
            if root == "supplements":
                for supplement_idx, supplement in enumerate(self.statute.supplements):
                    if supplement.attrs.get("eId") == eid or supplement.attrs.get("id") == eid:
                        return NodeLookupResult(
                            node=supplement,
                            parent=None,
                            index=supplement_idx,
                        )
                    node, parent, idx = self._find_node_and_parent(
                        supplement,
                        eid,
                        allow_sequence_match=allow_sequence_match,
                    )
                    if node is not None:
                        return NodeLookupResult(node=node, parent=parent, index=idx)
                return _MISSING_NODE_LOOKUP
            return _MISSING_NODE_LOOKUP
        cached_node, cached_parent, cached_idx = replay._cached_exact_eid_lookup(eid)
        if cached_node is not None:
            return NodeLookupResult(node=cached_node, parent=cached_parent, index=cached_idx)
        suffix_node, suffix_parent, suffix_idx = replay._cached_suffix_eid_lookup(eid)
        if suffix_node is not None:
            return NodeLookupResult(node=suffix_node, parent=suffix_parent, index=suffix_idx)
        cached_search = replay._cached_eid_search_lookup(
            eid,
            allow_sequence_match=allow_sequence_match,
        )
        if cached_search is not None:
            return cached_search
        scope_node, _scope_parent, _scope_idx = self._eid_top_scope_lookup(eid)
        if scope_node is not None:
            node, parent, idx = self._find_node_and_parent(
                scope_node,
                eid,
                allow_sequence_match=allow_sequence_match,
            )
            if node:
                result = NodeLookupResult(node=node, parent=parent, index=idx)
                replay._store_eid_search_cache(
                    eid,
                    allow_sequence_match=allow_sequence_match,
                    result=result,
                )
                return result
            if self._eid_has_strict_top_scope(eid):
                result = NodeLookupResult(node=None, parent=None, index=None)
                replay._store_eid_search_cache(
                    eid,
                    allow_sequence_match=allow_sequence_match,
                    result=result,
                )
                return result
        elif self._eid_has_strict_top_scope(eid):
            result = NodeLookupResult(node=None, parent=None, index=None)
            replay._store_eid_search_cache(
                eid,
                allow_sequence_match=allow_sequence_match,
                result=result,
            )
            return result
        node, parent, idx = self._find_node_and_parent(
            self.statute.body,
            eid,
            allow_sequence_match=allow_sequence_match,
        )
        if node:
            result = NodeLookupResult(node=node, parent=parent, index=idx)
            replay._store_eid_search_cache(
                eid,
                allow_sequence_match=allow_sequence_match,
                result=result,
            )
            return result
        for sched_idx, sched in enumerate(self.statute.supplements):
            if sched.attrs.get("eId") == eid:
                result = NodeLookupResult(node=sched, parent=None, index=sched_idx)
                replay._store_eid_search_cache(
                    eid,
                    allow_sequence_match=allow_sequence_match,
                    result=result,
                )
                return result
            node, parent, idx = self._find_node_and_parent(
                sched,
                eid,
                allow_sequence_match=allow_sequence_match,
            )
            if node:
                result = NodeLookupResult(node=node, parent=parent, index=idx)
                replay._store_eid_search_cache(
                    eid,
                    allow_sequence_match=allow_sequence_match,
                    result=result,
                )
                return result
        result = NodeLookupResult(node=None, parent=None, index=None)
        replay._store_eid_search_cache(
            eid,
            allow_sequence_match=allow_sequence_match,
            result=result,
        )
        return result

    def _find_node_and_parent(
        self,
        node: IRNode,
        eid: str,
        *,
        allow_sequence_match: bool = True,
        target_seq: tuple[str, ...] | None = None,
        suffix_eids: tuple[str, str] | None = None,
    ) -> NodeLookupResult:
        if target_seq is None:
            target_seq = _get_id_sequence(eid)
        if suffix_eids is None:
            suffix_eids = (f"-{eid}", f"_{eid}")
        for i, child in enumerate(node.children):
            c_eid = child.attrs.get("eId") or child.attrs.get("id")
            if c_eid:
                if c_eid == eid:
                    return NodeLookupResult(node=child, parent=node, index=i)
                if c_eid.endswith(suffix_eids):
                    return NodeLookupResult(node=child, parent=node, index=i)
                if allow_sequence_match and _get_id_sequence(c_eid) == target_seq:
                    return NodeLookupResult(node=child, parent=node, index=i)
            if not child.children:
                continue
            res_node, res_parent, res_idx = self._find_node_and_parent(
                child,
                eid,
                allow_sequence_match=allow_sequence_match,
                target_seq=target_seq,
                suffix_eids=suffix_eids,
            )
            if res_node:
                return NodeLookupResult(node=res_node, parent=res_parent, index=res_idx)
        # Failed recursive probes are the common path for absent EIDs. Reuse
        # the immutable typed sentinel rather than allocating a NamedTuple at
        # every stack frame; callers only inspect its fields/equality.
        return _MISSING_NODE_LOOKUP
