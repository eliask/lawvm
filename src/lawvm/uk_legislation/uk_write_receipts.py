"""Per-op :class:`WriteReceipt` emission for the UK replay executor.

This is the UK counterpart of ``norway/grafter.py::_no_emit_one_op_receipt``
(NO) and ``sweden/grafter.py::_se_emit_one_op_receipt`` (SE) — the second step
of the AGENTS.md §2.3 receipt contract. Given the before/after full statutes
that bracket one applied :class:`LegalOperation`, it synthesizes a typed
:class:`WriteReceipt` from the *landed* body/supplement diff and the op's
declared target.

Grounding-neutrality (the §2.7 byte-stable-bench invariant): receipts are
additive evidence. The UK replay path produces them ONLY when a caller opts in
by passing a ``write_receipts_out`` collection sink to :func:`replay_uk_ops`
(mirroring the existing ``mutation_events_out`` / ``lo_ops_out`` debug streams).
With the sink absent (the default), ``apply_op`` is byte-identical to its
pre-instrumentation behaviour — no snapshot is taken, no diff is run. The
receipt is the producer-side record; the independent observed before/after diff
(``core.observed_write_audit``) is the load-bearing cross-check.

A RENUMBER op's bound→landed divergence (source label → destination label) is
the typed named migration ``uk_section_renumber_relabel`` (registered in
``tools/spec_ledger_uk_catalog.py``), mirroring SE's ``se_renumber_relabel`` and
NO's ``no_section_renumber_relabel``. Without that named rule the RENUMBER
receipt is a §1.6 unstated-migration violation strict mode must reject.
"""

from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    paths_related,
)
from lawvm.core.statute_tree_paths import (
    diff_ir_statute_paths_identity_pruned,
    resolve_ir_statute_tree_path,
    root_statute_tree_path,
    statute_forest_root_path,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.core.semantic_types import legacy_text_action_value
from lawvm.uk_legislation.canonicalize import (
    UK_SUPPLEMENTS_ROOT,
    uk_is_schedule_address,
)
from lawvm.uk_legislation.provenance_notes import _table_row_insert_selector
from lawvm.uk_legislation.table_selectors import UK_TABLE_ENTRY_ROW_INSERT_RULE_ID

#: Named migration rule id owning the bound→landed divergence on a UK RENUMBER
#: op (source label → destination label). Mirrors SE's ``se_renumber_relabel``
#: and NO's ``no_section_renumber_relabel`` (one id per family). Registered in
#: ``tools/spec_ledger_uk_catalog.py`` so the divergence audits as ``qualified``
#: (named-rule-explained), not a ``violation``.
UK_SECTION_RENUMBER_RELABEL_RULE_ID = "uk_section_renumber_relabel"

# A top-level insertion is a copy-on-write replacement of its containing
# body/supplements root. The receipt lists that observed path. This rule
# names the parent only when the path is already in the footprint; it does
# not stand in for an unlisted ancestor.
UK_INSERT_COPY_ON_WRITE_PARENT_RULE_ID = (
    "uk_write_receipt.insert_copy_on_write_parent"
)

def _uk_legal_path_to_tree_path(addr: LegalAddress) -> TreePath:
    """Project a UK address into the full-statute evidence coordinate frame.

    Prepared addresses carry ``root="supplements"``.  The legacy first-step
    schedule signal remains accepted here because direct executor callers can
    still request receipts without passing through replay preparation.
    """
    if str(addr.special or "") == "whole_act":
        return statute_forest_root_path()
    root = UK_SUPPLEMENTS_ROOT if uk_is_schedule_address(addr) else addr.root
    relative = tuple((str(kind), str(label or "")) for kind, label in addr.path)
    return root_statute_tree_path(relative, root=root)


def emit_uk_op_receipt(
    before_statute: IRStatute,
    after_statute: IRStatute,
    op: LegalOperation,
    *,
    declared_recovery_paths: TreePaths = (),
    declared_recovery_rule_ids: tuple[str, ...] = (),
) -> WriteReceipt | None:
    """Emit a :class:`WriteReceipt` for one applied UK op, or ``None`` when skipped.

    Mirrors ``norway/grafter.py::_no_emit_one_op_receipt``. The receipt
    synthesizes the §2.3 contract fields from the actual before/after IR tree
    diff (core's identity-pruned diff) and the op's declared target. When the
    diff is empty the op was filtered/skipped (the replay path recorded an
    adjudication); no receipt is emitted — the adjudication carries the witness.

    The mutation footprint is the observed changed-path tuple, placed in the
    bucket the diff touched: REPLACE/text-replace → ``replaced_paths``;
    ordinary INSERT → ``created_paths``; REPEAL/text-repeal → ``removed_paths``.
    A RENUMBER stores ``(bound, destination)`` in ``renumbered_paths`` only
    when those legs are that tuple; otherwise the observed paths are
    ``replaced_paths``. ``migration_rule_ids=(uk_section_renumber_relabel,)``
    still names the relabel. A named copy-on-write or renumber rule does not
    omit a path from the tuple. A typed table-row INSERT is the physical-write
    exception: replay copy-on-writes the containing table, so its actual
    changed table path is recorded in ``replaced_paths`` and the source-owned
    row-insert rule explains the bound provision → landed table placement.

    Pre/post structural subtree hashes are taken at the landed primary path's
    covering region via :func:`structural_subtree_hash` (the canonical recipe
    from CERTIFIED_TREE_TRANSITION_TRACE_V0.md §2.2). For REPEAL the post hash
    is ``""`` (the hash of an absent subtree).
    """
    changed = diff_ir_statute_paths_identity_pruned(before_statute, after_statute)
    if not changed:
        # Op filtered/skipped — the replay adjudication ledger carries the
        # witness instead; no receipt for a no-op apply.
        return None

    action_value = legacy_text_action_value(op)
    leaf_kind = op.target.leaf_kind() or "unknown"
    helper = f"UKReplayExecutor.apply_op::{action_value}::{leaf_kind}"
    whole_act = str(op.target.special or "") == "whole_act"
    bound_target_path: TreePath = _uk_legal_path_to_tree_path(op.target)

    created_paths: TreePaths = ()
    replaced_paths: TreePaths = ()
    removed_paths: TreePaths = ()
    renumbered_paths: tuple[tuple[TreePath, TreePath], ...] = ()
    recovery_rule_ids: tuple[str, ...] = tuple(
        dict.fromkeys(str(rule_id) for rule_id in declared_recovery_rule_ids if str(rule_id))
    )
    migration_rule_ids: tuple[str, ...] = ()

    # The table-row selector is a typed provenance carrier.  Use it only to
    # classify the already-observed landed diff; replay authority remains with
    # the selector-aware apply helper.
    table_row_insert = action_value == "insert" and _table_row_insert_selector(op) is not None

    # Landed primary path stays the bound legal address (destination for a
    # renumber). The footprint bucket is the observed diff, not that address
    # alone. A copy-on-write parent is listed because it is in ``changed``.
    if whole_act:
        # A whole-act target owns the complete forest. Keep the synthetic
        # forest root as the identity and expose concrete changed paths in the
        # receipt footprint rather than pretending this is body-only.
        landed_primary_path: TreePath | None = statute_forest_root_path()
        if action_value in {"replace", "text_replace"}:
            replaced_paths = changed
        elif action_value in {"repeal", "text_repeal"}:
            removed_paths = changed
        elif action_value == "insert":
            created_paths = changed
        else:
            replaced_paths = changed
    elif action_value in {"replace", "text_replace"}:
        landed_primary_path: TreePath | None = bound_target_path or None
        replaced_paths = changed
    elif action_value == "insert":
        if table_row_insert and changed:
            # A row insertion rebuilds the existing table node.  The section
            # or subsection is the semantic binding, while the table path is
            # the physical write and therefore the receipt's landed primary.
            landed_primary_path = changed[0]
            replaced_paths = changed
            recovery_rule_ids = (UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,)
        else:
            landed_primary_path = bound_target_path or None
            created_paths = changed
            if (
                bound_target_path
                and any(path != bound_target_path for path in changed)
                and all(paths_related(path, bound_target_path) for path in changed)
            ):
                recovery_rule_ids = tuple(
                    dict.fromkeys((*recovery_rule_ids, UK_INSERT_COPY_ON_WRITE_PARENT_RULE_ID))
                )
    elif action_value in {"repeal", "text_repeal"}:
        landed_primary_path = bound_target_path or None
        removed_paths = changed
    elif action_value == "renumber":
        destination_path = (
            _uk_legal_path_to_tree_path(op.destination) if op.destination is not None else None
        )
        landed_primary_path = destination_path or None
        if destination_path is not None:
            migration_rule_ids = (UK_SECTION_RENUMBER_RELABEL_RULE_ID,)
            semantic_renumbered_paths = ((bound_target_path, destination_path),)
            leg_footprint = tuple(
                dict.fromkeys(path for pair in semantic_renumbered_paths for path in pair)
            )
            if leg_footprint == changed:
                renumbered_paths = semantic_renumbered_paths
            else:
                replaced_paths = changed
        else:
            replaced_paths = changed
    else:
        landed_primary_path = changed[0] if changed else None
        replaced_paths = changed

    # The UK resolver may have selected a source-named leaf whose physical
    # write is owned by a transparent wrapper/CoW parent.  The replay executor
    # declares that exact path and rule at the decision site; retain it on the
    # apply-owned receipt instead of making a later consumer rediscover the
    # relation from rendered tree paths.  These are additive evidence paths,
    # not a permission to broaden the mutation boundary.
    # A recovery rule explains a path only by listing it, and only a path the
    # diff actually touched. An unobserved recovery prefix is not a footprint
    # member and is not a substitute for one.
    changed_members = set(changed)
    recovery_paths = tuple(
        path for path in dict.fromkeys(declared_recovery_paths) if path in changed_members
    )
    if recovery_paths:
        replaced_paths = tuple(dict.fromkeys((*replaced_paths, *recovery_paths)))

    # pre/post hashes at the covering region of the landed primary path.
    pre_hashes: dict[str, str] = {}
    post_hashes: dict[str, str] = {}
    if whole_act:
        # ``lawvm_root:forest`` is evidence-only and cannot resolve to one
        # IRNode. Hash every concrete changed path so both body and supplements
        # remain represented in a whole-act receipt.
        for path in changed:
            key = receipt_address_string(path)
            before_node = resolve_ir_statute_tree_path(before_statute, path)
            after_node = resolve_ir_statute_tree_path(after_statute, path)
            pre_hashes[key] = (
                structural_subtree_hash(before_node) if before_node is not None else ""
            )
            post_hashes[key] = (
                structural_subtree_hash(after_node) if after_node is not None else ""
            )
    elif landed_primary_path:
        key = receipt_address_string(landed_primary_path)
        before_node = resolve_ir_statute_tree_path(before_statute, landed_primary_path)
        after_node = resolve_ir_statute_tree_path(after_statute, landed_primary_path)
        pre_hashes[key] = structural_subtree_hash(before_node) if before_node is not None else ""
        post_hashes[key] = structural_subtree_hash(after_node) if after_node is not None else ""

    return WriteReceipt(
        op_id=op.op_id or "",
        helper=helper,
        action=action_value,
        bound_target_path=bound_target_path,
        landed_primary_path=landed_primary_path,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
        removed_paths=removed_paths,
        renumbered_paths=renumbered_paths,
        recovery_rule_ids=recovery_rule_ids,
        migration_rule_ids=migration_rule_ids,
        pre_hashes=pre_hashes,
        post_hashes=post_hashes,
        # The receipt is emitted at the actual write boundary.  Carry the
        # parser-owned byte anchor through that boundary instead of forcing a
        # later consumer to re-join a receipt to the producer operation.  The
        # anchor remains evidence only; replay has already selected and
        # applied the typed operation before this record is constructed.
        source_anchor=(op.source.source_anchor if op.source is not None else None),
    )
