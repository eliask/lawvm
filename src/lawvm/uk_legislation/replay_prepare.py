"""UK replay preparation orchestration."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any
from collections.abc import Sequence

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePathStep
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.semantic_types import legacy_text_action_value
from lawvm.uk_legislation.replay_prepare_filters import (
    _is_unsafe_schedule_entry_repeal_op,
    _is_untyped_whole_container_structural_op,
)
from lawvm.uk_legislation.replay_prepare_ordering import (
    _classify_same_source_text_patch_overlaps,
    _classify_text_patch_preimage_chains,
    _collect_renumber_before_insert_edges,
    _find_before_edge_cycles,
    _order_op_indices_by_before_edges,
)
from lawvm.uk_legislation.replay_target_lookup import (
    append_uk_replay_malformed_target_address_adjudication,
    _uk_target_address_shape_error,
)
from lawvm.uk_legislation.replay_records import (
    UKReplayPrepareResult,
    append_same_source_text_patch_overlap_blocked_adjudication,
    append_same_source_text_patch_overlap_disjoint_adjudication,
    append_ordering_cycle_blocked_adjudication,
    append_schedule_entry_repeal_granularity_blocked_adjudication,
    append_text_patch_preimage_chain_blocked_adjudication,
    append_unsupported_whole_act_prepare_filter_adjudication,
    append_untyped_whole_container_structural_blocked_adjudication,
)
from lawvm.uk_legislation.whole_act_text_patch import (
    UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID,
)


_UK_ADDRESS_ALIAS_PROVENANCE_TAG = "uk_address_alias:point_to_item"


@dataclass(frozen=True, slots=True)
class _PreparedInputOperation:
    """One normalized operation plus its original input position."""

    input_index: int
    operation: LegalOperation


def _canonicalize_uk_address_aliases(address: LegalAddress | None) -> LegalAddress | None:
    """Canonicalize UK-local address aliases before crossing replay/core boundaries."""
    if address is None:
        return None
    changed = False
    path: list[TreePathStep] = []
    for kind, label in address.path:
        if kind == "point":
            path.append(("item", label))
            changed = True
        else:
            path.append((kind, label))
    if not changed:
        return address
    return LegalAddress(
        path=tuple(path),
        special=address.special,
        ordinals=address.ordinals,
        root=address.root,
    )


def _canonicalize_uk_operation_address_aliases(op: LegalOperation) -> LegalOperation:
    target = _canonicalize_uk_address_aliases(op.target)
    anchor = _canonicalize_uk_address_aliases(op.anchor)
    destination = _canonicalize_uk_address_aliases(op.destination)
    move_destination = _canonicalize_uk_address_aliases(op.move_destination)
    if (
        target is op.target
        and anchor is op.anchor
        and destination is op.destination
        and move_destination is op.move_destination
    ):
        return op

    provenance_tags = op.provenance_tags
    if _UK_ADDRESS_ALIAS_PROVENANCE_TAG not in provenance_tags:
        provenance_tags = (*provenance_tags, _UK_ADDRESS_ALIAS_PROVENANCE_TAG)

    return replace(
        op,
        target=target if target is not None else op.target,
        anchor=anchor,
        destination=destination,
        move_destination=move_destination,
        provenance_tags=provenance_tags,
    )


def prepare_replay_uk_ops(
    ops: Sequence[LegalOperation],
    *,
    base_executor: Any | None = None,
    verbose: bool = False,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> UKReplayPrepareResult:
    """Normalize replay ops so every UK replay entry point applies the same semantics."""
    prepared_input: list[_PreparedInputOperation] = []
    rejected_ops: list[LegalOperation] = []
    rejected_adjudications: list[CompileAdjudication] = []
    rejected_input_indices: list[int] = []
    for input_index, op in enumerate(ops):
        malformed_target = _uk_target_address_shape_error(op.target)
        if malformed_target is not None:
            rejected_ops.append(op)
            rejected_input_indices.append(input_index)
            rejected_adjudications.append(
                append_uk_replay_malformed_target_address_adjudication(
                    adjudications_out,
                    op=op,
                    error=malformed_target,
                )
            )
            continue
        prepared_input.append(
            _PreparedInputOperation(
                input_index=input_index,
                operation=_canonicalize_uk_operation_address_aliases(op),
            )
        )
    prepared_input_ops = tuple(entry.operation for entry in prepared_input)
    preimage_chain_ambiguities = _classify_text_patch_preimage_chains(
        prepared_input_ops
    )
    blocked_preimage_indices = {
        index: ambiguity
        for ambiguity in preimage_chain_ambiguities
        for index in ambiguity.operation_indices
    }
    overlap_classification = _classify_same_source_text_patch_overlaps(
        prepared_input_ops,
        base_executor=base_executor,
    )
    preimage_chain_ambiguities = _classify_text_patch_preimage_chains(
        prepared_input_ops
    )
    blocked_preimage_indices = {
        index: ambiguity
        for ambiguity in preimage_chain_ambiguities
        for index in ambiguity.operation_indices
    }

    filtered_entries: list[_PreparedInputOperation] = []
    for prepared_position, entry in enumerate(prepared_input):
        op = entry.operation
        preimage_ambiguity = blocked_preimage_indices.get(prepared_position)
        if preimage_ambiguity is not None:
            chain_entries = tuple(
                prepared_input[index]
                for index in preimage_ambiguity.operation_indices
            )
            rejected_adjudications.append(
                append_text_patch_preimage_chain_blocked_adjudication(
                    adjudications_out,
                    op=op,
                    chain_operation_ids=tuple(
                        chain_entry.operation.op_id for chain_entry in chain_entries
                    ),
                    chain_input_indices=tuple(
                        chain_entry.input_index for chain_entry in chain_entries
                    ),
                    reason_code=preimage_ambiguity.reason_code,
                )
            )
            rejected_ops.append(op)
            rejected_input_indices.append(entry.input_index)
            continue
        if _is_unsafe_schedule_entry_repeal_op(op):
            if verbose:
                print("  replay_uk_ops: skipping unsafe schedule-entry repeal widened to schedule")
            rejected_ops.append(op)
            rejected_input_indices.append(entry.input_index)
            rejected_adjudications.append(
                append_schedule_entry_repeal_granularity_blocked_adjudication(
                    adjudications_out,
                    op=op,
                )
            )
            continue
        if _is_untyped_whole_container_structural_op(op):
            if verbose:
                print(
                    "  replay_uk_ops: skipping untyped whole-Part/Chapter "
                    "repeal/replace (empty uk_effect_type) that would clobber children"
                )
            rejected_ops.append(op)
            rejected_input_indices.append(entry.input_index)
            rejected_adjudications.append(
                append_untyped_whole_container_structural_blocked_adjudication(
                    adjudications_out,
                    op=op,
                )
            )
            continue
        if op.op_id in overlap_classification.disjoint_overlap_op_ids:
            append_same_source_text_patch_overlap_disjoint_adjudication(
                adjudications_out,
                op=op,
                ordered_before_op_ids=tuple(
                    sorted(overlap_classification.disjoint_before_edges.get(op.op_id, ()))
                ),
            )
        if op.op_id in overlap_classification.overlapping_op_ids:
            if verbose:
                print("  replay_uk_ops: skipping overlapping same-source ordinal text patch")
            rejected_ops.append(op)
            rejected_input_indices.append(entry.input_index)
            rejected_adjudications.append(
                append_same_source_text_patch_overlap_blocked_adjudication(
                    adjudications_out,
                    op=op,
                )
            )
            continue
        if str(op.target.special or "") == "whole_act":
            if legacy_text_action_value(op) == "repeal":
                filtered_entries.append(entry)
                continue
            if (
                legacy_text_action_value(op) == "text_replace"
                and op.witness_rule_id
                == UK_SIMPLE_WHOLE_ACT_ALL_OCCURRENCES_SUBSTITUTION_RULE_ID
            ):
                filtered_entries.append(entry)
                continue
            if verbose:
                print("  replay_uk_ops: skipping unsupported whole_act op")
            rejected_ops.append(op)
            rejected_input_indices.append(entry.input_index)
            rejected_adjudications.append(
                append_unsupported_whole_act_prepare_filter_adjudication(
                    adjudications_out,
                    op=op,
                )
            )
            continue
        filtered_entries.append(entry)
    # A unique exact preimage chain is a typed dependency, not a preference.
    # Reuse the canonical lowering-order helper after the blocking groups have
    # been removed, then carry each operation's original input position with it.
    from lawvm.uk_legislation.ordering import _order_uk_text_patch_preimage_chains

    ordered_operations = _order_uk_text_patch_preimage_chains(
        tuple(entry.operation for entry in filtered_entries)
    )
    remaining_entries = list(filtered_entries)
    ordered_entries_by_chain: list[_PreparedInputOperation] = []
    for operation in ordered_operations:
        match_index = next(
            index
            for index, entry in enumerate(remaining_entries)
            if entry.operation is operation
        )
        ordered_entries_by_chain.append(remaining_entries.pop(match_index))
    filtered_entries = ordered_entries_by_chain
    filtered_ops = tuple(entry.operation for entry in filtered_entries)
    before_edges = {
        **overlap_classification.disjoint_before_edges,
        **_collect_renumber_before_insert_edges(filtered_ops),
    }
    cycles = _find_before_edge_cycles(filtered_ops, before_edges)
    cycle_operation_ids = tuple(
        sorted({operation_id for cycle in cycles for operation_id in cycle.operation_ids})
    )
    if cycle_operation_ids:
        cycle_id_set = set(cycle_operation_ids)
        cycle_witness = tuple(cycle_operation_ids)
        retained_entries: list[_PreparedInputOperation] = []
        for entry in filtered_entries:
            if entry.operation.op_id not in cycle_id_set:
                retained_entries.append(entry)
                continue
            rejected_ops.append(entry.operation)
            rejected_input_indices.append(entry.input_index)
            rejected_adjudications.append(
                append_ordering_cycle_blocked_adjudication(
                    adjudications_out,
                    op=entry.operation,
                    cycle_operation_ids=cycle_witness,
                )
            )
        filtered_entries = retained_entries
        filtered_ops = tuple(entry.operation for entry in filtered_entries)
        before_edges = {
            before_id: {
                after_id
                for after_id in after_ids
                if before_id not in cycle_id_set and after_id not in cycle_id_set
            }
            for before_id, after_ids in before_edges.items()
            if before_id not in cycle_id_set
        }
    ordered_indices = _order_op_indices_by_before_edges(filtered_ops, before_edges)
    ordered_entries = tuple(filtered_entries[index] for index in ordered_indices)
    ordered_ops = tuple(entry.operation for entry in ordered_entries)
    return UKReplayPrepareResult(
        accepted_ops=ordered_ops,
        rejected_ops=tuple(rejected_ops),
        rejected_adjudications=tuple(rejected_adjudications),
        accepted_input_indices=tuple(entry.input_index for entry in ordered_entries),
        rejected_input_indices=tuple(rejected_input_indices),
    )
