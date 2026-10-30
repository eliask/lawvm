"""UK replay text action branch."""

import re
from dataclasses import dataclass, replace as dc_replace
from typing import TYPE_CHECKING, Any

from lawvm.core.ir import (
    IRNode,
    IRNodeKind,
    IRStatute,
    LegalAddress,
    LegalOperation,
    StructuralAction,
    TextOccurrenceSelection,
    TextPatchSpec,
)
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.mutation_events import MutationEvent, MutationEventCoordinate
from lawvm.core.semantic_types import FacetKind, TextPatchKindEnum, legacy_text_action_value
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.addressing import _addr_container, _addr_leaf_kind
from lawvm.uk_legislation.canonicalize import UK_SUPPLEMENTS_ROOT
from lawvm.uk_legislation.heading_facets import (
    _CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE,
    _CROSSHEADING_BEFORE_ANCHOR_TEXT_PATCH_RULE,
    UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE,
    UK_CROSSHEADING_STRUCTURAL_HEADING_SIBLING_RECOVERY_RULE_ID,
    UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
    _heading_facet_carrier_for_target,
)
from lawvm.uk_legislation.provenance_notes import (
    NOTE_TEXT_REWRITE_RULE as _NOTE_TEXT_REWRITE_RULE,
    _table_cell_selector,
)
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.replay_recovery_observations import uk_replay_recovery_observation
from lawvm.uk_legislation.replay_table_geometry import (
    resolve_uk_table_entry_inline_cell,
    resolve_unique_uk_table_relating_cells,
    resolve_unique_uk_table_entry_cells,
    uk_table_selector_tables,
)
from lawvm.uk_legislation.replay_target_diagnostics import (
    _UK_REPLAY_SOURCE_CARRIED_LABELED_CHILD_TEXT_SUBSTITUTION_RULE_ID,
)
from lawvm.uk_legislation.replay_target_lookup import (
    UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
    uk_body_pgroup_heading_path_matches_target,
    uk_schedule_direct_path_matches_target,
    uk_schedule_p1group_wrapper_path_matches_target,
    uk_schedule_partition_heading_path_matches_target,
    uk_schedule_part_p1group_heading_path_matches_target,
)
from lawvm.uk_legislation.target_anchors import uk_match_kind_label
from lawvm.uk_legislation.replay_target_gaps import (
    uk_table_target_shape_gap,
)
from lawvm.uk_legislation.replay_text import (
    _normalized_replay_subtree_text,
    _replay_subtree_text_preview,
)
from lawvm.uk_legislation.replay_text_apply import _uk_apply_occurrence
from lawvm.uk_legislation.replay_text_miss import classify_uk_replay_text_miss
from lawvm.uk_legislation.source_table_entry_paragraph import (
    SOURCE_TABLE_CELL_PARAGRAPH_SENTINEL_RE as _TABLE_CELL_PARAGRAPH_SENTINEL_RE,
)
from lawvm.uk_legislation.table_selectors import UK_TABLE_CELL_WHOLE_TEXT_SENTINEL
from lawvm.uk_legislation.text_matching import (
    _node_text_patch_preimage_present,
    _rotated_trailing_comma_omission_match,
    _text_patch_pattern,
    _text_match_has_word_punctuation_elision_candidate,
    _unique_quote_shape_normalized_match,
    _unique_whitespace_elision_match,
)
from lawvm.uk_legislation.text_rewrite_fragments import (
    _fragment_substitution,
    _text_rewrite_rule_ids_for_op,
)
from lawvm.uk_legislation.whole_act_text_patch import (
    UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
)
from lawvm.core.quirks_disposition import QuirksDisposition

if TYPE_CHECKING:
    from lawvm.uk_legislation.replay_state import ParentIndexEntry

_UK_REPLAY_TABLE_ENTRY_INLINE_UNRESOLVED_RULE_ID = "uk_replay_table_entry_inline_text_insertion_unresolved"
_UK_REPLAY_TABLE_ENTRY_INLINE_PREIMAGE_GAP_RULE_ID = "uk_replay_table_entry_inline_text_preimage_gap"
_UK_REPLAY_DEFINITION_ENTRY_FLAT_TARGET_RECOVERED_RULE_ID = (
    "uk_replay_definition_entry_flat_target_recovered"
)
UK_REPLAY_TEXT_MATCH_QUOTE_SHAPE_NORMALIZED_RULE_ID = (
    "uk_replay_text_match_quote_shape_normalized"
)
_UK_TERMINOLOGY_TABLE_WORD_SUBSTITUTION_RULE_ID = (
    "uk_effect_schedule_terminology_table_word_substitution"
)


def _text_patch_target_key(target: LegalAddress) -> str:
    """Return the identity-bearing key for per-target text-patch accounting.

    ``LegalAddress.__str__`` is a display form: it intentionally omits sparse
    duplicate-occurrence ordinals.  Using it as the side-channel map key lets
    a patch against the first ``section:1`` occurrence make a later patch
    against the second occurrence look like a same-target preimage chain.  The
    identity token preserves the address root and every ordinal without
    changing the public diagnostic display.
    """

    return legal_address_identity_token(target)


@dataclass(frozen=True, slots=True)
class _WholeActTextPatchNode:
    """One text-bearing node plus its rooted top-level snapshot identity."""

    path: TreePath
    node: IRNode
    root: str | None
    top_ordinal: int | None
    ordinals: tuple[tuple[int, int], ...]


def _text_patch_detail(
    op: LegalOperation,
    target: LegalAddress,
    text_patch: TextPatchSpec,
    replacement: str,
    *,
    blocking: bool,
    strict_disposition: str | None = None,
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD,
    **extra: Any,
) -> dict[str, Any]:
    detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=blocking,
        text_match=text_patch.selector.match_text,
        replacement_text=replacement,
        **extra,
    )
    if strict_disposition is not None:
        detail["strict_disposition"] = strict_disposition
    detail["quirks_disposition"] = quirks_disposition
    return detail


class UKReplayTextActionApplyMixin:
    adjudications_out: list[CompileAdjudication]
    lo_ops_out: list[LegalOperation] | None
    mutation_events_out: list[MutationEvent] | None
    statute: IRStatute
    _applied_text_patch_targets: dict[str, list[str]]

    if TYPE_CHECKING:

        def _cached_node_tree_path(
            self,
            node: IRNode,
        ) -> TreePath | None: ...

        def _find_parent_tuple_for_node(
            self,
            target_node: IRNode,
        ) -> ParentIndexEntry: ...

        def _declare_uk_recovery_path(
            self,
            path: TreePath,
            *,
            rule_id: str,
            address: LegalAddress | None = None,
            root: str | None = None,
        ) -> bool: ...

        def _log(self, message: str) -> None: ...

        def _record_invariant_violations(self, op: LegalOperation) -> None: ...

        def _emit_top_section_snapshot(self, op: LegalOperation) -> None: ...

        def _apply_text_replace_on_node_text_only(
            self,
            node: IRNode,
            match: str,
            replacement: str,
            occurrence: int,
            end_occurrence: int = 0,
            *,
            allow_punctuation_spacing: bool = False,
            allow_word_punctuation_elision: bool = False,
            recovery_rule_ids_out: list[str] | None = None,
            selection: TextOccurrenceSelection | None = None,
        ) -> tuple[IRNode, bool]: ...

        def _apply_text_replace_on_subtree(
            self,
            node: IRNode,
            match: str,
            replacement: str,
            occurrence: int,
            end_occurrence: int = 0,
            *,
            allow_punctuation_spacing: bool = False,
            allow_word_punctuation_elision: bool = False,
            allow_flat_definition_entry_parent: bool = False,
            recovery_rule_ids_out: list[str] | None = None,
            selection: TextOccurrenceSelection | None = None,
        ) -> tuple[IRNode, bool]: ...

        def _apply_text_append_on_node_text_only(
            self,
            node: IRNode,
            replacement: str,
        ) -> tuple[IRNode, bool]: ...

        def _apply_text_append_on_subtree_text_end(
            self,
            node: IRNode,
            replacement: str,
        ) -> tuple[IRNode, bool]: ...

        def _apply_source_carried_table_cell_paragraph_substitution(
            self,
            cell: IRNode,
            match_text: str,
            replacement: str,
        ) -> Any: ...

        def _apply_numeric_list_trailing_comma_anchor_on_node_text_only(
            self,
            node: IRNode,
            match: str,
            replacement: str,
            occurrence: int,
            end_occurrence: int,
        ) -> Any: ...

        def _apply_numeric_list_trailing_comma_anchor_on_subtree(
            self,
            node: IRNode,
            match: str,
            replacement: str,
            occurrence: int,
            end_occurrence: int = 0,
        ) -> Any: ...

        def _recover_text_patch_on_implicit_first_subparagraph_parent_text(
            self,
            op: LegalOperation,
            target: LegalAddress,
            text_patch: TextPatchSpec,
            replacement: str,
        ) -> bool: ...

        def _recover_source_carried_labeled_child_text_substitution(
            self,
            op: LegalOperation,
            target: LegalAddress,
            node: IRNode,
            text_patch: TextPatchSpec,
            replacement: str,
        ) -> bool: ...

        def _recover_text_patch_on_empty_descendant_parent(
            self,
            op: LegalOperation,
            target: LegalAddress,
            text_patch: TextPatchSpec,
            replacement: str,
        ) -> bool: ...

        def _recover_text_patch_on_direct_section_paragraph_child_text(
            self,
            op: LegalOperation,
            target: LegalAddress,
            text_patch: TextPatchSpec,
            replacement: str,
        ) -> bool: ...

        def _empty_descendant_shape_gap(self, target: LegalAddress) -> bool: ...

        def _target_under_repealed_prefix(self, target: LegalAddress) -> bool: ...

        def _doubled_alpha_gap(self, target: LegalAddress) -> bool: ...

        def _missing_sibling_range_gap(self, target: LegalAddress) -> bool: ...

        def _annex_schedule_mismatch_gap(self, op: LegalOperation) -> bool: ...

        def _container_text_target_gap(self, op: LegalOperation) -> bool: ...

        def _subsection_alpha_text_target_gap(self, op: LegalOperation) -> bool: ...

        def _malformed_target_gap(self, target: LegalAddress) -> bool: ...

        def _malformed_target_gap_kind(self, target: LegalAddress) -> str: ...

        def _missing_schedule_branch_gap(self, target: LegalAddress) -> bool: ...

        def _missing_parent_shape_gap(self, target: LegalAddress) -> bool: ...

        def _missing_parent_shape_gap_kind(self, target: LegalAddress) -> str: ...

        def _schedule_paragraph_carrier_gap(self, target: LegalAddress) -> bool: ...

        def _schedule_paragraph_carrier_gap_kind(self, target: LegalAddress) -> str: ...

        def _direct_section_paragraph_carrier_gap(self, target: LegalAddress) -> bool: ...

        def _leading_blank_subparagraph_gap(self, target: LegalAddress) -> bool: ...

        def _missing_sectionlike_gap(self, target: LegalAddress) -> bool: ...

        def _missing_schedule_root_gap(self, target: LegalAddress) -> bool: ...

        def _prior_same_target_gap_kind(self, target: LegalAddress) -> str | None: ...

        # Sub-PR C+D (audit XJUR-02 / AGENTS.md §2.3): _apply_whole_act_text_patch_op
        # routes per-node text-only replaces through ``_replace_node_in_statute``
        # (defined on ``UKReplayStateMixin``) so the CoW ancestor-chain rebuild
        # and warm-EID-index re-keying stays consistent for the whole-Act batch
        # path. Declare the Protocol stub here so ty can resolve the method.
        def _replace_node_in_statute(self, old_node: IRNode, new_node: IRNode) -> bool: ...

        def _replace_descendant_at_path(
            self,
            root: IRNode,
            path: tuple[int, ...],
            new_node: IRNode,
        ) -> IRNode: ...

    def _whole_act_text_patch_nodes(self) -> list[_WholeActTextPatchNode]:
        def _kind_label(node: IRNode) -> tuple[str, str]:
            kind = node.kind.value if hasattr(node.kind, "value") else str(node.kind)
            return kind, node.label or ""

        def _walk(
            node: IRNode,
            path: TreePath,
            *,
            root: str | None,
            top_ordinal: int | None,
            ordinals: tuple[tuple[int, int], ...],
        ) -> list[_WholeActTextPatchNode]:
            nodes = [
                _WholeActTextPatchNode(
                    path=path,
                    node=node,
                    root=root,
                    top_ordinal=top_ordinal,
                    ordinals=ordinals,
                )
            ]
            child_keys = tuple(_kind_label(child) for child in node.children)
            child_counts = {key: child_keys.count(key) for key in set(child_keys)}
            seen_child_keys: dict[tuple[str, str], int] = {}
            for child in node.children:
                child_path = path + (_kind_label(child),)
                child_key = _kind_label(child)
                seen_child_keys[child_key] = seen_child_keys.get(child_key, 0) + 1
                child_ordinal = (
                    ordinals + ((len(path), seen_child_keys[child_key]),)
                    if child_counts[child_key] > 1
                    else ordinals
                )
                nodes.extend(
                    _walk(
                        child,
                        child_path,
                        root=root,
                        top_ordinal=top_ordinal,
                        ordinals=child_ordinal,
                    )
                )
            return nodes

        text_nodes: list[_WholeActTextPatchNode] = []
        for root, children in (
            (None, self.statute.body.children),
            (UK_SUPPLEMENTS_ROOT, self.statute.supplements),
        ):
            top_keys = tuple(_kind_label(child) for child in children)
            key_counts = {key: top_keys.count(key) for key in set(top_keys)}
            seen_keys: dict[tuple[str, str], int] = {}
            for child in children:
                top_key = _kind_label(child)
                seen_keys[top_key] = seen_keys.get(top_key, 0) + 1
                top_ordinal = (
                    seen_keys[top_key] if key_counts[top_key] > 1 else None
                )
                text_nodes.extend(
                    _walk(
                        child,
                        (top_key,),
                        root=root,
                        top_ordinal=top_ordinal,
                        ordinals=(
                            ((0, top_ordinal),)
                            if top_ordinal is not None
                            else ()
                        ),
                    )
                )
        return text_nodes

    def _record_whole_act_text_patch_mutation_event(
        self,
        op: LegalOperation,
        replaced_nodes: tuple[_WholeActTextPatchNode, ...],
    ) -> None:
        if self.mutation_events_out is None or not replaced_nodes:
            return
        replaced_paths = tuple(node.path for node in replaced_nodes)
        replaced_coordinates = tuple(
            MutationEventCoordinate(
                root=node.root,
                path=node.path,
                ordinals=node.ordinals,
            )
            for node in replaced_nodes
        )
        source = op.source
        self.mutation_events_out.append(
            MutationEvent(
                op_id=op.op_id,
                source_statute=source.statute_id if source is not None else "",
                action=legacy_text_action_value(op),
                helper="_apply_whole_act_text_patch_op",
                outcome="whole_act_text_patch_applied",
                resolved_target_path=(),
                parent_path=(),
                replaced_paths=replaced_paths,
                replaced_coordinates=replaced_coordinates,
                reason_code=UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
            )
        )

    def _top_node_for_whole_act_snapshot(
        self,
        top_path: tuple[str, str],
        *,
        root: str | None,
        top_ordinal: int | None,
    ) -> IRNode | None:
        top_kind, top_label = top_path
        children = (
            self.statute.supplements
            if root == UK_SUPPLEMENTS_ROOT
            else self.statute.body.children
        )
        matching: list[IRNode] = []
        for child in children:
            child_kind = child.kind.value if hasattr(child.kind, "value") else str(child.kind)
            if child_kind == top_kind and (child.label or "") == top_label:
                matching.append(child)
        if top_ordinal is None:
            return matching[0] if len(matching) == 1 else None
        if 1 <= top_ordinal <= len(matching):
            return matching[top_ordinal - 1]
        return None

    def _emit_whole_act_text_patch_snapshots(
        self,
        op: LegalOperation,
        replaced_nodes: tuple[_WholeActTextPatchNode, ...],
    ) -> None:
        if self.lo_ops_out is None:
            return
        top_nodes: dict[
            tuple[str | None, tuple[str, str], int | None],
            _WholeActTextPatchNode,
        ] = {}
        for replaced in replaced_nodes:
            if not replaced.path:
                continue
            top_path = replaced.path[0]
            top_nodes.setdefault(
                (replaced.root, top_path, replaced.top_ordinal),
                replaced,
            )
        for replaced in top_nodes.values():
            top_kind, top_label = replaced.path[0]
            top_node = self._top_node_for_whole_act_snapshot(
                (top_kind, top_label),
                root=replaced.root,
                top_ordinal=replaced.top_ordinal,
            )
            if top_node is None:
                continue
            snapshot_ordinals = (
                ((0, replaced.top_ordinal),)
                if replaced.top_ordinal is not None
                else ()
            )
            root_token = replaced.root or "body"
            ordinal_token = (
                f"_ordinal_{replaced.top_ordinal}"
                if replaced.top_ordinal is not None
                else ""
            )
            self.lo_ops_out.append(
                LegalOperation(
                    op_id=(
                        f"uk_snapshot_{root_token}_{top_kind}_{top_label}"
                        f"{ordinal_token}_{op.op_id}"
                    ),
                    sequence=op.sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(
                        path=((top_kind, top_label),),
                        ordinals=snapshot_ordinals,
                        root=replaced.root,
                    ),
                    payload=top_node,
                    source=op.source,
                    group_id=op.group_id,
                )
            )

    def _apply_whole_act_text_patch_op(
        self,
        op: LegalOperation,
        target: LegalAddress,
    ) -> None:
        text_patch = op.text_patch
        if (
            op.witness_rule_id != UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID
            or text_patch is None
            or text_patch.kind is not TextPatchKindEnum.REPLACE
            or text_patch.replacement is None
            or _uk_apply_occurrence(
                text_patch.selector.occurrence,
                text_patch.selector.selection,
            )
            != 0
            or text_patch.selector.end_occurrence != 0
        ):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_unsupported_action",
                message="UK replay skipped unsupported whole-act text patch.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    family="unsupported_target_scope",
                    reason_code="whole_act_text_patch_not_source_owned",
                ),
            )
            return

        match_text = text_patch.selector.match_text
        replacement = text_patch.replacement
        if not match_text:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_whole_act_text_patch_preimage_gap",
                message="UK replay skipped whole-Act text patch: empty source preimage.",
                op=op,
                detail=_text_patch_detail(
                    op,
                    target,
                    text_patch,
                    replacement,
                    blocking=True,
                    family="whole_act_text_patch_elaboration",
                    reason_code="empty_whole_act_text_patch_preimage",
                ),
            )
            return

        pattern = re.compile(_text_patch_pattern(match_text), flags=re.I)
        prefilter = match_text.lower()
        replaced_paths: list[tuple[tuple[str, str], ...]] = []
        replacement_count = 0
        # Sub-PR C+D (audit XJUR-02 / AGENTS.md §2.3): IRNode is frozen, so the
        # pre-CoW shape mutated each text-bearing node in place
        # (``node.text = new_text``). Pre-compute the (old, new) pairs first,
        # then route through ``_replace_node_in_statute`` for the CoW rebuild
        # (warm-EID-index fast path where possible, path-walk fallback
        # otherwise). Each replacement rebuilds the affected ancestor chain
        # bottom-up; sibling nodes' identities are preserved across the rebuild
        # so the next iteration's ``old_node`` still resolves via the live tree.
        #
        # Suppress per-replace ``replaced_node`` MutationEvents for the
        # duration of the batch: the meaningful event for the whole-Act op is
        # the aggregate ``whole_act_text_patch_applied`` event emitted below
        # (matching the pre-CoW contract where in-place mutation emitted zero
        # per-node events). This avoids inflating the audit trail with N
        # ``replaced_node`` rows for a single whole-Act op whose fan-out is
        # already summarized by ``changed_paths`` on the aggregate row.
        patched_nodes: list[tuple[_WholeActTextPatchNode, IRNode]] = []
        replaced_snapshot_nodes: list[_WholeActTextPatchNode] = []
        for patch_node in self._whole_act_text_patch_nodes():
            text = patch_node.node.text or ""
            if not text or prefilter not in text.lower():
                continue
            new_text, count = pattern.subn(lambda _match: replacement, text)
            if count == 0:
                continue
            patched_nodes.append(
                (
                    patch_node,
                    dc_replace(patch_node.node, text=new_text),
                )
            )
            replaced_snapshot_nodes.append(patch_node)
            replacement_count += count
            replaced_paths.append(patch_node.path)

        saved_mutation_events_out = self.mutation_events_out
        self.mutation_events_out = None
        try:
            for patch_node, new_node_v2 in patched_nodes:
                self._replace_node_in_statute(patch_node.node, new_node_v2)
        finally:
            self.mutation_events_out = saved_mutation_events_out

        if not replaced_paths:
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_whole_act_text_patch_preimage_gap",
                message="UK replay skipped whole-Act text patch: no descendant text node contained the source preimage.",
                op=op,
                detail=_text_patch_detail(
                    op,
                    target,
                    text_patch,
                    replacement,
                    blocking=True,
                    family="whole_act_text_patch_elaboration",
                    reason_code="whole_act_text_patch_preimage_absent",
                ),
            )
            return

        replaced_paths_tuple = tuple(replaced_paths)
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind="uk_replay_whole_act_text_patch_applied",
            message="UK replay applied a source-owned all-occurrences text patch across the Act body.",
            op=op,
            detail=_text_patch_detail(
                op,
                target,
                text_patch,
                replacement,
                blocking=False,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.APPLY,
                family="whole_act_text_patch_elaboration",
                replacement_count=replacement_count,
                changed_paths=replaced_paths_tuple,
            ),
        )
        self._record_whole_act_text_patch_mutation_event(
            op,
            tuple(replaced_snapshot_nodes),
        )
        self._emit_whole_act_text_patch_snapshots(
            op,
            tuple(replaced_snapshot_nodes),
        )
        target_key = _text_patch_target_key(target)
        if target_key:
            self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
        self._record_invariant_violations(op)

    def _crossheading_sibling_carrier_for_target(
        self,
        target: LegalAddress,
        node: IRNode,
        parent: IRNode | None,
    ) -> IRNode | None:
        """Recover the source-owned structural cross-heading sibling.

        Structural cross-heading insertion is deliberately a sibling of the
        named section, either directly or immediately before a transparent
        ``p1group``/``pgroup`` wrapper. A later ``cross-heading before section``
        text patch therefore cannot use the ordinary parent-heading carrier:
        that carrier is the section itself (or its local heading child). This
        helper follows the already resolved node identity and admits only the
        immediately preceding sibling carrying the structural insertion rule
        and the same typed target kind/label. It never searches by text or
        broadens to another cross-heading.
        """
        if target.special is not FacetKind.HEADING or parent is None:
            return None
        if not target.path:
            return None
        target_kind = str(_addr_leaf_kind(target) or "").casefold()
        target_label = str(target.path[-1][1]).strip().strip("()").casefold()

        def _matching_candidate(candidate: IRNode | None) -> IRNode | None:
            if candidate is None:
                return None
            candidate_kind = str(
                candidate.kind.value
                if isinstance(candidate.kind, IRNodeKind)
                else candidate.kind
            ).casefold()
            if candidate_kind != "crossheading" or not candidate.text:
                return None
            attrs = candidate.attrs
            if str(attrs.get("source_rule_id") or "") != UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID:
                return None
            candidate_target_kind = str(attrs.get("target_kind") or "").casefold()
            candidate_target_label = str(attrs.get("target_label") or "").strip().strip("()").casefold()
            if (
                candidate_target_kind != target_kind
                or candidate_target_label != target_label
            ):
                return None
            return candidate

        # First admit the ordinary direct sibling slot (the named target and
        # the structural cross-heading are siblings under the same parent).
        try:
            node_index = parent.children.index(node)
        except ValueError:
            node_index = -1
        if node_index > 0:
            direct_candidate = _matching_candidate(parent.children[node_index - 1])
            if direct_candidate is not None:
                return direct_candidate

        # CLML may instead place the named target below a transparent
        # p1group/pgroup while the cross-heading is immediately before that
        # wrapper.  Follow the exact wrapper identity for this second lane.
        parent_kind = str(
            parent.kind.value if isinstance(parent.kind, IRNodeKind) else parent.kind
        ).casefold()
        if parent_kind not in {"p1group", "pgroup"}:
            return None
        parent_entry = self._find_parent_tuple_for_node(parent)
        wrapper_parent = parent_entry.parent
        wrapper_index = parent_entry.index
        if wrapper_parent is None or wrapper_index is None or wrapper_index <= 0:
            return None
        return _matching_candidate(wrapper_parent.children[wrapper_index - 1])

    def _apply_text_action_op(
        self,
        op: LegalOperation,
        target: LegalAddress,
        node: IRNode | None,
        parent: IRNode | None,
    ) -> None:
        text_patch = op.text_patch
        if text_patch is None:
            self._log(
                f"  EXECUTOR: WARN text_replace/text_repeal op has no structured text patch — skipping {op.op_id}"
            )
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_text_patch_missing_structured_payload",
                message=(
                    "UK replay skipped text-based op: the operation has no "
                    "structured text_patch payload."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    family="unsupported_or_unresolved_action",
                    reason_code="missing_structured_text_patch",
                ),
            )
            return
        replacement = (
            text_patch.replacement
            if text_patch.kind in {TextPatchKindEnum.REPLACE, TextPatchKindEnum.APPEND}
            and text_patch.replacement is not None
            else ""
        )
        if node:
            recovery_rule_ids: list[str] = []
            allow_crossheading_parent = any(
                str(note)
                in {
                    f"{_NOTE_TEXT_REWRITE_RULE}{_CROSSHEADING_BEFORE_ANCHOR_REPLACEMENT_RULE}",
                    f"{_NOTE_TEXT_REWRITE_RULE}{_CROSSHEADING_BEFORE_ANCHOR_TEXT_PATCH_RULE}",
                    f"{_NOTE_TEXT_REWRITE_RULE}{UK_CROSSHEADING_INLINE_INSERT_TEXT_PATCH_RULE}",
                }
                for note in (op.provenance_tags or ())
            )
            sibling_carrier = (
                self._crossheading_sibling_carrier_for_target(target, node, parent)
                if allow_crossheading_parent
                else None
            )
            heading_carrier = sibling_carrier or _heading_facet_carrier_for_target(
                target,
                node,
                parent,
                allow_crossheading_parent=allow_crossheading_parent,
            )
            if sibling_carrier is not None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=UK_CROSSHEADING_STRUCTURAL_HEADING_SIBLING_RECOVERY_RULE_ID,
                    message=(
                        "UK replay recovered the source-owned structural "
                        "cross-heading sibling for a before-anchor heading "
                        "text patch."
                    ),
                    op=op,
                    detail=_text_patch_detail(
                        op,
                        target,
                        text_patch,
                        replacement,
                        blocking=False,
                        strict_disposition="record",
                        quirks_disposition=QuirksDisposition.APPLY,
                        family="target_resolution_recovery",
                        recovery_rule_id=(
                            UK_CROSSHEADING_STRUCTURAL_HEADING_SIBLING_RECOVERY_RULE_ID
                        ),
                        source_rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                        carrier_path=self._cached_node_tree_path(sibling_carrier),
                        target_parent_path=self._cached_node_tree_path(parent)
                        if parent is not None
                        else None,
                        placement_mode="immediately_preceding_structural_crossheading_sibling",
                    ),
                )
            heading_carrier_path = (
                self._cached_node_tree_path(heading_carrier)
                if heading_carrier is not None
                else None
            )
            target_carrier_path = self._cached_node_tree_path(node)
            schedule_direct_target_path = (
                target.special is None
                and target_carrier_path is not None
                and uk_schedule_direct_path_matches_target(
                    target_carrier_path,
                    target,
                    parent=False,
                )
            )
            if target.special is FacetKind.HEADING and heading_carrier is None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_heading_facet_target_gap",
                    message=(
                        "UK replay skipped heading-facet text op: target "
                        "has no unique replay heading carrier."
                    ),
                    op=op,
                    detail=_text_patch_detail(
                        op,
                        target,
                        text_patch,
                        replacement,
                        blocking=True,
                    ),
                )
                return
            if (
                target.special is None
                and self._recover_text_patch_on_implicit_first_subparagraph_parent_text(
                    op,
                    target,
                    text_patch,
                    replacement,
                )
            ):
                target_key = _text_patch_target_key(target)
                if target_key:
                    self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
                return
            table_cell_selector = _table_cell_selector(op)
            if table_cell_selector is not None:
                if str(table_cell_selector.get("selector_mode") or "") in {
                    "unique_entry_cells",
                    "unique_relating_cells",
                }:
                    selector_mode = str(table_cell_selector.get("selector_mode") or "")
                    table_cells_result = (
                        resolve_unique_uk_table_relating_cells(node, table_cell_selector)
                        if selector_mode == "unique_relating_cells"
                        else resolve_unique_uk_table_entry_cells(node, table_cell_selector)
                    )
                    if not table_cells_result.cells:
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=_UK_REPLAY_TABLE_ENTRY_INLINE_UNRESOLVED_RULE_ID,
                            message=(
                                "UK replay skipped multi-entry table text op: the "
                                "source-owned table cell selector did not resolve."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=True,
                                selector=dict(table_cell_selector),
                                reason_code=table_cells_result.reason_code,
                                **table_cells_result.detail,
                                family="source_table_elaboration",
                            ),
                        )
                        return
                    if text_patch.kind not in {TextPatchKindEnum.REPLACE, TextPatchKindEnum.DELETE}:
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=_UK_REPLAY_TABLE_ENTRY_INLINE_UNRESOLVED_RULE_ID,
                            message="UK replay skipped multi-entry table text op: unsupported text-patch kind.",
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=True,
                                selector=dict(table_cell_selector),
                                reason_code="unsupported_multi_cell_text_patch_kind",
                                **table_cells_result.detail,
                                family="source_table_elaboration",
                            ),
                        )
                        return
                    if selector_mode == "unique_relating_cells":
                        # The source names the relation rows and replacement
                        # text, not the old cell wording.  Resolution has
                        # nevertheless captured the live cell text as a
                        # preimage witness; reject an empty cell before any
                        # mutation instead of treating a missing preimage as
                        # an implicit whole-cell default.
                        preimage_gaps = [
                            str(cell.text or "")[:240]
                            for cell in table_cells_result.cells
                            if not str(cell.text or "").strip()
                        ]
                    else:
                        preimage_gaps = [
                            str(cell.text or "")[:240]
                            for cell in table_cells_result.cells
                            if not _node_text_patch_preimage_present(
                                cell,
                                text_patch.selector.match_text,
                                text_patch.selector.occurrence,
                                text_patch.selector.end_occurrence,
                            )
                        ]
                    if preimage_gaps:
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=_UK_REPLAY_TABLE_ENTRY_INLINE_PREIMAGE_GAP_RULE_ID,
                            message=(
                                "UK replay skipped multi-entry table text op: at least one "
                                "selected table cell lacked the source text preimage."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=True,
                                selector=dict(table_cell_selector),
                                reason_code="multi_cell_text_preimage_gap",
                                preimage_gap_cells=tuple(preimage_gaps),
                                **table_cells_result.detail,
                                family="source_table_elaboration",
                            ),
                        )
                        return
                    for table_cell in table_cells_result.cells:
                        if selector_mode == "unique_relating_cells":
                            # Whole-cell replacement is authorized only by the
                            # typed relation selector.  The raw source phrase
                            # is not re-scanned here (§1.12).
                            _new_cell = dc_replace(table_cell, text=replacement)
                            applied = self._replace_node_in_statute(table_cell, _new_cell)
                        else:
                            _new_cell, applied = self._apply_text_replace_on_node_text_only(
                                table_cell,
                                text_patch.selector.match_text,
                                replacement,
                                text_patch.selector.occurrence,
                                text_patch.selector.end_occurrence,
                                selection=text_patch.selector.selection,
                            )
                        if not applied:
                            _append_uk_replay_adjudication(
                                self.adjudications_out,
                                kind=_UK_REPLAY_TABLE_ENTRY_INLINE_PREIMAGE_GAP_RULE_ID,
                                message=(
                                    "UK replay skipped multi-entry table text op: "
                                    "preflight passed but apply failed."
                                ),
                                op=op,
                                detail=_text_patch_detail(
                                    op,
                                    target,
                                    text_patch,
                                    replacement,
                                    blocking=True,
                                    selector=dict(table_cell_selector),
                                    reason_code="multi_cell_text_apply_gap",
                                    **table_cells_result.detail,
                                    family="source_table_elaboration",
                                ),
                            )
                            return
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=(
                            "uk_replay_table_entry_relating_cells_text_patch_resolved"
                            if selector_mode == "unique_relating_cells"
                            else "uk_replay_table_entry_multi_cell_text_patch_resolved"
                        ),
                        message=(
                            "UK replay replaced the verified source-owned relation cells."
                            if selector_mode == "unique_relating_cells"
                            else "UK replay applied a source-owned text patch to multiple table cells."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=False,
                            quirks_disposition=QuirksDisposition.APPLY,
                            selector=dict(table_cell_selector),
                            **table_cells_result.detail,
                            family="source_table_elaboration",
                        ),
                    )
                    target_key = _text_patch_target_key(target)
                    if target_key:
                        self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                    self._record_invariant_violations(op)
                    self._emit_top_section_snapshot(op)
                    return
                table_cell_result = resolve_uk_table_entry_inline_cell(
                    node,
                    table_cell_selector,
                )
                if table_cell_result.cell is None:
                    resolution_reason = table_cell_result.reason_code
                    source_parent_preimage_detail: dict[str, Any] = {}
                    # A source-parent relation selector is executable only when
                    # the earlier table state contains the named row.  Do not
                    # broaden the relation, manufacture a row, or fall back to
                    # the official projection when it is absent: preserve the
                    # gap as a typed replay residual and carry the source
                    # witness that makes the missing historical state
                    # diagnosable without re-running extraction (§1.12).
                    if (
                        str(table_cell_selector.get("source_parent_mode") or "")
                        == "single_entry_relating_to"
                        and str(table_cell_selector.get("selector_mode") or "")
                        == "unique_relating_cell"
                        and table_cell_result.reason_code == "relating_cell_not_found"
                    ):
                        resolution_reason = "source_parent_relating_cell_preimage_missing"
                        source_parent_preimage_detail = {
                            "source_parent_preimage_status": "absent_at_replay_state",
                            "source_parent_preimage_gap_class": "historical_or_prior_effect_gap",
                            "source_parent_mode": str(
                                table_cell_selector.get("source_parent_mode") or ""
                            ),
                            "source_parent_id": str(
                                table_cell_selector.get("source_parent_id") or ""
                            ),
                            "source_table_witness_id": str(
                                table_cell_selector.get("source_table_witness_id") or ""
                            ),
                            "source_table_witness_text": str(
                                table_cell_selector.get("source_table_witness_text") or ""
                            )[:500],
                            "relating_text": str(
                                table_cell_selector.get("relating_text") or ""
                            ),
                        }
                    elif (
                        str(table_cell_selector.get("source_deictic_antecedent_id") or "")
                        and str(table_cell_selector.get("selector_mode") or "")
                        == "unique_column_text"
                        and str(table_cell_selector.get("table_column_entry_action") or "")
                        == "delete_entry_text"
                        and table_cell_result.reason_code
                        in {"cell_text_not_found", "relating_cell_not_found"}
                    ):
                        # A source-local ``that Act`` witness authorizes only
                        # the normalized full-cell preimage it names.  If the
                        # historical replay state has no such cell, preserve
                        # the gap and the deictic witness rather than broadening
                        # the search or deleting a nearby row.
                        resolution_reason = "source_deictic_table_cell_preimage_missing"
                        source_parent_preimage_detail = {
                            "source_deictic_preimage_status": "absent_at_replay_state",
                            "source_deictic_preimage_gap_class": (
                                "historical_or_prior_effect_gap"
                            ),
                            "source_deictic_antecedent_id": str(
                                table_cell_selector.get(
                                    "source_deictic_antecedent_id"
                                )
                                or ""
                            ),
                            "source_deictic_antecedent_kind": str(
                                table_cell_selector.get(
                                    "source_deictic_antecedent_kind"
                                )
                                or ""
                            ),
                            "source_deictic_antecedent_text": str(
                                table_cell_selector.get(
                                    "source_deictic_antecedent_text"
                                )
                                or ""
                            )[:400],
                            "source_deictic_context": str(
                                table_cell_selector.get("source_deictic_context")
                                or ""
                            ),
                            "source_deictic_reference": str(
                                table_cell_selector.get("source_deictic_reference")
                                or ""
                            )[:400],
                            "column_index": table_cell_selector.get("column_index"),
                            "match_text": str(
                                table_cell_selector.get("match_text") or ""
                            ),
                        }
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_TABLE_ENTRY_INLINE_UNRESOLVED_RULE_ID,
                        message=(
                            "UK replay skipped table-entry text op: the source-owned "
                            "table cell selector did not resolve to a replay cell."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=True,
                            selector=dict(table_cell_selector),
                            reason_code=resolution_reason,
                            **table_cell_result.detail,
                            **source_parent_preimage_detail,
                            family="source_table_elaboration",
                        ),
                    )
                    return
                table_cell = table_cell_result.cell
                table_selector_tables = uk_table_selector_tables(
                    node,
                    table_cell_selector,
                )
                physical_table_path = (
                    self._cached_node_tree_path(table_selector_tables.tables[0])
                    if len(table_selector_tables.tables) == 1
                    else None
                )
                resolved_match_text = str(
                    table_cell_result.detail.get("resolved_match_text")
                    or text_patch.selector.match_text
                )
                preimage_alias_rule_id = str(
                    table_cell_result.detail.get("preimage_alias_rule_id") or ""
                )
                if preimage_alias_rule_id:
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=preimage_alias_rule_id,
                        message=(
                            "UK replay resolved a source-witnessed statutory table-cell "
                            "preimage alias against one unique live full-cell citation."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=False,
                            strict_disposition="record",
                            quirks_disposition=QuirksDisposition.APPLY,
                            selector=dict(table_cell_selector),
                            **table_cell_result.detail,
                            family="source_table_elaboration",
                        ),
                    )
                symbolic_detail: dict[str, Any] = {}
                symbolic_reason = ""
                if text_patch.selector.match_text == UK_TABLE_CELL_WHOLE_TEXT_SENTINEL:
                    if not str(table_cell.text or "").strip() or not replacement:
                        applied = False
                        symbolic_reason = "whole_cell_text_preimage_gap"
                        symbolic_detail = {
                            "preimage_mode": "whole_cell_nonempty",
                            "preimage_text": str(table_cell.text or "")[:240],
                        }
                    else:
                        rebuilt_table_cell = dc_replace(table_cell, text=replacement)
                        applied = self._replace_node_in_statute(
                            table_cell,
                            rebuilt_table_cell,
                        )
                        table_cell = rebuilt_table_cell
                        symbolic_reason = "whole_cell_text_replaced"
                elif _TABLE_CELL_PARAGRAPH_SENTINEL_RE.match(text_patch.selector.match_text):
                    substitution_result = self._apply_source_carried_table_cell_paragraph_substitution(
                        table_cell,
                        text_patch.selector.match_text,
                        replacement,
                    )
                    table_cell = substitution_result.cell
                    applied = substitution_result.applied
                    symbolic_reason = substitution_result.reason_code
                    symbolic_detail = substitution_result.detail
                elif (
                    text_patch.kind is TextPatchKindEnum.APPEND
                    and text_patch.selector.match_text == "TEXT_END"
                ):
                    table_cell, applied = self._apply_text_append_on_node_text_only(
                        table_cell,
                        replacement,
                    )
                else:
                    table_cell, applied = self._apply_text_replace_on_node_text_only(
                        table_cell,
                        resolved_match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                        selection=text_patch.selector.selection,
                    )
                if applied:
                    if (
                        target.special is FacetKind.HEADING
                        and physical_table_path is not None
                        and self._declare_uk_recovery_path(
                            physical_table_path,
                            rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                            address=target,
                        )
                    ):
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                            message=(
                                "UK replay bound a typed table-cell text patch to "
                                "its exact physical table before the mutation-"
                                "boundary audit."
                            ),
                            op=op,
                            detail=uk_replay_recovery_action_target_detail(
                                op,
                                target,
                                family="target_resolution_recovery",
                                recovery_target=_text_patch_target_key(target),
                                source_shape="explicit_table_selector_storage_table",
                                physical_target_path="/".join(
                                    f"{kind}:{label}"
                                    for kind, label in physical_table_path
                                ),
                                declared_boundary_path="/".join(
                                    f"{kind}:{label}"
                                    for kind, label in physical_table_path
                                ),
                            ),
                        )
                    if symbolic_detail:
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_source_carried_table_entry_paragraph_substitution_resolved",
                            message=(
                                "UK replay applied a source-carried table-entry "
                                "paragraph substitution to one resolved table cell."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=False,
                                quirks_disposition=QuirksDisposition.APPLY,
                                selector=dict(table_cell_selector),
                                **table_cell_result.detail,
                                **symbolic_detail,
                                family="source_table_elaboration",
                            ),
                        )
                else:
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_TABLE_ENTRY_INLINE_PREIMAGE_GAP_RULE_ID,
                        message=(
                            "UK replay skipped table-entry text op: the selected "
                            "table cell lacked the source text preimage."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=True,
                            selector=dict(table_cell_selector),
                            reason_code=symbolic_reason or "cell_text_preimage_gap",
                            **table_cell_result.detail,
                            **symbolic_detail,
                            family="source_table_elaboration",
                        ),
                    )
                    return
            elif (
                heading_carrier is None
                and text_patch.kind is TextPatchKindEnum.REPLACE
                and self._recover_source_carried_labeled_child_text_substitution(
                    op,
                    target,
                    node,
                    text_patch,
                    replacement,
                )
            ):
                applied = True
                applied_rule_id = _UK_REPLAY_SOURCE_CARRIED_LABELED_CHILD_TEXT_SUBSTITUTION_RULE_ID
            elif heading_carrier is not None and text_patch.kind is TextPatchKindEnum.APPEND:
                node, applied = self._apply_text_append_on_node_text_only(
                    heading_carrier,
                    replacement,
                )
            elif (
                text_patch.kind is TextPatchKindEnum.APPEND
                and text_patch.selector.match_text == "TEXT_END"
            ):
                node, applied = self._apply_text_append_on_subtree_text_end(
                    node,
                    replacement,
                )
            elif heading_carrier is not None:
                node, applied = self._apply_text_replace_on_node_text_only(
                    heading_carrier,
                    text_patch.selector.match_text,
                    replacement,
                    text_patch.selector.occurrence,
                    text_patch.selector.end_occurrence,
                    recovery_rule_ids_out=recovery_rule_ids,
                    selection=text_patch.selector.selection,
                )
            else:
                source_marked_flat_definition_parent = (
                    text_patch.selector.match_text.startswith(
                        "TEXT_DEFINITION_ENTRY_"
                    )
                    and bool(node.children)
                    and str(
                        node.attrs.get("source_definition_list_class") or ""
                    ).casefold()
                    == "definition"
                    and bool(target.path)
                    and str(target.path[-1][0]).casefold()
                    in {"section", "subsection"}
                )
                allow_flat_definition_entry_parent = (
                    (
                        text_patch.selector.match_text.startswith(
                            "TEXT_BEFORE_DEFINITION_"
                        )
                        and len(target.path) >= 2
                        and str(target.path[-1][0]).casefold() == "schedule_entry"
                        and str(
                            node.kind.value
                            if isinstance(node.kind, IRNodeKind)
                            else node.kind
                        ).casefold()
                        == "schedule"
                        and str(target.root or "").casefold()
                        == UK_SUPPLEMENTS_ROOT.casefold()
                    )
                    or source_marked_flat_definition_parent
                )
                if source_marked_flat_definition_parent:
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_DEFINITION_ENTRY_FLAT_TARGET_RECOVERED_RULE_ID,
                        message=(
                            "UK replay recovered a source-named definition entry "
                            "against its explicit source-marked flat definition "
                            "parent; the typed selector still proves one live "
                            "definition preimage."
                        ),
                        op=op,
                        detail={
                            **uk_replay_recovery_action_target_detail(
                                op,
                                target,
                                family="target_resolution_recovery",
                                recovery_target=legal_address_identity_token(target),
                                source_shape="flat_definition_list_parent",
                            ),
                            "source_definition_term": text_patch.selector.match_text[
                                len("TEXT_DEFINITION_ENTRY_") :
                            ].strip(),
                            "selector": text_patch.selector.match_text,
                            "strict_disposition": "record",
                            "quirks_disposition": QuirksDisposition.APPLY,
                        },
                    )
                node, applied = self._apply_text_replace_on_subtree(
                    node,
                    text_patch.selector.match_text,
                    replacement,
                    text_patch.selector.occurrence,
                    text_patch.selector.end_occurrence,
                    allow_flat_definition_entry_parent=allow_flat_definition_entry_parent,
                    recovery_rule_ids_out=recovery_rule_ids,
                    selection=text_patch.selector.selection,
                )
            applied_match = text_patch.selector.match_text
            applied_replacement = replacement
            applied_rule_id = ""
            for recovery_rule_id in recovery_rule_ids:
                observation = uk_replay_recovery_observation(recovery_rule_id)
                source_shape = observation.source_shape
                message = observation.message
                family = observation.family
                strict_disposition = observation.strict_disposition
                detail = _text_patch_detail(
                    op,
                    target,
                    text_patch,
                    replacement,
                    blocking=False,
                    strict_disposition=strict_disposition,
                    family=family,
                )
                if source_shape is not None:
                    detail["source_shape"] = source_shape
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=recovery_rule_id,
                    message=message,
                    op=op,
                    detail=detail,
                )
            if not applied:
                if heading_carrier is not None:
                    heading_carrier, punctuation_applied = self._apply_text_replace_on_node_text_only(
                        heading_carrier,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                        allow_punctuation_spacing=True,
                        selection=text_patch.selector.selection,
                    )
                else:
                    node, punctuation_applied = self._apply_text_replace_on_subtree(
                        node,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                        allow_punctuation_spacing=True,
                        selection=text_patch.selector.selection,
                    )
                if punctuation_applied:
                    applied = True
                    applied_rule_id = "uk_replay_text_match_punctuation_space_normalized"
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=applied_rule_id,
                        message=(
                            "UK replay applied text-based op after normalizing "
                            "citation punctuation spacing in text_match."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=False,
                            family="text_match_recovery",
                        ),
                    )
            if (
                not applied
                and _text_match_has_word_punctuation_elision_candidate(text_patch.selector.match_text)
            ):
                if heading_carrier is not None:
                    heading_carrier, word_punctuation_applied = self._apply_text_replace_on_node_text_only(
                        heading_carrier,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                        allow_word_punctuation_elision=True,
                        selection=text_patch.selector.selection,
                    )
                else:
                    node, word_punctuation_applied = self._apply_text_replace_on_subtree(
                        node,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                        allow_word_punctuation_elision=True,
                        selection=text_patch.selector.selection,
                    )
                if word_punctuation_applied:
                    applied = True
                    applied_rule_id = "uk_replay_text_match_word_punctuation_elided"
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=applied_rule_id,
                        message=(
                            "UK replay applied text-based op after normalizing "
                            "word-internal apostrophe/hyphen elision in text_match."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=False,
                            family="text_match_recovery",
                        ),
                    )
            if (
                not applied
                and text_patch.kind in {TextPatchKindEnum.REPLACE, TextPatchKindEnum.DELETE}
            ):
                # XML text surfaces occasionally elide a source whitespace
                # boundary (``section 94(6)above`` / ``yearof assessment``).
                # Admit this only when a typed source selector has one unique
                # target-local candidate whose non-whitespace characters are
                # byte-for-byte identical; punctuation and ambiguous matches
                # remain unresolved (§1.11/§1.12).
                whitespace_root = heading_carrier if heading_carrier is not None else node
                whitespace_candidate = _unique_whitespace_elision_match(
                    whitespace_root,
                    text_patch.selector.match_text,
                    text_patch.selector.occurrence,
                    text_patch.selector.end_occurrence,
                )
                if whitespace_candidate is not None:
                    candidate_node = whitespace_candidate.node
                    candidate_match = whitespace_candidate.match
                    candidate_text = candidate_node.text or ""
                    rebuilt_candidate = dc_replace(
                        candidate_node,
                        text=(
                            f"{candidate_text[:candidate_match.start()]}"
                            f"{replacement}"
                            f"{candidate_text[candidate_match.end():]}"
                        ),
                    )
                    rebuilt_root = self._replace_descendant_at_path(
                        whitespace_root,
                        whitespace_candidate.path,
                        rebuilt_candidate,
                    )
                    if self._replace_node_in_statute(whitespace_root, rebuilt_root):
                        if heading_carrier is not None:
                            heading_carrier = rebuilt_root
                        else:
                            node = rebuilt_root
                        applied = True
                        applied_match = candidate_match.group(0)
                        applied_rule_id = "uk_replay_text_match_whitespace_elision_normalized"
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=applied_rule_id,
                            message=(
                                "UK replay applied a text patch after proving a unique "
                                "source-whitespace elision in the target XML surface."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=False,
                                applied_match=applied_match,
                                family="text_match_recovery",
                                source_shape="whitespace_elision_preimage",
                            ),
                        )
            if (
                not applied
                and _UK_TERMINOLOGY_TABLE_WORD_SUBSTITUTION_RULE_ID
                in _text_rewrite_rule_ids_for_op(op)
                and text_patch.kind in {TextPatchKindEnum.REPLACE, TextPatchKindEnum.DELETE}
            ):
                quote_root = heading_carrier if heading_carrier is not None else node
                quote_candidate = _unique_quote_shape_normalized_match(
                    quote_root,
                    text_patch.selector.match_text,
                    text_patch.selector.occurrence,
                    text_patch.selector.end_occurrence,
                )
                if quote_candidate is not None:
                    candidate_node = quote_candidate.node
                    candidate_text = candidate_node.text or ""
                    rebuilt_candidate = dc_replace(
                        candidate_node,
                        text=(
                            f"{candidate_text[:quote_candidate.match.start()]}"
                            f"{replacement}"
                            f"{candidate_text[quote_candidate.match.end():]}"
                        ),
                    )
                    rebuilt_root = self._replace_descendant_at_path(
                        quote_root,
                        quote_candidate.path,
                        rebuilt_candidate,
                    )
                    if self._replace_node_in_statute(quote_root, rebuilt_root):
                        if heading_carrier is not None:
                            heading_carrier = rebuilt_root
                        else:
                            node = rebuilt_root
                        applied = True
                        applied_match = quote_candidate.actual_text
                        applied_rule_id = UK_REPLAY_TEXT_MATCH_QUOTE_SHAPE_NORMALIZED_RULE_ID
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=applied_rule_id,
                            message=(
                                "UK replay applied a terminology-table text patch "
                                "after proving a unique source selector whose only "
                                "surface drift was straight versus curly quotes."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=False,
                                applied_match=applied_match,
                                family="text_match_recovery",
                                source_shape="terminology_table_quote_shape_preimage",
                                strict_disposition="record",
                            ),
                        )
            if (
                not applied
                and text_patch.kind is TextPatchKindEnum.REPLACE
                and bool(replacement)
            ):
                if heading_carrier is not None:
                    numeric_comma_result = self._apply_numeric_list_trailing_comma_anchor_on_node_text_only(
                        heading_carrier,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                    )
                    heading_carrier = numeric_comma_result.node
                else:
                    numeric_comma_result = self._apply_numeric_list_trailing_comma_anchor_on_subtree(
                        node,
                        text_patch.selector.match_text,
                        replacement,
                        text_patch.selector.occurrence,
                        text_patch.selector.end_occurrence,
                    )
                    node = numeric_comma_result.node
                if numeric_comma_result.applied:
                    applied = True
                    applied_match = numeric_comma_result.anchor or text_patch.selector.match_text
                    applied_rule_id = "uk_replay_numeric_list_trailing_comma_anchor_normalized"
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=applied_rule_id,
                        message=(
                            "UK replay applied insertion-style text op after proving "
                            "a unique numeric list anchor whose source selector carried "
                            "a trailing comma absent before a conjunction in the target."
                        ),
                        op=op,
                        detail=_text_patch_detail(
                            op,
                            target,
                            text_patch,
                            replacement,
                            blocking=False,
                            applied_match=applied_match,
                            family="text_match_recovery",
                            source_shape="numeric_list_trailing_comma_before_conjunction",
                            prior_same_target_text_patch_op_ids=tuple(
                                self._applied_text_patch_targets.get(
                                    _text_patch_target_key(target), ()
                                )
                            ),
                            prior_same_target_text_patch_count=len(
                                self._applied_text_patch_targets.get(
                                    _text_patch_target_key(target), ()
                                )
                            ),
                        ),
                    )
            if (
                not applied
                and text_patch.kind is TextPatchKindEnum.DELETE
                and not replacement
                and text_patch.selector.occurrence == 0
                and text_patch.selector.end_occurrence == 0
            ):
                rotated_match = _rotated_trailing_comma_omission_match(
                    text_patch.selector.match_text,
                    heading_carrier if heading_carrier is not None else node,
                )
                if rotated_match:
                    if heading_carrier is not None:
                        heading_carrier, rotated_comma_applied = self._apply_text_replace_on_node_text_only(
                            heading_carrier,
                            rotated_match,
                            replacement,
                            0,
                            0,
                            selection=text_patch.selector.selection,
                        )
                    else:
                        node, rotated_comma_applied = self._apply_text_replace_on_subtree(
                            node,
                            rotated_match,
                            replacement,
                            0,
                            0,
                            selection=text_patch.selector.selection,
                        )
                    if rotated_comma_applied:
                        applied = True
                        applied_match = rotated_match
                        applied_rule_id = "uk_replay_text_match_rotated_trailing_comma_omission"
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind=applied_rule_id,
                            message=(
                                "UK replay applied omission after proving a unique "
                                "rotated trailing-comma selector preimage."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=False,
                                applied_match=rotated_match,
                                family="text_match_recovery",
                                source_shape="trailing_comma_rotated_before_phrase",
                            ),
                        )
            if not applied:
                for frag_sub in _fragment_substitution(op) or []:
                    alt_match = str(frag_sub.get("original") or "").strip()
                    alt_replacement = str(frag_sub.get("replacement") or "")
                    if not alt_match or (
                        alt_match == text_patch.selector.match_text and alt_replacement == replacement
                    ):
                        continue
                    if heading_carrier is not None:
                        node, alt_applied = self._apply_text_replace_on_node_text_only(
                            node,
                            alt_match,
                            alt_replacement,
                            text_patch.selector.occurrence,
                            text_patch.selector.end_occurrence,
                            selection=text_patch.selector.selection,
                        )
                    else:
                        node, alt_applied = self._apply_text_replace_on_subtree(
                            node,
                            alt_match,
                            alt_replacement,
                            text_patch.selector.occurrence,
                            text_patch.selector.end_occurrence,
                            selection=text_patch.selector.selection,
                        )
                    if alt_applied:
                        applied = True
                        applied_match = alt_match
                        applied_replacement = alt_replacement
                        self._log(
                            f"  EXECUTOR: text_replace fallback in {node.kind} {node.label}: {alt_match!r} -> {alt_replacement!r}"
                        )
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_text_fragment_substitution_fallback_applied",
                            message=(
                                "UK replay applied a text replacement using a source-carried "
                                "fragment substitution after the primary selector missed."
                            ),
                            op=op,
                            detail=_text_patch_detail(
                                op,
                                target,
                                text_patch,
                                replacement,
                                blocking=False,
                                applied_match=alt_match,
                                applied_replacement=alt_replacement,
                                family="text_rewrite_recovery",
                                source_shape="fragment_substitution_provenance_tag",
                            ),
                        )
                        break
            if applied:
                if (
                    target.special is None
                    and target_carrier_path is not None
                    and uk_schedule_p1group_wrapper_path_matches_target(
                        target_carrier_path,
                        target,
                    )
                    and target_carrier_path
                    != tuple((str(kind), str(label)) for kind, label in target.path)
                    and self._declare_uk_recovery_path(
                        target_carrier_path,
                        rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                        address=target,
                    )
                ):
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                        message=(
                            "UK replay bound a source-named target below a direct "
                            "anonymous schedule p1group to its exact enacted "
                            "paragraph carrier before the mutation-boundary audit."
                        ),
                        op=op,
                        detail=uk_replay_recovery_action_target_detail(
                            op,
                            target,
                            family="target_resolution_recovery",
                            recovery_target=_text_patch_target_key(target),
                            source_shape="explicit_target_schedule_p1group_wrapper",
                            physical_target_path="/".join(
                                f"{kind}:{label}" for kind, label in target_carrier_path
                            ),
                            declared_boundary_path="/".join(
                                f"{kind}:{label}" for kind, label in target_carrier_path
                            ),
                        ),
                    )
                if (
                    schedule_direct_target_path
                    and target_carrier_path is not None
                    and target_carrier_path
                    != tuple((str(kind), str(label)) for kind, label in target.path)
                    and self._declare_uk_recovery_path(
                        target_carrier_path,
                        rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                        address=target,
                    )
                ):
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                        message=(
                            "UK replay bound a direct schedule target whose "
                            "presentation labels differ from the typed address."
                        ),
                        op=op,
                        detail=uk_replay_recovery_action_target_detail(
                            op,
                            target,
                            family="target_resolution_recovery",
                            recovery_target=_text_patch_target_key(target),
                            source_shape=(
                                "explicit_target_schedule_label_normalized_text_path"
                            ),
                            physical_target_path="/".join(
                                f"{kind}:{label}" for kind, label in target_carrier_path
                            ),
                            declared_boundary_path="/".join(
                                f"{kind}:{label}" for kind, label in target_carrier_path
                            ),
                        ),
                    )
                if (
                    target.special is FacetKind.HEADING
                    and table_cell_selector is None
                    and heading_carrier_path is not None
                ):
                    physical_root_kind = str(heading_carrier_path[0][0]).casefold()
                    schedule_part_wrapper = (
                        physical_root_kind == "schedule"
                        and len(heading_carrier_path) > 1
                        and str(heading_carrier_path[1][0]).casefold() == "part"
                    )
                    schedule_root_heading = (
                        physical_root_kind == "schedule"
                        and len(heading_carrier_path) == 1
                        and bool(target.path)
                        and str(target.path[-1][0]).casefold() == "schedule"
                        and uk_match_kind_label(
                            heading_carrier,
                            "schedule",
                            str(target.path[-1][1]),
                        )
                    )
                    schedule_part_p1group_heading = (
                        uk_schedule_part_p1group_heading_path_matches_target(
                            heading_carrier_path,
                            target,
                        )
                    )
                    body_pgroup_heading = (
                        uk_body_pgroup_heading_path_matches_target(
                            heading_carrier_path,
                            target,
                        )
                    )
                    schedule_partition_heading = (
                        uk_schedule_partition_heading_path_matches_target(
                            heading_carrier_path,
                            target,
                        )
                    )
                    if (
                        physical_root_kind == "part"
                        or schedule_part_wrapper
                        or schedule_root_heading
                        or schedule_partition_heading
                    ):
                        nominal_path = tuple(
                            (str(kind), str(label)) for kind, label in target.path
                        )
                        if heading_carrier_path != nominal_path:
                            if schedule_part_p1group_heading:
                                declared_boundary_path = heading_carrier_path[:2]
                            elif body_pgroup_heading:
                                section_index = next(
                                    index
                                    for index, (kind, _label)
                                    in enumerate(heading_carrier_path)
                                    if str(kind).casefold() == "section"
                                )
                                declared_boundary_path = heading_carrier_path[: section_index + 1]
                            elif schedule_partition_heading:
                                declared_boundary_path = heading_carrier_path[:1]
                            else:
                                declared_boundary_path = heading_carrier_path
                            if schedule_root_heading:
                                source_shape = (
                                    "explicit_heading_facet_physical_schedule_root"
                                )
                            elif schedule_part_p1group_heading:
                                source_shape = (
                                    "explicit_heading_facet_schedule_part_p1group_storage_parent"
                                )
                            elif body_pgroup_heading:
                                source_shape = (
                                    "explicit_heading_facet_body_pgroup_storage_parent"
                                )
                            elif schedule_partition_heading:
                                source_shape = (
                                    "explicit_heading_facet_schedule_partition_storage_parent"
                                )
                            else:
                                source_shape = "explicit_heading_facet_physical_wrapper"
                            if self._declare_uk_recovery_path(
                                declared_boundary_path,
                                rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                                address=target,
                            ):
                                _append_uk_replay_adjudication(
                                    self.adjudications_out,
                                    kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
                                    message=(
                                        "UK replay bound a source-owned heading facet "
                                        "to its exact enacted physical carrier before "
                                        "the mutation-boundary audit."
                                    ),
                                    op=op,
                                    detail=uk_replay_recovery_action_target_detail(
                                        op,
                                        target,
                                        family="target_resolution_recovery",
                                        recovery_target=_text_patch_target_key(target),
                                        source_shape=source_shape,
                                        physical_target_path="/".join(
                                            f"{kind}:{label}"
                                            for kind, label in heading_carrier_path
                                        ),
                                        declared_boundary_path="/".join(
                                            f"{kind}:{label}"
                                            for kind, label in declared_boundary_path
                                        ),
                                    ),
                                )
                self._log(
                    f"  EXECUTOR: text_replace in {node.kind} {node.label}: {applied_match!r} -> {applied_replacement!r}"
                )
                if applied_rule_id:
                    self._log(f"  EXECUTOR: text_replace recovery rule: {applied_rule_id}")
                target_key = _text_patch_target_key(target)
                if target_key:
                    self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            else:
                text_miss = classify_uk_replay_text_miss(
                    op=op,
                    target=target,
                    node=node,
                    heading_carrier=heading_carrier,
                    text_patch=text_patch,
                    replacement=replacement,
                    prior_same_target_text_patch_count=len(
                        self._applied_text_patch_targets.get(
                            _text_patch_target_key(target), ()
                        )
                    ),
                )
                self._log(
                    f"  EXECUTOR: WARN text_replace target found but text_match not in subtree: {text_patch.selector.match_text!r} in {node.kind} {node.label}"
                )
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=text_miss.kind,
                    message=text_miss.message,
                    op=op,
                    detail=_text_patch_detail(
                        op,
                        target,
                        text_patch,
                        replacement,
                        blocking=text_miss.blocking,
                        prior_same_target_text_patch_op_ids=tuple(
                            self._applied_text_patch_targets.get(
                                _text_patch_target_key(target), ()
                            )
                        ),
                        prior_same_target_text_patch_count=len(
                            self._applied_text_patch_targets.get(
                                _text_patch_target_key(target), ()
                            )
                        ),
                        target_container=_addr_container(target),
                        target_granularity=_addr_leaf_kind(target) or "",
                        source_shape=text_miss.source_shape,
                        target_text_preview=_replay_subtree_text_preview(node),
                        target_text_normalized_preview=_normalized_replay_subtree_text(node)[:240],
                    ),
                )
        else:
            self._log(f"  EXECUTOR: WARN text_replace target not found: {op.target}")
            if self._recover_text_patch_on_empty_descendant_parent(op, target, text_patch, replacement):
                target_key = _text_patch_target_key(target)
                if target_key:
                    self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            elif self._recover_text_patch_on_implicit_first_subparagraph_parent_text(
                op,
                target,
                text_patch,
                replacement,
            ):
                target_key = _text_patch_target_key(target)
                if target_key:
                    self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            elif uk_table_target_shape_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_table_shape_gap",
                    message="UK replay skipped text-based op: table target has no structural table node.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._empty_descendant_shape_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_empty_descendant_shape_gap",
                    message="UK replay skipped text-based op: parent target exists but has no descendant structural shape.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._target_under_repealed_prefix(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_repealed_target_gap",
                    message="UK replay skipped text-based op: target path was already repealed earlier in the chain.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._doubled_alpha_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_absent_sibling_range_gap",
                    message="UK replay skipped text-based op: target falls inside an absent doubled-alpha sibling range under the parent path.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_sibling_range_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_absent_sibling_range_gap",
                    message="UK replay skipped text-based op: target falls inside an absent sibling range under the parent path.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._annex_schedule_mismatch_gap(op):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_annex_schedule_reference_gap",
                    message="UK replay skipped text-based op: Annex reference was lowered to a missing schedule root target.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._container_text_target_gap(op):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_schedule_container_text_target_gap",
                    message="UK replay skipped text-based op: lowered target points at a missing schedule container instead of the textual descendant.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._subsection_alpha_text_target_gap(op):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_subsection_descendant_target_collapse_gap",
                    message="UK replay skipped text-based op: lowered target collapsed a numeric subsection and alphabetic descendant into one subsection label.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._malformed_target_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=self._malformed_target_gap_kind(target),
                    message="UK replay skipped text-based op: lowered target path is malformed.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_schedule_branch_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_missing_schedule_branch_gap",
                    message="UK replay skipped text-based op: schedule root branch is absent.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_parent_shape_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=self._missing_parent_shape_gap_kind(target),
                    message="UK replay skipped text-based op: immediate parent target path is structurally absent.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._schedule_paragraph_carrier_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=self._schedule_paragraph_carrier_gap_kind(target),
                    message="UK replay skipped text-based op: schedule paragraph carrier is structurally absent or wrapped.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._recover_text_patch_on_direct_section_paragraph_child_text(
                op,
                target,
                text_patch,
                replacement,
            ):
                target_key = _text_patch_target_key(target)
                if target_key:
                    self._applied_text_patch_targets.setdefault(target_key, []).append(op.op_id)
                self._record_invariant_violations(op)
                self._emit_top_section_snapshot(op)
            elif self._direct_section_paragraph_carrier_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_direct_section_paragraph_carrier_gap",
                    message=(
                        "UK replay skipped text-based op: direct section paragraph "
                        "target is not represented as an addressable carrier in source XML."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._leading_blank_subparagraph_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_absent_sibling_range_gap",
                    message="UK replay skipped text-based op: target falls inside an absent leading numeric subparagraph gap under blank schedule placeholders.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_sectionlike_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_missing_sectionlike_range_gap",
                    message="UK replay skipped text-based op: target falls inside an absent sectionlike range gap.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif target.special is FacetKind.HEADING:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_heading_facet_target_gap",
                    message=(
                        "UK replay skipped heading-facet text op: target "
                        "has no unique replay heading carrier."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_schedule_root_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_missing_schedule_range_gap",
                    message=(
                        "UK replay skipped text-based op: schedule target falls "
                        "inside an absent schedule range gap."
                    ),
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif self._missing_schedule_branch_gap(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_missing_schedule_branch_gap",
                    message="UK replay skipped text-based op: schedule root branch is absent.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            elif prior_kind := self._prior_same_target_gap_kind(target):
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=prior_kind,
                    message="UK replay skipped text-based op: target already exhibited the same structural gap earlier in the chain.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            else:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind="uk_replay_target_not_found",
                    message="UK replay skipped text-based op: target not found.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
