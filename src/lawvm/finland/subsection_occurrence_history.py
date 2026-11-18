"""Replay-owned historical section evidence for sparse replacement capture."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from lawvm.core.ir import IRNode
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland._receipt_path_norm import _resolve_canonical_receipt_path
from lawvm.finland.promotion_apply_occurrence import FiMutationBoundaryDisposition

if TYPE_CHECKING:
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourcePlanSlot,
        FinlandParentSourceProcessTerminal,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot


@dataclass(frozen=True, slots=True, eq=False)
class SparseReplacementReplayPrefix:
    """The fold's existing terminals up to the current, independently bound input."""

    current_slot: FinlandParentSourcePlanSlot
    input_snapshot: ImmutableIRStateSnapshot = field(repr=False)
    input_tree: IRNode = field(repr=False)
    input_revision: int
    terminals: tuple[FinlandParentSourceProcessTerminal, ...] = field(repr=False)

    def inserted_section_path(
        self,
        *,
        source_work_id: str,
        cited_work_id: str,
        cited_section_path: TreePath,
        live_tree: IRNode,
    ) -> TreePath | None:
        """Check one exact cited insertion and uninterrupted physical survival."""
        from lawvm.finland.apply_resolved_op import _proves_exact_full_tree_transition
        from lawvm.finland.subsection_context_account import (
            _receipt_paths_related,
            _mutation_events_touch_section,
        )

        slot = self.current_slot
        if (
            source_work_id != slot.source_work_id
            or not cited_work_id
            or len(self.terminals) != slot.order_index
            or tuple(kind for kind, _ in cited_section_path) != ("chapter", "section")
        ):
            return None
        cited = tuple(
            (index, terminal)
            for index, terminal in enumerate(self.terminals)
            if terminal.source_work_id == cited_work_id
        )
        if len(cited) != 1:
            return None
        insertion_index, insertion = cited[0]
        invocation = insertion.invocation_subject
        process = insertion.process_evidence
        original = insertion.original_process_result
        if (
            invocation is None
            or insertion.order_index != insertion_index
            or invocation.source_slot.source_work_id != cited_work_id
            or invocation.source_slot.order_index != insertion.order_index
            or invocation.source_slot.source_parent_id != slot.source_parent_id
            or invocation.parent_id != slot.source_parent_id
            or invocation.amendment_id != cited_work_id
            or invocation.input_state is not insertion.input_state
            or invocation.input_revision != insertion.input_revision
            or not invocation.source_slot.effective_date
            or not slot.effective_date
            or invocation.source_slot.effective_date > slot.effective_date
            or process is None
            or original is None
            or len(original.composition_process_evidence) != 1
            or original.composition_process_evidence[0] is not process
            or process.rollback is not None
        ):
            return None

        section_label = normalized_label_key(cited_section_path[-1][1])
        matches = tuple(
            (receipt, path)
            for receipt in insertion.write_receipts
            if receipt.action == "insert"
            for path in receipt.created_paths
            if path and path[-1][0] == "section"
            and normalized_label_key(path[-1][1]) == section_label
        )
        if len(matches) != 1:
            return None
        receipt, path = matches[0]
        if (
            len(path) != 3
            or path[0][0] != "part"
            or not path[0][1]
            or path[1:] != cited_section_path
            or receipt.bound_target_path != path
            or receipt.landed_primary_path != path
            or receipt.declared_footprint != (path,)
            or receipt.created_paths != (path,)
            or receipt.replaced_paths
            or receipt.removed_paths
            or receipt.consumed_paths
            or receipt.renumbered_paths
            or receipt.placeholder_created_paths
            or receipt.placeholder_consumed_paths
            or receipt.migration_rule_ids
            or receipt.fallback_rule_ids
        ):
            return None

        members = tuple(
            member for member in process.applied_members
            if member.write_receipt is receipt
        )
        if len(members) != 1:
            return None
        member = members[0]
        before, after = member.full_tree_before, member.full_tree_after
        audit = member.write_audit
        source = member.source_rop
        if (
            member.disposition != "APPLIED"
            or member.boundary_account.disposition is not FiMutationBoundaryDisposition.CLEAR
            or source is None
            or source.resolved_source_statute != cited_work_id
            or source.resolved_action_type != "INSERT"
            or not source.targets_whole_unit("section")
            or source.op_id != receipt.op_id
            or source.resolved_op_source is None
            or source.resolved_op_source.source_anchor != receipt.source_anchor
            or audit is None
            or not any(row is audit for row in insertion.write_audits)
            or audit.op_id != receipt.op_id
            or audit.audit_status != "clean"
            or audit.receipt_declared_paths != (path,)
            or audit.observed_changed_paths != (path,)
            or audit.undeclared_paths
            or audit.unobserved_declared_paths
            or before is None
            or after is None
            or not _proves_exact_full_tree_transition(
                before, after, target_path=path, action="INSERT"
            )
        ):
            return None
        node = _resolve_canonical_receipt_path(after, path)
        if node is None or _resolve_canonical_receipt_path(live_tree, path) is not node:
            return None

        # Receipt order, the actual returned roots and the next invocation
        # anchors are independent of the replacement candidate. Track the
        # original section object across member endpoints as well so equal
        # text at an address cannot repair a break in the occurrence.
        receipt_index = next(i for i, row in enumerate(insertion.write_receipts) if row is receipt)
        member_index = next(i for i, row in enumerate(process.applied_members) if row is member)
        for index in range(insertion_index, slot.order_index):
            terminal = self.terminals[index]
            returned = terminal.returned_state
            returned_revision = terminal.returned_revision
            original = terminal.original_process_result
            if index + 1 < slot.order_index:
                next_terminal = self.terminals[index + 1]
                next_input = next_terminal.input_state
                next_revision = next_terminal.input_revision
            else:
                next_input = self.input_snapshot
                next_revision = self.input_revision
            if (
                terminal.order_index != index
                or returned is not next_input
                or returned_revision != next_revision
                or original is None
                or original.output.revision != returned_revision
                or _resolve_canonical_receipt_path(original.output.ir, path) is not node
            ):
                return None
            terminal_receipts = terminal.write_receipts
            terminal_members = (
                terminal.process_evidence.applied_members
                if terminal.process_evidence is not None else ()
            )
            if terminal is insertion:
                terminal_receipts = terminal_receipts[receipt_index + 1:]
                terminal_members = terminal_members[member_index + 1:]
            if any(
                _receipt_paths_related(effect, path)
                for row in terminal_receipts
                for effect in row.declared_footprint
            ):
                return None
            for step in terminal_members:
                if step.disposition != "APPLIED":
                    continue
                if (
                    step.full_tree_before is None
                    or step.full_tree_after is None
                    or _resolve_canonical_receipt_path(step.full_tree_before, path) is not node
                    or _resolve_canonical_receipt_path(step.full_tree_after, path) is not node
                    or step.mutation_events is None
                    or _mutation_events_touch_section(
                        mutation_events=step.mutation_events, section_path=path,
                    )
                ):
                    return None
        return path
