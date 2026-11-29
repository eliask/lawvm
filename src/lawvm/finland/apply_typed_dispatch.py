"""Typed dispatch layer for Finland apply.

This module owns the CanonicalIntent-driven section/container dispatch and the
typed action routing helpers. Lane selection lives in
:mod:`lawvm.finland.apply_intent_facade`; ``apply.py`` keeps the public
``apply_op`` compatibility entrypoint.
"""

import logging
import re
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING, cast

from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.recovery_kind import RecoveryKind, coerce_recovery_kind
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import (
    diff_ir_paths_identity_pruned,
    path_has_prefix,
    path_is_strict_prefix,
)
from lawvm.core.observed_write_audit import ObservedWriteAudit, build_observed_write_audit
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.resolver_binding import binding_id_for
from lawvm.core.totalization import FailureClass, NoopIdempotent
from lawvm.core import tree_ops as _tops
from lawvm.core.tree_ops import Path, default_label_sort_key, normalized_label_key
from lawvm.finland.ops import (
    FailedOp,
    ReplayProfile,
    ResolvedOp,
    SectionPathResolutionReason,
    _assert_intent_compat,
)
from lawvm.finland.payload_normalize import has_whole_subsection_completeness_mismatch
from lawvm.finland.standalone_targets import StandaloneSectionTargetsInput
from lawvm.finland.totalization_table import FI_TOTALIZATION_TABLE
from lawvm.finland.apply_policy import (
    FiSectionResolutionPreparation,
    FiSectionResolverAttempt,
    FiSectionResolverAttemptRecorder,
    _check_occupancy_policy,
    _resolve_section_path_with_fallbacks,
    section_resolver_binding,
    same_wave_migration_follow_is_allowed,
)
from lawvm.finland.scoped_section_resolver import (
    section_paths_for_label,
    unique_root_or_only_section_path,
    unique_same_part_different_chapter_section_path,
)
from lawvm.finland.apply_structure_ops import (
    _structure_apply_view_for_op,
    _apply_container_op,
    _apply_whole_section_op,
    _apply_materialization,
)
from lawvm.finland.apply_subsection_dispatch import (
    _apply_deterministic_subsection_op,
    classify_subsection_dispatch_failure,
    _normalize_subsection_dispatch_inputs,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.apply_events import (
    ApplyMutationEvent,
    DeclaredMutationAllowance,
    FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID,
    RenumberedTreePaths,
    TreePath,
    TreePaths,
    _emit_apply_mutation_event_for_rop,
    _emit_apply_mutation_event_from_receipt,
    _path_to_tuple,
    _resolved_target_path_for_rop_event,
    _target_address_path_for_rop_event,
    landed_section_event_path,
)
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
    _qualify_canonical_receipt_storage_path,
    _reconcile_path_step_kind,
)
from lawvm.substrate.canonical_json import nfc

# ---------------------------------------------------------------------------
# §1.8 (replay conservation) APPLY.OP_SKIPPED_WITNESSED emission helper
# ---------------------------------------------------------------------------
# An applyResolvedOp path that emits ``outcome="skipped"`` to its
# mutation_events_out ledger without a typed Finding OR FailedOp consumes the
# op silently — the audit mutation_event carries the failure_reason but the
# apply disposition stays APPLIED. This helper is called at each of the 13
# ``outcome="skipped"`` sites in apply_typed_dispatch.py so the findings ledger
# ALSO carries a non-blocking observation with rule_id=reason_code naming the
# specific skip site (source_not_found, destination_exists,
# container_op_returned_none, source_address_empty, source_resolved_none,
# destination_parent_not_found, source_container_missing,
# resolver_binding_contract_error, unhandled_insert_target /
# unhandled_repeal_target / unhandled_replace_target,
# idempotent_repeal_parent_section_absent, ...). Non-blocking so quirks mode
# continues; the existing FailedOp path for typed-target skips is preserved.
_APPLY_OP_SKIPPED_WITNESSED_KIND = "APPLY.OP_SKIPPED_WITNESSED"

# A section attempt carries two typed views of the same lookup: the resolver's
# ladder result and the binding that the apply contract is allowed to consume.
# They must agree before a write is even considered. Keep the diagnostic
# stable so a production-path falsifier can distinguish this stale-envelope
# failure from an ordinary unresolved target.
FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE = (
    "FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH"
)


class WholeSubsectionCompletenessMismatch(ValueError):
    """A complete claim does not bind the operation offered for apply."""


def _emit_apply_op_skipped_witness(
    findings_out: list[Finding] | None,
    *,
    rop: ResolvedOp,
    reason_code: str,
    failure_reason: str,
    clause_text: str = "",
) -> None:
    """Witness one ``outcome="skipped"`` applyResolvedOp path (§1.8).

    Append a :class:`Finding` with kind ``APPLY.OP_SKIPPED_WITNESSED`` carrying
    ``rule_id`` = ``reason_code`` (distinguishes the 13 known skip sites),
    ``failure_reason`` prose, ``op_id``, ``clause_text``, and the rop's
    source_statute. Non-blocking so quirks mode continues (audit total). The
    caller may always pass ``findings_out=None`` (no sink wired); in that case
    the witness is silently not emitted, mirroring how other optional
    findings_out sinks behave when not plumbed at the call site.
    """
    if findings_out is None:
        return
    findings_out.append(
        Finding(
            kind=_APPLY_OP_SKIPPED_WITNESSED_KIND,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=rop.resolved_source_statute or "",
            detail={
                "message": (
                    f"applyResolvedOp outcome='skipped' at reason_code="
                    f"{reason_code!r}. The mutation-events-out ledger carries "
                    f"the skip (failure_reason={failure_reason!r}); this "
                    f"finding is the §1.8 witness so the findings-ledger audit "
                    f"is total — the disposition tracking applies but the op "
                    f"did not produce a write."
                ),
                "rule_id": reason_code,
                "reason_code": reason_code,
                "failure_reason": failure_reason,
                "op_id": rop.op_id or "",
                "clause_text": (clause_text or failure_reason)[:400],
            },
        )
    )
from lawvm.finland.apply_ir_ops import (
    _rebuild_section_with_subsections_ir,
    _rebuild_subsection_with_items_ir,
    _relabel_chapter_ir,
    _relabel_item_ir,
    _relabel_paragraph_ir,
    _relabel_section_ir,
    _relabel_subsection_ir,
)
from lawvm.finland.apply_payload_ops import _find_amend_paragraph
from lawvm.finland.apply_runtime_support import (
    _find_insert_parent_path,
    exact_expired_subsection_proof_matches_live_destination,
)
from lawvm.finland.migration_ledger import MigrationLedger, migration_lower_bound_for_op
from lawvm.finland.relabel_identity import (
    FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID,
    AtomicSubsectionRelabelAuthorization,
    bound_renumber_destination_payload,
)
from lawvm.finland.replay_notices import replay_print
from lawvm.finland.source_pathology import (
    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    build_renumber_destination_payload_source_absent_pathology,
)

if TYPE_CHECKING:  # pragma: no cover
    from lawvm.core.canonical_intent import CanonicalIntent, Insert, Repeal, Relabel, Replace
    from lawvm.core.canonical_intent import Move
    from lawvm.finland.statute import ReplayState, StatuteContext

logger = logging.getLogger(__name__)


_MOVE_SKIP_REASON_CODES = {
    "source_address_empty": "source_address_empty",
    "source_not_found": "source_not_found",
    "source_resolved_none": "source_resolved_none",
    "destination_parent_not_found": "destination_parent_not_found",
    "destination_exists": "destination_exists",
}

_SECTION_RELABEL_MIGRATION_RULE_ID = "section_relabel_renumber"
_SUBSECTION_RELABEL_MIGRATION_RULE_ID = "subsection_relabel_renumber"
_ITEM_RELABEL_MIGRATION_RULE_ID = "item_relabel_renumber"
_CHAPTER_RELABEL_MIGRATION_RULE_ID = "chapter_relabel_renumber"
_PART_RELABEL_MIGRATION_RULE_ID = "part_relabel_renumber"
_RENUMBER_DESTINATION_PAYLOAD_STRICT_REJECT_REASON_CODE = (
    "renumber_destination_payload_absent_source_strict_rejected"
)
_MOVE_REPARENT_MIGRATION_RULE_ID = "move_reparent"
_INTRO_LIST_MOMENT_SHAPE_RULE_ID = RecoveryKind.INTRO_LIST_MOMENT_SHAPE
_MISSING_EXACT_SUBSECTION_LABEL_RULE_ID = RecoveryKind.MISSING_EXACT_SUBSECTION_LABEL
_SPARSE_ALAKOHTA_INSERT_MERGE_RULE_ID = RecoveryKind.SPARSE_ALAKOHTA_INSERT_MERGE
_SPARSE_ALAKOHTA_REPLACE_MERGE_RULE_ID = RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE
_SPARSE_ITEM_TAIL_SUBSECTION_PRUNE_RULE_ID = RecoveryKind.SPARSE_ITEM_TAIL_SUBSECTION_PRUNE
_SUBSECTION_REPLACE_SPARSE_GAP_INSERT_RULE_ID = RecoveryKind.SUBSECTION_REPLACE_SPARSE_GAP_INSERT
_SECTION_REPLACE_CONSUME_UNSCOPED_ROOT_DUPLICATE_RULE_ID = (
    RecoveryKind.SECTION_REPLACE_CONSUME_UNSCOPED_ROOT_DUPLICATE
)
_SUBSECTION_DISPATCH_LANDED_RECOVERY_RULE_IDS: tuple[RecoveryKind, ...] = (
    _INTRO_LIST_MOMENT_SHAPE_RULE_ID,
    _MISSING_EXACT_SUBSECTION_LABEL_RULE_ID,
    _SPARSE_ALAKOHTA_REPLACE_MERGE_RULE_ID,
    _SPARSE_ALAKOHTA_INSERT_MERGE_RULE_ID,
    _SPARSE_ITEM_TAIL_SUBSECTION_PRUNE_RULE_ID,
    _SUBSECTION_REPLACE_SPARSE_GAP_INSERT_RULE_ID,
)


def _address_leaf_kind(address) -> str:
    return address.leaf_kind() if address is not None else ""


def _is_container_facet_replace(intent: "Replace") -> bool:
    from lawvm.core.canonical_intent import FacetTarget

    return isinstance(intent.target, FacetTarget) and intent.target.facet in {FacetKind.HEADING, FacetKind.INTRO} and (
        _address_leaf_kind(intent.target.host) in {"chapter", "part"}
    )


def _relabel_source_unit_kind(intent: "Relabel") -> str:
    return _address_leaf_kind(intent.source.address)


def _move_relabeled_sibling_to_insert_sorted_index(
    siblings: list[IRNode],
    moved: IRNode,
) -> list[IRNode]:
    """Place ``moved`` where ``insert_sorted`` would, without sorting the rest.

    ``default_label_sort_key`` chooses the insertion slot only. Every other
    sibling stays in its previous order. This is not a legal-order sort.
    """

    retained = [child for child in siblings if child is not moved]
    target_key = default_label_sort_key(moved.label)
    insert_at = len(retained)
    for index, child in enumerate(retained):
        if child.kind is not moved.kind:
            continue
        if default_label_sort_key(child.label) > target_key:
            insert_at = index
            break
    retained.insert(insert_at, moved)
    return retained


def _resolved_container_relabel_prefixes(
    state: "ReplayState",
    *,
    kind: str,
    target_norm: str,
    candidates: tuple[Path | None, ...],
) -> tuple[Path, ...]:
    """Return each resolvable same-label container prefix, in candidate order.

    This is a census, not a first-match selector. Callers fail when more than
    one prefix resolves.
    """

    seen: dict[Path, None] = {}
    target_key = normalized_label_key(target_norm)
    for candidate in candidates:
        if not candidate:
            continue
        prefix: Path = ()
        for step_kind, step_label in candidate:
            prefix = prefix + ((step_kind, step_label),)
            if step_kind != kind:
                continue
            if normalized_label_key(step_label) != target_key:
                continue
            if _tops.resolve(state.ir, prefix) is None:
                continue
            seen.setdefault(prefix, None)
    return tuple(seen)


def _required_tree_path(path: Path) -> TreePath:
    tree_path = _path_to_tuple(path)
    if tree_path is None:
        raise ValueError("non-empty apply path unexpectedly converted to None")
    return tree_path


def _build_relabel_write_receipt(
    *,
    rop: ResolvedOp,
    src_path: Path,
    landed_path: Path,
    source_node: IRNode,
    landed_node: IRNode,
    migration_rule_id: str,
) -> WriteReceipt:
    """Record the landed write for a relabel/renumber operation.

    The source path is the resolver-bound old address; the landed path is where
    the renamed node exists after the write. Their divergence is the legal
    migration itself and must be named on the receipt.
    """
    source_tree_path = _required_tree_path(src_path)
    landed_tree_path = _required_tree_path(landed_path)
    source_addr = receipt_address_string(source_tree_path)
    landed_addr = receipt_address_string(landed_tree_path)
    return WriteReceipt(
        op_id=rop.op_id or "",
        helper="_apply_intent_relabel",
        action=rop.resolved_action_type.lower(),
        bound_target_path=source_tree_path,
        landed_primary_path=landed_tree_path,
        renumbered_paths=((source_tree_path, landed_tree_path),),
        migration_rule_ids=(migration_rule_id,),
        pre_hashes={
            source_addr: structural_subtree_hash(source_node),
            landed_addr: "",
        },
        post_hashes={
            source_addr: "",
            landed_addr: structural_subtree_hash(landed_node),
        },
    )


def _append_observed_write_audit(
    write_audits_out: list[ObservedWriteAudit] | None,
    *,
    before_ir: IRNode,
    after_ir: IRNode,
    receipt: WriteReceipt,
) -> None:
    if write_audits_out is None:
        return
    write_audits_out.append(build_observed_write_audit(before_ir, after_ir, receipt))


def _container_relabel_migration_rule_id(kind: str) -> str:
    if kind == "chapter":
        return _CHAPTER_RELABEL_MIGRATION_RULE_ID
    if kind == "part":
        return _PART_RELABEL_MIGRATION_RULE_ID
    raise ValueError(f"unsupported container relabel kind: {kind!r}")


def _materialization_root_move_allowances(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir: IRNode | None,
    sec_path: Path | None,
) -> tuple[DeclaredMutationAllowance, ...]:
    root_move_paths = _materialization_root_move_paths(state, rop, muutos_ir, sec_path)
    if not root_move_paths:
        return ()
    return (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=root_move_paths,
            rule_id="section_materialization_root_move_destination_rebind",
        ),
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=root_move_paths,
            rule_id="section_materialization_root_move_destination_rebind",
        ),
    )


def _materialization_root_move_paths(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir: IRNode | None,
    sec_path: Path | None,
) -> TreePaths:
    if sec_path is not None or muutos_ir is None or muutos_ir.kind is not IRNodeKind.SECTION:
        return ()
    target_chapter = rop.resolved_target_scope_chapter_label
    target_norm = str(rop.resolved_target_label or "").strip()
    payload_label = str(muutos_ir.label or "").strip()
    if not target_chapter or not target_norm or not payload_label:
        return ()
    if normalized_label_key(payload_label) != normalized_label_key(target_norm):
        return ()
    matches = (state.provision_index[("section", normalized_label_key(target_norm))] if ("section", normalized_label_key(target_norm)) in state.provision_index else [])
    root_matches = [
        _tops._as_path(path)
        for path in matches
        if not any(kind == "chapter" for kind, _label in _tops._as_path(path))
    ]
    if len(root_matches) != 1:
        return ()
    return (root_matches[0],)


def _whole_section_move_rebind_paths(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir: IRNode | None,
    sec_path: Path | None,
) -> TreePaths:
    if sec_path is not None or muutos_ir is None or muutos_ir.kind is not IRNodeKind.SECTION:
        return ()
    target_chapter = rop.resolved_target_scope_chapter_label
    target_norm = str(rop.resolved_target_label or "").strip()
    payload_label = str(muutos_ir.label or "").strip()
    if not target_chapter or not target_norm or not payload_label:
        return ()
    if normalized_label_key(payload_label) != normalized_label_key(target_norm):
        return ()
    # The provision index is a performance aid, not semantic authority.  A
    # persistent replay state can retain an index entry for a section that a
    # prior migration already removed (the 2008/521 witness leaves a stale
    # root-level ``section:26`` alias).  Rebind only paths that resolve in the
    # live IR; otherwise a stale alias can select the wrong move source and the
    # mutation event will under-declare the actual source container touch.
    matches = tuple(
        path
        for path in section_paths_for_label(state.provision_index, target_norm)
        if _tops.resolve(state.ir, path) is not None
    )
    target_part = str(rop.resolved_target_scope_part_label or "").strip() or None
    # An explicit part scope outranks the convenience preference for a
    # root-level duplicate.  A malformed/replayed body can expose both a
    # direct ``section:26`` and the actual source ``part:deliv/chapter:25``;
    # the target's part/chapter scope identifies the latter as the node being
    # vacated.  Only fall back to the root/unique rule when that scoped proof
    # is unavailable.
    existing_path = unique_same_part_different_chapter_section_path(
        matches,
        target_part=target_part,
        target_chapter=target_chapter,
    )
    if existing_path is None:
        existing_path = unique_root_or_only_section_path(matches)
    if existing_path is None:
        return ()
    existing_chapter = next((label for kind, label in existing_path if kind == "chapter"), None)
    if rop.resolved_action_type == "REPLACE":
        if not existing_chapter or existing_chapter != target_chapter:
            return (existing_path,)
        return ()
    if rop.resolved_action_type == "INSERT":
        if not existing_chapter:
            return (existing_path,)
        existing_node = _tops.resolve(state.ir, existing_path)
        is_placeholder = existing_node is not None and existing_node.attrs.get("lawvm_repeal_placeholder") == "1"
        if (
            not is_placeholder
            and re.fullmatch(
                rf"{re.escape(existing_chapter)}[a-z]+",
                target_chapter,
                re.I,
            )
            is not None
            and normalized_label_key(str(rop.body_chapter_move_from or "").strip())
            == normalized_label_key(existing_chapter)
        ):
            return (existing_path,)
    return ()


def _whole_section_move_rebind_allowances(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir: IRNode | None,
    sec_path: Path | None,
) -> tuple[DeclaredMutationAllowance, ...]:
    rebind_paths = _whole_section_move_rebind_paths(state, rop, muutos_ir, sec_path)
    if not rebind_paths:
        return ()
    rule_id = ""
    if rop.resolved_action_type == "REPLACE":
        rule_id = "section_move_replace_destination_rebind"
    elif rop.resolved_action_type == "INSERT":
        rule_id = "section_move_insert_destination_rebind"
    if not rule_id:
        return ()
    # Removing a nested source section is observed at its source container
    # when the immutable tree diff conservatively reports the child-list
    # change at that host.  Carry both exact source section and non-empty host
    # paths; root-level moves deliberately omit the empty body path because it
    # would authorize unrelated state.
    source_host_paths = tuple(
        path[:-1]
        for path in rebind_paths
        if len(path) > 1
    )
    declared_paths = tuple(dict.fromkeys((*rebind_paths, *source_host_paths)))
    return (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=declared_paths,
            rule_id=rule_id,
        ),
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=declared_paths,
            rule_id=rule_id,
        ),
    )


def _intent_targets_section(intent: "CanonicalIntent") -> bool:
    from lawvm.core.canonical_intent import (
        FacetTarget,
        Insert,
        NodeTarget,
        Relabel,
        Repeal,
        Replace,
    )

    match intent:
        case (Replace() | Insert() | Repeal()) as structural:
            target = structural.target
            if isinstance(target, NodeTarget):
                return any(kind == "section" for kind, _label in target.address.path)
            if isinstance(target, FacetTarget):
                return any(kind == "section" for kind, _label in target.host.path)
            return False
        case Relabel(source=source):
            return _address_leaf_kind(source.address) == "section"
        case _:
            return False


def prepare_section_resolution(
    state: "ReplayState",
    rop: ResolvedOp,
    intent: "CanonicalIntent",
    *,
    path_hint: Path | None,
    ctx_label: str,
    migration_ledger: MigrationLedger | None,
) -> FiSectionResolutionPreparation:
    """Prepare the canonical section binding before any apply mutation."""
    from lawvm.core.canonical_intent import Insert, Repeal, Replace

    if not _intent_targets_section(intent):
        return FiSectionResolutionPreparation(
            resolution=None,
            attempt=None,
        )
    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        path_hint,
        ctx_label,
        migration_ledger=migration_ledger,
    )
    if not isinstance(intent, (Replace, Insert, Repeal)):
        return FiSectionResolutionPreparation(
            resolution=resolution,
            attempt=None,
        )
    try:
        binding = section_resolver_binding(
            rop,
            resolution,
            ctx_label,
        )
    except ValueError as error:
        attempt = FiSectionResolverAttempt(
            resolution=resolution,
            binding=None,
            rejection_diagnostic=(
                nfc(str(error).strip())[:400] or type(error).__name__
            ),
        )
    else:
        attempt = FiSectionResolverAttempt(
            resolution=resolution,
            binding=binding,
        )
    return FiSectionResolutionPreparation(
        resolution=resolution,
        attempt=attempt,
    )


def _parent_path(path: TreePath | None) -> TreePath | None:
    if path is None or not path:
        return None
    return path[:-1]


def _section_heading_node(sec_node: IRNode | None) -> IRNode | None:
    if sec_node is None:
        return None
    return next((c for c in sec_node.children if c.kind is IRNodeKind.HEADING), None)


def _section_heading_touch_paths(
    before_sec: IRNode | None,
    after_state: "ReplayState",
    sec_path: Path,
) -> tuple[TreePaths, TreePaths]:
    """Return (created, replaced) heading paths the subsection dispatch touched.

    The subsection handlers rewrite a section's ``heading`` sibling as a
    side-effect when the amendment payload carries a differing heading. The
    diff observes that change at ``<sec_path>/heading:`` but the op's declared
    paths only cover the subsection/item target. Compare the section's heading
    node before and after dispatch and declare what actually moved: ``created``
    when no heading existed before, ``replaced`` when its text/attrs changed.
    """
    after_sec = _tops.resolve(after_state.ir, sec_path)
    before_heading = _section_heading_node(before_sec)
    after_heading = _section_heading_node(after_sec)
    if after_heading is None:
        return ((), ())
    base_path = _path_to_tuple(sec_path)
    if base_path is None:
        return ((), ())
    if before_heading is None:
        heading_path = base_path + (("heading", after_heading.label or ""),)
        return ((heading_path,), ())
    if (
        before_heading.text == after_heading.text
        and dict(before_heading.attrs) == dict(after_heading.attrs)
        and (before_heading.label or "") == (after_heading.label or "")
    ):
        return ((), ())
    heading_path = base_path + (("heading", after_heading.label or ""),)
    return ((), (heading_path,))


def _section_subtree_landed_touch_paths(
    before_sec: IRNode | None,
    after_state: "ReplayState",
    sec_path: Path,
) -> TreePaths:
    """Return the section-subtree paths the subsection dispatch actually changed.

    The op's nominal resolved address counts list items as ``subsection:N/item:M``,
    but the elaboration rails (sparse-slot rebase, single-subsection item
    fallback) legitimately land the write at a different live subsection index:
    intro subsections, single-subsection paragraph lists, and leading OMISSION
    nodes all shift the subsection axis relative to the nominal count. A
    declaration built from the nominal address alone therefore misses the landed
    node. Diff the section subtree before vs after dispatch and declare the
    descendant paths that actually changed — the same before/after treatment as
    ``_section_heading_touch_paths``, generalised to all section children.

    Scoped on purpose: only paths inside the resolved section are declared, so
    the observed-vs-declared cross-check stays live for any touch outside the
    section the op resolved to. The section root itself is excluded — its
    child-shape change is already explained by the declared children via the
    container-ancestor rule, and declaring it would widen the declared region
    to the whole section.
    """
    after_sec = _tops.resolve(after_state.ir, sec_path)
    if before_sec is None or after_sec is None:
        return ()
    base_path = _path_to_tuple(sec_path)
    if base_path is None:
        return ()
    return tuple(
        base_path + rel_path
        for rel_path in diff_ir_paths_identity_pruned(before_sec, after_sec)
        if rel_path
    )


def _path_explained_by_effect_roots(path: TreePath, roots: TreePaths) -> bool:
    """Mirror mutation-accounting target coverage for local allowance pruning."""
    return path_has_prefix(path, roots) or any(
        path_is_strict_prefix(path, root) for root in roots
    )


def _path_is_alias_equivalent_effect_root(
    path: TreePath,
    roots: TreePaths,
) -> bool:
    """Recognize one FI item/paragraph spelling of an already declared root.

    This deliberately handles only an exact root match after the existing FI
    receipt canonicalization.  It does not suppress ordinary descendant paths:
    those remain visible in the landed-touch account and keep the boundary
    guard narrow.
    """
    normalized_path = _normalize_receipt_path_for_comparison(path)
    path_aliases = tuple(
        kind for kind, _label in path if kind in {"item", "subitem"}
    )
    for root in roots:
        normalized_root = _normalize_receipt_path_for_comparison(root)
        if normalized_path != normalized_root:
            continue
        root_aliases = tuple(
            kind for kind, _label in root if kind in {"item", "subitem"}
        )
        if path_aliases != root_aliases:
            return True
    return False


def _new_pathologies_include_recovery_kind(
    pathologies: tuple[SourcePathology, ...],
    recovery_kind: RecoveryKind,
) -> bool:
    for pathology in pathologies:
        raw = pathology.detail.get("recovery_kind") or pathology.detail.get("rebound_kind")
        if raw is None or raw == "":
            continue
        if not isinstance(raw, str):
            raise TypeError(
                "FI recovery-kind authorization detail must be a string; "
                "rule_id=fi_recovery_kind_detail_type"
            )
        # Fail loud (UnregisteredRecoveryKind) rather than silently no-matching a
        # typoed/unregistered kind: the allowance authorization keys on this value.
        if coerce_recovery_kind(raw) == recovery_kind:
            return True
    return False


def _proved_item_insert_suffix_renumber_paths(
    *,
    before_state: "ReplayState",
    after_state: "ReplayState",
    rop: ResolvedOp,
    resolved_target_path: TreePath | None,
    new_pathologies: tuple[SourcePathology, ...],
) -> RenumberedTreePaths:
    """Validate and own the sibling relabels performed by numeric item insertion.

    ``_insert_item_with_suffix_renumber_ir`` is the candidate generator.  This
    checker runs at the apply waist while both sides of the mutation are still
    available.  It admits only an order-preserving one-node insertion whose
    remaining paragraph children are byte-for-structure equal after their
    visible numeric label is changed.  The returned path pairs are therefore a
    typed migration account; later receipt/timeline code consumes them and does
    not reconstruct sibling semantics from rendered text.
    """

    recovery_kind = RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER
    if not _new_pathologies_include_recovery_kind(
        new_pathologies,
        recovery_kind,
    ):
        return ()
    if (
        not rop.is_insert_action
        or resolved_target_path is None
        or not resolved_target_path
        or resolved_target_path[-1][0] not in {"item", "paragraph"}
    ):
        raise RuntimeError(
            "FI_ITEM_INSERT_SUFFIX_RENUMBER_TARGET_INVALID"
        )
    target_label = normalized_label_key(resolved_target_path[-1][1])
    if not target_label.isdigit():
        raise RuntimeError(
            "FI_ITEM_INSERT_SUFFIX_RENUMBER_TARGET_NONNUMERIC"
        )
    target_path = (
        resolved_target_path[:-1]
        + (("paragraph", target_label),)
    )
    parent_path = target_path[:-1]
    before_parent = _tops.resolve(before_state.ir, parent_path)
    after_parent = _tops.resolve(after_state.ir, parent_path)
    if (
        before_parent is None
        or after_parent is None
        or before_parent.kind is not IRNodeKind.SUBSECTION
        or after_parent.kind is not IRNodeKind.SUBSECTION
    ):
        raise RuntimeError(
            "FI_ITEM_INSERT_SUFFIX_RENUMBER_PARENT_UNRESOLVED"
        )

    before_paragraphs = tuple(
        child
        for child in before_parent.children
        if child.kind is IRNodeKind.PARAGRAPH
    )
    after_paragraphs = tuple(
        child
        for child in after_parent.children
        if child.kind is IRNodeKind.PARAGRAPH
    )
    target_candidates = tuple(
        (index, child)
        for index, child in enumerate(after_paragraphs)
        if normalized_label_key(child.label or "") == target_label
    )
    if (
        len(target_candidates) != 1
        or len(after_paragraphs) != len(before_paragraphs) + 1
    ):
        raise RuntimeError(
            "FI_ITEM_INSERT_SUFFIX_RENUMBER_INSERTION_NOT_ATOMIC"
        )
    inserted_index = target_candidates[0][0]
    carried_after = (
        after_paragraphs[:inserted_index]
        + after_paragraphs[inserted_index + 1 :]
    )

    renumbered: list[tuple[TreePath, TreePath]] = []
    seen_before_labels: set[str] = set()
    seen_after_labels: set[str] = set()
    target_number = int(target_label)
    for before_node, after_node in zip(
        before_paragraphs,
        carried_after,
        strict=True,
    ):
        before_label = normalized_label_key(before_node.label or "")
        after_label = normalized_label_key(after_node.label or "")
        if before_label.isdigit() != after_label.isdigit():
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_PARAGRAPH_KIND_DRIFT"
            )
        if not before_label.isdigit():
            if before_node != after_node:
                raise RuntimeError(
                    "FI_ITEM_INSERT_SUFFIX_RENUMBER_NONNUMERIC_DRIFT"
                )
            continue
        if (
            before_label in seen_before_labels
            or after_label in seen_after_labels
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_DUPLICATE_NUMERIC_LABEL"
            )
        seen_before_labels.add(before_label)
        seen_after_labels.add(after_label)
        before_number = int(before_label)
        after_number = int(after_label)
        if (
            after_number < before_number
            or (
                before_number < target_number
                and after_number != before_number
            )
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_DIRECTION_INVALID"
            )
        expected_numbered = _relabel_paragraph_ir(
            before_node,
            after_label,
        )
        expected_implicit = _relabel_paragraph_ir(
            before_node,
            after_label,
            preserve_implicit_numbering=True,
        )
        if (
            after_node != expected_numbered
            and after_node != expected_implicit
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_NODE_MISMATCH"
            )
        if before_label != after_label:
            renumbered.append(
                (
                    parent_path + (("paragraph", before_label),),
                    parent_path + (("paragraph", after_label),),
                )
            )

    result = tuple(renumbered)
    if not result or result[0][0] != target_path:
        raise RuntimeError(
            "FI_ITEM_INSERT_SUFFIX_RENUMBER_CHAIN_START_INVALID"
        )
    previous_destination: TreePath | None = None
    for source_path, destination_path in result:
        if (
            previous_destination is not None
            and source_path != previous_destination
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_CHAIN_DISCONTIGUOUS"
            )
        source_number = int(source_path[-1][1])
        destination_number = int(destination_path[-1][1])
        if destination_number != source_number + 1:
            raise RuntimeError(
                "FI_ITEM_INSERT_SUFFIX_RENUMBER_STEP_INVALID"
            )
        previous_destination = destination_path
    return result


def _proved_numeric_item_replace_as_insert_target(
    *,
    before_state: "ReplayState",
    after_state: "ReplayState",
    rop: ResolvedOp,
    resolved_target_path: TreePath | None,
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
    new_pathologies: tuple[SourcePathology, ...],
) -> TreePath | None:
    """Authorize the exact absent→present effect of a numeric REPLACE recovery.

    The original canonical action remains REPLACE.  This checker proves only
    the landed effect needed for mutation accounting: the named FI recovery
    inserted exactly the source-owned numeric paragraph into an absent target
    and left every prior sibling unchanged.  Strict mode never reaches this
    boundary because the recovery pathology blocks in ``_apply_item_replace``.
    """

    recovery_kind = RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT
    if not _new_pathologies_include_recovery_kind(
        new_pathologies,
        recovery_kind,
    ):
        return None
    if (
        not rop.is_replace_action
        or resolved_target_path is None
        or not resolved_target_path
        or resolved_target_path[-1][0] not in {"item", "paragraph"}
    ):
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_TARGET_INVALID"
        )
    target_label = normalized_label_key(resolved_target_path[-1][1])
    if not target_label.isdigit():
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_TARGET_NONNUMERIC"
        )
    target_path = (
        resolved_target_path[:-1]
        + (("paragraph", target_label),)
    )
    parent_path = target_path[:-1]
    before_parent = _tops.resolve(before_state.ir, parent_path)
    after_parent = _tops.resolve(after_state.ir, parent_path)
    if (
        before_parent is None
        or after_parent is None
        or before_parent.kind is not IRNodeKind.SUBSECTION
        or after_parent.kind is not IRNodeKind.SUBSECTION
        or _tops.resolve(before_state.ir, target_path) is not None
    ):
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_OCCUPANCY_INVALID"
        )
    after_candidates = tuple(
        (index, child)
        for index, child in enumerate(after_parent.children)
        if (
            child.kind is IRNodeKind.PARAGRAPH
            and normalized_label_key(child.label or "") == target_label
        )
    )
    if len(after_candidates) != 1:
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_LANDING_AMBIGUOUS"
        )
    inserted_index, inserted_node = after_candidates[0]
    after_without_insert = (
        after_parent.children[:inserted_index]
        + after_parent.children[inserted_index + 1 :]
    )
    if after_without_insert != before_parent.children:
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_SIBLING_DRIFT"
        )
    source_payload = _find_amend_paragraph(
        target_label,
        amend_sub,
        muutos_ir,
    )
    if source_payload is None:
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_PAYLOAD_MISSING"
        )
    expected_numbered = _relabel_paragraph_ir(
        source_payload,
        target_label,
    )
    expected_implicit = _relabel_paragraph_ir(
        source_payload,
        target_label,
        preserve_implicit_numbering=True,
    )
    if (
        inserted_node != expected_numbered
        and inserted_node != expected_implicit
    ):
        raise RuntimeError(
            "FI_NUMERIC_ITEM_REPLACE_AS_INSERT_PAYLOAD_MISMATCH"
        )
    return target_path


def _sparse_item_tail_prune_recovery_paths(
    *,
    new_pathologies: tuple[SourcePathology, ...],
    landed_paths: TreePaths,
    resolved_target_path: TreePath | None,
    parent_path: TreePath | None,
) -> TreePaths:
    """Return non-target paths owned by sparse item tail-subsection pruning.

    The item merge helper emits a source pathology when it removes the adjacent
    duplicate tail subsection. Mutation events must still keep the nominal item
    target narrow; this helper only declares the concrete landed paths that are
    outside the target/parent effect region and only when that exact recovery
    fired during the dispatch call.
    """
    if not landed_paths or not _new_pathologies_include_recovery_kind(
        new_pathologies,
        _SPARSE_ITEM_TAIL_SUBSECTION_PRUNE_RULE_ID,
    ):
        return ()
    effect_roots: TreePaths = tuple(path for path in (resolved_target_path, parent_path) if path)
    return tuple(path for path in landed_paths if not _path_explained_by_effect_roots(path, effect_roots))


def _subsection_dispatch_landed_recovery_allowances(
    *,
    new_pathologies: tuple[SourcePathology, ...],
    landed_paths: TreePaths,
    resolved_target_path: TreePath | None,
    parent_path: TreePath | None,
) -> tuple[DeclaredMutationAllowance, ...]:
    """Declare known sparse-item recoveries that legitimately landed off-axis."""
    if not landed_paths:
        return ()
    effect_roots: TreePaths = tuple(path for path in (resolved_target_path, parent_path) if path)
    recovery_paths = tuple(path for path in landed_paths if not _path_explained_by_effect_roots(path, effect_roots))
    if not recovery_paths:
        return ()
    return tuple(
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=recovery_paths,
            rule_id=rule_id,
        )
        for rule_id in _SUBSECTION_DISPATCH_LANDED_RECOVERY_RULE_IDS
        if _new_pathologies_include_recovery_kind(new_pathologies, rule_id)
    )


def _whole_section_unscoped_duplicate_consumed_paths(
    *,
    before_state: "ReplayState",
    after_state: "ReplayState",
    new_pathologies: tuple[SourcePathology, ...],
    rop: ResolvedOp,
    sec_path: Path | None,
) -> TreePaths:
    if sec_path is None:
        return ()
    if not _new_pathologies_include_recovery_kind(
        new_pathologies,
        _SECTION_REPLACE_CONSUME_UNSCOPED_ROOT_DUPLICATE_RULE_ID,
    ):
        return ()
    target_label = rop.resolved_target_label or (str(sec_path[-1][1]) if sec_path else "")
    if not target_label:
        return ()
    consumed: list[TreePath] = []
    for candidate in section_paths_for_label(before_state.provision_index, target_label):
        path = tuple(candidate)
        if path == tuple(sec_path):
            continue
        if any(kind in {"chapter", "part"} for kind, _value in path[:-1]):
            continue
        if _tops.resolve(before_state.ir, path) is None:
            continue
        if _tops.resolve(after_state.ir, path) is not None:
            continue
        consumed_path = _path_to_tuple(path)
        if consumed_path is not None:
            consumed.append(consumed_path)
    return tuple(consumed)


@dataclass(frozen=True, slots=True)
class _SectionRelabelDestinationParent:
    """Unique section-relabel parent, or a named refusal to guess one."""

    path: Path | None = None
    reason_code: str | None = None
    failure_reason: str | None = None


def _concrete_paths(paths: list[Path]) -> tuple[Path, ...]:
    """Keep one entry per physical match, including identical address tuples.

    Two containers can share a kind and label. Collapsing those tuples would
    make ``resolve`` bind whichever node is first in DFS order.
    """

    return tuple(_tops._as_path(path) for path in paths)


def _resolve_section_relabel_destination_parent(
    ir: IRNode,
    *,
    chapter_label: str | None,
    part_label: str | None,
) -> _SectionRelabelDestinationParent:
    """Bind a section-relabel parent without first-match chapter lookup.

    Bare chapter-label lookup is unsafe when multiple parts contain the same
    chapter label, as in ``2017/320 <- 2019/371``. A declared part that does
    not match is not dropped, and more than one matching parent is ambiguity.
    """

    if part_label:
        part_paths = _concrete_paths(list(_tops.find_all(ir, "part", part_label)))
        if not part_paths:
            return _SectionRelabelDestinationParent(
                reason_code="destination_part_not_found",
                failure_reason=(
                    f"declared destination part {part_label} does not match a part"
                ),
            )
        if len(part_paths) > 1:
            return _SectionRelabelDestinationParent(
                reason_code="destination_parent_ambiguous",
                failure_reason=(
                    f"destination part {part_label} has {len(part_paths)} physical matches"
                ),
            )
        part_path = part_paths[0]
        if not chapter_label:
            return _SectionRelabelDestinationParent(path=part_path)
        part_node = _tops.resolve(ir, part_path)
        chapter_paths = (
            _concrete_paths(list(_tops.find_all(part_node, "chapter", chapter_label)))
            if part_node is not None
            else ()
        )
        if len(chapter_paths) > 1:
            return _SectionRelabelDestinationParent(
                reason_code="destination_parent_ambiguous",
                failure_reason=(
                    f"destination chapter {chapter_label} under part {part_label} "
                    f"has {len(chapter_paths)} physical matches"
                ),
            )
        if len(chapter_paths) == 1:
            return _SectionRelabelDestinationParent(path=part_path + chapter_paths[0])
        # The part matched and the chapter is absent inside it. Inserting
        # under that part is the typed-relabel policy; it is not a search of
        # other chapters with the same label.
        return _SectionRelabelDestinationParent(path=part_path)

    if chapter_label:
        chapter_paths = _concrete_paths(list(_tops.find_all(ir, "chapter", chapter_label)))
        if len(chapter_paths) > 1:
            return _SectionRelabelDestinationParent(
                reason_code="destination_parent_ambiguous",
                failure_reason=(
                    f"destination chapter {chapter_label} has "
                    f"{len(chapter_paths)} physical matches"
                ),
            )
        if len(chapter_paths) == 1:
            return _SectionRelabelDestinationParent(path=chapter_paths[0])
    parent_path = _tops._as_path(_find_insert_parent_path(ir, chapter_label))
    return _SectionRelabelDestinationParent(path=parent_path)


def _move_address_step_matches(child: IRNode, kind: str, label: str) -> bool:
    expected_kinds = {kind, _reconcile_path_step_kind(kind)}
    if child.kind.value not in expected_kinds:
        return False
    return normalized_label_key(child.label) == normalized_label_key(label)


def _non_section_move_source_paths(
    ir: IRNode,
    address_path: tuple[tuple[str, str], ...],
) -> tuple[Path, ...]:
    """Bind every storage path that carries the full Move source address.

    Each address step must match in order. Containers the address does not
    name, including a chapter or part above a section, stay on the storage
    path but do not consume a step. A parent-leaf lookup is not a substitute:
    two sections with the same label are two matches.
    """

    matches: list[Path] = []

    def collect(node: IRNode, remaining: tuple[tuple[str, str], ...], prefix: Path) -> None:
        if not remaining:
            matches.append(prefix)
            return
        kind, label = remaining[0]
        for child in node.children:
            child_prefix = prefix + ((child.kind.value, child.label or ""),)
            if _move_address_step_matches(child, kind, label):
                collect(child, remaining[1:], child_prefix)
            else:
                collect(child, remaining, child_prefix)

    collect(ir, address_path, ())
    return _concrete_paths(matches)


def _post_apply_section_path(result_state: "ReplayState", rop: ResolvedOp) -> TreePath | None:
    """Resolve the rop's target section in the post-apply tree, for declaration."""
    return landed_section_event_path(
        result_state,
        section_label=rop.resolved_target_label,
        chapter_label=rop.resolved_target_scope_chapter_label,
        part_label=rop.resolved_target_scope_part_label,
    )


def _event_path_explains_observed(candidate: TreePath | None, observed_paths: TreePaths) -> bool:
    if candidate is None:
        return not observed_paths
    declared = (candidate,)
    return all(
        path_has_prefix(path, declared) or path_is_strict_prefix(path, candidate)
        for path in observed_paths
    )


def _observed_single_write_event_path(
    before_state: "ReplayState",
    after_state: "ReplayState",
    candidate: TreePath | None,
) -> TreePath | None:
    """Return the single observed landed path when the nominal event path is stale.

    Section materialization can temporarily make a chapter/section lookup
    ambiguous. If ``landed_section_event_path`` then falls back to an unrelated
    same-numbered section, the mutation event under-declares the actual write.
    For a single observed write, prefer the observed landed container/path.
    """
    if before_state.ir is after_state.ir:
        return candidate
    observed_paths = diff_ir_paths_identity_pruned(before_state.ir, after_state.ir)
    if not observed_paths or _event_path_explains_observed(candidate, observed_paths):
        return candidate
    if len(observed_paths) == 1:
        return observed_paths[0]
    return candidate


def _apply_intent_section_level(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    muutos_ir: IRNode | None,
    *,
    section_attempt: FiSectionResolverAttempt,
    cross_ir: IRNode | None = None,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    strict_profile: StrictProfile | None = None,
    path_hint: Path | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    migration_ledger: MigrationLedger | None = None,
) -> "ReplayState":
    used_fallback_tags: tuple[str, ...] = ()
    base_ir = ctx.base_ir

    def _fail(
        reason: str,
        *,
        reason_code: str = "",
        helper: str = "apply_op",
        resolved_target_path: Path | None = None,
        use_resolved_target_path: bool = False,
    ) -> None:
        replay_print(f"  {ctx_label} → FAILED ({reason})")
        if failed_ops_out is not None:
            failed_ops_out.append(
                FailedOp.from_scope(
                    amendment_id=rop.resolved_source_statute,
                    description=rop_description,
                    action_type=rop.resolved_action_type,
                    reason=reason,
                    reason_code=reason_code,
                    target_section=rop.resolved_target_label,
                    target_chapter=rop.resolved_target_scope_chapter_label,
                    target_part=rop.resolved_target_scope_part_label,
                    target_subsection=rop.resolved_target_subsection_label,
                    target_item=rop.resolved_target_item_label,
                    target_unit_kind=rop.target_unit_kind,
                )
            )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper=helper,
            outcome="failed",
            resolved_target_path=(
                resolved_target_path
                if use_resolved_target_path
                else _target_address_path_for_rop_event(rop, path_hint)
            ),
            used_fallback_tags=used_fallback_tags,
            failure_reason=reason,
            reason_code=reason_code,
        )

    def _emit_idempotent_subsection_repeal() -> None:
        """Account a typed repeal whose named subsection is already absent.

        A repeal of an absent subsection is a legal no-op, whether the parent
        section is absent or merely contains no such subsection.  Keep the
        historical totalization code for this one FI no-op family, but project
        its evidence path into the legal-address frame: the leading unlabeled
        storage ``hcontainer`` is transport-only and must not leak into the
        mutation-event target identity.
        """
        _idempotent_repeal_disp = FI_TOTALIZATION_TABLE.lookup(
            StructuralAction.REPEAL, FailureClass.TARGET_ABSENT
        )
        if not isinstance(_idempotent_repeal_disp, NoopIdempotent):
            raise AssertionError("invariant violated: isinstance(_idempotent_repeal_disp, NoopIdempotent)")
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_idempotent_repeal_disp.code,
            failure_reason="target subsection already absent (idempotent repeal)",
            clause_text=(
                "repeal target subsection label="
                f"{rop.resolved_target_subsection_label}"
            ),
        )
        idempotent_target_path = _target_address_path_for_rop_event(rop)
        if idempotent_target_path is not None:
            idempotent_target_path = _normalize_receipt_path_for_comparison(
                idempotent_target_path
            )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="apply_op",
            outcome="skipped",
            resolved_target_path=idempotent_target_path,
            parent_path=(
                idempotent_target_path[:-1]
                if idempotent_target_path
                else None
            ),
            used_fallback_tags=used_fallback_tags,
            failure_reason="target subsection already absent (idempotent repeal)",
            reason_code=_idempotent_repeal_disp.code,
        )

    if type(section_attempt) is not FiSectionResolverAttempt:
        raise TypeError(
            "section_attempt must be the exact canonical resolver attempt"
        )
    section_resolution = section_attempt.resolution
    binding = section_attempt.binding
    if binding is None:
        logger.warning(
            "  %s → APPLY.RESOLVER_BINDING_CONTRACT_ERROR: %s",
            ctx_label,
            section_attempt.rejection_diagnostic,
        )
        used_fallback_tags = (
            "APPLY.RESOLVER_BINDING_CONTRACT_ERROR",
            "resolver_binding_contract_error",
        )
        _fail(
            section_attempt.rejection_diagnostic,
            reason_code="resolver_binding_contract_error",
            helper="section_resolver_binding",
            resolved_target_path=(
                _resolved_target_path_for_rop_event(
                    rop,
                    section_resolution.path,
                )
                if section_resolution.path is not None
                else None
            ),
            use_resolved_target_path=True,
        )
        return state
    if binding.target_path != section_resolution.path:
        mismatch_reason = (
            "section resolver binding target path differs from the resolver "
            f"result (binding={binding.target_path!r}, "
            f"resolution={section_resolution.path!r})"
        )
        used_fallback_tags = (
            FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE,
        )
        _fail(
            mismatch_reason,
            reason_code=FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE,
            helper="section_resolver_binding",
            resolved_target_path=(
                _resolved_target_path_for_rop_event(
                    rop,
                    section_resolution.path,
                )
                if section_resolution.path is not None
                else None
            ),
            use_resolved_target_path=True,
        )
        return state
    logger.debug(
        "  %s → resolver binding %s rung=%s status=%s candidates=%s",
        ctx_label,
        binding.binding_id,
        binding.rung_id,
        binding.binding_status,
        binding.candidate_count,
    )
    # The validated binding is the mutation-facing owner of the target path.
    # ``SectionPathResolution`` remains ladder evidence; consuming it directly
    # here would leave a stale resolver result able to steer the write after
    # the binding boundary.
    sec_path = binding.target_path
    if (
        section_resolution.reason_code
        is SectionPathResolutionReason.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
    ):
        used_fallback_tags = (
            "APPLY.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER",
            SectionPathResolutionReason
            .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
            .value,
        )
    elif section_resolution.used_live_unique_global_fallback:
        used_fallback_tags = (
            "APPLY.SCOPE_CONFIDENCE_GLOBAL_FALLBACK",
            str(section_resolution.reason_code or SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK),
        )
    elif section_resolution.reason_code is SectionPathResolutionReason.FOLLOW_SAME_WAVE_MIGRATION:
        used_fallback_tags = (
            "APPLY.SAME_WAVE_MIGRATION_REBASE",
            str(SectionPathResolutionReason.FOLLOW_SAME_WAVE_MIGRATION),
        )
    mixed_sparse_insert = (
        rop.slot_assignment is not None
        and rop.effective_target_paragraph is None
        and rop.effective_target_item_label is None
        and rop.effective_target_special is None
        and any(binding.op_type == "INSERT" for binding in rop.slot_assignment.sparse_slot_bindings)
    )
    descendant_scoped_target = (
        rop.resolved_target_subsection_label is not None
        or rop.effective_target_paragraph is not None
        or rop.effective_target_item_label is not None
        or rop.effective_target_special is not None
    )
    migration_rebased_target_path: TreePath | None = None
    migration_rebase_source_path: TreePath | None = None
    if (
        rop.resolved_action_type in {"INSERT", "REPLACE"}
        and migration_ledger is not None
        and same_wave_migration_follow_is_allowed(rop)
    ):
        source_address = rop.resolved_target_address
        if source_address is not None:
            op_effective = migration_lower_bound_for_op(rop)
            migrated = migration_ledger.current_address_with_prefix_migrations(
                source_address, not_before=op_effective
            )
            if migrated != source_address and migrated.path and migrated.path[-1][0] == "section":
                migrated_legal_path = _path_to_tuple(migrated.path)
                if migrated_legal_path is None:
                    raise RuntimeError(
                        "FI_MIGRATION_REBASE_PATH_EMPTY: a section migration yielded "
                        "no canonical destination path"
                    )
                # The migration ledger stores legal addresses, which omit
                # Finland's optional unlabeled body ``hcontainer`` wrapper.
                # Apply/tree_ops needs the unique concrete storage coordinate;
                # qualify it through the same typed bridge used by move writes
                # instead of handing a logical path to the tree mutator.
                migration_rebased_target_path = (
                    _qualify_canonical_receipt_storage_path(
                        state.ir,
                        migrated_legal_path,
                    )
                )
                if migration_rebased_target_path is None:
                    raise RuntimeError(
                        "FI_MIGRATION_REBASE_STORAGE_PATH_UNRESOLVED: migrated "
                        f"destination is not uniquely present in replay state: {migrated_legal_path!r}"
                    )
                source_labels = {kind: label for kind, label in source_address.path}
                source_section = source_labels.get("section")
                if source_section:
                    migration_rebase_source_path = _path_to_tuple(
                        state.find_section_path(
                            source_section,
                            source_labels.get("chapter"),
                            source_labels.get("part"),
                        )
                    )
                # The migration ledger owns the continuing provision's exact
                # live address.  Keep that binding for whole-section REPLACE as
                # well as descendant operations; discarding it here made the
                # whole-section lane treat the migrated section as absent and
                # bootstrap a duplicate beside it.  Whole-section INSERT never
                # reaches this branch because same_wave_migration_follow_is_allowed
                # deliberately reserves the vacated source slot for the insert.
                sec_path = migration_rebased_target_path

    move_rebind_paths = _whole_section_move_rebind_paths(
        state, rop, muutos_ir, sec_path
    )
    if (
        binding.binding_status != "resolved"
        and migration_rebased_target_path is None
        and not move_rebind_paths
    ):
        # Only a proved-empty complete census authorizes the absent-target
        # insert/replace lane. Ambiguity, a bounded/partial census, or any
        # other non-authoritative status must refuse here: re-resolving in the
        # writer would turn target order into legal precedence. A same-wave
        # migration rebase above is itself a typed owner of the destination,
        # so it remains an explicit alternative to the resolver binding.
        proved_absence = (
            binding.binding_status == "not_found"
            and binding.candidate_count == 0
        )
        if not proved_absence:
            binding_reason = (
                "section target binding is "
                f"{binding.binding_status!r} with candidate_count="
                f"{binding.candidate_count!r}; refusing a non-authoritative "
                "target before the write"
            )
            used_fallback_tags = (
                "APPLY.RESOLVER_BINDING_NOT_AUTHORITATIVE",
                "resolver_binding_not_authoritative",
            )
            _fail(
                binding_reason,
                reason_code="resolver_binding_not_authoritative",
                helper="section_resolver_binding",
                resolved_target_path=None,
                use_resolved_target_path=True,
            )
            return state

    whole_pathology_cursor = len(source_pathologies_out) if source_pathologies_out is not None else 0
    whole_result = None
    if not descendant_scoped_target:
        whole_result = _apply_whole_section_op(
            state,
            rop,
            sec_path,
            muutos_ir,
            cross_ir,
            profile,
            ctx_label,
            base_ir=base_ir,
            replay_history_ops=replay_history_ops,
            source_pathologies_out=source_pathologies_out,
            mixed_sparse_insert=mixed_sparse_insert,
            migration_ledger=migration_ledger,
        )
    if whole_result is not None:
        whole_new_pathologies: tuple[SourcePathology, ...] = ()
        if source_pathologies_out is not None:
            whole_new_pathologies = tuple(source_pathologies_out[whole_pathology_cursor:])
        resolved_target_path = _resolved_target_path_for_rop_event(rop, sec_path)
        if migration_rebased_target_path is not None:
            resolved_target_path = migration_rebased_target_path
        elif sec_path is None and whole_result is not state:
            post_path = _post_apply_section_path(whole_result, rop)
            if post_path is not None:
                resolved_target_path = post_path
            resolved_target_path = _observed_single_write_event_path(
                state,
                whole_result,
                resolved_target_path,
            )
        parent_path = _parent_path(resolved_target_path)
        rebind_paths = _whole_section_move_rebind_paths(state, rop, muutos_ir, sec_path)
        declared_allowances = _whole_section_move_rebind_allowances(state, rop, muutos_ir, sec_path)
        if migration_rebase_source_path is not None:
            declared_allowances = declared_allowances + (
                DeclaredMutationAllowance(
                    kind="migration_path",
                    paths=(migration_rebase_source_path,),
                    rule_id="pending_source_chain_insert_rebase",
                ),
            )
        consumed_unscoped_duplicate_paths = _whole_section_unscoped_duplicate_consumed_paths(
            before_state=state,
            after_state=whole_result,
            new_pathologies=whole_new_pathologies,
            rop=rop,
            sec_path=sec_path,
        )
        if consumed_unscoped_duplicate_paths:
            declared_allowances = declared_allowances + (
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=consumed_unscoped_duplicate_paths,
                    rule_id=_SECTION_REPLACE_CONSUME_UNSCOPED_ROOT_DUPLICATE_RULE_ID,
                ),
            )
        created_paths: TreePaths = ()
        replaced_paths: TreePaths = ()
        removed_paths: TreePaths = ()
        placeholder_created_paths: TreePaths = ()
        # Mutation-event paths are an observed write footprint, not a
        # prediction from the requested action.  Several whole-section
        # helpers legitimately return the exact input state for an unresolved
        # or idempotent operation; emitting the nominal remove/create path in
        # that case manufactured ``REPLAY_FAILED_OP_MUTATED_TREE`` findings.
        # Keep the target coordinate as evidence, but only declare paths when
        # the helper returned a distinct replay state.
        if whole_result is not state:
            if rop.resolved_action_type == "INSERT":
                if resolved_target_path is not None:
                    created_paths = (resolved_target_path,)
                if rebind_paths:
                    removed_paths = rebind_paths
                if migration_rebase_source_path is not None:
                    removed_paths = tuple(dict.fromkeys((*removed_paths, migration_rebase_source_path)))
            elif rop.resolved_action_type == "REPLACE":
                if resolved_target_path is not None:
                    if sec_path is None:
                        if resolved_target_path[-1][0] == "section":
                            created_paths = (resolved_target_path,)
                        else:
                            replaced_paths = (resolved_target_path,)
                    else:
                        replaced_paths = (resolved_target_path,)
                    if rebind_paths:
                        removed_paths = rebind_paths
                    if migration_rebase_source_path is not None:
                        removed_paths = tuple(dict.fromkeys((*removed_paths, migration_rebase_source_path)))
                    if consumed_unscoped_duplicate_paths:
                        removed_paths = tuple(
                            dict.fromkeys((*removed_paths, *consumed_unscoped_duplicate_paths))
                        )
            elif rop.resolved_action_type == "REPEAL":
                if profile.synthesize_repeal_placeholders:
                    if resolved_target_path is not None:
                        placeholder_created_paths = (resolved_target_path,)
                elif resolved_target_path is not None:
                    removed_paths = (resolved_target_path,)
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_whole_section_op",
            outcome="applied" if whole_result is not state else "failed",
            resolved_target_path=resolved_target_path,
            parent_path=parent_path,
            declared_allowances=declared_allowances,
            created_paths=created_paths,
            replaced_paths=replaced_paths,
            removed_paths=removed_paths,
            placeholder_created_paths=placeholder_created_paths,
            used_fallback_tags=used_fallback_tags,
        )
        return whole_result

    if sec_path is None:
        mat_landed_paths: list[Path] = []
        mat_result = _apply_materialization(
            state,
            rop,
            muutos_ir,
            ctx_label,
            migration_ledger=migration_ledger,
            source_pathologies_out=source_pathologies_out,
            landed_paths_out=mat_landed_paths,
        )
        if mat_result is not None:
            resolved_target_path = _resolved_target_path_for_rop_event(rop, sec_path)
            if mat_result is not state:
                # Declare the path the materialization actually wrote to. The
                # nominal target label can be a pre-renumber label under a
                # restructure plan, and re-resolving it post-apply can bind an
                # unrelated same-labeled section via the global fallback.
                landed_path = _path_to_tuple(mat_landed_paths[0]) if mat_landed_paths else None
                if landed_path is not None:
                    resolved_target_path = landed_path
                else:
                    post_path = _post_apply_section_path(mat_result, rop)
                    if post_path is not None:
                        resolved_target_path = post_path
                    resolved_target_path = _observed_single_write_event_path(
                        state,
                        mat_result,
                        resolved_target_path,
                    )
            root_move_paths = _materialization_root_move_paths(state, rop, muutos_ir, sec_path)
            materialized_created_paths: TreePaths = ()
            materialized_replaced_paths: TreePaths = ()
            if mat_result is not state and resolved_target_path is not None:
                if resolved_target_path[-1][0] == "section":
                    materialized_created_paths = (resolved_target_path,)
                else:
                    materialized_replaced_paths = (resolved_target_path,)
            _emit_apply_mutation_event_for_rop(
                mutation_events_out,
                rop=rop,
                helper="_apply_materialization",
                outcome="applied" if mat_result is not state else "failed",
                resolved_target_path=resolved_target_path,
                parent_path=_parent_path(resolved_target_path),
                declared_allowances=_materialization_root_move_allowances(state, rop, muutos_ir, sec_path),
                created_paths=materialized_created_paths,
                replaced_paths=materialized_replaced_paths,
                removed_paths=root_move_paths if mat_result is not state else (),
                used_fallback_tags=used_fallback_tags,
            )
            return mat_result

    if sec_path is None:
        if rop.is_repeal_action and rop.targets_subsection_only():
            logger.debug(
                "  %s → subsection repeal skipped (parent section §%s already absent)",
                ctx_label,
                rop.resolved_target_label,
            )
            # θ (REPEAL, TARGET_ABSENT): a subsection repeal whose parent
            # section is absent is an idempotent no-op.
            _emit_idempotent_subsection_repeal()
            return state
        _fail(
            f"master §{rop.resolved_target_label} not found",
            reason_code="section_not_found",
        )
        return state

    sec_node = _tops.resolve(state.ir, sec_path)
    if sec_node is None:
        raise AssertionError(f"resolve failed for {sec_path}")
    master_subsecs_ir = [c for c in sec_node.children if c.kind == IRNodeKind.SUBSECTION]
    resolved_amend_sub_ir = rop.resolved_amend_sub_ir()
    subsection_dispatch_op, subsection_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=rop,
        rop=rop,
        master_subsecs=master_subsecs_ir,
        amend_sub_ir=resolved_amend_sub_ir,
        ctx_label=ctx_label,
        source_pathologies_out=source_pathologies_out,
        strict_profile=strict_profile,
    )
    if subsection_rop is None:
        raise AssertionError("typed subsection normalization must preserve the late-waist op")

    pathology_cursor = len(source_pathologies_out) if source_pathologies_out is not None else 0
    subsection_result = _apply_deterministic_subsection_op(
        state,
        subsection_dispatch_op,
        sec_path,
        muutos_ir,
        resolved_amend_sub_ir,
        rop.slot_assignment,
        profile,
        ctx_label,
        source_pathologies_out,
        strict_profile=strict_profile,
        cross_ir=cross_ir,
        rop=subsection_rop,
        replay_history_ops=replay_history_ops,
        base_ir=base_ir,
        migration_ledger=migration_ledger,
    )
    if subsection_result is not None:
        target_subsection = rop.effective_target_paragraph
        target_subsection_is_absent = (
            rop.is_repeal_action
            and rop.targets_subsection_only()
            and target_subsection is not None
            and not any(
                child.kind is IRNodeKind.SUBSECTION
                and normalized_label_key(child.label or "")
                == str(target_subsection)
                for child in master_subsecs_ir
            )
        )
        if subsection_result is state and target_subsection_is_absent:
            # The section itself exists, but the named subsection does not.
            # ``_apply_subsection_repeal`` intentionally leaves the immutable
            # state untouched in this case; totalize the typed no-op here so
            # it is not reported as a failed mutation.
            _emit_idempotent_subsection_repeal()
            return state
        # The subsection helper applies ``subsection_rop`` after typed target
        # normalization.  Keep the mutation event on that same resolved
        # coordinate: the outer ROP may still carry the source's bare
        # ``section/item`` spelling, while the live tree write is proved at
        # ``section/subsection/paragraph``.  This is evidence propagation, not
        # a second target resolver; ``_normalize_subsection_dispatch_inputs``
        # already emitted the named recovery pathology and strict mode still
        # withholds the rebound.
        dispatch_target_recovery_tags = tuple(
            tag
            for tag in subsection_rop.target_guessing_provenance_tags
            if tag == RecoveryKind.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK.value
        )
        event_rop = subsection_rop if dispatch_target_recovery_tags else rop
        event_fallback_tags = tuple(
            dict.fromkeys((*used_fallback_tags, *dispatch_target_recovery_tags))
        )
        resolved_target_path = _resolved_target_path_for_rop_event(
            event_rop,
            sec_path,
        )
        parent_path = _parent_path(resolved_target_path)
        new_pathologies: tuple[SourcePathology, ...] = ()
        if source_pathologies_out is not None:
            new_pathologies = tuple(source_pathologies_out[pathology_cursor:])
        consumed_paths: TreePaths = ()
        created_paths: TreePaths = ()
        replaced_paths: TreePaths = ()
        placeholder_created_paths: TreePaths = ()
        declared_allowances: tuple[DeclaredMutationAllowance, ...] = ()
        if subsection_result is not state and resolved_target_path is not None:
            action = rop.resolved_action_type.lower()
            if action == "insert":
                created_paths = (resolved_target_path,)
            elif action == "replace":
                replaced_paths = (resolved_target_path,)
            else:
                if profile.synthesize_repeal_placeholders:
                    resolved_target_path = (
                        _normalize_receipt_path_for_comparison(
                            resolved_target_path
                        )
                    )
                    parent_path = _parent_path(resolved_target_path)
                    placeholder_created_paths = (
                        (resolved_target_path,)
                    )
                else:
                    consumed_paths = (resolved_target_path,)
        # The subsection dispatch updates the section heading as a side-effect
        # when the amendment payload carries a differing heading
        # (``_maybe_update_section_heading``). Declare the heading sibling the
        # helper actually touched so the change is accounted, not undeclared.
        heading_created, heading_replaced = _section_heading_touch_paths(
            sec_node, subsection_result, sec_path
        )
        created_paths = created_paths + heading_created
        replaced_paths = replaced_paths + heading_replaced
        heading_projection_paths = heading_created + heading_replaced
        heading_projection_allowances = (
            (
                DeclaredMutationAllowance(
                    kind="editorial_projection",
                    paths=heading_projection_paths,
                    rule_id=FI_SUBSECTION_HEADING_PAYLOAD_PROJECTION_RULE_ID,
                    note=(
                        "section heading is source-owned by the typed payload "
                        "carried through subsection dispatch"
                    ),
                ),
            )
            if heading_projection_paths
            else ()
        )
        declared_allowances = heading_projection_allowances
        # The nominal subsection:N/item:M suffix can disagree with the live
        # subsection index the elaboration rails landed on; declare the landed
        # section-subtree touches so the declaration reflects reality, not the
        # address' subsection count.
        already_declared = set(
            created_paths
            + replaced_paths
            + consumed_paths
            + placeholder_created_paths
        )
        alias_effect_roots = tuple(
            tuple(already_declared)
            + ((parent_path,) if parent_path is not None else ())
        )
        landed_paths = tuple(
            path
            for path in _section_subtree_landed_touch_paths(
                sec_node,
                subsection_result,
                sec_path,
            )
            if path not in already_declared
            # Rebuilding an immutable subsection to update one descendant
            # changes the subsection node's identity in the structural diff,
            # but does not authorize a host-level mutation.  The target and
            # its immediate parent already explain that container-ancestor
            # touch; retain only genuine sibling/descendant drift here.
            and not any(
                path_is_strict_prefix(path, effect_root)
                for effect_root in (resolved_target_path, parent_path)
                if effect_root
            )
            and not _path_is_alias_equivalent_effect_root(
                path,
                alias_effect_roots,
            )
        )
        declared_allowances = (
            *heading_projection_allowances,
            *_subsection_dispatch_landed_recovery_allowances(
                new_pathologies=new_pathologies,
                landed_paths=landed_paths,
                resolved_target_path=resolved_target_path,
                parent_path=parent_path,
            ),
        )
        replaced_paths = replaced_paths + landed_paths
        suffix_renumbered_paths = _proved_item_insert_suffix_renumber_paths(
            before_state=state,
            after_state=subsection_result,
            rop=rop,
            resolved_target_path=resolved_target_path,
            new_pathologies=new_pathologies,
        )
        numeric_replace_insert_target = (
            _proved_numeric_item_replace_as_insert_target(
                before_state=state,
                after_state=subsection_result,
                rop=rop,
                resolved_target_path=resolved_target_path,
                amend_sub=resolved_amend_sub_ir,
                muutos_ir=muutos_ir,
                new_pathologies=new_pathologies,
            )
        )
        shift_effect = rop.resolved_post_repeal_item_shift_effect
        if (
            shift_effect is not None
            and (
                suffix_renumbered_paths
                or numeric_replace_insert_target is not None
            )
        ):
            raise RuntimeError(
                "FI_ITEM_MIGRATION_RECOVERY_FAMILIES_CONFLICT"
            )
        if (
            suffix_renumbered_paths
            and numeric_replace_insert_target is not None
        ):
            raise RuntimeError(
                "FI_ITEM_INSERT_RECOVERY_FAMILIES_CONFLICT"
            )
        if shift_effect is not None and subsection_result is not state:
            subsection_label = normalized_label_key(
                str(rop.resolved_target_subsection_label or "")
            )
            item_label = normalized_label_key(
                str(rop.resolved_target_item_label or "")
            )
            shift_parent_path = _path_to_tuple(sec_path)
            if (
                shift_parent_path is None
                or not subsection_label
                or not item_label
            ):
                raise RuntimeError(
                    "FI_POST_REPEAL_ITEM_SHIFT_MUTATION_EVENT_TARGET_UNRESOLVED"
                )
            shift_parent_path += (("subsection", subsection_label),)
            resolved_target_path = shift_parent_path + (
                ("paragraph", item_label),
            )
            parent_path = shift_parent_path
            consumed_paths = (resolved_target_path,)
            renumbered_paths = tuple(
                (
                    shift_parent_path + (("paragraph", source_item),),
                    shift_parent_path + (("paragraph", target_item),),
                )
                for source_item, target_item in zip(
                    shift_effect.source_items,
                    shift_effect.target_items,
                    strict=True,
                )
            )
            migration_paths = tuple(
                path
                for migration in renumbered_paths
                for path in migration
            )
            declared_allowances = (
                *heading_projection_allowances,
                DeclaredMutationAllowance(
                    kind="migration_path",
                    paths=migration_paths,
                    rule_id=shift_effect.rule_id,
                ),
            )
            created_paths = ()
            replaced_paths = ()
        elif suffix_renumbered_paths:
            if resolved_target_path is None:
                raise RuntimeError(
                    "FI_ITEM_INSERT_SUFFIX_RENUMBER_TARGET_LOST"
                )
            target_label = normalized_label_key(
                resolved_target_path[-1][1]
            )
            resolved_target_path = (
                resolved_target_path[:-1]
                + (("paragraph", target_label),)
            )
            parent_path = resolved_target_path[:-1]
            migration_paths = tuple(
                path
                for migration in suffix_renumbered_paths
                for path in migration
            )
            declared_allowances = (
                *heading_projection_allowances,
                DeclaredMutationAllowance(
                    kind="migration_path",
                    paths=migration_paths,
                    rule_id=(
                        RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value
                    ),
                ),
            )
            created_paths = (resolved_target_path,)
            replaced_paths = ()
            consumed_paths = ()
            renumbered_paths = suffix_renumbered_paths
            if migration_ledger is not None:
                source = rop.resolved_op_source
                effective = (
                    (source.effective or source.enacted)
                    if source is not None
                    else ""
                )
                witness = next(
                    (
                        pathology
                        for pathology in new_pathologies
                        if _new_pathologies_include_recovery_kind(
                            (pathology,),
                            RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
                        )
                    ),
                    RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
                )
                if isinstance(witness, SourcePathology):
                    owner_sequence = (
                        rop.op.lo.sequence
                        if rop.op.lo is not None
                        else 0
                    )
                    witness_detail = {
                        **dict(witness.detail),
                        "owner_op_id": rop.op_id,
                    }
                    # ``ResolvedOp.op.lo`` is the pre-emission template and
                    # commonly has sequence 0.  Do not publish that sentinel
                    # as if it were the emitted operation's ordering; the
                    # timeline export may infer the sequence from the
                    # source-owned versions, or a later producer may bind it.
                    if owner_sequence > 0:
                        witness_detail["owner_operation_sequence"] = owner_sequence
                    witness = dc_replace(
                        witness,
                        detail=witness_detail,
                    )
                for source_path, destination_path in renumbered_paths:
                    migration_ledger.record_renumber(
                        LegalAddress(path=source_path),
                        LegalAddress(path=destination_path),
                        effective=effective,
                        source_statute=rop.resolved_source_statute,
                        witness=witness,
                        identity_discriminator=rop.op_id,
                    )
        elif numeric_replace_insert_target is not None:
            resolved_target_path = numeric_replace_insert_target
            parent_path = resolved_target_path[:-1]
            declared_allowances = (
                *heading_projection_allowances,
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=(resolved_target_path,),
                    rule_id=(
                        RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT.value
                    ),
                ),
            )
            created_paths = (resolved_target_path,)
            replaced_paths = ()
            consumed_paths = ()
            renumbered_paths = ()
        else:
            renumbered_paths = ()
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=event_rop,
            helper="_apply_deterministic_subsection_op",
            outcome="applied" if subsection_result is not state else "failed",
            resolved_target_path=resolved_target_path,
            parent_path=parent_path,
            declared_allowances=declared_allowances,
            used_fallback_tags=event_fallback_tags,
            consumed_paths=consumed_paths,
            created_paths=created_paths,
            replaced_paths=replaced_paths,
            renumbered_paths=renumbered_paths,
            placeholder_created_paths=placeholder_created_paths,
        )
        return subsection_result

    failure_reason = classify_subsection_dispatch_failure(subsection_dispatch_op, sec_node)
    _fail(failure_reason.reason, reason_code=failure_reason.reason_code)
    return state


def _record_unhandled_typed_target_failed_op(
    failed_ops_out: list[FailedOp] | None,
    *,
    rop: ResolvedOp,
    rop_description: str,
    reason: str,
    reason_code: str,
) -> None:
    if failed_ops_out is None:
        return
    failed_ops_out.append(
        FailedOp.from_scope(
            amendment_id=rop.resolved_source_statute,
            description=rop_description,
            action_type=rop.resolved_action_type,
            reason=reason,
            reason_code=reason_code,
            target_section=rop.resolved_target_label,
            target_chapter=rop.resolved_target_scope_chapter_label,
            target_part=rop.resolved_target_scope_part_label,
            target_subsection=rop.resolved_target_subsection_label,
            target_item=rop.resolved_target_item_label,
            target_unit_kind=rop.target_unit_kind,
        )
    )


def _apply_intent_container(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    muutos_ir: IRNode | None,
    *,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    migration_ledger: MigrationLedger | None = None,
    strict_profile: StrictProfile | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    base_ir = ctx.base_ir
    structure_view = _structure_apply_view_for_op(rop)
    mixed_sparse_insert = (
        rop.slot_assignment is not None
        and structure_view.target_paragraph is None
        and structure_view.target_item is None
        and structure_view.target_special is None
        and any(binding.op_type == "INSERT" for binding in rop.slot_assignment.sparse_slot_bindings)
    )
    write_receipts: list[WriteReceipt] = []
    container_result = _apply_container_op(
        state,
        structure_view,
        muutos_ir,
        profile,
        ctx_label,
        base_ir=base_ir,
        standalone_section_targets=standalone_section_targets,
        mixed_sparse_insert=mixed_sparse_insert,
        source_pathologies_out=source_pathologies_out,
        migration_ledger=migration_ledger,
        write_receipts_out=write_receipts,
        replay_history_ops=replay_history_ops,
        findings_out=findings_out,
        strict_profile=strict_profile,
    )
    if container_result is not None:
        # Receipt-first declaration (apply contract §4): when the container
        # helper produced a WriteReceipt — currently the chapter/part INSERT
        # family — the mutation event is DERIVED from the landed footprint,
        # never re-assembled from the nominal target address.
        if write_receipts and container_result is not state:
            receipt = write_receipts[-1]
            _append_observed_write_audit(
                write_audits_out,
                before_ir=state.ir,
                after_ir=container_result.ir,
                receipt=receipt,
            )
            _emit_apply_mutation_event_from_receipt(
                mutation_events_out,
                rop=rop,
                receipt=receipt,
                outcome="applied",
            )
            return container_result
        container_applied = container_result is not state
        resolved_target_path = (
            _target_address_path_for_rop_event(rop, path_hint)
            if container_applied
            else None
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_container_op",
            outcome="applied" if container_applied else "failed",
            resolved_target_path=resolved_target_path,
            parent_path=_parent_path(resolved_target_path),
            created_paths=(resolved_target_path,) if container_applied and rop.resolved_action_type == "INSERT" and resolved_target_path is not None else (),
            # The container helper removes a whole chapter/part; it does not
            # construct a placeholder IR node.  Report the observed
            # consumption regardless of the generic profile flag.  The event
            # is a write witness, not a prediction from configuration.
            removed_paths=(),
            consumed_paths=(resolved_target_path,) if container_applied and rop.resolved_action_type == "REPEAL" and resolved_target_path is not None else (),
            replaced_paths=(resolved_target_path,) if container_applied and rop.resolved_action_type == "REPLACE" and resolved_target_path is not None else (),
        )
        return container_result

    logger.warning("  %s → container intent dispatch: _apply_container_op returned None", ctx_label)
    _emit_apply_op_skipped_witness(
        findings_out,
        rop=rop,
        reason_code="container_op_returned_none",
        failure_reason="_apply_container_op returned None for container intent",
        clause_text=f"container intent target={rop.target_norm}",
    )
    _emit_apply_mutation_event_for_rop(
        mutation_events_out,
        rop=rop,
        helper="_apply_intent_container",
        outcome="skipped",
        resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
        failure_reason="_apply_container_op returned None for container intent",
        reason_code="container_op_returned_none",
    )
    return state


def _apply_intent_replace(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "Replace",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    section_attempt: FiSectionResolverAttempt | None = None,
    cross_ir: IRNode | None = None,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    strict_profile: StrictProfile | None = None,
    path_hint: Path | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    migration_ledger: MigrationLedger | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    from lawvm.core.canonical_intent import FacetTarget, NodeTarget

    muutos_ir = rop.muutos_ir
    match intent.target:
        case FacetTarget(facet=FacetKind.HEADING | FacetKind.INTRO) if _is_container_facet_replace(intent):
            return _apply_intent_container(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case FacetTarget(facet=FacetKind.HEADING | FacetKind.INTRO):
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"item", "subitem", "row", "subsection"}:
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) == "section":
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"chapter", "part"}:
            return _apply_intent_container(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case _:
            reason = f"unhandled Replace target: {type(intent.target).__name__}"
            reason_code = "unhandled_replace_target"
            logger.warning(
                "UNHANDLED_TYPED_TARGET: %s %s — Replace target %r unsupported in Finland apply",
                ctx_label,
                rop.target_norm,
                intent.target,
            )
            _record_unhandled_typed_target_failed_op(
                failed_ops_out,
                rop=rop,
                rop_description=rop_description,
                reason=reason,
                reason_code=reason_code,
            )
            _emit_apply_op_skipped_witness(
                findings_out,
                rop=rop,
                reason_code=reason_code,
                failure_reason=reason,
                clause_text=f"unhandled Replace target type={type(intent.target).__name__}",
            )
            _emit_apply_mutation_event_for_rop(
                mutation_events_out,
                rop=rop,
                helper="_apply_intent_replace",
                outcome="skipped",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
                failure_reason=reason,
                reason_code=reason_code,
            )
            return state


def _required_section_attempt(
    attempt: FiSectionResolverAttempt | None,
) -> FiSectionResolverAttempt:
    """Require the one canonical prefix-state resolver attempt."""

    if type(attempt) is not FiSectionResolverAttempt:
        raise RuntimeError(
            "FI_SECTION_RESOLUTION_REQUIRED: section intent reached apply "
            "without the canonical prefix-state resolver attempt"
        )
    return attempt


def _apply_intent_insert(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "Insert",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    section_attempt: FiSectionResolverAttempt | None = None,
    cross_ir: IRNode | None = None,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    strict_profile: StrictProfile | None = None,
    path_hint: Path | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    migration_ledger: MigrationLedger | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    from lawvm.core.canonical_intent import NodeTarget

    muutos_ir = rop.muutos_ir
    match intent.target:
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"item", "subitem", "row", "subsection"}:
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) == "section":
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"chapter", "part"}:
            return _apply_intent_container(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case _:
            reason = f"unhandled Insert target: {type(intent.target).__name__}"
            reason_code = "unhandled_insert_target"
            logger.warning(
                "UNHANDLED_TYPED_TARGET: %s %s — Insert target %r unsupported in Finland apply",
                ctx_label,
                rop.target_norm,
                intent.target,
            )
            _record_unhandled_typed_target_failed_op(
                failed_ops_out,
                rop=rop,
                rop_description=rop_description,
                reason=reason,
                reason_code=reason_code,
            )
            _emit_apply_op_skipped_witness(
                findings_out,
                rop=rop,
                reason_code=reason_code,
                failure_reason=reason,
                clause_text=f"unhandled Insert target type={type(intent.target).__name__}",
            )
            _emit_apply_mutation_event_for_rop(
                mutation_events_out,
                rop=rop,
                helper="_apply_intent_insert",
                outcome="skipped",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
                failure_reason=reason,
                reason_code=reason_code,
            )
            return state


def _apply_intent_repeal(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "Repeal",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    section_attempt: FiSectionResolverAttempt | None = None,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    strict_profile: StrictProfile | None = None,
    path_hint: Path | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    migration_ledger: MigrationLedger | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    from lawvm.core.canonical_intent import NodeTarget

    muutos_ir = rop.muutos_ir
    match intent.target:
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"item", "subitem", "row", "subsection"}:
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) == "section":
            return _apply_intent_section_level(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                section_attempt=_required_section_attempt(section_attempt),
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
            )
        case NodeTarget(address=addr) if _address_leaf_kind(addr) in {"chapter", "part"}:
            return _apply_intent_container(
                state,
                rop,
                rop_description,
                ctx,
                profile,
                ctx_label,
                muutos_ir,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case _:
            reason = f"unhandled Repeal target: {type(intent.target).__name__}"
            reason_code = "unhandled_repeal_target"
            logger.warning(
                "UNHANDLED_TYPED_TARGET: %s %s — Repeal target %r unsupported in Finland apply",
                ctx_label,
                rop.target_norm,
                intent.target,
            )
            _record_unhandled_typed_target_failed_op(
                failed_ops_out,
                rop=rop,
                rop_description=rop_description,
                reason=reason,
                reason_code=reason_code,
            )
            _emit_apply_op_skipped_witness(
                findings_out,
                rop=rop,
                reason_code=reason_code,
                failure_reason=reason,
                clause_text=f"unhandled Repeal target type={type(intent.target).__name__}",
            )
            _emit_apply_mutation_event_for_rop(
                mutation_events_out,
                rop=rop,
                helper="_apply_intent_repeal",
                outcome="skipped",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
                failure_reason=reason,
                reason_code=reason_code,
            )
            return state


def apply_authorized_atomic_subsection_terminal_relabel(
    state: "ReplayState",
    rop: ResolvedOp,
    authorization: AtomicSubsectionRelabelAuthorization,
    *,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    migration_ledger: MigrationLedger | None = None,
) -> "ReplayState":
    """Apply the terminal member authorized by atomic-wave preflight.

    Only the terminal edge with a proved expired destination reaches this
    helper.  It removes that exact destination and relabels the exact source in
    one immutable section rebuild, deriving the single mutation event from the
    single write receipt.
    """
    from lawvm.core.canonical_intent import Relabel

    proof = authorization.terminal_expired_slot_proof
    intent = rop.intent
    if (
        proof is None
        or authorization.op_id != (rop.op_id or "")
        or not isinstance(intent, Relabel)
        or intent.destination is None
    ):
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_INVALID"
        )
    intent_source_path = intent.source.address.path
    intent_destination_path = intent.destination.address.path
    resolved_source = rop.resolved_target_address
    resolved_destination = rop.resolved_destination_address
    if (
        not intent_source_path
        or not intent_destination_path
        or resolved_source != intent.source.address
        or resolved_destination is None
        or resolved_destination.special
        != intent.destination.address.special
        or resolved_destination.ordinals
        != intent.destination.address.ordinals
        or resolved_destination.root != intent.destination.address.root
        or not resolved_destination.path
        or len(resolved_destination.path)
        > len(intent_destination_path)
        or intent_destination_path[
            -len(resolved_destination.path) :
        ] != resolved_destination.path
        or authorization.source_path[
            -len(intent_source_path) :
        ] != intent_source_path
        or authorization.destination_path[
            -len(intent_destination_path) :
        ] != intent_destination_path
        or proof.target_path != authorization.destination_path
        or authorization.source_path[:-1]
        != authorization.destination_path[:-1]
    ):
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_SCOPE_MISMATCH"
        )
    source = rop.resolved_op_source
    incoming_effective = (
        (source.effective or source.enacted) if source is not None else ""
    )
    if (
        not incoming_effective
        or incoming_effective != proof.incoming_effective
        or incoming_effective < proof.owner_expires
    ):
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_TEMPORAL_MISMATCH"
        )

    parent_path = authorization.source_path[:-1]
    section_node = _tops.resolve(state.ir, parent_path)
    source_node = _tops.resolve(state.ir, authorization.source_path)
    destination_node = _tops.resolve(
        state.ir,
        authorization.destination_path,
    )
    if (
        section_node is None
        or section_node.kind is not IRNodeKind.SECTION
        or source_node is None
        or source_node.kind is not IRNodeKind.SUBSECTION
        or destination_node is None
        or not exact_expired_subsection_proof_matches_live_destination(
            proof,
            destination_node,
        )
    ):
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_LIVE_WITNESS_CHANGED"
        )
    source_label = authorization.source_path[-1][1]
    destination_label = authorization.destination_path[-1][1]
    subsections = [
        child
        for child in section_node.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    if (
        sum(child.label == source_label for child in subsections) != 1
        or sum(child.label == destination_label for child in subsections) != 1
    ):
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_OCCUPANCY_CHANGED"
        )

    relabelled = _relabel_subsection_ir(source_node, destination_label)
    rebuilt_subsections = [
        (
            relabelled
            if child is source_node
            else child
        )
        for child in subsections
        if child is not destination_node
    ]
    rebuilt_subsections = _move_relabeled_sibling_to_insert_sorted_index(
        rebuilt_subsections,
        relabelled,
    )
    rebuilt_section = _rebuild_section_with_subsections_ir(
        section_node,
        rebuilt_subsections,
    )
    new_ir = _tops.replace_at(state.ir, parent_path, rebuilt_section)
    landed_node = _tops.resolve(
        new_ir,
        authorization.destination_path,
    )
    if landed_node != relabelled:
        raise RuntimeError(
            "FI_ATOMIC_SUBSECTION_RELABEL_TERMINAL_LANDING_MISMATCH"
        )

    recovery_kind = (
        RecoveryKind.SUBSECTION_RELABEL_EXPIRED_TEMPORARY_DESTINATION_CONSUME
    )
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="_apply_intent_relabel",
        action=rop.resolved_action_type.lower(),
        bound_target_path=_required_tree_path(authorization.source_path),
        landed_primary_path=_required_tree_path(
            authorization.destination_path
        ),
        removed_paths=(
            _required_tree_path(authorization.destination_path),
        ),
        renumbered_paths=(
            (
                _required_tree_path(authorization.source_path),
                _required_tree_path(authorization.destination_path),
            ),
        ),
        recovery_rule_ids=(recovery_kind.value,),
        migration_rule_ids=(_SUBSECTION_RELABEL_MIGRATION_RULE_ID,),
        pre_hashes={
            receipt_address_string(authorization.source_path):
            structural_subtree_hash(source_node),
            receipt_address_string(authorization.destination_path):
            structural_subtree_hash(destination_node),
        },
        post_hashes={
            receipt_address_string(authorization.source_path): "",
            receipt_address_string(authorization.destination_path):
            structural_subtree_hash(landed_node),
        },
    )
    _emit_apply_mutation_event_from_receipt(
        mutation_events_out,
        receipt=receipt,
        rop=rop,
        outcome="applied",
    )
    if findings_out is not None:
        findings_out.append(
            Finding(
                kind=(
                    "APPLY.ATOMIC_SUBSECTION_RELABEL_"
                    "EXPIRED_TERMINAL_CONSUMED"
                ),
                role="observation",
                stage="apply",
                blocking=False,
                source_statute=rop.resolved_source_statute,
                detail={
                    "message": (
                        "Atomic subsection relabel consumed an exact expired "
                        "temporary terminal destination."
                    ),
                    "rule_id": FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID,
                    "recovery_kind": recovery_kind,
                    "op_id": rop.op_id or "",
                    "wave_id": authorization.wave_id,
                    "source_path": [
                        list(step) for step in authorization.source_path
                    ],
                    "destination_path": [
                        list(step) for step
                        in authorization.destination_path
                    ],
                    "owner_op_id": proof.owner_op_id,
                    "owner_source_statute": proof.owner_source_statute,
                    "owner_effective": proof.owner_effective,
                    "owner_expires": proof.owner_expires,
                    "incoming_effective": proof.incoming_effective,
                    "owner_payload_hash": proof.owner_payload_hash,
                },
            )
        )
    if migration_ledger is not None:
        migration_ledger.record_renumber(
            LegalAddress(path=authorization.source_path),
            LegalAddress(path=authorization.destination_path),
            effective=incoming_effective,
            source_statute=rop.resolved_source_statute,
            witness=recovery_kind,
        )
    return state.with_ir(new_ir)


def _relabel_section_candidates(
    state: "ReplayState",
    section_label: str,
    chapter_label: str | None,
    part_label: str | None,
) -> tuple[Path, ...]:
    """Return every physically scoped section matching the canonical parent."""

    chapter_key = (
        normalized_label_key(chapter_label)
        if chapter_label is not None
        else None
    )
    return tuple(
        dict.fromkeys(
            path
            for path in section_paths_for_label(
                state.provision_index,
                section_label,
                target_part=part_label,
            )
            if chapter_key is None
            or any(
                kind == "chapter"
                and normalized_label_key(label) == chapter_key
                for kind, label in path
            )
        )
    )


def _apply_intent_relabel(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "Relabel",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    migration_ledger: MigrationLedger | None = None,
    strict_profile: StrictProfile | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    def _emit_relabel_skip(
        *,
        reason_tag: str,
        failure_reason: str,
        resolved_target_path: TreePath | None,
    ) -> None:
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=reason_tag,
            failure_reason=failure_reason,
            clause_text=f"relabel source={rop.target_norm} reason_tag={reason_tag}",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_relabel",
            outcome="skipped",
            resolved_target_path=resolved_target_path,
            used_fallback_tags=("APPLY.RELABEL_SKIPPED", reason_tag),
            failure_reason=failure_reason,
            reason_code=reason_tag,
        )

    def _emit_relabel_failure(
        *,
        reason_code: str,
        failure_reason: str,
        resolved_target_path: TreePath | None,
    ) -> None:
        if failed_ops_out is not None:
            failed_ops_out.append(
                FailedOp.from_scope(
                    amendment_id=rop.resolved_source_statute,
                    description=rop_description,
                    action_type=rop.resolved_action_type,
                    reason=failure_reason,
                    reason_code=reason_code,
                    target_section=rop.resolved_target_label,
                    target_chapter=rop.resolved_target_scope_chapter_label,
                    target_part=rop.resolved_target_scope_part_label,
                    target_subsection=rop.resolved_target_subsection_label,
                    target_item=rop.resolved_target_item_label,
                    target_unit_kind=rop.target_unit_kind,
                )
            )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_relabel",
            outcome="failed",
            resolved_target_path=resolved_target_path,
            failure_reason=failure_reason,
            reason_code=reason_code,
        )

    dest_label = (
        intent.destination.address.leaf_label()
        if intent.destination is not None and intent.destination.address.path
        else None
    )

    source_unit_kind = _relabel_source_unit_kind(intent)

    if dest_label and source_unit_kind in {"chapter", "part"}:
        kind = source_unit_kind
        src_path = None
        part_scoped_prefix: Path | None = None
        if source_unit_kind == "chapter":
            part_label = rop.resolved_target_scope_part_label
            if part_label and rop.target_norm:
                part_scoped_prefix = (
                    ("part", part_label),
                    ("chapter", rop.target_norm),
                )
        elif source_unit_kind == "part" and rop.target_norm:
            part_scoped_prefix = (("part", rop.target_norm),)
        if (
            part_scoped_prefix is not None
            and _tops.resolve(state.ir, part_scoped_prefix) is not None
        ):
            # A resolved part-qualified path is the target. Do not replace it
            # with a shorter address or path-hint prefix.
            src_path = part_scoped_prefix
        elif part_scoped_prefix is not None:
            src_path = None
        else:
            resolved_prefixes = _resolved_container_relabel_prefixes(
                state,
                kind=kind,
                target_norm=rop.target_norm,
                candidates=(
                    (("chapter", rop.target_norm),)
                    if source_unit_kind == "chapter" and rop.target_norm
                    else None,
                    rop.resolved_target_address.path
                    if rop.resolved_target_address is not None
                    else None,
                    path_hint,
                ),
            )
            if len(resolved_prefixes) > 1:
                reason = (
                    f"source container {source_unit_kind}:{rop.target_norm} has "
                    f"{len(resolved_prefixes)} physical matches"
                )
                _emit_relabel_failure(
                    reason_code="source_container_ambiguous",
                    failure_reason=reason,
                    resolved_target_path=_target_address_path_for_rop_event(
                        rop,
                        path_hint,
                    ),
                )
                return state
            src_path = resolved_prefixes[0] if resolved_prefixes else None
        if src_path is not None:
            node = _tops.resolve(state.ir, src_path)
            if node is not None:
                renamed = (
                    _relabel_chapter_ir(node, dest_label)
                    if source_unit_kind == "chapter"
                    else IRNode(
                        kind=node.kind,
                        label=dest_label,
                        text=node.text,
                        attrs=dict(node.attrs),
                        children=tuple(node.children),
                    )
                )
                logger.debug("  %s → Relabel container %s → %s", ctx_label, rop.target_norm, dest_label)
                landed_path = src_path[:-1] + ((source_unit_kind, dest_label),)
                new_ir = _tops.replace_at(state.ir, src_path, renamed)
                landed_node = _tops.resolve(new_ir, landed_path)
                if landed_node is None:
                    raise RuntimeError(f"container relabel landed path disappeared: {landed_path!r}")
                receipt = _build_relabel_write_receipt(
                    rop=rop,
                    src_path=src_path,
                    landed_path=landed_path,
                    source_node=node,
                    landed_node=landed_node,
                    migration_rule_id=_container_relabel_migration_rule_id(source_unit_kind),
                )
                _append_observed_write_audit(
                    write_audits_out,
                    before_ir=state.ir,
                    after_ir=new_ir,
                    receipt=receipt,
                )
                _emit_apply_mutation_event_from_receipt(
                    mutation_events_out,
                    receipt=receipt,
                    rop=rop,
                    outcome="applied",
                )
                if migration_ledger is not None:
                    source = rop.resolved_op_source
                    effective = (source.effective or source.enacted) if source is not None else ""
                    migration_ledger.record_renumber(
                        LegalAddress(path=src_path),
                        LegalAddress(path=landed_path),
                        effective=effective,
                        source_statute=rop.resolved_source_statute,
                    )
                return state.with_ir(new_ir)
        logger.debug(
            "  %s → Relabel container %s not found (absent — may have been renamed already)", ctx_label, rop.target_norm
        )
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code="source_container_missing",
            failure_reason=f"source container {source_unit_kind}:{rop.target_norm} not found",
            clause_text=f"relabel source_container_missing kind={source_unit_kind} label={rop.target_norm}",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_relabel",
            outcome="skipped",
            resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            used_fallback_tags=("APPLY.RELABEL_SKIPPED", "source_container_missing"),
            failure_reason=f"source container {source_unit_kind}:{rop.target_norm} not found",
            reason_code="source_container_missing",
        )
        return state

    if dest_label and source_unit_kind == "section":
        dest_path = intent.destination.address.path if intent.destination is not None else ()
        lookup_scope = rop.resolved_section_lookup_scope_view
        source_target_chapter = lookup_scope.target_chapter
        source_target_part = lookup_scope.target_part
        dest_chapter = next((lbl for kind, lbl in dest_path if kind == "chapter"), None) or rop.resolved_target_scope_chapter_label
        dest_part = next((lbl for kind, lbl in dest_path if kind == "part"), None) or lookup_scope.target_part
        src_path = state.find_section_path(
            lookup_scope.target_norm,
            lookup_scope.target_chapter,
            lookup_scope.target_part,
        )
        if src_path is not None:
            node = _tops.resolve(state.ir, src_path)
            if node is not None:
                if dest_chapter == source_target_chapter and dest_part == source_target_part:
                    parent_path: Path = src_path[:-1]
                else:
                    destination_parent = _resolve_section_relabel_destination_parent(
                        state.ir,
                        chapter_label=dest_chapter,
                        part_label=dest_part,
                    )
                    if destination_parent.reason_code is not None:
                        _emit_relabel_failure(
                            reason_code=destination_parent.reason_code,
                            failure_reason=(
                                destination_parent.failure_reason
                                or "section relabel destination parent refused"
                            ),
                            resolved_target_path=cast(
                                TreePath,
                                _path_to_tuple(src_path),
                            ),
                        )
                        return state
                    if destination_parent.path is None:
                        raise AssertionError("invariant violated: destination_parent.path is not None")
                    parent_path = destination_parent.path
                without_source = _tops.remove_at(state.ir, src_path)
                parent_node = _tops.resolve(without_source, parent_path)
                existing_dest = _tops.find(parent_node, "section", dest_label) if parent_node is not None else None
                if existing_dest is not None:
                    logger.debug(
                        "  %s → Relabel section %s -> %s skipped (destination already exists)",
                        ctx_label,
                        rop.target_norm,
                        dest_label,
                    )
                    _emit_relabel_skip(
                        reason_tag="destination_exists",
                        failure_reason=f"destination section {dest_label} already exists",
                        resolved_target_path=cast(TreePath, _path_to_tuple(src_path)),
                    )
                    return state
                relabelled = _relabel_section_ir(node, dest_label)
                logger.debug(
                    "  %s → Relabel section %s -> %s%s",
                    ctx_label,
                    rop.target_norm,
                    dest_label,
                    f" in chapter {dest_chapter}" if dest_chapter else "",
                )
                landed_path = parent_path + (("section", dest_label),)
                new_ir = _tops.insert_sorted(without_source, parent_path, relabelled)
                landed_node = _tops.resolve(new_ir, landed_path)
                if landed_node is None:
                    raise RuntimeError(f"section relabel landed path disappeared: {landed_path!r}")
                receipt = _build_relabel_write_receipt(
                    rop=rop,
                    src_path=src_path,
                    landed_path=landed_path,
                    source_node=node,
                    landed_node=landed_node,
                    migration_rule_id=_SECTION_RELABEL_MIGRATION_RULE_ID,
                )
                _append_observed_write_audit(
                    write_audits_out,
                    before_ir=state.ir,
                    after_ir=new_ir,
                    receipt=receipt,
                )
                _emit_apply_mutation_event_from_receipt(
                    mutation_events_out,
                    receipt=receipt,
                    rop=rop,
                    outcome="applied",
                )
                if migration_ledger is not None:
                    source = rop.resolved_op_source
                    effective = (source.effective or source.enacted) if source is not None else ""
                    migration_ledger.record_renumber(
                        LegalAddress(path=src_path),
                        LegalAddress(path=landed_path),
                        effective=effective,
                        source_statute=rop.resolved_source_statute,
                    )
                return state.with_ir(new_ir)
        logger.debug(
            "  %s → Relabel section %s not found (absent — may have been renamed already)", ctx_label, rop.target_norm
        )
        _emit_relabel_skip(
            reason_tag="source_section_missing",
            failure_reason=f"source section {rop.target_norm} not found",
            resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
        )
        return state

    if dest_label and source_unit_kind == "subsection":
        source_path = intent.source.address.path
        source_section = next((lbl for kind, lbl in source_path if kind == "section"), None)
        source_chapter = next((lbl for kind, lbl in source_path if kind == "chapter"), None)
        source_part = next((lbl for kind, lbl in source_path if kind == "part"), None)
        source_subsection = intent.source.address.leaf_label()

        dest_path = intent.destination.address.path if intent.destination is not None else ()
        dest_section = next((lbl for kind, lbl in dest_path if kind == "section"), None) or source_section
        dest_chapter = next((lbl for kind, lbl in dest_path if kind == "chapter"), None) or source_chapter
        dest_part = next((lbl for kind, lbl in dest_path if kind == "part"), None) or source_part

        if source_section is None or dest_section != source_section or dest_chapter != source_chapter or dest_part != source_part:
            logger.warning(
                "RELABEL_UNHANDLED: %s %s — subsection relabel across parent boundaries not yet implemented",
                rop.resolved_action_type,
                rop.target_norm,
            )
            _emit_relabel_skip(
                reason_tag="cross_parent_unimplemented",
                failure_reason="subsection relabel across parent boundaries not yet implemented",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            )
            return state

        section_candidates = _relabel_section_candidates(
            state,
            source_section,
            source_chapter,
            source_part,
        )
        if len(section_candidates) != 1:
            reason = (
                f"source section {source_section} not found for subsection relabel"
                if not section_candidates
                else (
                    f"source section {source_section} has "
                    f"{len(section_candidates)} physical matches for "
                    "subsection relabel"
                )
            )
            if section_candidates:
                _emit_relabel_failure(
                    reason_code="source_section_ambiguous",
                    failure_reason=reason,
                    resolved_target_path=_target_address_path_for_rop_event(
                        rop,
                        path_hint,
                    ),
                )
            else:
                _emit_relabel_skip(
                    reason_tag="source_section_missing",
                    failure_reason=reason,
                    resolved_target_path=_target_address_path_for_rop_event(
                        rop,
                        path_hint,
                    ),
                )
            return state
        section_path = section_candidates[0]
        section_node = _tops.resolve(state.ir, section_path)
        if section_node is None:
            return state

        subsections = [child for child in section_node.children if child.kind is IRNodeKind.SUBSECTION]
        source_idx = next((idx for idx, child in enumerate(subsections) if child.label == source_subsection), None)
        if source_idx is None:
            destination_payload = bound_renumber_destination_payload(
                rop,
                destination_label=dest_label,
            )
            destination_exists = any(
                child.label == dest_label for child in subsections
            )
            if destination_payload is not None and destination_exists:
                _emit_relabel_skip(
                    reason_tag="destination_exists",
                    failure_reason=(
                        f"destination subsection {dest_label} already exists"
                    ),
                    resolved_target_path=cast(
                        TreePath,
                        _path_to_tuple(section_path),
                    ),
                )
                return state
            if destination_payload is not None:
                source_subsection_path = section_path + (
                    ("subsection", source_subsection),
                )
                landed_subsection_path = section_path + (
                    ("subsection", dest_label),
                )
                source = rop.resolved_op_source
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_renumber_destination_payload_source_absent_pathology(
                            source_statute=rop.resolved_source_statute,
                            op_id=rop.op_id or "",
                            source_path=source_subsection_path,
                            destination_path=landed_subsection_path,
                            payload_slot_label=destination_payload.label or "",
                            source_clause=(
                                source.raw_text if source is not None else ""
                            ),
                        )
                    )
                if strict_profile is not None:
                    _emit_relabel_skip(
                        reason_tag=(
                            _RENUMBER_DESTINATION_PAYLOAD_STRICT_REJECT_REASON_CODE
                        ),
                        failure_reason=(
                            "strict replay withheld the payload-backed "
                            f"subsection renumber {source_subsection} -> "
                            f"{dest_label} because the declared source "
                            "subsection is absent from the live tree"
                        ),
                        resolved_target_path=cast(
                            TreePath,
                            _path_to_tuple(section_path),
                        ),
                    )
                    return state

                landed_subsection_node = _relabel_subsection_ir(
                    destination_payload,
                    dest_label,
                )
                rebuilt_subsections = _move_relabeled_sibling_to_insert_sorted_index(
                    [*subsections, landed_subsection_node],
                    landed_subsection_node,
                )
                rebuilt_section = _rebuild_section_with_subsections_ir(
                    section_node,
                    rebuilt_subsections,
                )
                receipt = WriteReceipt(
                    op_id=rop.op_id or "",
                    helper="_apply_intent_relabel",
                    action=rop.resolved_action_type.lower(),
                    bound_target_path=source_subsection_path,
                    landed_primary_path=landed_subsection_path,
                    created_paths=(landed_subsection_path,),
                    renumbered_paths=(
                        (
                            source_subsection_path,
                            landed_subsection_path,
                        ),
                    ),
                    recovery_rule_ids=(
                        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
                    ),
                    migration_rule_ids=(
                        _SUBSECTION_RELABEL_MIGRATION_RULE_ID,
                    ),
                    pre_hashes={
                        receipt_address_string(source_subsection_path): "",
                        receipt_address_string(landed_subsection_path): "",
                    },
                    post_hashes={
                        receipt_address_string(source_subsection_path): "",
                        receipt_address_string(
                            landed_subsection_path
                        ): structural_subtree_hash(landed_subsection_node),
                    },
                )
                new_ir = _tops.replace_at(
                    state.ir,
                    section_path,
                    rebuilt_section,
                )
                _append_observed_write_audit(
                    write_audits_out,
                    before_ir=state.ir,
                    after_ir=new_ir,
                    receipt=receipt,
                )
                _emit_apply_mutation_event_from_receipt(
                    mutation_events_out,
                    receipt=receipt,
                    rop=rop,
                    outcome="applied",
                )
                if migration_ledger is not None:
                    effective = (
                        (source.effective or source.enacted)
                        if source is not None
                        else ""
                    )
                    migration_ledger.record_renumber(
                        LegalAddress(path=source_subsection_path),
                        LegalAddress(path=landed_subsection_path),
                        effective=effective,
                        source_statute=rop.resolved_source_statute,
                        witness=(
                            FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
                        ),
                    )
                return state.with_ir(new_ir)
            _emit_relabel_skip(
                reason_tag="source_subsection_missing",
                failure_reason=f"source subsection {source_subsection} not found",
                resolved_target_path=cast(TreePath, _path_to_tuple(section_path)),
            )
            return state
        if any(child.label == dest_label for idx, child in enumerate(subsections) if idx != source_idx):
            _emit_relabel_skip(
                reason_tag="destination_exists",
                failure_reason=f"destination subsection {dest_label} already exists",
                resolved_target_path=cast(TreePath, _path_to_tuple(section_path)),
            )
            return state

        rebuilt_subsections = list(subsections)
        source_subsection_node = rebuilt_subsections[source_idx]
        relabelled_subsection = _relabel_subsection_ir(source_subsection_node, dest_label)
        rebuilt_subsections[source_idx] = relabelled_subsection
        rebuilt_subsections = _move_relabeled_sibling_to_insert_sorted_index(
            rebuilt_subsections,
            relabelled_subsection,
        )
        rebuilt_section = _rebuild_section_with_subsections_ir(section_node, rebuilt_subsections)

        source_subsection_path = section_path + (("subsection", source_subsection),)
        landed_subsection_path = section_path + (("subsection", dest_label),)
        landed_subsection_node = next(
            child for child in rebuilt_subsections if child.kind is IRNodeKind.SUBSECTION and child.label == dest_label
        )
        receipt = _build_relabel_write_receipt(
            rop=rop,
            src_path=source_subsection_path,
            landed_path=landed_subsection_path,
            source_node=source_subsection_node,
            landed_node=landed_subsection_node,
            migration_rule_id=_SUBSECTION_RELABEL_MIGRATION_RULE_ID,
        )
        new_ir = _tops.replace_at(state.ir, section_path, rebuilt_section)
        _append_observed_write_audit(
            write_audits_out,
            before_ir=state.ir,
            after_ir=new_ir,
            receipt=receipt,
        )
        _emit_apply_mutation_event_from_receipt(
            mutation_events_out,
            receipt=receipt,
            rop=rop,
            outcome="applied",
        )
        if migration_ledger is not None:
            source = rop.resolved_op_source
            effective = (source.effective or source.enacted) if source is not None else ""
            migration_ledger.record_renumber(
                LegalAddress(path=source_subsection_path),
                LegalAddress(path=landed_subsection_path),
                effective=effective,
                source_statute=rop.resolved_source_statute,
            )
        return state.with_ir(new_ir)

    if dest_label and source_unit_kind == "item":
        source_path = intent.source.address.path
        source_section = next((lbl for kind, lbl in source_path if kind == "section"), None)
        source_chapter = next((lbl for kind, lbl in source_path if kind == "chapter"), None)
        source_part = next((lbl for kind, lbl in source_path if kind == "part"), None)
        source_subsection = next((lbl for kind, lbl in source_path if kind == "subsection"), None)
        source_item = intent.source.address.leaf_label()

        dest_path = intent.destination.address.path if intent.destination is not None else ()
        dest_section = next((lbl for kind, lbl in dest_path if kind == "section"), None) or source_section
        dest_chapter = next((lbl for kind, lbl in dest_path if kind == "chapter"), None) or source_chapter
        dest_part = next((lbl for kind, lbl in dest_path if kind == "part"), None) or source_part
        dest_subsection = next((lbl for kind, lbl in dest_path if kind == "subsection"), None) or source_subsection

        if (
            source_section is None
            or source_subsection is None
            or dest_section != source_section
            or dest_chapter != source_chapter
            or dest_part != source_part
            or dest_subsection != source_subsection
        ):
            logger.warning(
                "RELABEL_UNHANDLED: %s %s — item relabel across parent boundaries not yet implemented",
                rop.resolved_action_type,
                rop.target_norm,
            )
            _emit_relabel_skip(
                reason_tag="cross_parent_unimplemented",
                failure_reason="item relabel across parent boundaries not yet implemented",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            )
            return state

        section_candidates = _relabel_section_candidates(
            state,
            source_section,
            source_chapter,
            source_part,
        )
        if len(section_candidates) != 1:
            reason = (
                f"source section {source_section} not found for item relabel"
                if not section_candidates
                else (
                    f"source section {source_section} has "
                    f"{len(section_candidates)} physical matches for "
                    "item relabel"
                )
            )
            if section_candidates:
                _emit_relabel_failure(
                    reason_code="source_section_ambiguous",
                    failure_reason=reason,
                    resolved_target_path=_target_address_path_for_rop_event(
                        rop,
                        path_hint,
                    ),
                )
            else:
                _emit_relabel_skip(
                    reason_tag="source_section_missing",
                    failure_reason=reason,
                    resolved_target_path=_target_address_path_for_rop_event(
                        rop,
                        path_hint,
                    ),
                )
            return state
        section_path = section_candidates[0]
        section_node = _tops.resolve(state.ir, section_path)
        if section_node is None:
            return state

        subsections = [child for child in section_node.children if child.kind is IRNodeKind.SUBSECTION]
        sub_idx = next(
            (idx for idx, child in enumerate(subsections) if child.label == source_subsection),
            None,
        )
        if sub_idx is None:
            _emit_relabel_skip(
                reason_tag="source_subsection_missing",
                failure_reason=f"source subsection {source_subsection} not found for item relabel",
                resolved_target_path=cast(TreePath, _path_to_tuple(section_path)),
            )
            return state
        subsection_node = subsections[sub_idx]
        subsection_path = section_path + (("subsection", source_subsection),)

        items = [child for child in subsection_node.children if child.kind is IRNodeKind.PARAGRAPH]
        source_item_idx = next(
            (idx for idx, child in enumerate(items) if child.label == source_item),
            None,
        )
        if source_item_idx is None:
            _emit_relabel_skip(
                reason_tag="source_item_missing",
                failure_reason=f"source item {source_item} not found",
                resolved_target_path=cast(TreePath, _path_to_tuple(subsection_path)),
            )
            return state
        if any(child.label == dest_label for idx, child in enumerate(items) if idx != source_item_idx):
            _emit_relabel_skip(
                reason_tag="destination_exists",
                failure_reason=f"destination item {dest_label} already exists",
                resolved_target_path=cast(TreePath, _path_to_tuple(subsection_path)),
            )
            return state

        rebuilt_items = list(items)
        source_item_node = rebuilt_items[source_item_idx]
        relabelled_item = _relabel_item_ir(source_item_node, dest_label)
        rebuilt_items[source_item_idx] = relabelled_item
        rebuilt_items = _move_relabeled_sibling_to_insert_sorted_index(
            rebuilt_items,
            relabelled_item,
        )
        rebuilt_subsection = _rebuild_subsection_with_items_ir(subsection_node, rebuilt_items)

        rebuilt_subsections = list(subsections)
        rebuilt_subsections[sub_idx] = rebuilt_subsection
        rebuilt_section = _rebuild_section_with_subsections_ir(section_node, rebuilt_subsections)

        source_item_path = subsection_path + (("item", source_item),)
        landed_item_path = subsection_path + (("item", dest_label),)
        landed_item_node = next(
            child for child in rebuilt_items if child.kind is IRNodeKind.PARAGRAPH and child.label == dest_label
        )
        receipt = _build_relabel_write_receipt(
            rop=rop,
            src_path=source_item_path,
            landed_path=landed_item_path,
            source_node=source_item_node,
            landed_node=landed_item_node,
            migration_rule_id=_ITEM_RELABEL_MIGRATION_RULE_ID,
        )
        new_ir = _tops.replace_at(state.ir, section_path, rebuilt_section)
        _append_observed_write_audit(
            write_audits_out,
            before_ir=state.ir,
            after_ir=new_ir,
            receipt=receipt,
        )
        _emit_apply_mutation_event_from_receipt(
            mutation_events_out,
            receipt=receipt,
            rop=rop,
            outcome="applied",
        )
        if migration_ledger is not None:
            source = rop.resolved_op_source
            effective = (source.effective or source.enacted) if source is not None else ""
            migration_ledger.record_renumber(
                LegalAddress(path=source_item_path),
                LegalAddress(path=landed_item_path),
                effective=effective,
                source_statute=rop.resolved_source_statute,
            )
        return state.with_ir(new_ir)

    logger.warning(
        "RELABEL_UNHANDLED: %s %s — Relabel target kind %r not yet implemented",
        rop.resolved_action_type,
        rop.target_norm,
        source_unit_kind,
    )
    _emit_relabel_skip(
        reason_tag="target_kind_unimplemented",
        failure_reason=f"Relabel target kind {source_unit_kind!r} not yet implemented",
        resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
    )
    return state


def _apply_intent_move(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "Move",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    failed_ops_out: list[FailedOp] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    migration_ledger: MigrationLedger | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> "ReplayState":
    source_addr = intent.source.address
    dest_parent_path = intent.destination_parent.path

    source_leaf_kind = source_addr.leaf_kind()
    source_leaf_label = source_addr.leaf_label()
    if not source_leaf_kind or not source_leaf_label:
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_MOVE_SKIP_REASON_CODES["source_address_empty"],
            failure_reason="Move source address is empty",
            clause_text=f"move source address path={source_addr.path}",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_move",
            outcome="skipped",
            resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            failure_reason="Move source address is empty",
            reason_code=_MOVE_SKIP_REASON_CODES["source_address_empty"],
        )
        return state

    source_part = next((lbl for kind, lbl in source_addr.path if kind == "part"), None)
    source_chapter = next((lbl for kind, lbl in source_addr.path if kind == "chapter"), None)
    if source_leaf_kind == "section":
        src_path = state.find_section_path(source_leaf_label, source_chapter, source_part)
    else:
        source_paths = _non_section_move_source_paths(state.ir, tuple(source_addr.path))
        if len(source_paths) > 1:
            failure_reason = (
                f"source {source_leaf_kind}:{source_leaf_label} has "
                f"{len(source_paths)} physical matches for the source address"
            )
            if failed_ops_out is not None:
                failed_ops_out.append(
                    FailedOp.from_scope(
                        amendment_id=rop.resolved_source_statute,
                        description=rop_description,
                        action_type=rop.resolved_action_type,
                        reason=failure_reason,
                        reason_code="source_address_ambiguous",
                        target_section=rop.resolved_target_label,
                        target_chapter=rop.resolved_target_scope_chapter_label,
                        target_part=rop.resolved_target_scope_part_label,
                        target_subsection=rop.resolved_target_subsection_label,
                        target_item=rop.resolved_target_item_label,
                        target_unit_kind=rop.target_unit_kind,
                    )
                )
            _emit_apply_mutation_event_for_rop(
                mutation_events_out,
                rop=rop,
                helper="_apply_intent_move",
                outcome="failed",
                resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
                failure_reason=failure_reason,
                reason_code="source_address_ambiguous",
            )
            return state
        src_path = source_paths[0] if source_paths else None

    if src_path is None:
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_MOVE_SKIP_REASON_CODES["source_not_found"],
            failure_reason=f"source {source_leaf_kind}:{source_leaf_label} not found",
            clause_text=f"move source {source_leaf_kind}:{source_leaf_label} not found in tree",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_move",
            outcome="skipped",
            resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            failure_reason=f"source {source_leaf_kind}:{source_leaf_label} not found",
            reason_code=_MOVE_SKIP_REASON_CODES["source_not_found"],
        )
        return state

    node = _tops.resolve(state.ir, src_path)
    if node is None:
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_MOVE_SKIP_REASON_CODES["source_resolved_none"],
            failure_reason=f"source {source_leaf_kind}:{source_leaf_label} could not be resolved",
            clause_text=f"move source {source_leaf_kind}:{source_leaf_label} path-resolved to None",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_move",
            outcome="skipped",
            resolved_target_path=cast(TreePath, _path_to_tuple(src_path)),
            failure_reason=f"source {source_leaf_kind}:{source_leaf_label} could not be resolved",
            reason_code=_MOVE_SKIP_REASON_CODES["source_resolved_none"],
        )
        return state

    # Legal addresses omit the optional unlabeled body ``hcontainer`` while
    # tree writes need its concrete storage coordinate.  Reuse the exact
    # receipt/mutation-proof bridge: it accepts only one direct or one
    # single-wrapper match and rejects duplicate/ambiguous coordinates.
    destination_parent_storage_path = (
        _qualify_canonical_receipt_storage_path(
            state.ir,
            dest_parent_path,
        )
    )
    destination_node = (
        _tops.resolve(state.ir, destination_parent_storage_path)
        if destination_parent_storage_path is not None
        else None
    )
    if destination_node is None:
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_MOVE_SKIP_REASON_CODES["destination_parent_not_found"],
            failure_reason=f"destination parent {'/'.join(f'{k}:{v}' for k, v in dest_parent_path) or '<root>'} not found",
            clause_text=f"move destination parent path={dest_parent_path} not found",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_move",
            outcome="skipped",
            resolved_target_path=cast(TreePath, _path_to_tuple(src_path)),
            failure_reason=f"destination parent {'/'.join(f'{k}:{v}' for k, v in dest_parent_path) or '<root>'} not found",
            reason_code=_MOVE_SKIP_REASON_CODES["destination_parent_not_found"],
        )
        return state

    if any(child.kind == node.kind and child.label == node.label for child in destination_node.children):
        _emit_apply_op_skipped_witness(
            findings_out,
            rop=rop,
            reason_code=_MOVE_SKIP_REASON_CODES["destination_exists"],
            failure_reason=f"destination already contains {node.kind.value}:{node.label}",
            clause_text=f"move destination already contains kind={node.kind.value} label={node.label}",
        )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_intent_move",
            outcome="skipped",
            resolved_target_path=cast(TreePath, _path_to_tuple(src_path)),
            failure_reason=f"destination already contains {node.kind.value}:{node.label}",
            reason_code=_MOVE_SKIP_REASON_CODES["destination_exists"],
        )
        return state

    if destination_parent_storage_path is None:
        raise AssertionError("invariant violated: destination_parent_storage_path is not None")
    destination_path = destination_parent_storage_path + (
        (source_leaf_kind, source_leaf_label),
    )
    destination_legal_path = dest_parent_path + (
        (source_leaf_kind, source_leaf_label),
    )
    moved_ir = _tops.remove_at(state.ir, src_path)
    moved_ir = _tops.insert_sorted(
        moved_ir,
        destination_parent_storage_path,
        node,
    )

    if migration_ledger is not None:
        source = rop.resolved_op_source
        effective = (source.effective or source.enacted) if source is not None else ""
        destination_address = LegalAddress(
            path=destination_legal_path,
            special=source_addr.special,
        )
        migration_ledger.record_move(
            source_addr,
            destination_address,
            effective=effective,
            source_statute=rop.resolved_source_statute,
        )

    source_tree_path = _required_tree_path(src_path)
    destination_tree_path = _required_tree_path(destination_path)
    source_receipt_addr = receipt_address_string(source_tree_path)
    destination_receipt_addr = receipt_address_string(destination_tree_path)
    landed_node = _tops.resolve(moved_ir, destination_path)
    receipt = WriteReceipt(
        op_id=rop.op_id or "",
        helper="_apply_intent_move",
        action=rop.resolved_action_type.lower(),
        bound_target_path=source_tree_path,
        landed_primary_path=destination_tree_path,
        renumbered_paths=((source_tree_path, destination_tree_path),),
        migration_rule_ids=(_MOVE_REPARENT_MIGRATION_RULE_ID,),
        pre_hashes={
            source_receipt_addr: structural_subtree_hash(node),
            destination_receipt_addr: structural_subtree_hash(_tops.resolve(state.ir, destination_path)),
        },
        post_hashes={
            source_receipt_addr: "",
            destination_receipt_addr: structural_subtree_hash(landed_node),
        },
    )
    _append_observed_write_audit(
        write_audits_out,
        before_ir=state.ir,
        after_ir=moved_ir,
        receipt=receipt,
    )
    _emit_apply_mutation_event_from_receipt(
        mutation_events_out,
        receipt=receipt,
        outcome="applied",
        rop=rop,
    )
    return state.with_ir(moved_ir)


def _apply_canonical_intent(
    state: "ReplayState",
    rop: ResolvedOp,
    rop_description: str,
    intent: "CanonicalIntent",
    ctx: "StatuteContext",
    profile: ReplayProfile,
    ctx_label: str,
    *,
    cross_ir: IRNode | None = None,
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    migration_ledger: MigrationLedger | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    strict_profile: StrictProfile | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
    section_attempt_recorder: FiSectionResolverAttemptRecorder | None = None,
    section_attempt_prepared: FiSectionResolverAttempt | None = None,
    section_attempts_out: list[FiSectionResolverAttempt] | None = None,
) -> "ReplayState":
    from lawvm.core.canonical_intent import Replace, Insert, Repeal, Relabel, Move, TextPatch

    def _fail(reason: str, *, reason_code: str = "") -> None:
        replay_print(f"  {ctx_label} → FAILED ({reason})")
        if failed_ops_out is not None:
            failed_ops_out.append(
                FailedOp.from_scope(
                    amendment_id=rop.resolved_source_statute,
                    description=rop_description,
                    action_type=rop.resolved_action_type,
                    reason=reason,
                    reason_code=reason_code,
                    target_section=rop.resolved_target_label,
                    target_chapter=rop.resolved_target_scope_chapter_label,
                    target_part=rop.resolved_target_scope_part_label,
                    target_subsection=rop.resolved_target_subsection_label,
                    target_item=rop.resolved_target_item_label,
                    target_unit_kind=rop.target_unit_kind,
                )
            )
        _emit_apply_mutation_event_for_rop(
            mutation_events_out,
            rop=rop,
            helper="_apply_canonical_intent",
            outcome="failed",
            resolved_target_path=_target_address_path_for_rop_event(rop, path_hint),
            failure_reason=reason,
            reason_code=reason_code,
        )

    if strict_profile is not None and has_whole_subsection_completeness_mismatch(rop):
        raise WholeSubsectionCompletenessMismatch(
            "whole-subsection completeness belongs to a different source operation or payload"
        )

    if cross_ir is None:
        cross_ir = rop.cross_ir
    # Occupancy is observational and must read the SAME slot the apply lands on.
    # Resolving the section here through the narrow scoped find_section_path
    # diverged from the apply's real binding (the full ladder in
    # _apply_intent_section_level), so the check reported "absent" on part-nested
    # / live-unique-global slots the op actually resolves and writes — producing
    # large numbers of false occupancy_violation findings. Use the same ladder so
    # the observation tracks the binding instead of a separate, narrower lookup.
    if section_attempt_prepared is not None:
        if type(section_attempt_prepared) is not FiSectionResolverAttempt:
            raise TypeError(
                "section_attempt_prepared must be exactly "
                "FiSectionResolverAttempt"
            )
        if not _intent_targets_section(intent):
            raise ValueError(
                "section_attempt_prepared is only valid for a section-targeting "
                "canonical intent"
            )
        binding = section_attempt_prepared.binding
        if binding is None:
            raise RuntimeError(
                "FI_SECTION_RESOLVER_ATTEMPT_UNBOUND: apply-local section "
                "attempt has no resolver binding"
            )
        if binding.binding_id != binding_id_for(
            op_label=binding.op_label,
            target_text=binding.target_text,
            rung_id=binding.rung_id,
            target_path=binding.target_path,
        ):
            raise RuntimeError(
                "FI_SECTION_RESOLVER_ATTEMPT_STALE: binding identity is stale"
            )
        if section_attempt_prepared.resolution.path is None:
            raise RuntimeError(
                "FI_SECTION_RESOLVER_ATTEMPT_UNRESOLVED: apply-local section "
                "attempt has no live target path"
            )
        target_node = _tops.resolve(state.ir, section_attempt_prepared.resolution.path)
        if target_node is None or target_node.kind is not IRNodeKind.SECTION:
            raise RuntimeError(
                "FI_SECTION_RESOLVER_ATTEMPT_STALE: target path is absent from "
                "the live state"
            )
        if binding.target_path != section_attempt_prepared.resolution.path:
            raise RuntimeError(
                "FI_SECTION_RESOLVER_ATTEMPT_STALE: binding path differs from "
                "the resolver result"
            )
        section_preparation = FiSectionResolutionPreparation(
            resolution=section_attempt_prepared.resolution,
            attempt=section_attempt_prepared,
        )
    else:
        section_preparation = prepare_section_resolution(
            state,
            rop,
            intent,
            path_hint=path_hint,
            ctx_label=ctx_label,
            migration_ledger=migration_ledger,
        )
    section_attempt = section_preparation.attempt
    if (
        section_attempt_recorder is not None
        and section_attempt is not None
    ):
        section_attempt_recorder.record(state, rop, section_attempt)
    if section_attempts_out is not None and section_attempt is not None:
        section_attempts_out.append(section_attempt)
    # Section apply consumes the exact binding path after the envelope check
    # above. Keep the ladder result as evidence, but do not let it become a
    # second target authority at occupancy/apply time.
    if section_attempt is not None and section_attempt.binding is not None:
        sec_path = section_attempt.binding.target_path
    else:
        # Non-structural section intents (notably relabel) do not emit a
        # ``FiSectionResolverAttempt`` and keep their existing observation-only
        # resolution path. Structural section lanes are the ones whose binding
        # was validated and now owns the mutation target above.
        sec_path = (
            section_preparation.resolution.path
            if section_preparation.resolution is not None
            else None
        )
    _check_occupancy_policy(
        state,
        rop,
        intent,
        sec_path,
        ctx_label,
        findings_out=findings_out,
        replay_history_ops=replay_history_ops,
    )
    _assert_intent_compat(rop, intent, ctx_label, findings_out=findings_out)

    match intent:
        case Replace() as it:
            logger.debug("  %s → canonical dispatch: Replace(%s)", ctx_label, type(it.target).__name__)
            return _apply_intent_replace(
                state,
                rop,
                rop_description,
                it,
                ctx,
                profile,
                ctx_label,
                section_attempt=section_attempt,
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case Insert() as it:
            logger.debug("  %s → canonical dispatch: Insert(%s)", ctx_label, type(it.target).__name__)
            return _apply_intent_insert(
                state,
                rop,
                rop_description,
                it,
                ctx,
                profile,
                ctx_label,
                section_attempt=section_attempt,
                cross_ir=cross_ir,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case Repeal() as it:
            logger.debug("  %s → canonical dispatch: Repeal(%s)", ctx_label, type(it.target).__name__)
            return _apply_intent_repeal(
                state,
                rop,
                rop_description,
                it,
                ctx,
                profile,
                ctx_label,
                section_attempt=section_attempt,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                strict_profile=strict_profile,
                path_hint=path_hint,
                replay_history_ops=replay_history_ops,
                migration_ledger=migration_ledger,
                write_audits_out=write_audits_out,
            )
        case Relabel() as it:
            logger.debug("  %s → canonical dispatch: Relabel(%s)", ctx_label, type(it.source).__name__)
            return _apply_intent_relabel(
                state,
                rop,
                rop_description,
                it,
                ctx,
                profile,
                ctx_label,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                migration_ledger=migration_ledger,
                strict_profile=strict_profile,
                write_audits_out=write_audits_out,
            )
        case Move() as move_intent:
            logger.debug(
                "  %s → canonical dispatch: Move(%s -> %s)",
                ctx_label,
                type(move_intent.source).__name__,
                type(move_intent.destination_parent).__name__,
            )
            return _apply_intent_move(
                state,
                rop,
                rop_description,
                move_intent,
                ctx,
                profile,
                ctx_label,
                failed_ops_out=failed_ops_out,
                mutation_events_out=mutation_events_out,
                findings_out=findings_out,
                path_hint=path_hint,
                migration_ledger=migration_ledger,
                write_audits_out=write_audits_out,
            )
        case TextPatch():
            logger.warning(
                "TEXTPATCH_UNSUPPORTED: %s %s — TextPatch is UK-only; failing closed in Finland apply",
                rop.resolved_action_type,
                rop.target_norm,
            )
            _fail(
                "TextPatch is UK-only and unsupported in Finland apply",
                reason_code="textpatch_unsupported",
            )
            return state
        case _:
            logger.warning(
                "UNKNOWN_TYPED_INTENT: %s %s — unknown intent type %r, failing closed",
                rop.resolved_action_type,
                rop.target_norm,
                type(intent).__name__,
            )
            _fail(
                f"unhandled intent type: {type(intent).__name__}",
                reason_code="unhandled_intent_type",
            )
            return state
