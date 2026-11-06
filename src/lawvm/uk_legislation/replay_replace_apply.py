"""UK replay structural replacement action branch."""

from dataclasses import replace as dc_replace
from typing import Any, Protocol

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.addressing import _addr_leaf_kind, _addr_leaf_label
from lawvm.uk_legislation.canonicalize import uk_kind_matches
from lawvm.uk_legislation.apply_rebuild import uk_with_attr_set
from lawvm.uk_legislation.provenance_notes import (
    _historical_table_replace_selector,
    _schedule_list_entry_replace_selector,
    _table_row_replace_selector,
)
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.replay_schedule_list_apply import (
    _UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult
from lawvm.uk_legislation.source_definition_structural_insert import (
    UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_RULE_ID,
)
from lawvm.uk_legislation.substitution_metadata import (
    UK_SOURCE_LABEL_CHANGING_SUBSTITUTION_RULE_ID,
)
from lawvm.uk_legislation.text_rewrite_fragments import _fragment_substitution
from lawvm.uk_legislation.uk_grafter import _clean_num

_UK_REPLAY_SOURCE_LABEL_CHANGING_SUBSTITUTION_RESOLVED_RULE_ID = (
    "uk_replay_source_label_changing_substitution_resolved"
)
_UK_REPLAY_REPLACE_MATERIALIZED_AS_INSERT_FOR_MISSING_LEAF_RULE_ID = (
    "uk_replay_replace_materialized_as_insert_for_missing_leaf"
)
_UK_REPLAY_HISTORICAL_TABLE_REPLACE_APPLIED_RULE_ID = (
    "uk_replay_historical_table_chain_substitution_applied"
)
_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID = (
    "uk_replay_historical_table_chain_substitution_unresolved"
)


class _ReplaceReplaySelf(Protocol):
    @property
    def statute(self) -> IRStatute: ...
    @property
    def adjudications_out(self) -> list[CompileAdjudication]: ...
    # §2.9 per-op carrier (reset in ``apply_op``): authorized recovery-retarget
    # write-parent tree paths surfaced to the per-op mutation-boundary audit.
    @property
    def _uk_declared_recovery_paths(self) -> list[tuple[tuple[str, str], ...]]: ...

    def _declare_uk_recovery_path(
        self,
        path: tuple[tuple[str, str], ...],
        *,
        rule_id: str,
        address: LegalAddress | None = None,
        root: str | None = None,
    ) -> bool: ...

    def _cached_node_tree_path(self, node: IRNode) -> tuple[tuple[str, str], ...] | None: ...

    def _find_node_by_target(
        self,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult: ...

    def _replace_node_in_statute(self, old_node: IRNode, new_node: IRNode) -> bool: ...

    def _replace_schedule_list_entry(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _replace_table_entry_rows(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _replace_historical_table_chain_substitution(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool: ...

    def _record_invariant_violations(self, op: LegalOperation) -> None: ...

    def _emit_top_section_snapshot(self, op: LegalOperation) -> None: ...

    def _log(self, message: str) -> None: ...

    def _apply_text_substitution_on_node(
        self,
        node: IRNode,
        subs: list[dict[str, Any]],
    ) -> tuple[IRNode, tuple[dict[str, Any], ...]]: ...

    def _malformed_target_gap(self, target: LegalAddress) -> bool: ...

    def _malformed_target_gap_kind(self, target: LegalAddress) -> str: ...

    def _missing_parent_shape_gap(self, target: LegalAddress) -> bool: ...

    def _missing_parent_shape_gap_kind(self, target: LegalAddress) -> str: ...

    def _missing_sectionlike_gap(self, target: LegalAddress) -> bool: ...

    def _recover_source_carried_structured_tail_substitution(
        self,
        op: LegalOperation,
        target: LegalAddress,
        new_node: IRNode,
    ) -> bool: ...

    def _recover_source_parent_flattened_child_range_replace(
        self,
        op: LegalOperation,
        target: LegalAddress,
        new_node: IRNode,
    ) -> bool: ...

    def _insert_node_v2(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool: ...

    def _schedule_paragraph_carrier_gap(self, target: LegalAddress) -> bool: ...

    def _schedule_paragraph_carrier_gap_kind(self, target: LegalAddress) -> str: ...

    def _leading_blank_subparagraph_gap(self, target: LegalAddress) -> bool: ...

    def _missing_sibling_range_gap(self, target: LegalAddress) -> bool: ...

    def _empty_descendant_shape_gap(self, target: LegalAddress) -> bool: ...

    def _replace_definition_child_structural_substitution(
        self,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool: ...


def _source_label_changing_substitution_detail(
    op: LegalOperation,
    target: LegalAddress,
    node: IRNode,
    new_node: IRNode,
) -> dict[str, object]:
    return uk_replay_action_target_detail(
        op,
        target,
        blocking=False,
        source_label=str(node.label or ""),
        replacement_label=str(new_node.label or ""),
        family="lineage_normalization",
    )


class UKReplayReplaceApplyMixin:
    def _replace_historical_table_chain_substitution(
        self: _ReplaceReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
        selector: dict[str, Any],
    ) -> bool:
        """Replace one uniquely-owned physical descendant table in place.

        ``s. N Table`` is a logical UK source target, not permission to insert a
        sibling subsection.  The source-pinned lowering selector proves the
        logical section and complete table payload; this method resolves only
        the unique descendant ``IRNodeKind.TABLE`` under that section and
        replaces that node, preserving every enclosing subsection/paragraph.
        """
        target_section = str(selector.get("section_label") or "").strip()
        expected_claim_id = str(selector.get("claim_id") or "").strip()
        if (
            not target_section
            or not expected_claim_id
            or len(target.path) != 2
            or target.path[-1] != ("subsection", "table")
            or str(target.path[0][0]).casefold() != "section"
            or str(target.path[0][1]).strip().casefold() != target_section.casefold()
            or new_node.kind is not IRNodeKind.TABLE
        ):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay withheld historical table substitution: the typed "
                    "selector, logical target, or TABLE payload did not match."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="selector_or_payload_mismatch",
                    family="historical_table_chain_substitution",
                    strict_disposition="block",
                ),
            )
            return False

        parent_target = dc_replace(
            target,
            path=target.path[:-1],
            special=None,
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < len(target.path) - 1
            ),
        )
        parent_node, _, _ = self._find_node_by_target(
            parent_target,
            allow_recursive_match=True,
            target_resolution_op=op,
        )
        if parent_node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay withheld historical table substitution: its named "
                    "section was absent from the enacted IR."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="logical_section_absent",
                    family="historical_table_chain_substitution",
                    strict_disposition="block",
                ),
            )
            return False

        matches: list[tuple[IRNode, IRNode, int]] = []

        def _walk(container: IRNode) -> None:
            for child_index, child in enumerate(container.children):
                if child.kind is IRNodeKind.TABLE:
                    matches.append((child, container, child_index))
                    continue
                _walk(child)

        _walk(parent_node)
        expected_count = selector.get("expected_table_count")
        if expected_count not in (None, 1, "1") or len(matches) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay withheld historical table substitution: the named "
                    "section did not contain exactly one physical descendant table."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="physical_table_not_unique",
                    family="historical_table_chain_substitution",
                    match_count=len(matches),
                    strict_disposition="block",
                ),
            )
            return False

        existing_table, _physical_parent, _physical_index = matches[0]
        physical_table_path = self._cached_node_tree_path(existing_table)
        if physical_table_path is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay withheld historical table substitution: its unique "
                    "physical table had no indexed tree path."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="physical_table_path_absent",
                    family="historical_table_chain_substitution",
                    strict_disposition="block",
                ),
            )
            return False
        existing_eid = str(existing_table.attrs.get("eId") or existing_table.attrs.get("id") or "")
        if existing_eid:
            new_node = uk_with_attr_set(new_node, "eId", existing_eid)
        if not self._replace_node_in_statute(existing_table, new_node):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                message=(
                    "UK replay withheld historical table substitution: the exact "
                    "physical table replacement did not land."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    selector=dict(selector),
                    reason_code="physical_replace_failed",
                    family="historical_table_chain_substitution",
                    strict_disposition="block",
                ),
            )
            return False
        self._declare_uk_recovery_path(
            physical_table_path,
            rule_id=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_APPLIED_RULE_ID,
            address=target,
        )
        physical_parent_path = physical_table_path[:-1]
        if physical_parent_path:
            self._declare_uk_recovery_path(
                physical_parent_path,
                rule_id=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_APPLIED_RULE_ID,
                address=target,
            )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_APPLIED_RULE_ID,
            message=(
                "UK replay replaced the unique physical descendant table named by "
                "a source-pinned logical table substitution; no pseudo-subsection "
                "was inserted."
            ),
            op=op,
            detail=uk_replay_recovery_action_target_detail(
                op,
                target,
                family="historical_table_chain_substitution",
                recovery_target="/".join(
                    f"{kind}:{label}" for kind, label in physical_table_path
                ),
                physical_table_path="/".join(
                    f"{kind}:{label}" for kind, label in physical_table_path
                ),
                physical_parent_path="/".join(
                    f"{kind}:{label}" for kind, label in physical_parent_path
                ),
                claim_id=expected_claim_id,
                table_row_count=len(new_node.children),
                strict_disposition="proceed",
            ),
        )
        return True

    def _replace_definition_child_structural_substitution(
        self: _ReplaceReplaySelf,
        target: LegalAddress,
        new_node: IRNode,
        op: LegalOperation,
    ) -> bool:
        if new_node.attrs.get("source_rule_id") != UK_DEFINITION_CHILD_STRUCTURAL_SUBSTITUTION_RULE_ID:
            return False
        if len(target.path) < 2:
            return False
        definition_term = " ".join(str(new_node.attrs.get("definition_term") or "").split()).strip()
        child_label = _clean_num(str(new_node.attrs.get("definition_child_label") or ""))
        target_label = _clean_num(_addr_leaf_label(target) or "")
        if not definition_term or not child_label or child_label != target_label:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_definition_child_structural_substitution_target_gap",
                message=(
                    "UK replay skipped definition-child structural substitution: "
                    "payload identity did not match the lowered target."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    definition_term=definition_term,
                    child_label=child_label,
                    target_label=target_label,
                    strict_disposition="block",
                ),
            )
            return True
        parent_target = dc_replace(
            target,
            path=target.path[:-1],
            special=None,
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < len(target.path) - 1
            ),
        )
        parent_node, _, _ = self._find_node_by_target(parent_target)
        if parent_node is None:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_definition_child_structural_substitution_parent_gap",
                message=(
                    "UK replay skipped definition-child structural substitution: "
                    "definition child parent target was absent."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    definition_term=definition_term,
                    child_label=child_label,
                    strict_disposition="block",
                ),
            )
            return True

        matches: list[IRNode] = []
        stack = list(parent_node.children)
        while stack:
            current = stack.pop()
            if (
                current.kind == new_node.kind
                and _clean_num(current.attrs.get("definition_child_label") or "") == child_label
                and " ".join(str(current.attrs.get("definition_term") or "").split()).strip().lower()
                == definition_term.lower()
            ):
                matches.append(current)
            stack.extend(reversed(current.children))
        if len(matches) != 1:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_definition_child_structural_substitution_target_gap",
                message=(
                    "UK replay skipped definition-child structural substitution: "
                    "definition child target did not resolve uniquely."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    definition_term=definition_term,
                    child_label=child_label,
                    match_count=len(matches),
                    strict_disposition="block",
                ),
            )
            return True
        existing = matches[0]
        existing_eid = str(existing.attrs.get("eId") or existing.attrs.get("id") or "")
        if existing_eid:
            new_node = uk_with_attr_set(new_node, "eId", existing_eid)
        self._replace_node_in_statute(existing, new_node)
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind="uk_replay_definition_child_structural_substitution_applied",
            message=(
                "UK replay replaced a source-owned definition child with a "
                "structured payload scoped by definition term and child label."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=False,
                definition_term=definition_term,
                child_label=child_label,
                payload_child_count=len(new_node.children),
            ),
        )
        return True

    def _apply_replace_op(
        self: _ReplaceReplaySelf,
        op: LegalOperation,
        target: LegalAddress,
        node: IRNode | None,
        parent: IRNode | None,
        idx: int | None,
        target_found: bool,
    ) -> None:
        historical_table_selector = _historical_table_replace_selector(op)
        if historical_table_selector is not None:
            if op.payload is None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_HISTORICAL_TABLE_REPLACE_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay withheld historical table substitution: its "
                        "source-pinned replacement payload was missing."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(historical_table_selector),
                        reason_code="payload_missing",
                        family="historical_table_chain_substitution",
                        strict_disposition="block",
                    ),
                )
                return
            if self._replace_historical_table_chain_substitution(
                target,
                op.payload,
                op,
                historical_table_selector,
            ):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            return
        schedule_list_entry_replace_selector = _schedule_list_entry_replace_selector(op)
        if schedule_list_entry_replace_selector is not None:
            if op.payload is None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPLACE_UNRESOLVED_RULE_ID,
                    message=(
                        "UK replay skipped schedule-list-entry replacement: "
                        "replacement payload was missing."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(schedule_list_entry_replace_selector),
                        reason_code="payload_missing",
                        family="source_schedule_list_entry_elaboration",
                    ),
                )
                return
            new_node = op.payload
            if self._replace_schedule_list_entry(
                target,
                new_node,
                op,
                schedule_list_entry_replace_selector,
            ):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            return
        table_row_replace_selector = _table_row_replace_selector(op)
        if table_row_replace_selector is not None:
            if op.payload is None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_table_entry_row_replace_unresolved",
                    message=(
                        "UK replay skipped table-entry row replacement: "
                        "replacement payload was missing."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        selector=dict(table_row_replace_selector),
                        reason_code="payload_missing",
                        family="source_table_elaboration",
                    ),
                )
                return
            new_node = op.payload
            if self._replace_table_entry_rows(
                target,
                new_node,
                op,
                table_row_replace_selector,
            ):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            return
        frag_subs = _fragment_substitution(op)
        if frag_subs is not None:
            if node:
                self._log(f"  EXECUTOR: substituting text in {node.kind} {node.label}")
                _, substitution_observations = self._apply_text_substitution_on_node(node, frag_subs)
                for observation in substitution_observations:
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind="uk_replay_fragment_substitution_child_range_deleted",
                        message=(
                            "UK replay applied a fragment-substitution child range "
                            "deletion after resolving both labelled child endpoints."
                        ),
                        op=op,
                        detail=uk_replay_action_target_detail(
                            op,
                            target,
                            blocking=False,
                            family="text_rewrite_recovery",
                            **observation,
                        ),
                    )
                self._record_invariant_violations(op)
            else:
                if self._malformed_target_gap(target):
                    kind = self._malformed_target_gap_kind(target)
                    message = "UK replay skipped replace: lowered target path is malformed."
                elif self._missing_parent_shape_gap(target):
                    kind = self._missing_parent_shape_gap_kind(target)
                    message = "UK replay skipped replace: immediate parent target path is structurally absent."
                elif self._missing_sectionlike_gap(target):
                    kind = "uk_replay_missing_sectionlike_range_gap"
                    message = "UK replay skipped replace: target falls inside an absent sectionlike range gap."
                else:
                    kind = "uk_replay_target_not_found"
                    message = "UK replay skipped replace: target not found."
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=str(kind),
                    message=message,
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
        elif op.payload is not None:
            # Sub-PR C+D: ``IRNode`` is immutable — no per-op cloning needed
            # to keep repeated ops from sharing state; ``op.payload`` itself
            # is safe to thread into the live tree directly.
            new_node = op.payload
            # A source-owned recovery must get first refusal when the lowered
            # target carries its exact witness.  Generic recursive descent is
            # deliberately a later fallback: allowing it to bind a missing
            # child to an unrelated host section would make the typed
            # parent-range recovery unreachable and could authorize the wrong
            # mutation boundary.
            if self._recover_source_parent_flattened_child_range_replace(
                op,
                target,
                new_node,
            ):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
                return
            if self._replace_definition_child_structural_substitution(target, new_node, op):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
                return
            if node:
                node_kind = str(node.kind).lower()
                new_kind = str(new_node.kind).lower()
                if node_kind != "content" and new_kind != "content":
                    label_changing_substitution = (
                        op.witness_rule_id == UK_SOURCE_LABEL_CHANGING_SUBSTITUTION_RULE_ID
                    )
                    existing_eid = str(node.attrs.get("eId") or node.attrs.get("id") or "")
                    if existing_eid and not label_changing_substitution:
                        new_node = uk_with_attr_set(new_node, "eId", existing_eid)
                    if parent and idx is not None:
                        self._replace_node_in_statute(node, new_node)
                        if label_changing_substitution:
                            _append_uk_replay_adjudication(
                                self.adjudications_out,
                                kind=_UK_REPLAY_SOURCE_LABEL_CHANGING_SUBSTITUTION_RESOLVED_RULE_ID,
                                message=(
                                    "UK replay applied a source-owned label-changing "
                                    "substitution by replacing the old sibling with "
                                    "the new labelled payload."
                                ),
                                op=op,
                                detail=_source_label_changing_substitution_detail(
                                    op,
                                    target,
                                    node,
                                    new_node,
                                ),
                            )
                        self._record_invariant_violations(op)
                    elif idx is not None and node in self.statute.supplements:
                        self._replace_node_in_statute(node, new_node)
                        if label_changing_substitution:
                            _append_uk_replay_adjudication(
                                self.adjudications_out,
                                kind=_UK_REPLAY_SOURCE_LABEL_CHANGING_SUBSTITUTION_RESOLVED_RULE_ID,
                                message=(
                                    "UK replay applied a source-owned label-changing "
                                    "substitution by replacing the old sibling with "
                                    "the new labelled payload."
                                ),
                                op=op,
                                detail=_source_label_changing_substitution_detail(
                                    op,
                                    target,
                                    node,
                                    new_node,
                                ),
                            )
                        self._record_invariant_violations(op)
                elif node_kind != "content" and new_kind == "content":
                    self._replace_node_in_statute(node, dc_replace(node, text=new_node.text))
                    self._record_invariant_violations(op)
                else:
                    existing_eid = str(node.attrs.get("eId") or node.attrs.get("id") or "")
                    if existing_eid:
                        new_node = uk_with_attr_set(new_node, "eId", existing_eid)
                    if parent and idx is not None:
                        self._replace_node_in_statute(node, new_node)
                        self._record_invariant_violations(op)
            elif self._recover_source_carried_structured_tail_substitution(op, target, new_node):
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            elif uk_kind_matches(
                node_kind=str(new_node.kind),
                target_kind=_addr_leaf_kind(op.target) or "",
                node_label=_clean_num(new_node.label or ""),
                target_label=_clean_num(_addr_leaf_label(op.target) or ""),
            ) and _clean_num(new_node.label or "") == _clean_num(_addr_leaf_label(op.target) or ""):
                # Some UK replace ops target a node that is missing from the
                # base shape but present in the commensurable oracle shape
                # (for example a collapsed section lead becoming an explicit
                # subsection 1). If the replacement payload already matches
                # the missing target leaf exactly, materialize it under the
                # parent instead of silently dropping the replace.
                leaf_kind = str(_addr_leaf_kind(op.target) or "").lower()
                parent_target = dc_replace(
                    target,
                    path=target.path[:-1],
                    special=None,
                    ordinals=tuple(
                        (index, ordinal)
                        for index, ordinal in target.ordinals
                        if index < len(target.path) - 1
                    ),
                )
                parent_node, _, _ = self._find_node_by_target(parent_target)
                inserted = False
                # Capture the recovery write-parent tree path BEFORE the insert
                # mutates (CoW-rebuilds) the tree and invalidates the node index.
                # The REPLACE op's nominal storage boundary is its missing target
                # leaf, but the recovery INSERT lands under this resolved parent
                # (the body root for a top-level section), so the parent path must
                # be DECLARED as an authorized recovery boundary or the per-op
                # mutation-boundary audit reads the write as an escape (§2.9).
                recovery_parent_path = (
                    self._cached_node_tree_path(parent_node)
                    if parent_node is not None
                    else None
                )
                if parent_node is not None and leaf_kind not in {"subparagraph", "item", "point"}:
                    inserted = self._insert_node_v2(op.target, new_node, op)
                if inserted:
                    if recovery_parent_path is not None:
                        self._declare_uk_recovery_path(
                            recovery_parent_path,
                            rule_id=_UK_REPLAY_REPLACE_MATERIALIZED_AS_INSERT_FOR_MISSING_LEAF_RULE_ID,
                            address=op.target,
                        )
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_REPLACE_MATERIALIZED_AS_INSERT_FOR_MISSING_LEAF_RULE_ID,
                        message=(
                            "UK replay materialized a REPLACE op as an INSERT because the "
                            "target leaf was absent from the base shape but the replacement "
                            "payload matched the target leaf kind and label exactly."
                        ),
                        op=op,
                        detail=uk_replay_recovery_action_target_detail(
                            op,
                            target,
                            family="target_resolution_recovery",
                            recovery_target=legal_address_identity_token(op.target),
                            leaf_kind=leaf_kind,
                            parent_path=legal_address_identity_token(parent_target),
                            payload_kind=str(new_node.kind),
                            payload_label=str(new_node.label or ""),
                            source_shape="missing_leaf_payload_matches_target",
                        ),
                    )
                    self._record_invariant_violations(op)
                    self._emit_top_section_snapshot(op)
                else:
                    if self._malformed_target_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=self._malformed_target_gap_kind(target),
                            message="UK replay skipped replace: lowered target path is malformed.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    if self._missing_parent_shape_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=self._missing_parent_shape_gap_kind(target),
                            message="UK replay skipped replace: immediate parent target path is structurally absent.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    if self._schedule_paragraph_carrier_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=self._schedule_paragraph_carrier_gap_kind(target),
                            message="UK replay skipped replace: schedule paragraph carrier is structurally absent or wrapped.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    if self._leading_blank_subparagraph_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_absent_sibling_range_gap",
                            message="UK replay skipped replace: target falls inside an absent leading numeric subparagraph gap under blank schedule placeholders.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    if self._missing_sibling_range_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_absent_sibling_range_gap",
                            message="UK replay skipped replace: target falls inside an absent sibling range under the parent path.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    if self._empty_descendant_shape_gap(target):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_empty_descendant_shape_gap",
                            message="UK replay skipped replace: parent target exists but has no descendant structural shape.",
                            op=op,
                            detail=uk_replay_blocking_action_target_detail(
                                op,
                                target,
                                payload_kind=str(new_node.kind),
                                payload_label=new_node.label or "",
                            ),
                        )
                        return
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind="uk_replay_payload_mismatch",
                        message="UK replay skipped replace: payload could not be inserted by target path.",
                        op=op,
                        detail=uk_replay_blocking_action_target_detail(
                            op,
                            target,
                            payload_kind=str(new_node.kind),
                            payload_label=new_node.label or "",
                        ),
                    )
            else:
                if _addr_leaf_kind(op.target) and (
                    str(new_node.kind or "").lower() != str(_addr_leaf_kind(op.target) or "").lower()
                    or _clean_num(new_node.label or "") != _clean_num(_addr_leaf_label(op.target) or "")
                ):
                    kind = "uk_replay_replace_payload_target_leaf_mismatch_gap"
                    message = "UK replay skipped replace: payload does not match lowered target leaf."
                elif self._malformed_target_gap(target):
                    kind = self._malformed_target_gap_kind(target)
                    message = "UK replay skipped replace: lowered target path is malformed."
                elif self._missing_parent_shape_gap(target):
                    kind = self._missing_parent_shape_gap_kind(target)
                    message = "UK replay skipped replace: immediate parent target path is structurally absent."
                elif self._missing_sectionlike_gap(target):
                    kind = "uk_replay_missing_sectionlike_range_gap"
                    message = "UK replay skipped replace: target falls inside an absent sectionlike range gap."
                else:
                    kind = "uk_replay_target_not_found"
                    message = "UK replay skipped replace: target not found."
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=str(kind),
                    message=message,
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
        else:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_payload_missing",
                message="UK replay skipped replace: payload missing.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(op, target),
            )
        if target_found or node is not None:
            self._emit_top_section_snapshot(op)
