"""Proof gate for one FI sparse-omission subsection recovery."""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import normalized_label_key
from lawvm.core.write_receipt import DivergenceKind, receipt_address_string
from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
from lawvm.finland.apply_subsection_ops import parse_sparse_omission_source_row
from lawvm.finland.helpers import _is_omission_ir
from lawvm.finland.ops import ResolvedOp


_SPARSE_MERGE_RULE = (
    RecoveryKind.SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE
)
_SPARSE_SLOT_CONTEXT_ATTR = "original_sparse_subsection_label"
# These attrs are source-ingest witnesses, not semantic projection markers.
# The same allowlist is owned by the timeline export firewall in
# ``replay_history_emission``.  Sparse omission recovery runs in this smaller
# validator to prove the exact before/after subtree, so it keeps a local copy
# rather than reaching back across the module boundary.  An unchanged
# positional witness must not withhold an otherwise exact timeline row;
# semantic markers (for example repeal placeholders) remain rejectable.
_NON_SEMANTIC_SOURCE_WITNESS_ATTRS = frozenset(
    {
        "lawvm_source_inline_tags",
        "lawvm_source_positional_label",
    }
)


@dataclass(frozen=True, slots=True)
class _SparseSourceAccount:
    rows: tuple[IRNode, ...]
    row_numbers: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _LiveRowAccount:
    rows: tuple[IRNode, ...]
    first_index: int
    last_index: int


def sparse_omission_item_merge_projection_failure_reason(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: TreePath,
) -> str | None:
    """Prove that the landed subsection is exactly the source-row merge.

    This validator consumes only the resolved operation, producer receipt,
    observed-write audit, exact before/after state, and the source-bound
    ``muutos_ir``. It does not call the mutation generator and does not inspect
    raw clauses, materialized output, or an oracle.
    """

    if not rop.is_replace_action:
        return "exact_sparse_omission_item_merge_action_not_replace"
    address = rop.resolved_target_address
    if (
        not target_path
        or target_path[-1][0] != "subsection"
        or address is None
        or address.special is not None
        or tuple(address.path) != target_path
        or address.path[-1][0] != "subsection"
    ):
        return "exact_sparse_omission_item_merge_target_not_exact_subsection"
    if evidence.disposition != "APPLIED":
        return "exact_sparse_omission_item_merge_apply_not_applied"

    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if receipt is None or audit is None:
        return "exact_sparse_omission_item_merge_write_proof_missing"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
    ):
        return "exact_sparse_omission_item_merge_write_identity_mismatch"
    if receipt.action != "replace":
        return "exact_sparse_omission_item_merge_receipt_action_mismatch"
    if receipt.recovery_rule_ids != (_SPARSE_MERGE_RULE.value,):
        return "exact_sparse_omission_item_merge_rule_not_sole"
    if (
        receipt.bound_target_path != target_path
        or receipt.landed_primary_path != target_path
    ):
        return "exact_sparse_omission_item_merge_target_receipt_mismatch"
    if receipt.replaced_paths != (target_path,):
        return "exact_sparse_omission_item_merge_replace_account_invalid"
    if (
        receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
    ):
        return "exact_sparse_omission_item_merge_other_write_lane_present"
    if receipt.divergence_kind is not DivergenceKind.EXACT_MATCH:
        return "exact_sparse_omission_item_merge_divergence_not_exact"

    target_state = evidence.exact_target_state
    if (
        target_state is None
        or target_state.path != target_path
        or evidence.path_states != (target_state,)
        or target_state.before_node is None
        or target_state.after_node is None
    ):
        return "exact_sparse_omission_item_merge_before_after_incomplete"
    before = target_state.before_node
    after = target_state.after_node
    target_label = normalized_label_key(target_path[-1][1])
    if (
        before.kind is not IRNodeKind.SUBSECTION
        or after.kind is not IRNodeKind.SUBSECTION
        or normalized_label_key(before.label) != target_label
        or normalized_label_key(after.label) != target_label
    ):
        return "exact_sparse_omission_item_merge_state_not_target_subsection"
    if before == after:
        return "exact_sparse_omission_item_merge_transition_is_noop"
    if _has_semantic_projection_attrs(after):
        return "exact_sparse_omission_item_merge_semantic_attrs_unproved"

    target_key = receipt_address_string(target_path)
    if (
        set(receipt.pre_hashes) != {target_key}
        or set(receipt.post_hashes) != {target_key}
    ):
        return "exact_sparse_omission_item_merge_hash_account_not_exact"
    if receipt.pre_hashes[target_key] != structural_subtree_hash(before):
        return "exact_sparse_omission_item_merge_pre_hash_mismatch"
    after_hash = structural_subtree_hash(after)
    if receipt.post_hashes[target_key] != after_hash:
        return "exact_sparse_omission_item_merge_post_hash_mismatch"

    if (
        audit.audit_status != "clean"
        or audit.observed_changed_paths != (target_path,)
        or audit.receipt_declared_paths != (target_path,)
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
    ):
        return "exact_sparse_omission_item_merge_audit_not_exact"

    source_ir = rop.muutos_ir
    if source_ir is None:
        return "exact_sparse_omission_item_merge_source_ir_missing"
    if source_ir.kind is not IRNodeKind.SECTION:
        return "exact_sparse_omission_item_merge_source_not_section"
    section_labels = tuple(
        label for kind, label in target_path if kind == "section"
    )
    if (
        len(section_labels) != 1
        or normalized_label_key(source_ir.label)
        != normalized_label_key(section_labels[0])
    ):
        return "exact_sparse_omission_item_merge_source_section_mismatch"
    if source_ir.text or source_ir.attrs:
        return "exact_sparse_omission_item_merge_source_container_unaccounted"

    source_account, source_reason = _account_sparse_source_children(source_ir)
    if source_reason is not None:
        return source_reason
    if source_account is None:
        raise RuntimeError("FI_SPARSE_SOURCE_ACCOUNT_VALIDATION_LOST")

    live_account, live_reason = _account_live_rows(before)
    if live_reason is not None:
        return live_reason
    if live_account is None:
        raise RuntimeError("FI_SPARSE_LIVE_ACCOUNT_VALIDATION_LOST")

    live_numbers = tuple(
        int(normalized_label_key(row.label)) for row in live_account.rows
    )
    live_by_number = dict(zip(live_numbers, live_account.rows, strict=True))
    source_by_number = dict(
        zip(source_account.row_numbers, source_account.rows, strict=True)
    )
    extension_numbers = tuple(
        number
        for number in source_account.row_numbers
        if number not in live_by_number
    )
    if extension_numbers:
        max_live = live_numbers[-1]
        expected_extension = tuple(
            range(max_live + 1, max_live + 1 + len(extension_numbers))
        )
        if extension_numbers != expected_extension:
            return "exact_sparse_omission_item_merge_append_not_contiguous_suffix"

    merged_numbers = sorted(set(live_numbers).union(source_account.row_numbers))
    merged_rows = tuple(
        (
            source_by_number[number]
            if number in source_by_number
            else live_by_number[number]
        )
        for number in merged_numbers
    )
    expected_after = IRNode(
        kind=before.kind,
        label=before.label,
        text=before.text,
        attrs=before.attrs,
        children=(
            *before.children[: live_account.first_index],
            *merged_rows,
            *before.children[live_account.last_index + 1 :],
        ),
    )
    if after != expected_after:
        return "exact_sparse_omission_item_merge_landed_ir_mismatch"
    if structural_subtree_hash(expected_after) != after_hash:
        return "exact_sparse_omission_item_merge_landed_hash_mismatch"
    return None


def _has_semantic_projection_attrs(node: IRNode) -> bool:
    if any(
        str(key).startswith("lawvm_")
        and str(key) not in _NON_SEMANTIC_SOURCE_WITNESS_ATTRS
        for key in node.attrs
    ):
        return True
    if (
        node.kind is IRNodeKind.HCONTAINER
        and node.attrs.get("name") is not None
    ):
        return True
    return any(_has_semantic_projection_attrs(child) for child in node.children)


def _account_sparse_source_children(
    source_ir: IRNode,
) -> tuple[_SparseSourceAccount | None, str | None]:
    rows: list[IRNode] = []
    semantic_kinds: list[str] = []
    context_kinds: set[IRNodeKind] = set()
    saw_semantic_child = False

    for child in source_ir.children:
        if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}:
            if saw_semantic_child:
                return (
                    None,
                    "exact_sparse_omission_item_merge_context_not_leading",
                )
            if child.children:
                return (
                    None,
                    "exact_sparse_omission_item_merge_context_descendant_unaccounted",
                )
            if child.kind in context_kinds:
                return (
                    None,
                    "exact_sparse_omission_item_merge_context_duplicated",
                )
            context_kinds.add(child.kind)
            continue

        saw_semantic_child = True
        if _is_omission_ir(child):
            if child.text.strip() or child.children:
                return (
                    None,
                    "exact_sparse_omission_item_merge_omission_not_empty",
                )
            semantic_kinds.append("omission")
            continue
        if child.kind is not IRNodeKind.SUBSECTION:
            return (
                None,
                "exact_sparse_omission_item_merge_source_child_unaccounted",
            )
        if child.text:
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_text_unaccounted",
            )
        unexpected_attrs = (
            set(child.attrs)
            - {_SPARSE_SLOT_CONTEXT_ATTR}
            - _NON_SEMANTIC_SOURCE_WITNESS_ATTRS
        )
        if unexpected_attrs:
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_attrs_unaccounted",
            )
        if len(child.children) != 1 or child.children[0].kind not in {
            IRNodeKind.CONTENT,
            IRNodeKind.INTRO,
            IRNodeKind.PARAGRAPH,
        }:
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_children_unaccounted",
            )
        if (
            child.children[0].kind
            in {IRNodeKind.CONTENT, IRNodeKind.INTRO}
            and child.children[0].children
        ):
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_descendant_unaccounted",
            )
        row = parse_sparse_omission_source_row(child)
        if row is None:
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_unparsed",
            )
        if (
            child.children[0].kind is IRNodeKind.PARAGRAPH
            and row != child.children[0]
        ):
            return (
                None,
                "exact_sparse_omission_item_merge_source_row_projection_mismatch",
            )
        rows.append(row)
        semantic_kinds.append("source_row")

    if (
        not rows
        or not semantic_kinds
        or semantic_kinds[0] != "omission"
        or semantic_kinds[-1] != "omission"
    ):
        return (
            None,
            "exact_sparse_omission_item_merge_source_not_omission_bracketed",
        )
    labels = tuple(normalized_label_key(row.label) for row in rows)
    if any(not label.isdigit() for label in labels):
        return (
            None,
            "exact_sparse_omission_item_merge_source_row_label_not_numeric",
        )
    row_numbers = tuple(int(label) for label in labels)
    if (
        row_numbers != tuple(sorted(row_numbers))
        or len(set(row_numbers)) != len(row_numbers)
    ):
        return (
            None,
            "exact_sparse_omission_item_merge_source_row_order_invalid",
        )
    if row_numbers == tuple(range(1, len(row_numbers) + 1)):
        return (
            None,
            "exact_sparse_omission_item_merge_source_rows_not_sparse",
        )
    return _SparseSourceAccount(rows=tuple(rows), row_numbers=row_numbers), None


def _account_live_rows(
    before: IRNode,
) -> tuple[_LiveRowAccount | None, str | None]:
    row_positions = tuple(
        index
        for index, child in enumerate(before.children)
        if child.kind is IRNodeKind.PARAGRAPH and child.label
    )
    if len(row_positions) < 3:
        return (
            None,
            "exact_sparse_omission_item_merge_live_rows_insufficient",
        )
    first_row = row_positions[0]
    last_row = row_positions[-1]
    live_rows = before.children[first_row : last_row + 1]
    if any(
        child.kind is not IRNodeKind.PARAGRAPH or not child.label
        for child in live_rows
    ):
        return (
            None,
            "exact_sparse_omission_item_merge_live_row_span_unaccounted",
        )
    labels = tuple(normalized_label_key(row.label) for row in live_rows)
    if any(not label.isdigit() for label in labels):
        return (
            None,
            "exact_sparse_omission_item_merge_live_row_label_not_numeric",
        )
    numbers = tuple(int(label) for label in labels)
    if (
        numbers != tuple(sorted(numbers))
        or len(set(numbers)) != len(numbers)
    ):
        return (
            None,
            "exact_sparse_omission_item_merge_live_row_order_invalid",
        )
    return (
        _LiveRowAccount(
            rows=tuple(live_rows),
            first_index=first_row,
            last_index=last_row,
        ),
        None,
    )
