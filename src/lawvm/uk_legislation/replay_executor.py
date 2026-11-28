"""UK replay executor and public replay API."""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
UK_APPLY_RELIANCE_NONCLAIM = "uk_apply.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


import os
from typing import cast, override

import time
from collections import Counter
from dataclasses import dataclass, replace as dc_replace
from datetime import date
from typing import Any
from collections.abc import Mapping, Sequence

from lawvm.core.apply_seam import (
    AppliedOp,
    ApplyProfile,
    IR_STATUTE_PATH_METRIC,
    MaterializeResult,
    default_phase_local_admission,
)
from lawvm.core.apply_seam import (
    apply_op as core_apply_op,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.statute_tree_paths import (
    diff_ir_statute_paths_identity_pruned,
    root_statute_tree_path,
    statute_forest_root_path,
)
from lawvm.core.mutation_events import DeclaredMutationAllowance, MutationEvent
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.phase_result import Finding
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.state_head import StateHeadCache
from lawvm.core.operation_calculus import StateHeadMemo
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.semantic_types import FacetKind, StructuralAction, legacy_text_action_value
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.totalization import FailureClass, Reject
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.uk_legislation.execution_authorization import _uk_execution_authorization
from lawvm.uk_legislation.canonicalize import (
    UK_SUPPLEMENTS_ROOT,
    uk_is_schedule_address,
)
from lawvm.uk_legislation.target_anchors import uk_match_kind_label
from lawvm.uk_legislation.uk_write_receipts import (
    UK_SECTION_RENUMBER_RELABEL_RULE_ID,
    emit_uk_op_receipt,
)
from lawvm.uk_legislation.mutation_boundary_per_op_probe import (
    drain_seam_boundary_observations as _uk_drain_seam_boundary_observations,
)
from lawvm.uk_legislation.replay_grounding import UKReplayGroundingMixin
from lawvm.uk_legislation.replay_heading_apply import UKReplayHeadingApplyMixin
from lawvm.uk_legislation.replay_insert_apply import UKReplayInsertApplyMixin
from lawvm.uk_legislation.replay_invariant_diagnostics import UKReplayInvariantDiagnosticsMixin
from lawvm.uk_legislation.replay_prepare import prepare_replay_uk_ops
from lawvm.uk_legislation.replay_records import (
    UKReplayPrepareResult,
    append_replay_fold_text_duplication_adjudications,
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.provenance_notes import (
    _malformed_selector_note,
    _malformed_rewrite_witness_note,
    _schedule_list_entry_repeal_selector,
    _schedule_list_entry_selector,
    _schedule_list_entry_table_rows_selector,
    _schedule_table_end_rows_selector,
    _table_cell_selector,
    _table_cell_child_list_insert_selector,
    _table_column_insert_selector,
    _table_row_insert_selector,
)
from lawvm.uk_legislation.text_rewrite_fragments import (
    _malformed_fragment_substitution_note,
)
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.replay_renumber_apply import UKReplayRenumberApplyMixin
from lawvm.uk_legislation.replay_repeal_apply import UKReplayRepealApplyMixin
from lawvm.uk_legislation.replay_replace_apply import UKReplayReplaceApplyMixin
from lawvm.uk_legislation.replay_schedule_list_apply import (
    UKReplayScheduleListApplyMixin,
    _UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_RESOLVED_RULE_ID,
)
from lawvm.uk_legislation.replay_state import UKReplayStateMixin
from lawvm.uk_legislation.replay_table_apply import UKReplayTableApplyMixin
from lawvm.uk_legislation.replay_table_geometry import (
    UKTableGeometryIssue,
    uk_table_geometry_issues,
    uk_table_selector_tables,
)
from lawvm.uk_legislation.replay_target_diagnostics import UKReplayTargetDiagnosticsMixin
from lawvm.uk_legislation.replay_target_lookup import (
    UKReplayTargetLookupMixin,
    UK_REPLAY_MALFORMED_STATUTE_METADATA_RULE_ID,
    UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
    append_uk_replay_malformed_target_address_adjudication,
    _uk_node_in_target_root,
    _uk_target_address_shape_error,
    _uk_statute_metadata_shape_error,
    uk_target_lookup_root,
    _target_resolution_address_for_node,
    uk_body_crossheading_p1group_path_matches_target,
    uk_body_chapter_p1group_path_matches_target,
    uk_body_chapter_p1group_pgroup_path_matches_target,
    uk_body_pgroup_wrapper_path_matches_target,
    uk_schedule_p1group_wrapper_path_matches_target,
    uk_schedule_direct_path_matches_target,
    uk_schedule_partition_paragraph_path_matches_target,
    uk_schedule_part_p1group_wrapper_path_matches_target,
)
from lawvm.uk_legislation.replay_text_action_apply import UKReplayTextActionApplyMixin
from lawvm.uk_legislation.replay_text_apply import UKReplayTextApplyMixin
from lawvm.uk_legislation.phase_discipline import uk_phase_owner_for_diagnostic
from lawvm.uk_legislation.totalization_table import UK_TOTALIZATION_TABLE
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminal,
    UKApplyTerminalStatus,
    changed_paths_for_transition,
    uk_statute_root_hash,
)
from lawvm.uk_legislation.spec_ledger_catalog import _UK_RULE_SPECS

_UK_REPLAY_MALFORMED_SELECTOR_NOTE_RULE_ID = (
    "uk_replay_malformed_provenance_selector"
)
_UK_REPLAY_MALFORMED_FRAGMENT_NOTE_RULE_ID = (
    "uk_replay_malformed_fragment_substitution_provenance"
)
_UK_REPLAY_MALFORMED_REWRITE_WITNESS_NOTE_RULE_ID = (
    "uk_replay_malformed_rewrite_witness_provenance"
)
_UK_REPLAY_MALFORMED_TABLE_GEOMETRY_RULE_ID = (
    "uk_replay_malformed_table_geometry"
)
_UK_REPLAY_DEFINITION_ENTRY_FLAT_TARGET_RECOVERED_RULE_ID = (
    "uk_replay_definition_entry_flat_target_recovered"
)
UK_REPLAY_SCHEDULE_ROOT_STAMPED_RULE_ID = "uk_replay_schedule_root_stamped"
UK_REPLAY_RECOVERY_ALLOWANCE_WITNESS_MISSING_RULE_ID = (
    "uk_replay_recovery_allowance_witness_missing"
)


@dataclass(frozen=True, slots=True)
class UKRecoveryWitness:
    """Typed same-operation proof for one declared recovery path.

    ``DeclaredMutationAllowance`` is deliberately only a proposal carrier.  A
    UK replay branch records this exact rooted path when it makes the named
    recovery decision; the seam then requires both this typed witness and the
    public adjudication before the path can widen the mutation boundary.  Keep
    the path typed here rather than attempting to recover it from a rendered
    adjudication string.
    """

    rule_id: str
    path: TreePath


def _uk_recovery_allowance_validator(
    op: LegalOperation,
    allowance: DeclaredMutationAllowance,
    before_state: IRStatute,
    candidate_state: IRStatute,
) -> bool:
    """Admit only rooted, registered UK recovery ownership at the seam.

    A registered rule id is necessary but not sufficient: a recovery declared
    for a body operation cannot self-authorize a supplement path (or vice
    versa).  The replay waist has already normalized legacy schedule targets,
    so this check compares the allowance's rooted coordinate with the exact
    target compartment before the core boundary audit can consume it.
    """

    if not (
        type(before_state) is IRStatute
        and type(candidate_state) is IRStatute
        and allowance.kind in {"recovery", "recovery_path"}
        and bool(allowance.paths)
        and allowance.rule_id in _UK_RULE_SPECS
    ):
        return False
    if str(op.target.special or "") == "whole_act":
        allowed_roots = {
            root_statute_tree_path((), root=None)[0],
            root_statute_tree_path((), root=UK_SUPPLEMENTS_ROOT)[0],
        }
    else:
        target_root = op.target.root
        if target_root is None and op.target.path:
            first_kind = str(op.target.path[0][0]).casefold()
            if first_kind == "schedule":
                target_root = UK_SUPPLEMENTS_ROOT
        allowed_roots = {root_statute_tree_path((), root=target_root)[0]}
    changed_paths = diff_ir_statute_paths_identity_pruned(
        before_state,
        candidate_state,
    )
    return bool(changed_paths) and all(
        path
        and path[0] in allowed_roots
        and any(
            path == changed[: len(path)] or changed == path[: len(changed)]
            for changed in changed_paths
        )
        for path in allowance.paths
    )


def _uk_recovery_allowance_has_replay_witness(
    adjudications: Sequence[CompileAdjudication],
    *,
    op: LegalOperation,
    allowance: DeclaredMutationAllowance,
    declared_witnesses: Sequence[UKRecoveryWitness] = (),
) -> bool:
    """Require the named recovery finding that owns an allowance.

    A path/rule pair is only a proposal at the apply seam.  UK replay emits a
    same-op adjudication when the typed recovery branch actually selects that
    physical or root retarget.  Requiring that exact ``(op_id, rule_id)`` pair
    prevents a materializer from self-declaring a catalogued path and turning
    a candidate diff into boundary authority without the source-owned recovery
    witness.  The boundary validator still proves the changed paths and root;
    this check only closes the evidence-to-authority seam.
    """

    # A schedule-list entry repeal owns its physical-path allowance through a
    # more specific selector branch.  That branch deliberately emits its
    # dedicated resolved finding instead of the generic physical-path binding;
    # keep the alias exact and same-op-scoped rather than treating any UK
    # adjudication as authority for a declared path.
    witness_rule_ids = {
        allowance.rule_id,
    }
    if allowance.rule_id == UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID:
        witness_rule_ids.add(_UK_REPLAY_SCHEDULE_LIST_ENTRY_REPEAL_RESOLVED_RULE_ID)
    if not any(
        witness.rule_id in witness_rule_ids
        and witness.path in allowance.paths
        for witness in declared_witnesses
    ):
        return False
    return any(
        adjudication.op_id == op.op_id
        and (
            adjudication.kind in witness_rule_ids
            or (
                allowance.rule_id == UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID
                and adjudication.detail.get("blocking") is False
                and adjudication.detail.get("family")
                in {
                    "source_schedule_list_entry_elaboration",
                    "source_table_elaboration",
                }
            )
        )
        for adjudication in adjudications
    )


def _uk_node_contains_table_shape(node: IRNode) -> bool:
    kind = str(node.kind.value).casefold()
    if kind in {"table", "row", "cell", "header_cell"}:
        return True
    return any(_uk_node_contains_table_shape(child) for child in node.children)


def _uk_operation_uses_table_geometry(op: LegalOperation) -> bool:
    """Route only typed table lanes into the geometry preflight.

    Provenance tags and witness ids are prefilters only.  They never authorize
    a write; the typed geometry scanner below decides whether replay must block.
    """

    if op.target.path and str(op.target.path[-1][0]).casefold() in {
        "table",
        "row",
        "cell",
        "header_cell",
    }:
        return True
    if op.witness_rule_id and "table" in op.witness_rule_id.casefold():
        return True
    if any("table" in str(tag).casefold() for tag in op.provenance_tags):
        return True
    return op.payload is not None and _uk_node_contains_table_shape(op.payload)


def _uk_geometry_issue_detail(
    issue: UKTableGeometryIssue,
    *,
    scope: str,
) -> dict[str, Any]:
    return {
        "geometry_scope": scope,
        "geometry_attribute": issue.attribute,
        "geometry_raw_value": issue.raw_value,
        "geometry_path": "/".join(
            f"{kind}:{label}" for kind, label in issue.path
        ),
        "reason_code": issue.reason_code,
    }


class UKReplayExecutor(
    UKReplayTableApplyMixin,
    UKReplayTextActionApplyMixin,
    UKReplayTextApplyMixin,
    UKReplayInvariantDiagnosticsMixin,
    UKReplayScheduleListApplyMixin,
    UKReplayGroundingMixin,
    UKReplayTargetDiagnosticsMixin,
    UKReplayTargetLookupMixin,
    UKReplayInsertApplyMixin,
    UKReplayStateMixin,
    UKReplayRenumberApplyMixin,
    UKReplayHeadingApplyMixin,
    UKReplayRepealApplyMixin,
    UKReplayReplaceApplyMixin,
):
    # Sub-PR C+D (mutable_ir Wave N3d, now complete): explicit class-level
    # annotation so ty narrows ``UKReplayExecutor.statute`` to ``IRStatute``.
    # The historical ``UKMutableStatute`` annotation on sibling apply mixins
    # was widened to ``IRNode``/``IRStatute`` when mutable_ir Wave N3d Sub-PR B
    # completed and the ``mutable_ir.py`` shadow module was deleted.
    statute: IRStatute
    def __init__(
        self,
        statute: IRStatute,
        eid_map: dict[str, str] | None = None,
        text_map: dict[str, str] | None = None,
        verbose: bool = False,
        lo_ops_out: list[LegalOperation] | None = None,
        adjudications_out: list[CompileAdjudication] | None = None,
        mutation_events_out: list[MutationEvent] | None = None,
        write_receipts_out: list[WriteReceipt] | None = None,
        write_audits_out: list[ObservedWriteAudit] | None = None,
    ):
        # Sub-PR C (mutable_ir Wave N3d): store the input ``IRStatute`` directly.
        # All downstream mutation now goes through
        # ``self.statute = dataclasses.replace(self.statute, body=..., supplements=...)``
        # because ``IRStatute`` is a frozen dataclass — no in-place writes
        # survive past the boundary. Sub-PR B-completion widened the previously
        # ``UKMutableNode``-typed fields in apply modules to ``IRNode``; the
        # ``mutable_ir.py`` shadow module (including ``UKMutableNode``,
        # ``UKMutableStatute``) is now deleted.
        self.statute: IRStatute = statute
        # Keep only the active immutable fold heads for apply-owned observation
        # commitments; this avoids retaining the full replay history.
        self._state_head_cache = StateHeadCache()
        self.eid_map = eid_map or {}
        self.text_map = text_map or {}
        self.verbose = bool(verbose)
        self.lo_ops_out = lo_ops_out  # None = don't collect snapshots
        self.mutation_events_out = mutation_events_out
        # §2.3 per-op WriteReceipt collection sink. None (the default) = don't
        # collect — ``apply_op`` is then byte-identical to its
        # pre-instrumentation behaviour (no body snapshot, no diff). A list opts
        # the caller into additive per-op receipts (the §2.7 grounding-neutral
        # debug stream shape, mirroring ``mutation_events_out`` / ``lo_ops_out``).
        self.write_receipts_out = write_receipts_out
        self.write_audits_out = write_audits_out
        self._current_mutation_op: LegalOperation | None = None
        # Replay-owned physical paths touched by the current op. The timeline
        # snapshot channel uses these only when ``lo_ops_out`` is requested;
        # ``apply_op`` resets the list before every dispatch so a prior
        # operation can never authorize a later snapshot.
        self._uk_snapshot_physical_paths: list[TreePath] = []
        # §2.9 per-op carrier: when a recovery lane INTENTIONALLY retargets the
        # write to a node outside the op's nominal storage boundary (e.g. a
        # missing-leaf REPLACE recovered as an INSERT under the resolved parent /
        # body root), the recovered write-parent tree path is appended here so the
        # per-op mutation-boundary audit (the seam observer AND the in-fold probe)
        # can declare it as an authorized ``declared_recovery`` boundary
        # extension rather than reading the retargeted write as an undeclared
        # escape. Reset per op in ``_uk_materialize_one`` / ``apply_op``; stays
        # empty (and is ignored) when no recovery retarget fired. This records the
        # SPECIFIC authorized recovery parent — never a blanket boundary widening.
        self._uk_declared_recovery_paths: list[TreePath] = []
        self._uk_declared_recovery_rule_ids: list[str] = []
        self._uk_declared_recovery_allowances: list[DeclaredMutationAllowance] = []
        self._uk_declared_recovery_witnesses: list[UKRecoveryWitness] = []
        self._uk_materialize_findings: list[CompileAdjudication] = []
        self.adjudications_out = adjudications_out if adjudications_out is not None else []
        self._seen_invariant_violations = self._collect_invariant_violations()
        self._repealed_target_prefixes: set[LegalAddress] = set()
        self._applied_text_patch_targets: dict[str, list[str]] = {}
        self.oracle_alignment_events: list[dict[str, Any]] = []
        self._structure_mutation_serial = 0
        self._last_invariant_structure_serial = 0
        self._eid_lookup_index = None
        self._eid_lookup_ambiguous: set[str] = set()
        self._eid_node_root = None
        self._eid_suffix_lookup_index = None
        self._eid_suffix_lookup_ambiguous: set[tuple[str, str]] = set()
        self._eid_search_cache = {}
        self._target_lookup_cache = {}
        self._recursive_match_cache = {}
        self._recursive_match_all_cache = {}
        self._node_tree_path_index = None
        # State-head projections are additive evidence.  Reusing this bounded
        # carrier across the fold lets the next seam call reuse the immutable
        # predecessor's digest without making the cache a legal-state owner.
        self._state_head_memo = StateHeadMemo()

    def clear_state_head_memo(self) -> None:
        """Release the fold-local state-head evidence cache explicitly."""

        self._state_head_memo.clear()

    @override
    def _log(self, message: str) -> None:
        if self.verbose:
            print(message)

    def _record_whole_act_repeal_mutation_event(self, op: LegalOperation) -> None:
        if self.mutation_events_out is None:
            return
        source = op.source
        self.mutation_events_out.append(
            MutationEvent(
                op_id=op.op_id,
                source_statute=source.statute_id if source is not None else "",
                action=legacy_text_action_value(op),
                helper="_apply_op_with_context",
                outcome="whole_act_repealed",
                resolved_target_path=statute_forest_root_path(),
                parent_path=statute_forest_root_path(),
                removed_paths=(
                    root_statute_tree_path((), root=None),
                    root_statute_tree_path((), root=UK_SUPPLEMENTS_ROOT),
                ),
            )
        )

    def _root_mutation_events_for_op(
        self,
        op: LegalOperation,
        *,
        event_start: int,
        before_statute: IRStatute,
    ) -> None:
        """Project newly emitted UK mutation-event paths into the statute frame.

        Mutation helpers operate on relative ``IRNode`` paths for historical
        reasons.  The apply seam and receipts use a collision-free body /
        supplements coordinate frame, so the event side channel must be
        projected at the same write boundary rather than left rootless.
        """

        if self.mutation_events_out is None:
            return
        events = self.mutation_events_out[event_start:]
        if not events:
            return
        source_effective = (
            str(op.source.effective or "")
            if op.source is not None
            else ""
        )
        # Carry the typed operation coordinate frame alongside the relative
        # mutation paths. Label paths alone cannot identify the second of two
        # equal siblings; lineage projection must not reconstruct that fact
        # from the rendered tree or operation source later.
        target_ordinals = tuple(op.target.ordinals)
        destination_ordinals = (
            tuple(op.destination.ordinals)
            if op.destination is not None
            else ()
        )
        whole_act = str(op.target.special or "") == "whole_act"
        changed = diff_ir_statute_paths_identity_pruned(before_statute, self.statute)
        root = (
            UK_SUPPLEMENTS_ROOT
            if uk_is_schedule_address(op.target)
            else op.target.root
        )

        def _root_path(path: TreePath | None) -> TreePath | None:
            if path is None:
                return path
            if path and path[0][0] == "lawvm_root":
                return path
            # A recovery may name a body target while the payload actually
            # lands in the supplements compartment (notably a schedule
            # inserted through the body-root fallback).  Project each event
            # path from its own typed top-level kind rather than borrowing the
            # operation root for every side-channel path.
            path_root = root
            if path_root is None and path and str(path[0][0]).casefold() == "schedule":
                path_root = UK_SUPPLEMENTS_ROOT
            return root_statute_tree_path(path, root=path_root)

        def _whole_act_paths(paths: tuple[TreePath, ...]) -> tuple[TreePath, ...]:
            projected: list[TreePath] = []
            for path in paths:
                if path and path[0][0] == "lawvm_root":
                    projected.append(path)
                    continue
                candidates = tuple(
                    candidate for candidate in changed if candidate[1:] == path
                )
                if candidates:
                    projected.extend(candidates)
                else:
                    # The event still needs an explicit frame when a helper's
                    # path is coarser than the identity-pruned diff.  Body is
                    # the only honest default for a non-schedule path.
                    projected.append(root_statute_tree_path(path, root=None))
            return tuple(dict.fromkeys(projected))

        def _whole_act_coordinate_paths(event: MutationEvent) -> tuple[TreePath, ...]:
            """Project exact fan-out coordinates without diff-path guessing."""

            return tuple(
                root_statute_tree_path(
                    coordinate.path,
                    root=coordinate.root,
                )
                for coordinate in event.replaced_coordinates
            )

        for index in range(event_start, len(self.mutation_events_out)):
            event = self.mutation_events_out[index]
            if whole_act:
                self.mutation_events_out[index] = dc_replace(
                    event,
                    source_effective=source_effective,
                    resolved_target_ordinals=(),
                    resolved_destination_ordinals=(),
                    resolved_target_path=statute_forest_root_path(),
                    parent_path=statute_forest_root_path(),
                    consumed_paths=_whole_act_paths(event.consumed_paths),
                    created_paths=_whole_act_paths(event.created_paths),
                    removed_paths=_whole_act_paths(event.removed_paths),
                    replaced_paths=(
                        _whole_act_coordinate_paths(event)
                        if event.replaced_coordinates
                        else _whole_act_paths(event.replaced_paths)
                    ),
                    placeholder_created_paths=_whole_act_paths(
                        event.placeholder_created_paths
                    ),
                    placeholder_consumed_paths=_whole_act_paths(
                        event.placeholder_consumed_paths
                    ),
                    renumbered_paths=tuple(
                        (
                            _whole_act_paths((old_path,))[0],
                            _whole_act_paths((new_path,))[0],
                        )
                        for old_path, new_path in event.renumbered_paths
                    ),
                )
                continue
            self.mutation_events_out[index] = dc_replace(
                event,
                source_effective=source_effective,
                resolved_target_ordinals=target_ordinals,
                resolved_destination_ordinals=destination_ordinals,
                resolved_target_path=_root_path(event.resolved_target_path),
                parent_path=_root_path(event.parent_path),
                consumed_paths=tuple(
                    _root_path(path) for path in event.consumed_paths
                ),
                created_paths=tuple(
                    _root_path(path) for path in event.created_paths
                ),
                removed_paths=tuple(
                    _root_path(path) for path in event.removed_paths
                ),
                replaced_paths=tuple(
                    _root_path(path) for path in event.replaced_paths
                ),
                placeholder_created_paths=tuple(
                    _root_path(path) for path in event.placeholder_created_paths
                ),
                placeholder_consumed_paths=tuple(
                    _root_path(path) for path in event.placeholder_consumed_paths
                ),
                renumbered_paths=tuple(
                    (_root_path(old_path), _root_path(new_path))
                    for old_path, new_path in event.renumbered_paths
                ),
            )

    def apply_op(self, op: LegalOperation):
        previous_mutation_op = self._current_mutation_op
        before_statute = self.statute
        mutation_event_start = (
            len(self.mutation_events_out)
            if self.mutation_events_out is not None
            else None
        )
        write_receipt_start = (
            len(self.write_receipts_out)
            if self.write_receipts_out is not None
            else None
        )
        write_audit_start = (
            len(self.write_audits_out)
            if self.write_audits_out is not None
            else None
        )
        snapshot_start = len(self.lo_ops_out) if self.lo_ops_out is not None else None
        repealed_prefixes_before = set(self._repealed_target_prefixes)
        text_patch_targets_before = {
            key: list(value)
            for key, value in self._applied_text_patch_targets.items()
        }
        oracle_alignment_start = len(self.oracle_alignment_events)
        structure_serial_before = self._structure_mutation_serial
        invariant_serial_before = self._last_invariant_structure_serial
        invariant_violations_before = set(self._seen_invariant_violations)
        # A rootless schedule address is a legacy surface carrier, not an
        # authorization to let replay re-sniff the raw path at every lookup.
        # Normalize it once at this waist into the typed supplements
        # compartment; retain ``op`` below only as the source-facing witness
        # for the normalization finding.
        replay_op = op
        stamped_target: LegalAddress | None = None
        if (
            op.target.root is None
            and op.target.path
            and str(op.target.path[0][0]).casefold() == "schedule"
        ):
            stamped_target = dc_replace(op.target, root=UK_SUPPLEMENTS_ROOT)
            replay_op = dc_replace(op, target=stamped_target)
        self._current_mutation_op = replay_op
        # Reset the per-op declared-recovery carrier so a recovery retarget from a
        # prior op never leaks into this op's boundary. The recovery apply branches
        # (e.g. the missing-leaf REPLACE→INSERT lane) append the resolved write
        # parent path here during the dispatch below.
        self._uk_declared_recovery_paths = []
        self._uk_declared_recovery_rule_ids = []
        self._uk_declared_recovery_allowances = []
        self._uk_declared_recovery_witnesses = []
        self._uk_materialize_findings = []
        # Physical mutation paths belong to this op only. A later snapshot
        # must never inherit evidence from an earlier dispatch.
        self._uk_snapshot_physical_paths = []
        # §2.9 per-op mutation-boundary observation: the in-fold env-probe is
        # RETIRED. The seam's always-on observer (``core/apply_seam.apply_op``,
        # reached via ``seam_apply_op``→``_uk_materialize_one``) runs the IDENTICAL
        # core ``audit_op_mutation_boundary`` — reading the SAME
        # ``_uk_declared_recovery_paths`` via the ``MaterializeResult`` — and routes
        # the witness to ``AppliedOp.observations``; ``replay_uk_ops`` drains that
        # observation into the env-gated adjudication. No per-op snapshot is taken
        # here for the boundary; the §2.3 receipt sink keeps its own before-snapshot.
        # §2.3 receipt collection captures the immutable full statute BEFORE the
        # apply mutates it. ``IRStatute`` is frozen so this is a cheap reference,
        # not a deep copy (§2.7). The snapshot is only taken when the receipt sink
        # is opted in; with it off ``apply_op`` does no extra work (byte-stable).
        receipts_on = self.write_receipts_out is not None
        before_snapshot = self.statute if receipts_on else None
        try:
            # A schedule-shaped address without an explicit compartment is a
            # legacy surface carrier, not replay authority.  Stamp the typed
            # supplements root once at the replay waist and retain the
            # normalization as a named finding; all later lookup, boundary,
            # receipt, and event paths consume the stamped address.
            if stamped_target is not None:
                self._uk_materialize_findings.append(
                    _append_uk_replay_adjudication(
                        None,
                        kind=UK_REPLAY_SCHEDULE_ROOT_STAMPED_RULE_ID,
                        message=(
                            "UK replay stamped a legacy schedule-shaped address "
                            "with the typed supplements root before lookup."
                        ),
                        # Keep the legacy surface operation in downstream
                        # diagnostics while replay consumes the typed
                        # supplements address.  This is a one-time named
                        # normalization, not a late path-kind authorization.
                        op=op,
                        detail=uk_replay_recovery_action_target_detail(
                            op,
                            stamped_target,
                            family="target_resolution_recovery",
                            recovery_target=legal_address_identity_token(stamped_target),
                            source_shape="legacy_rootless_schedule_address",
                            normalization_rule=UK_REPLAY_SCHEDULE_ROOT_STAMPED_RULE_ID,
                        ),
                    )
                )
            malformed_target = _uk_target_address_shape_error(replay_op.target)
            if malformed_target is not None:
                append_uk_replay_malformed_target_address_adjudication(
                    self.adjudications_out,
                    op=replay_op,
                    error=malformed_target,
                )
                return
            malformed_selector = _malformed_selector_note(replay_op)
            if malformed_selector is not None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_MALFORMED_SELECTOR_NOTE_RULE_ID,
                    message=(
                        "UK replay blocked an operation whose recognized typed "
                        "selector provenance note is malformed; the generic "
                        "target path is not an authorized substitute."
                    ),
                    op=replay_op,
                    detail=uk_replay_blocking_action_target_detail(
                        replay_op,
                        replay_op.target,
                        family="selector_provenance_decode",
                        reason=malformed_selector.reason,
                        selector_prefix=malformed_selector.prefix,
                        selector_field=malformed_selector.field_name,
                        selector_field_raw=malformed_selector.field_raw,
                        raw_note_preview=malformed_selector.raw_preview,
                        strict_disposition="block",
                        quirks_disposition=QuirksDisposition.RECORD,
                    ),
                )
                return
            malformed_metadata = _uk_statute_metadata_shape_error(self.statute)
            if malformed_metadata is not None:
                metadata_field, metadata_raw = malformed_metadata
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=UK_REPLAY_MALFORMED_STATUTE_METADATA_RULE_ID,
                    message=(
                        "UK replay blocked an operation because parser-owned "
                        "statute metadata has a malformed typed field; target "
                        "resolution cannot safely select a jurisdiction lane."
                    ),
                    op=replay_op,
                    detail=uk_replay_blocking_action_target_detail(
                        replay_op,
                        replay_op.target,
                        family="statute_metadata_decode",
                        reason=f"invalid_typed_shape:{metadata_field}_not_boolean",
                        metadata_field=metadata_field,
                        metadata_field_raw=metadata_raw,
                        strict_disposition="block",
                        quirks_disposition=QuirksDisposition.RECORD,
                    ),
                )
                return
            malformed_fragment = _malformed_fragment_substitution_note(replay_op)
            if malformed_fragment is not None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_MALFORMED_FRAGMENT_NOTE_RULE_ID,
                    message=(
                        "UK replay blocked an operation whose fragment-substitution "
                        "provenance carrier is malformed; no primary or fallback "
                        "text path may reinterpret it."
                    ),
                    op=replay_op,
                    detail=uk_replay_blocking_action_target_detail(
                        replay_op,
                        replay_op.target,
                        family="fragment_substitution_provenance_decode",
                        reason=malformed_fragment.reason,
                        raw_note_preview=malformed_fragment.raw_preview,
                        item_index=malformed_fragment.item_index,
                        strict_disposition="block",
                        quirks_disposition=QuirksDisposition.RECORD,
                    ),
                )
                return
            malformed_rewrite_witness = _malformed_rewrite_witness_note(replay_op)
            if malformed_rewrite_witness is not None:
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=_UK_REPLAY_MALFORMED_REWRITE_WITNESS_NOTE_RULE_ID,
                    message=(
                        "UK replay blocked an operation whose rewrite-witness "
                        "provenance carrier is malformed; no primary text path "
                        "may reinterpret the operation after its typed witness "
                        "disappears."
                    ),
                    op=replay_op,
                    detail=uk_replay_blocking_action_target_detail(
                        replay_op,
                        replay_op.target,
                        family="rewrite_witness_provenance_decode",
                        carrier=malformed_rewrite_witness.carrier,
                        reason=malformed_rewrite_witness.reason,
                        missing_keys=malformed_rewrite_witness.missing_keys,
                        raw_note_preview=malformed_rewrite_witness.raw_preview,
                        strict_disposition="block",
                        quirks_disposition=QuirksDisposition.RECORD,
                    ),
                )
                return
            self._apply_op_with_context(replay_op)
        finally:
            self._current_mutation_op = previous_mutation_op

        # ``apply_op`` is also a supported direct executor lane, not merely an
        # implementation detail of the higher apply seam.  Project any events
        # emitted by the dispatch into the same collision-free statute forest
        # frame used by receipts and seam-routed replay.  Passing the stamped
        # ``replay_op`` matters for legacy rootless schedule addresses: the
        # typed supplements root chosen at this waist must reach every side
        # channel, rather than letting a direct caller receive rootless paths.
        if mutation_event_start is not None:
            self._root_mutation_events_for_op(
                replay_op,
                event_start=mutation_event_start,
                before_statute=before_statute,
            )

        # Direct executor callers are a supported production lane in addition
        # to the higher apply seam.  Reconcile their side channels against the
        # same typed full-statute diff: an equal CoW rebuild is an exact no-op,
        # never a fresh state identity with a fabricated mutation event.
        if not diff_ir_statute_paths_identity_pruned(before_statute, self.statute):
            self.statute = before_statute
            if mutation_event_start is not None and self.mutation_events_out is not None:
                del self.mutation_events_out[mutation_event_start:]
            if write_receipt_start is not None and self.write_receipts_out is not None:
                del self.write_receipts_out[write_receipt_start:]
            if write_audit_start is not None and self.write_audits_out is not None:
                del self.write_audits_out[write_audit_start:]
            if snapshot_start is not None and self.lo_ops_out is not None:
                del self.lo_ops_out[snapshot_start:]
            self._repealed_target_prefixes = repealed_prefixes_before
            self._applied_text_patch_targets = text_patch_targets_before
            del self.oracle_alignment_events[oracle_alignment_start:]
            self._structure_mutation_serial = structure_serial_before
            self._last_invariant_structure_serial = invariant_serial_before
            self._seen_invariant_violations = invariant_violations_before
            self._eid_lookup_index = None
            self._eid_lookup_ambiguous = set()
            self._eid_node_root = None
            self._eid_suffix_lookup_index = None
            self._eid_suffix_lookup_ambiguous = set()
            self._eid_search_cache = {}
            self._target_lookup_cache = {}
            self._recursive_match_cache = {}
            self._recursive_match_all_cache = {}
            self._node_tree_path_index = None
            self._uk_declared_recovery_paths = []
            self._uk_declared_recovery_rule_ids = []
            self._uk_declared_recovery_allowances = []
            self._uk_declared_recovery_witnesses = []
            return

        if self.write_receipts_out is not None and before_snapshot is not None:
            after_snapshot = self.statute
            receipt = emit_uk_op_receipt(
                before_snapshot,
                after_snapshot,
                replay_op,
                declared_recovery_paths=tuple(self._uk_declared_recovery_paths),
                declared_recovery_rule_ids=tuple(self._uk_declared_recovery_rule_ids),
            )
            if receipt is not None:
                self.write_receipts_out.append(receipt)
                if self.write_audits_out is not None:
                    self.write_audits_out.append(
                        build_observed_write_audit(
                            before_snapshot,
                            after_snapshot,
                            receipt,
                        )
                    )

    def _declare_uk_recovery_path(
        self,
        path: TreePath,
        *,
        rule_id: str,
        address: LegalAddress | None = None,
        root: str | None = None,
    ) -> bool:
        """Carry one recovery path in the full-statute evidence frame.

        The compartment is fixed at the recovery decision site, never inferred
        later from the landed diff.  ``address`` is the ordinary case; ``root``
        is reserved for a recovery that deliberately changes compartment (the
        named body-root fallback that inserts a schedule).
        """

        if not isinstance(rule_id, str) or not rule_id.strip():
            raise ValueError("UK recovery declarations require a non-empty rule_id")
        if address is not None and root is not None:
            raise ValueError("declare recovery with address or root, not both")
        resolved_root = root
        if address is not None:
            resolved_root = (
                UK_SUPPLEMENTS_ROOT
                if uk_is_schedule_address(address)
                else address.root
            )
        rooted_path = root_statute_tree_path(path, root=resolved_root)
        path_added = rooted_path not in self._uk_declared_recovery_paths
        if path_added:
            self._uk_declared_recovery_paths.append(rooted_path)
        if rule_id not in self._uk_declared_recovery_rule_ids:
            self._uk_declared_recovery_rule_ids.append(rule_id)
        allowance = DeclaredMutationAllowance(
            kind="recovery_path",
            paths=(rooted_path,),
            rule_id=rule_id,
        )
        if allowance not in self._uk_declared_recovery_allowances:
            self._uk_declared_recovery_allowances.append(allowance)
        witness = UKRecoveryWitness(rule_id=rule_id, path=rooted_path)
        if witness not in self._uk_declared_recovery_witnesses:
            self._uk_declared_recovery_witnesses.append(witness)
        return path_added

    def _declare_uk_resolved_target_boundary(
        self,
        op: LegalOperation,
        node: IRNode | None,
        parent: IRNode | None,
    ) -> None:
        """Carry an exact physical target binding into the boundary audit.

        UK effect rows commonly name a body section without the enacted IR's
        transparent ``part``/``crossheading``/``p1group`` carrier.  The typed
        target resolver has already selected one exact node at this point; the
        CoW tree diff nevertheless reports the physical path.  Treating that
        path as an implicit sibling escape produces a false §1.0 finding.  The
        binding is therefore declared as a narrow, named recovery prefix and
        emitted as evidence.  Missing or non-leaf/container selector matches
        deliberately do not enter this lane.
        """
        if (
            node is None
            or not op.target.path
            or op.action is StructuralAction.INSERT
            or op.target.special is FacetKind.HEADING
        ):
            return
        physical_path = self._tree_path_for_mutable_node(node)
        if physical_path is None:
            return
        target_kind, target_label = op.target.path[-1]
        node_kind = node.kind.value
        schedule_direct_label_target = (
            op.action in {StructuralAction.RENUMBER, StructuralAction.REPEAL}
            and op.target.root == UK_SUPPLEMENTS_ROOT
            and op.source is not None
            and len(op.target.path) == 1
            and uk_schedule_direct_path_matches_target(
                physical_path,
                op.target,
                parent=False,
            )
        )
        schedule_part_label_normalized_target = (
            op.action is StructuralAction.REPEAL
            and op.target.root in (None, UK_SUPPLEMENTS_ROOT)
            and len(op.target.path) == 2
            and str(op.target.path[0][0]).casefold() == "schedule"
            and str(op.target.path[1][0]).casefold() == "part"
            and uk_schedule_direct_path_matches_target(
                physical_path,
                op.target,
                parent=False,
            )
        )
        if (
            node_kind.casefold() != str(target_kind).casefold()
            or (node.label or "").strip().casefold()
            != str(target_label).strip().casefold()
        ) and not (
            schedule_direct_label_target
            or (
                schedule_part_label_normalized_target
                and uk_match_kind_label(node, str(target_kind), str(target_label))
            )
        ):
            return
        # This lane owns transparent top-level Part wrappers in the body, the
        # corresponding Schedule/Part wrappers in the supplements forest, one
        # direct anonymous Schedule/p1group/paragraph carrier, the narrow
        # Schedule/Part/anonymous-p1group storage carrier below, and one body
        # Part/.../p1group/Section/pgroup carrier.  The resolver has already
        # selected the exact leaf in the operation's compartment; declaring
        # that physical prefix is therefore a narrow recovery allowance, not a
        # path search or a permission to cross roots. Other wrapper/facet
        # shapes remain conservative until they have their own typed
        # physical-identity witness.
        physical_root_kind = str(physical_path[0][0]).casefold()
        schedule_part_wrapper = (
            physical_root_kind == "schedule"
            and len(physical_path) > 1
            and str(physical_path[1][0]).casefold() == "part"
        )
        schedule_p1group_wrapper = (
            physical_root_kind == "schedule"
            and uk_schedule_p1group_wrapper_path_matches_target(
                physical_path,
                op.target,
            )
        )
        schedule_part_p1group_wrapper = (
            physical_root_kind == "schedule"
            and uk_schedule_part_p1group_wrapper_path_matches_target(
                physical_path,
                op.target,
            )
        )
        schedule_direct_target = (
            schedule_direct_label_target
            and physical_root_kind == "schedule"
        )
        schedule_partition_paragraph_target = (
            physical_root_kind == "schedule"
            and uk_schedule_partition_paragraph_path_matches_target(
                physical_path,
                op.target,
            )
        )
        body_pgroup_wrapper = (
            physical_root_kind == "part"
            and uk_body_pgroup_wrapper_path_matches_target(
                physical_path,
                op.target,
            )
        )
        body_crossheading_p1group_wrapper = (
            physical_root_kind == "crossheading"
            and uk_body_crossheading_p1group_path_matches_target(
                physical_path,
                op.target,
                parent=False,
            )
        )
        body_chapter_p1group_wrapper = (
            physical_root_kind == "part"
            and uk_body_chapter_p1group_path_matches_target(
                physical_path,
                op.target,
            )
        )
        if (
            physical_root_kind != "part"
            and not body_crossheading_p1group_wrapper
            and not schedule_part_wrapper
            and not schedule_p1group_wrapper
            and not schedule_part_p1group_wrapper
            and not schedule_direct_target
            and not schedule_partition_paragraph_target
        ):
            return
        nominal_path = tuple(
            (str(kind), str(label)) for kind, label in op.target.path
        )
        if physical_path == nominal_path:
            return

        boundary_path = physical_path
        if op.action in {
            StructuralAction.INSERT,
            StructuralAction.REPEAL,
            StructuralAction.RENUMBER,
        }:
            if parent is None:
                # A top-level schedule is stored directly in the supplements
                # forest.  Its enacted label may carry the presentation
                # prefix ``SCHEDULE`` while the typed source target carries
                # only ``1``.  The resolver has already proved the unique
                # physical node; retain that exact node path as the named
                # target-resolution recovery witness instead of dropping the
                # boundary declaration merely because the forest list has no
                # IRNode parent.
                if not (
                    op.action is StructuralAction.REPEAL
                    and schedule_direct_target
                ):
                    return
                boundary_path = physical_path
            else:
                parent_path = self._tree_path_for_mutable_node(parent)
                if parent_path is None:
                    return
                boundary_path = parent_path
        elif op.action is StructuralAction.REPLACE and op.payload is not None:
            target_kind, target_label = op.target.path[-1]
            payload_kind = op.payload.kind.value
            payload_key = (str(payload_kind), str(op.payload.label or ""))
            if payload_key != (str(target_kind), str(target_label)):
                if parent is None:
                    return
                parent_path = self._tree_path_for_mutable_node(parent)
                if parent_path is None:
                    return
                boundary_path = parent_path
        if schedule_part_p1group_wrapper:
            # The enacted Schedule/Part node is the CoW storage owner for this
            # exact anonymous-p1group carrier.  The typed helper above proves
            # the wrapper shape and target suffix; it does not search or admit
            # a sibling part.
            boundary_path = physical_path[:2]
        elif schedule_partition_paragraph_target:
            # A transparent Part/crossheading partition owns the selected
            # paragraph's CoW parent. The typed path proof admits only the
            # already-selected schedule/paragraph shape and exact labels.
            if op.action in {
                StructuralAction.INSERT,
                StructuralAction.REPEAL,
                StructuralAction.RENUMBER,
            } and parent is not None:
                parent_path = self._tree_path_for_mutable_node(parent)
                if parent_path is None:
                    return
                boundary_path = parent_path
        elif body_chapter_p1group_wrapper:
            # This body carrier has no nested pgroup: the transparent
            # chapter owns the CoW write for the exact selected section.
            # The typed helper proves the chapter/p1group/section shape and
            # logical target suffix before this prefix is admitted.
            boundary_path = physical_path[:2]
        elif body_pgroup_wrapper:
            # The enacted body section is the CoW storage owner for this exact
            # pgroup carrier. The typed helper proves the transparent wrapper
            # sequence and the source target suffix before this prefix is
            # admitted.
            section_index = next(
                index
                for index, (kind, _label) in enumerate(physical_path)
                if str(kind).casefold() == "section"
            )
            boundary_path = physical_path[: section_index + 1]
        elif body_crossheading_p1group_wrapper:
            # Some bodies omit the outer part/chapter carrier and store the
            # selected section below one transparent crossheading and one
            # anonymous p1group.  The exact physical path is the already
            # selected write owner; retain it as named recovery evidence.
            boundary_path = physical_path
        if not boundary_path:
            return
        if not self._declare_uk_recovery_path(
            boundary_path,
            rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
            address=op.target,
        ):
            return
        recovery_target = _target_resolution_address_for_node(
            self.statute,
            node,
            path_resolver=self._tree_path_for_mutable_node,
            root_selector=op.target.root,
            source_address=op.target,
        ) or str(LegalAddress(path=physical_path, root=op.target.root))
        if schedule_part_p1group_wrapper:
            source_shape = "explicit_target_schedule_part_p1group_storage_parent"
        elif schedule_part_label_normalized_target:
            source_shape = "explicit_target_schedule_part_label_normalized"
        elif schedule_partition_paragraph_target:
            source_shape = "explicit_target_schedule_partition_paragraph_storage_parent"
        elif body_chapter_p1group_wrapper:
            source_shape = "explicit_target_body_chapter_p1group_storage_parent"
        elif body_pgroup_wrapper:
            source_shape = "explicit_target_body_pgroup_storage_parent"
        elif body_crossheading_p1group_wrapper:
            source_shape = "explicit_target_body_crossheading_p1group_storage_parent"
        elif schedule_p1group_wrapper:
            source_shape = "explicit_target_schedule_p1group_wrapper"
        elif schedule_direct_target:
            source_shape = "explicit_target_schedule_label_normalized"
        else:
            source_shape = "explicit_target_physical_wrapper"
        # Schedule-list repeals already emit their source-owned resolution
        # adjudication from the dedicated selector lane. Keep that lane's
        # established one-record contract while retaining the paired physical
        # allowance declared above for the seam's boundary proof.
        if (
            op.action is StructuralAction.REPEAL
            and (
                _schedule_list_entry_repeal_selector(op) is not None
                or schedule_direct_target
            )
        ):
            return
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
            message=(
                "UK replay bound an explicitly resolved source target to its "
                "unique enacted physical path before mutation-boundary audit; "
                "the wrapper path is retained as typed recovery evidence."
            ),
            op=op,
            detail=uk_replay_recovery_action_target_detail(
                op,
                op.target,
                family="target_resolution_recovery",
                recovery_target=recovery_target,
                source_shape=source_shape,
                physical_target_path="/".join(
                    f"{kind}:{label}" for kind, label in physical_path
                ),
                declared_boundary_path="/".join(
                    f"{kind}:{label}" for kind, label in boundary_path
                ),
            ),
        )

    def _declare_uk_insert_parent_boundary(
        self,
        op: LegalOperation,
        target: LegalAddress,
        parent: IRNode | None,
        *,
        emit_adjudication: bool = True,
    ) -> None:
        """Account for an exact structural-insert parent under a UK Part.

        Specialized insert lanes may call this before dispatch solely to carry
        the physical recovery path into the apply receipt.  They own their
        existing adjudication vocabulary, so that early declaration can opt out
        of emitting a duplicate observation while the generic inserter retains
        the historical record when it reaches the same path.
        """
        if parent is None or not target.path:
            return
        physical_path = self._tree_path_for_mutable_node(parent)
        if physical_path is None or not physical_path:
            return
        physical_root_kind = str(physical_path[0][0]).casefold()
        schedule_part_wrapper = (
            physical_root_kind == "schedule"
            and len(physical_path) > 1
            and str(physical_path[1][0]).casefold() == "part"
        )
        schedule_root_parent = (
            physical_root_kind == "schedule"
            and len(physical_path) == 1
            and len(target.path) > 1
            and str(target.path[-2][0]).casefold() == "schedule"
            and uk_match_kind_label(parent, "schedule", str(target.path[-2][1]))
        )
        schedule_direct_parent = (
            physical_root_kind == "schedule"
            and uk_schedule_direct_path_matches_target(
                physical_path,
                target,
                parent=True,
            )
        )
        schedule_root_target = (
            physical_root_kind == "schedule"
            and len(physical_path) == 1
            and len(target.path) == 1
            and uk_schedule_direct_path_matches_target(
                physical_path,
                target,
                parent=False,
            )
        )
        target_parent = target.parent()
        schedule_p1group_parent = (
            target_parent is not None
            and uk_schedule_p1group_wrapper_path_matches_target(
                physical_path,
                target_parent,
            )
        )
        schedule_part_p1group_parent = (
            physical_root_kind == "schedule"
            and target_parent is not None
            and uk_schedule_part_p1group_wrapper_path_matches_target(
                physical_path,
                target_parent,
            )
        )
        schedule_partition_paragraph_parent = (
            physical_root_kind == "schedule"
            and target_parent is not None
            and uk_schedule_partition_paragraph_path_matches_target(
                physical_path,
                target_parent,
            )
        )
        body_pgroup_parent = (
            physical_root_kind == "part"
            and target_parent is not None
            and uk_body_pgroup_wrapper_path_matches_target(
                physical_path,
                target_parent,
            )
        )
        body_crossheading_p1group_parent = (
            physical_root_kind == "crossheading"
            and target_parent is not None
            and uk_body_crossheading_p1group_path_matches_target(
                physical_path,
                target,
                parent=True,
            )
        )
        body_chapter_p1group_pgroup_parent = (
            physical_root_kind == "part"
            and target_parent is not None
            and uk_body_chapter_p1group_pgroup_path_matches_target(
                physical_path,
                target_parent,
            )
            and self._uk_body_pgroup_parent_has_duplicate_carriers(
                physical_path,
                target_parent,
                parent,
            )
        )
        body_chapter_p1group_parent = (
            physical_root_kind == "part"
            and target_parent is not None
            and uk_body_chapter_p1group_path_matches_target(
                physical_path,
                target_parent,
            )
        )
        if (
            physical_root_kind != "part"
            and not body_crossheading_p1group_parent
            and not schedule_part_wrapper
            and not schedule_root_parent
            and not schedule_direct_parent
            and not schedule_root_target
            and not schedule_p1group_parent
            and not schedule_part_p1group_parent
            and not schedule_partition_paragraph_parent
            and not body_chapter_p1group_pgroup_parent
            and not body_chapter_p1group_parent
            and not body_pgroup_parent
        ):
            return
        nominal_parent = tuple(
            (str(kind), str(label)) for kind, label in target.path[:-1]
        )
        if physical_path == nominal_parent:
            return
        if schedule_part_p1group_parent:
            boundary_path = physical_path[:2]
        elif schedule_partition_paragraph_parent:
            boundary_path = physical_path
        elif schedule_direct_parent:
            boundary_path = physical_path
        elif schedule_root_target:
            # A single-segment schedule target is the explicit insertion
            # parent.  Preserve the selected schedule's normalized physical
            # label as recovery evidence; do not route to another schedule.
            boundary_path = physical_path
        elif body_chapter_p1group_pgroup_parent:
            # In the nested-pgroup body carrier the transparent chapter owns
            # the CoW insert, even though the selected physical parent is the
            # anonymous pgroup below its section.  The dedicated path proof
            # above admits only that exact shape.
            boundary_path = physical_path[:2]
        elif body_chapter_p1group_parent:
            boundary_path = physical_path[:2]
        elif body_pgroup_parent:
            section_index = next(
                index
                for index, (kind, _label) in enumerate(physical_path)
                if str(kind).casefold() == "section"
            )
            boundary_path = physical_path[: section_index + 1]
        elif body_crossheading_p1group_parent:
            # The exact selected section is the CoW owner for this direct
            # crossheading/p1group carrier.  Keep the physical parent path in
            # the recovery footprint; no sibling or ancestor is admitted.
            boundary_path = physical_path
        else:
            boundary_path = physical_path
        path_added = self._declare_uk_recovery_path(
            boundary_path,
            rule_id=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
            address=target,
        )
        if not emit_adjudication or not path_added:
            return
        recovery_target = _target_resolution_address_for_node(
            self.statute,
            parent,
            path_resolver=self._tree_path_for_mutable_node,
            root_selector=target.root,
            source_address=target,
        ) or str(LegalAddress(path=physical_path, root=target.root))
        if schedule_part_p1group_parent:
            source_shape = (
                "explicit_insert_parent_schedule_part_p1group_storage_parent"
            )
        elif schedule_partition_paragraph_parent:
            source_shape = (
                "explicit_insert_parent_schedule_partition_paragraph_storage_parent"
            )
        elif schedule_direct_parent:
            source_shape = "explicit_insert_parent_schedule_label_normalized"
        elif schedule_root_target:
            source_shape = "explicit_insert_parent_schedule_root"
        elif body_chapter_p1group_pgroup_parent:
            source_shape = (
                "explicit_insert_parent_body_chapter_p1group_pgroup_"
                "storage_parent"
            )
        elif body_chapter_p1group_parent:
            source_shape = (
                "explicit_insert_parent_body_chapter_p1group_storage_parent"
            )
        elif body_pgroup_parent:
            source_shape = "explicit_insert_parent_body_pgroup_storage_parent"
        elif body_crossheading_p1group_parent:
            source_shape = (
                "explicit_insert_parent_body_crossheading_p1group_storage_parent"
            )
        elif schedule_p1group_parent:
            source_shape = "explicit_insert_parent_schedule_p1group_wrapper"
        else:
            source_shape = "explicit_insert_parent_physical_wrapper"
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID,
            message=(
                "UK replay bound a source-named structural insertion to its "
                "unique enacted physical parent before mutation-boundary audit."
            ),
            op=op,
            detail=uk_replay_recovery_action_target_detail(
                op,
                target,
                family="target_resolution_recovery",
                recovery_target=recovery_target,
                source_shape=source_shape,
                physical_target_path="/".join(
                    f"{kind}:{label}" for kind, label in physical_path
                ),
                declared_boundary_path="/".join(
                    f"{kind}:{label}" for kind, label in boundary_path
                ),
            ),
        )

    def _uk_body_pgroup_parent_has_duplicate_carriers(
        self,
        physical_path: TreePath,
        target_parent: LegalAddress,
        parent: IRNode | None,
    ) -> bool:
        """Require duplicate pgroup evidence before a chapter-level allowance.

        The identity-pruned boundary diff conservatively reports the
        transparent ``part/chapter`` prefix when a section contains multiple
        anonymous ``pgroup`` siblings: their physical paths are not distinct
        enough for the diff to retain one child carrier.  A unique pgroup is
        still owned by the section and must stay on the existing, narrower
        allowance.  Resolve the already-selected logical section and require
        the exact selected pgroup to be one of its children; no sibling search
        or target broadening is performed.
        """

        if parent is None:
            return False
        section_path: list[tuple[str, str]] = []
        for kind, label in physical_path:
            section_path.append((str(kind), str(label)))
            if str(kind).casefold() == "section":
                break
        if not section_path or str(section_path[-1][0]).casefold() != "section":
            return False
        section_result = self._find_node_by_target(
            # Reuse the already-selected logical section address, including
            # its compartment and sparse occurrence selector.  Rebuilding a
            # physical wrapper path and shifting the ordinal would change the
            # ordinal's sibling frame: UK's transparent carriers flatten
            # duplicate sections at the logical level, while the physical
            # ``p1group`` path has one section child per carrier.
            target_parent,
            allow_recursive_match=True,
        )
        section = section_result.node
        if section is None or not any(child is parent for child in section.children):
            return False
        anonymous_pgroups = sum(
            1
            for child in section.children
            if str(child.kind).casefold() == "pgroup"
            and not str(child.label or "").strip()
        )
        return anonymous_pgroups > 1

    def _block_malformed_uk_table_geometry(
        self,
        op: LegalOperation,
        node: IRNode | None,
    ) -> bool:
        """Reject malformed table geometry before a table lane can write.

        ``uk_table_cell_span`` retains legacy unit-span defaults for callers
        that are only inspecting source shape.  The replay boundary is
        stricter: a typed table operation must first prove that every explicit
        geometry attribute it may consume is well-formed.  The blocker carries
        the cell path and raw attribute, so no source re-fetch is needed to
        diagnose the residual.
        """

        if not _uk_operation_uses_table_geometry(op):
            return False
        scoped_issues: list[tuple[str, UKTableGeometryIssue]] = []
        if node is not None:
            scoped_issues.extend(
                ("target", issue) for issue in uk_table_geometry_issues(node)
            )
        if op.payload is not None:
            scoped_issues.extend(
                ("payload", issue)
                for issue in uk_table_geometry_issues(op.payload)
            )
        if not scoped_issues:
            return False
        first_scope, first_issue = scoped_issues[0]
        witnesses = tuple(
            {
                **_uk_geometry_issue_detail(issue, scope=scope),
            }
            for scope, issue in scoped_issues[:8]
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_MALFORMED_TABLE_GEOMETRY_RULE_ID,
            message=(
                "UK replay blocked a typed table operation because an explicit "
                "row/column span attribute was malformed; unit-span defaults "
                "cannot acquire replay authority."
            ),
            op=op,
            detail=uk_replay_blocking_action_target_detail(
                op,
                op.target,
                family="source_table_elaboration",
                **_uk_geometry_issue_detail(first_issue, scope=first_scope),
                geometry_issue_count=len(scoped_issues),
                geometry_issue_witnesses=witnesses,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
            ),
        )
        return True

    # ── UK materializer (Wave 5, design §3.1/§3.5). ──────────────────────────
    # The per-op tree dispatch — UK's executor ``apply_op`` (the whole
    # ``_apply_op_with_context`` dispatch over the action mixins, the warm-EID
    # CoW in ``replay_state``, the ``MutationEvent`` stream, the env-gated
    # mutation-boundary probe, and the optional ``write_receipts_out`` sink) IS
    # the UK :class:`~lawvm.core.apply_seam.Materializer`. It is a thin closure
    # over the verbatim ``self.apply_op(op)`` call: NO semantic rewrite, the body
    # mutation is the same warm-EID CoW the prior inline fold ran, and the
    # side channels (``lo_ops_out`` section snapshots, ``mutation_events_out``,
    # ``adjudications_out``, ``write_receipts_out``) stay UK-specific and remain
    # the single producers of their output — exactly like EE's ``_ee_apply_op``
    # closure (``estonia/grafter.py``).
    #
    # UK-SPECIFIC vs SEAM-OWNED. The executor threads its OWN immutable
    # ``self.statute`` across calls (it is a stateful object, unlike NO/SE/EE/EU's
    # pure ``(body, op) -> body`` folds). The materializer therefore verifies the
    # seam supplied that exact live statute, calls the existing dispatch, and
    # returns the new full ``IRStatute``. The seam's identity signal now covers
    # body AND supplements; schedule-only writes cannot be misreported as skips.
    # The boundary gate is ``off`` and receipt/coverage emission is
    # disabled on the bare lane (see ``_uk_seam_apply_profile``) so the
    # seam-routed bare fold is byte-identical to the pre-cutover loop: UK keeps
    # its own per-op probe + receipt sink inside ``apply_op`` as the single
    # producers.
    def _uk_materialize_one(
        self, before_statute: IRStatute, op: LegalOperation
    ) -> MaterializeResult[IRStatute]:
        # ``before_statute`` is the seam's exact state at loop entry. A mismatch
        # is a load-bearing state-threading error, never a reason to keep going.
        if before_statute is not self.statute:
            raise ValueError(
                "UK apply seam state diverged from UKReplayExecutor.statute"
            )
        # The
        # verbatim dispatch (warm-EID CoW + MutationEvent + probe + receipt sink)
        # runs exactly as the pre-cutover ``executor.apply_op(op)`` call did.
        # ``apply_op`` resets ``_uk_declared_recovery_paths`` at entry and the
        # recovery apply branches append to it during the dispatch, so after it
        # returns the carrier holds exactly this op's authorized recovery-retarget
        # parent paths. They are surfaced on the :class:`MaterializeResult` so the
        # seam's always-on LS-01 observer declares the retargeted write as
        # in-boundary (mirrors NO/EE) instead of reading it as an undeclared
        # escape. Production materialization output is unchanged — this only
        # DECLARES the already-happening authorized recovery write.
        mutation_event_start = (
            len(self.mutation_events_out)
            if self.mutation_events_out is not None
            else None
        )
        write_receipt_start = (
            len(self.write_receipts_out)
            if self.write_receipts_out is not None
            else None
        )
        snapshot_start = len(self.lo_ops_out) if self.lo_ops_out is not None else None
        repealed_prefixes_before = set(self._repealed_target_prefixes)
        text_patch_targets_before = {
            key: list(value)
            for key, value in self._applied_text_patch_targets.items()
        }
        oracle_alignment_start = len(self.oracle_alignment_events)
        structure_serial_before = self._structure_mutation_serial
        invariant_serial_before = self._last_invariant_structure_serial
        invariant_violations_before = set(self._seen_invariant_violations)
        # The materializer may build, clear, or patch these indexes while
        # attempting an operation that ultimately proves value-equal.  The
        # immutable ``before_statute`` remains the exact live tree in that
        # case, so preserve its lookup state transactionally instead of
        # discarding every warm index and rebuilding the whole statute on the
        # next lookup.  Shallow copies are sufficient: index entries and cached
        # results point at immutable nodes in ``before_statute``.
        eid_lookup_index_before = (
            None if self._eid_lookup_index is None else dict(self._eid_lookup_index)
        )
        eid_lookup_ambiguous_before = set(self._eid_lookup_ambiguous)
        eid_suffix_lookup_index_before = (
            None
            if self._eid_suffix_lookup_index is None
            else dict(self._eid_suffix_lookup_index)
        )
        eid_suffix_lookup_ambiguous_before = set(self._eid_suffix_lookup_ambiguous)
        eid_search_cache_before = dict(self._eid_search_cache)
        target_lookup_cache_before = dict(self._target_lookup_cache)
        recursive_match_cache_before = dict(self._recursive_match_cache)
        recursive_match_all_cache_before = dict(self._recursive_match_all_cache)
        node_tree_path_index_before = (
            None
            if self._node_tree_path_index is None
            else dict(self._node_tree_path_index)
        )
        self.apply_op(op)
        self._root_mutation_events_for_op(
            op,
            event_start=mutation_event_start or 0,
            before_statute=before_statute,
        )
        changed_paths = diff_ir_statute_paths_identity_pruned(
            before_statute,
            self.statute,
        )
        if not changed_paths:
            # Several UK CoW helpers intentionally mint an equal node before
            # the seam derives landed reality. Restore the no-op identity and
            # retract any side-channel event/receipt/snapshot those helpers
            # emitted; an equal transition is a rejected/no-write op, never a
            # mutation event with a fabricated footprint.
            self.statute = before_statute
            if mutation_event_start is not None and self.mutation_events_out is not None:
                del self.mutation_events_out[mutation_event_start:]
            if write_receipt_start is not None and self.write_receipts_out is not None:
                del self.write_receipts_out[write_receipt_start:]
            if snapshot_start is not None and self.lo_ops_out is not None:
                del self.lo_ops_out[snapshot_start:]
            self._repealed_target_prefixes = repealed_prefixes_before
            self._applied_text_patch_targets = text_patch_targets_before
            del self.oracle_alignment_events[oracle_alignment_start:]
            self._structure_mutation_serial = structure_serial_before
            self._last_invariant_structure_serial = invariant_serial_before
            self._seen_invariant_violations = invariant_violations_before
            # A failed CoW may have patched indexes against temporary equal
            # nodes. Restore the snapshots that belonged to ``before_statute``;
            # retaining the mutated live objects would leave stale identities,
            # while clearing them forces repeated full-tree rebuilds.
            self._eid_lookup_index = eid_lookup_index_before
            self._eid_lookup_ambiguous = eid_lookup_ambiguous_before
            self._eid_suffix_lookup_index = eid_suffix_lookup_index_before
            self._eid_suffix_lookup_ambiguous = eid_suffix_lookup_ambiguous_before
            self._eid_search_cache = eid_search_cache_before
            self._target_lookup_cache = target_lookup_cache_before
            self._recursive_match_cache = recursive_match_cache_before
            self._recursive_match_all_cache = recursive_match_all_cache_before
            self._node_tree_path_index = node_tree_path_index_before
            self._uk_declared_recovery_paths = []
            self._uk_declared_recovery_rule_ids = []
            self._uk_declared_recovery_allowances = []
            self._uk_declared_recovery_witnesses = []
            return MaterializeResult[IRStatute](
                new_state=before_statute,
                applied=False,
                findings=cast(tuple[Finding, ...], tuple(self._uk_materialize_findings)),
            )
        applied = True
        return MaterializeResult[IRStatute](
            new_state=self.statute,
            applied=applied,
            findings=cast(tuple[Finding, ...], tuple(self._uk_materialize_findings)),
            declared_recovery_prefixes=tuple(self._uk_declared_recovery_paths),
            declared_recovery_rule_ids=tuple(self._uk_declared_recovery_rule_ids),
            declared_recovery_allowances=tuple(self._uk_declared_recovery_allowances),
        )

    def _uk_seam_apply_profile(self) -> ApplyProfile[IRStatute]:
        # ``boundary_mode="off"``: the seam's always-on observer is the SINGLE
        # LS-01 producer; the in-fold probe is retired and ``replay_uk_ops`` drains
        # the seam observation into the env-gated
        # ``uk_replay_mutation_boundary_per_op_violation_observed`` adjudication, so
        # the env-flag-ON output is byte-identical to the pre-cutover fold (mirrors
        # NO/SE). ``emit_receipts``/``emit_coverage`` are False on the bare
        # lane: UK's bare ``replay_uk_ops`` result (the materialized
        # ``IRStatute`` + the ``write_receipts_out`` / ``lo_ops_out`` /
        # ``mutation_events_out`` side channels produced INSIDE ``apply_op``)
        # stays byte-identical (no new artifacts). The additive conserved +
        # seam-synthesized-receipt lane is the dedicated
        # ``replay_uk_ops_conserved`` / ``uk_replay_write_receipts`` callers.
        # ``receipt_helper_prefix="UKReplayExecutor.apply_op"`` +
        # ``renumber_migration_rule_ids=(uk_section_renumber_relabel,)`` make the
        # seam-synthesized receipt byte-identical to UK's existing
        # ``emit_uk_op_receipt`` if a caller routes receipts through the seam.
        # ``authorization_resolver=_uk_execution_authorization`` (EV-05): UK is now
        # a MINTING frontend. The resolver reads a proof already on the op's
        # ``execution_authorization`` carrier, else mints one from the op's
        # affecting-act identity (``op.source.statute_id``). A mutating op with a
        # known affecting act goes QUIET on the EV-05 observe gate; an op with no
        # affecting-act identity (unknown authority) emits the non-blocking
        # ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED`` witness to
        # ``AppliedOp.observations`` — never to ``findings`` (byte-identity: the
        # gate's verdict drives no production output; the witness is drained only
        # via the opt-in ``seam_observations_out``). No proof is fabricated for an
        # unknown-authority op (§2.10). UK carries no typed Parsed-vs-Recovered
        # signal on its ops (no ``LegalOperation.scope_confidence`` rider, no
        # ``scope_confidence:`` provenance-tag rung), so AM-01 is NOT wired here.
        def _recovery_allowance_validator(
            op: LegalOperation,
            allowance: DeclaredMutationAllowance,
            before_state: IRStatute,
            candidate_state: IRStatute,
        ) -> bool:
            if not _uk_recovery_allowance_validator(
                op,
                allowance,
                before_state,
                candidate_state,
            ):
                return False
            if _uk_recovery_allowance_has_replay_witness(
                self.adjudications_out,
                op=op,
                allowance=allowance,
                declared_witnesses=self._uk_declared_recovery_witnesses,
            ):
                return True
            # The candidate path/root is structurally valid, but no typed UK
            # replay branch emitted the named proof for this exact operation.
            # Keep the missing-proof residue in the normal adjudication ledger;
            # the core seam will reject the allowance and retain the boundary
            # observation instead of silently widening the mutation region.
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=UK_REPLAY_RECOVERY_ALLOWANCE_WITNESS_MISSING_RULE_ID,
                message=(
                    "UK replay rejected a recovery allowance because its named "
                    "same-operation recovery adjudication was not emitted."
                ),
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    op.target,
                    family="target_resolution_recovery",
                    reason_code="recovery_allowance_witness_missing",
                    recovery_rule_id=allowance.rule_id,
                    declared_recovery_paths=tuple(allowance.paths),
                    strict_disposition="block",
                    quirks_disposition=QuirksDisposition.RECORD,
                ),
            )
            return False

        return ApplyProfile(
            jurisdiction="uk",
            materializer=self._uk_materialize_one,
            region_metric=IR_STATUTE_PATH_METRIC,
            boundary_mode="off",
            emit_receipts=False,
            emit_coverage=False,
            renumber_migration_rule_ids=(UK_SECTION_RENUMBER_RELABEL_RULE_ID,),
            receipt_helper_prefix="UKReplayExecutor.apply_op",
            authorization_resolver=_uk_execution_authorization,
            phase_local_admission_validator=default_phase_local_admission,
            phase_local_admission_mode="observe",
            recovery_allowance_validator=_recovery_allowance_validator,
        )

    def seam_apply_op(self, op: LegalOperation) -> AppliedOp[IRStatute]:
        """Apply one op through the unified core apply seam (Wave 5).

        Routes UK's per-op dispatch through ``core/apply_seam.apply_op`` instead
        of calling ``self.apply_op`` directly. The materializer carries the
        verbatim executor dispatch (warm-EID CoW + MutationEvent + probe +
        receipt sink); the seam owns the ``applied`` derivation. Returns the
        :class:`~lawvm.core.apply_seam.AppliedOp` so a conserved wrapper can read
        ``applied`` for its accepted/rejected partition. The executor's
        ``self.statute`` is replaced by the materializer (UK's stateful
        contract), so the seam's returned ``new_state`` and ``self.statute`` are
        the same reference.
        """
        return core_apply_op(
            self.statute,
            op,
            provenance=op.source,
            profile=self._uk_seam_apply_profile(),
            source_statute=self.statute.statute_id,
            state_head_cache=self._state_head_cache,
        )

    def _apply_op_with_context(self, op: LegalOperation) -> None:
        target = op.target
        # Keep legacy warnings visible during replay runs while also recording
        # structured adjudications for downstream analyses.

        if str(target.special or "") == "whole_act":
            if legacy_text_action_value(op) == "repeal":
                self._log("  EXECUTOR: repealing WHOLE ACT")
                # An already-empty forest is an exact no-op.  The apply seam
                # derives landed truth from the statute diff and rolls back an
                # equal CoW result, but direct executor callers also own the
                # mutation-event/receipt contract and must not see a fabricated
                # whole-act repeal event or a fresh equal statute identity.
                if not self.statute.body.children and not self.statute.supplements:
                    return
                # Sub-PR C+D (audit XJUR-02 / AGENTS.md §2.3): copy-on-write
                # whole-act repeal. ``IRStatute`` is frozen, so the body
                # rebuild assigns a NEW IRNode whose children tuple is empty
                # (no in-place list mutation), then ``self.statute`` itself
                # is rebuilt via ``dc_replace`` to thread the new body/supplements
                # into the immutable statute.
                self.statute = dc_replace(
                    self.statute,
                    body=dc_replace(self.statute.body, children=()),
                    supplements=(),
                )
                self._clear_eid_lookup_index()
                self._note_structure_mutation()
                self._record_whole_act_repeal_mutation_event(op)
                self._record_invariant_violations(op)
            elif legacy_text_action_value(op) == "text_replace":
                self._apply_whole_act_text_patch_op(op, target)
            else:
                self._log(
                    f"  EXECUTOR: WARN whole_act target with unhandled action {op.action!r} — skipping {op.op_id}"
                )
                # θ (§2.3): the unsupported-action reject code is sourced from the
                # UK table's (META, UNSUPPORTED_ACTION) action-admissibility cell,
                # so the code has a single source. Byte-identical
                # (``uk_replay_unsupported_action``). This defensive apply-time
                # arm is normally pre-empted by the whole-act prepare filter
                # (``replay_prepare.py``), which routes through the SAME cell.
                disposition = UK_TOTALIZATION_TABLE.lookup(
                    StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
                )
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
                _append_uk_replay_adjudication(
                    self.adjudications_out,
                    kind=disposition.code,
                    message="UK replay skipped unsupported whole-act action.",
                    op=op,
                    detail=uk_replay_blocking_action_target_detail(op, target),
                )
            return

        target_eid = self._derive_target_eid(target)
        node: IRNode | None
        parent: IRNode | None
        idx: int | None
        node, parent, idx = None, None, None
        # An EID is only a unique identity when the source did not carry an
        # occurrence selector.  Duplicate enacted labels can legitimately
        # share an EID (or the same derived EID); an explicit ``LegalAddress``
        # ordinal is the typed disambiguator and must route through the
        # sibling-aware path resolver below.  The fast path used to ignore the
        # selector and mutate the first EID match in the production fold,
        # while direct resolver callers honored it (AGENTS.md §1.1/§1.9).
        if target_eid and not target.ordinals:
            node, parent, idx = self._find_node_and_parent_statute(
                target_eid,
                allow_sequence_match=False,
                root=uk_target_lookup_root(target),
            )
            if node is not None and (
                not _uk_node_in_target_root(self.statute, target, node)
                or not self._eid_candidate_matches_target_leaf(node, target)
                or self._unordinaled_direct_sibling_collision(target)
            ):
                # A derived eId names one node. It does not choose among
                # unordinaled direct siblings; the path walk below refuses
                # that collision and records the finding.
                node, parent, idx = None, None, None

        if not node:
            allow_compound_subsection_alias = legacy_text_action_value(op) in ("text_replace", "text_repeal")
            node, parent, idx = self._find_node_by_target(
                target,
                allow_compound_subsection_alias=allow_compound_subsection_alias,
                allow_recursive_match=legacy_text_action_value(op) != "insert",
                target_resolution_op=op,
            )
        # A source-owned table-cell selector may deliberately carry the feed's
        # pseudo target ``section:98/subsection:table`` while the enacted IR
        # stores the table under a real subsection (or another transparent
        # descendant).  Resolve only the explicitly declared parent container;
        # the typed selector then proves one unique descendant table/cell.  Do
        # not broaden ordinary targets or turn a missing structural target into
        # a generic recursive fallback (§1.1/§1.11).
        if (
            node is None
            and legacy_text_action_value(op) in {"text_replace", "text_repeal"}
            and target.path
            and target.leaf_label().casefold() == "table"
        ):
            table_selector = _table_cell_selector(op)
            if table_selector is not None and bool(
                table_selector.get("allow_unique_descendant_table")
            ):
                parent_target = target.parent()
                if parent_target is not None:
                    parent_node, parent_parent, parent_index = self._find_node_by_target(
                        parent_target,
                        allow_recursive_match=True,
                    )
                    if parent_node is not None:
                        node, parent, idx = parent_node, parent_parent, parent_index
                        _append_uk_replay_adjudication(
                            self.adjudications_out,
                            kind="uk_replay_target_resolved_by_recursive_descent",
                            message=(
                                "UK replay resolved a source-owned table selector "
                                "against the explicitly addressed parent container; "
                                "the selector must still prove one unique descendant table."
                            ),
                            op=op,
                            detail={
                                **uk_replay_action_target_detail(
                                    op,
                                    target,
                                    blocking=False,
                                ),
                                "recovery_mode": "source_owned_table_descendant_parent",
                                "resolved_parent_target": legal_address_identity_token(
                                    parent_target
                                ),
                                "selector_mode": str(
                                    table_selector.get("selector_mode") or ""
                                ),
                            },
                        )
        # A source-owned table-row insertion may name a subsection/paragraph
        # that an earlier amendment renumbered away while retaining one table
        # under its explicit parent section.  Admit this recovery only when the
        # lowered selector explicitly names a table, opts into unique-descendant
        # carrier resolution, and the immediate parent proves exactly one live
        # table.  Ordinary INSERT targets never recurse or broaden (§1.1/§1.11).
        if (
            node is None
            and legacy_text_action_value(op) == "insert"
            and target.path
        ):
            row_selector = _table_row_insert_selector(op)
            if (
                row_selector is not None
                and bool(row_selector.get("source_names_table"))
                and bool(row_selector.get("allow_unique_descendant_table"))
            ):
                parent_target = target.parent()
                if parent_target is not None:
                    parent_node, parent_parent, parent_index = self._find_node_by_target(
                        parent_target,
                        allow_recursive_match=False,
                    )
                    if parent_node is not None:
                        table_selection = uk_table_selector_tables(
                            parent_node,
                            row_selector,
                        )
                        if len(table_selection.tables) == 1:
                            node, parent, idx = (
                                parent_node,
                                parent_parent,
                                parent_index,
                            )
                            # The table apply helper resolves its target again
                            # from the address it receives.  Thread the exact
                            # proven parent through that local dispatch target;
                            # the operation and selector still retain the
                            # source-named child address as evidence.
                            target = parent_target
                            _append_uk_replay_adjudication(
                                self.adjudications_out,
                                kind="uk_replay_target_resolved_by_recursive_descent",
                                message=(
                                    "UK replay resolved a source-owned table-row "
                                    "insertion against its explicit parent because "
                                    "the parent proved one unique descendant table."
                                ),
                                op=op,
                                detail={
                                    **uk_replay_action_target_detail(
                                        op,
                                        target,
                                        blocking=False,
                                        family="target_resolution_recovery",
                                    ),
                                    "recovery_mode": (
                                        "source_owned_table_descendant_parent_insert"
                                    ),
                                    "resolved_parent_target": legal_address_identity_token(
                                        parent_target
                                    ),
                                    "selector_mode": str(
                                        row_selector.get("selector_mode") or ""
                                    ),
                                    "table_carrier": table_selection.detail.get(
                                        "table_carrier", ""
                                    ),
                                },
                            )
        insert_existing_target_resolution = ""
        if not node:
            node, parent, idx, insert_existing_target_resolution = (
                self._find_existing_insert_target_by_explicit_parent_leaf(target, op)
            )
        if not node and legacy_text_action_value(op) in {"replace", "repeal"}:
            node, parent, idx = self._find_unique_schedule_item_for_source_parent_substitution_range_target(
                target,
                op,
            )
        # Some enacted schedules preserve a named definition entry as a flat
        # text carrier rather than a typed ``schedule_entry`` child. The
        # lowering still owns the exact term in its typed selector. If the
        # explicit entry path is absent, recover only to its explicit schedule
        # parent and let replay prove the unique definition-text preimage.
        if (
            node is None
            and legacy_text_action_value(op) in {"text_replace", "text_repeal"}
            and len(target.path) >= 2
            and str(target.path[-1][0]).casefold() == "schedule_entry"
            and op.text_patch is not None
            and str(op.text_patch.selector.match_text).startswith(
                (
                    "TEXT_IN_DEFINITION_",
                    "TEXT_BEFORE_DEFINITION_",
                    "TEXT_AFTER_DEFINITION_",
                    "TEXT_DEFINITION_ENTRY_",
                )
            )
        ):
            parent_target = target.parent()
            if parent_target is not None:
                parent_node, parent_parent, parent_index = self._find_node_by_target(
                    parent_target,
                    allow_recursive_match=True,
                    target_resolution_op=op,
                )
                if parent_node is not None:
                    node, parent, idx = parent_node, parent_parent, parent_index
                    physical_path = self._tree_path_for_mutable_node(node)
                    if physical_path is not None:
                        self._declare_uk_recovery_path(
                            physical_path,
                            rule_id=_UK_REPLAY_DEFINITION_ENTRY_FLAT_TARGET_RECOVERED_RULE_ID,
                            address=target,
                        )
                    selector_match = str(op.text_patch.selector.match_text)
                    selector_body = selector_match.split("_", 3)[-1]
                    selector_term = selector_body.split(US, 1)[0].strip()
                    _append_uk_replay_adjudication(
                        self.adjudications_out,
                        kind=_UK_REPLAY_DEFINITION_ENTRY_FLAT_TARGET_RECOVERED_RULE_ID,
                        message=(
                            "UK replay recovered a source-named definition entry "
                            "against its explicit schedule parent because the "
                            "enacted IR carries the entry as flat text."
                        ),
                        op=op,
                        detail={
                            **uk_replay_recovery_action_target_detail(
                                op,
                                target,
                                family="target_resolution_recovery",
                                recovery_target=legal_address_identity_token(parent_target),
                                source_shape="flat_definition_entry_text_carrier",
                            ),
                            "source_definition_term": selector_term,
                            "selector": selector_match,
                            "strict_disposition": "record",
                            "quirks_disposition": QuirksDisposition.APPLY,
                        },
                    )
        target_found = node is not None
        if self._block_malformed_uk_table_geometry(op, node):
            return
        self._declare_uk_resolved_target_boundary(op, node, parent)
        if not target_found and self._empty_schedule_root_shape_gap(target):
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind="uk_replay_empty_schedule_shape_gap",
                message="UK replay skipped text-based op: empty schedule root has no descendant target shape.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(
                    op,
                    target,
                    source_shape="empty_schedule_root",
                ),
            )
            return

        if legacy_text_action_value(op) == "repeal":
            self._apply_repeal_op(op, target, node, parent, idx)
            return
        elif legacy_text_action_value(op) == "replace":
            self._apply_replace_op(op, target, node, parent, idx, target_found)
            return
        elif legacy_text_action_value(op) in ("text_replace", "text_repeal"):
            self._apply_text_action_op(op, target, node, parent)
            return
        elif legacy_text_action_value(op) == "insert":
            # Source-owned schedule/table selectors return before the generic
            # inserter reaches its physical-parent declaration.  Declare the
            # exact selected parent only for those typed lanes; ordinary/body
            # inserts retain the generic declaration and its historical
            # adjudication vocabulary.  Missing parents remain unresolved and
            # are handled by the specialized resolver, never guessed here.
            specialized_insert_lane = any(
                selector(op) is not None
                for selector in (
                    _schedule_list_entry_table_rows_selector,
                    _schedule_table_end_rows_selector,
                    _schedule_list_entry_selector,
                    _table_cell_child_list_insert_selector,
                    _table_column_insert_selector,
                    _table_row_insert_selector,
                )
            )
            if specialized_insert_lane:
                insert_parent = parent if parent is not None else node
                self._declare_uk_insert_parent_boundary(
                    op,
                    target,
                    insert_parent,
                    emit_adjudication=False,
                )
            self._apply_insert_op(op, target, node, insert_existing_target_resolution)
            return
        elif legacy_text_action_value(op) == "renumber":
            self._apply_renumber_op(op, target)
            return
        elif legacy_text_action_value(op) == "move":
            # MOVE is part of the neutral operation vocabulary, but UK has no
            # typed relocation/migration lowerer yet.  Keep the lane conserved
            # and fail closed instead of letting an enum member escape through
            # the programming-error arm below.
            self._log(f"  EXECUTOR: unsupported MOVE action — skipping {op.op_id}")
            disposition = UK_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
            )
            if not isinstance(disposition, Reject):
                raise AssertionError("invariant violated: isinstance(disposition, Reject)")
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=disposition.code,
                message=(
                    "UK replay skipped MOVE: no typed UK relocation/migration "
                    "lowerer is available."
                ),
                op=op,
                detail={
                    **uk_replay_blocking_action_target_detail(
                        op,
                        target,
                        family="unsupported_or_unresolved_action",
                        reason_code="uk_move_relocation_unlowered",
                    ),
                    "destination": str(op.destination)
                    if op.destination is not None
                    else "",
                },
            )
            return
        elif legacy_text_action_value(op) == "unknown":
            self._log(f"  EXECUTOR: unknown action — skipping {op.op_id}")
            # θ (§2.3): same (META, UNSUPPORTED_ACTION) action-admissibility cell
            # — the code has a single source. Byte-identical.
            disposition = UK_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
            )
            if not isinstance(disposition, Reject):
                raise AssertionError("invariant violated: isinstance(disposition, Reject)")
            _append_uk_replay_adjudication(
                self.adjudications_out,
                kind=disposition.code,
                message="UK replay skipped unsupported action.",
                op=op,
                detail=uk_replay_blocking_action_target_detail(op, target),
            )
        else:
            raise ValueError(
                f"UKReplayExecutor.apply_op: unhandled action {op.action!r} "
                f"on op {op.op_id}. This is a programming error — every action "
                f"type must be explicitly handled (even if only to skip+warn)."
            )


# ---------------------------------------------------------------------------
# Commencement-aware EID filtering
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Public replay API
# ---------------------------------------------------------------------------


def _prepare_replay_uk_ops(
    ops: Sequence[LegalOperation],
    *,
    base_ir: IRStatute | None = None,
    verbose: bool = False,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> UKReplayPrepareResult:
    """Normalize replay ops so every entry point applies the same semantics."""
    base_executor: UKReplayExecutor | None = UKReplayExecutor(base_ir) if base_ir is not None else None
    return prepare_replay_uk_ops(
        ops,
        base_executor=base_executor,
        verbose=verbose,
        adjudications_out=adjudications_out,
    )


def replay_uk_ops(
    base: IRStatute,
    ops: Sequence[LegalOperation],
    *,
    eid_map: dict[str, str] | None = None,
    text_map: dict[str, str] | None = None,
    allow_oracle_alignment: bool = True,
    verbose: bool = False,
    lo_ops_out: list[LegalOperation] | None = None,
    adjudications_out: list[CompileAdjudication] | None = None,
    mutation_events_out: list[MutationEvent] | None = None,
    migration_events_out: list[MigrationEvent] | None = None,
    write_receipts_out: list[WriteReceipt] | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
    replay_phase_timings_out: dict[str, float] | None = None,
    applied_op_ids_out: set[str] | None = None,
    applied_op_id_counts_out: Counter[str] | None = None,
    applied_op_outcomes_out: list[bool] | None = None,
    apply_terminals_out: list[UKApplyTerminal] | None = None,
    seam_observations_out: list[Finding] | None = None,
    effect_records: Sequence[UKEffectRecord] | None = None,
    effect_diagnostics: Sequence[Mapping[str, Any]] | None = None,
) -> IRStatute:
    """Apply compiled UK legal operations to enacted base, return amended statute.

    This is the primary public entry point for the UK replay engine.  It wraps
    UKReplayExecutor with a clean function signature so callers do not need to
    instantiate the executor directly.

    Args:
        base:       Enacted (base) IRStatute produced by parse_uk_statute_ir().
        ops:        Compiled LegalOperation list from compile_effect_to_ir_ops()
                    or UKReplayPipeline.compile_ops_for_statute().
        eid_map:    Optional oracle EID map for grounding (key → oracle EID).
        text_map:   Optional oracle text map for fuzzy-text grounding.
        allow_oracle_alignment:
                    When True, replay-time oracle adapter behavior is enabled:
                    oracle-zombie collapse preparation plus post-apply EID grounding.
                    When False, replay runs without ORACLE_ALIGNMENT_ONLY mutation help.
        verbose:    If True, executor prints each applied op to stdout.
        lo_ops_out: Optional list to collect top-section snapshots after each
                    structural op.  Pass an empty list; it will be populated with
                    legal operations suitable for replay timelines.
        adjudications_out: Optional list to collect replay skip/no-op adjudications.
                    Entries are `CompileAdjudication` with one of the `uk_replay_*`
                    kinds defined by this executor.
        mutation_events_out:
                    Optional list to collect core mutation events at UK replay
                    mutation sites. This is a debug/evidence stream, not a replay
                    control path.
        migration_events_out:
                    Optional list to collect frontend-owned ``MigrationEvent``
                    projections for renumber/path-changing mutations. Supplying
                    this sink also captures the structural mutation events needed
                    for the projection; the emitted events are evidence for core
                    PIT lineage and do not authorize or alter replay.
        write_receipts_out:
                    Optional list to collect per-op ``WriteReceipt`` records
                    (AGENTS.md §2.3 receipt contract). One receipt per APPLIED
                    op (skipped ops emit none — the adjudication carries the
                    witness). Additive evidence: passing the sink does NOT change
                    the replayed statute (the §2.7 grounding-neutral invariant).
        write_audits_out:
                    Optional list to collect independent observed-vs-declared
                    audits for each emitted write receipt. This is additive
                    evidence and never authorizes replay.
        replay_phase_timings_out:
                    Optional accumulator for replay preparation, per-action
                    apply, and replay finalization timing diagnostics.
        applied_op_ids_out:
                    Optional set to collect the ``op_id`` of every PREPARED op
                    whose seam apply LANDED a write (``AppliedOp.applied`` True).
                    The §1.8 conserved wrapper (:func:`replay_uk_ops_conserved`)
                    reads this to partition prepared ops into accepted (landed)
                    vs apply-skipped (prepared but no body change) — a robust
                    per-op signal sourced from the seam, not from enumerating UK's
                    ~70 adjudication kinds. Additive: passing the sink does NOT
                    change the replayed statute (the §2.7 grounding-neutral
                    invariant); with it absent ``replay_uk_ops`` is byte-identical.
        applied_op_id_counts_out:
                    Optional ``Counter`` accumulating, per ``op_id``, HOW MANY
                    prepared ops carrying that ``op_id`` landed a write. Unlike
                    ``applied_op_ids_out`` (a set that collapses duplicates), this
                    preserves multiplicity so the §1.8 conserved wrapper can build
                    a MULTISET accepted/rejected partition that is faithful even
                    when the compiled op set carries duplicate ``op_id`` values
                    (real UK lowering emits same-op_id sibling ops, e.g. an
                    effect's structural + text repeal legs). Additive: passing the
                    sink does NOT change the replayed statute (the §2.7
                    grounding-neutral invariant); with it absent
                    ``replay_uk_ops`` is byte-identical.
        applied_op_outcomes_out:
                    Optional list receiving one seam ``applied`` boolean for
                    each preparation-accepted op, in exact prepared replay
                    order. Unlike op-id keyed sinks, this positional carrier
                    remains unambiguous when duplicate ids have different
                    prepare/apply outcomes. Additive: passing the sink does
                    NOT change the replayed statute.
        apply_terminals_out:
                    Optional list receiving exactly one typed actual terminal
                    per input operation. Landed rows carry the apply-owned
                    ``WriteReceipt`` and before/after roots; no-write,
                    preparation-rejected, and exceptional rows carry a typed
                    reason. This is evidence only and never changes replay
                    authority. On an exception, the current operation and all
                    remaining input positions are retained before the original
                    exception is re-raised.

    Returns:
        A new IRStatute with all ops applied (deep copy — base is not mutated).

    Op ordering:
        Ops are applied in the order supplied.  Callers should pre-sort by
        (effective_date, sequence) before passing.  UKReplayPipeline already
        does this in compile_ops_for_statute().
    """
    if verbose:
        print(f"  replay_uk_ops: applying {len(ops)} ops to {base.statute_id}")
    replay_phase_t0 = time.perf_counter()
    from lawvm.uk_legislation.strict_profile import active_uk_strict_profile

    strict_profile = active_uk_strict_profile()
    strict_dossier_enabled = bool(
        strict_profile is not None and strict_profile.enforces_uk_fold_exit_dossier
    )
    if strict_dossier_enabled and adjudications_out is None:
        # Strict admission must retain the complete fold ledger even when the
        # caller did not request the public observation sink.  Allocate it
        # before preparation and the seam loop so per-op boundary observations
        # are not lost before the fold-exit gate runs.
        adjudications_out = []
    guard_liveness_enabled = os.environ.get("LAWVM_UK_GUARD_LIVENESS", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    } or strict_dossier_enabled
    # The fold-exit totality probes need the typed mutation-event ledger to
    # distinguish a landed structural removal from a silent disappearance.  A
    # caller may already request that ledger; otherwise collect a private,
    # env-gated copy for the guard only.  Ordinary replay stays byte-identical
    # and pays no event-allocation cost.
    migration_capture: list[MutationEvent] | None = (
        [] if migration_events_out is not None and mutation_events_out is None else None
    )
    guard_mutation_events: list[MutationEvent] | None = (
        None
        if mutation_events_out is not None or migration_capture is not None or not guard_liveness_enabled
        else []
    )
    effective_mutation_events_out = (
        mutation_events_out
        if mutation_events_out is not None
        else migration_capture if migration_capture is not None else guard_mutation_events
    )
    # The timeline probe is opt-in.  When its guard lane is enabled, collect a
    # private physical-snapshot stream even if the caller did not request the
    # public ``lo_ops_out`` projection.  The snapshots are evidence-only and
    # are consumed by the probe's exact witness binder; ordinary replay and
    # public output remain unchanged.
    timeline_snapshot_sink: list[LegalOperation] | None = (
        lo_ops_out
        if lo_ops_out is not None
        else []
        if guard_liveness_enabled
        else None
    )
    mutation_event_start = (
        len(effective_mutation_events_out)
        if effective_mutation_events_out is not None
        else 0
    )
    # Strict fold-exit admission must consider every adjudication emitted by
    # this fold, including per-op seam observations drained inside the loop.
    # Capture the ledger boundary before preparation and replay; taking it
    # after the loop would silently exclude a mutation-boundary observation
    # from the strict trigger set.
    fold_exit_adjudication_start = (
        len(adjudications_out) if adjudications_out is not None else 0
    )

    def _mark_replay_phase(name: str) -> None:
        nonlocal replay_phase_t0
        if replay_phase_timings_out is None:
            return
        now = time.perf_counter()
        replay_phase_timings_out[name] = replay_phase_timings_out.get(name, 0.0) + (
            now - replay_phase_t0
        )
        replay_phase_t0 = now

    prepared_ops = _prepare_replay_uk_ops(
        ops,
        base_ir=base,
        verbose=verbose,
        adjudications_out=adjudications_out,
    )
    _mark_replay_phase("replay_prepare")

    # R9a terminal accounting is built around the existing normal-batch seam.
    # A private receipt sink is used only when the caller asks for terminals so
    # a landed terminal always carries the exact receipt emitted by apply.
    terminal_receipts_out = write_receipts_out
    if apply_terminals_out is not None and terminal_receipts_out is None:
        terminal_receipts_out = []

    executor = UKReplayExecutor(
        base,
        eid_map=(eid_map or {}) if allow_oracle_alignment else {},
        text_map=(text_map or {}) if allow_oracle_alignment else {},
        verbose=verbose,
        lo_ops_out=timeline_snapshot_sink,
        adjudications_out=adjudications_out,
        mutation_events_out=effective_mutation_events_out,
        write_receipts_out=terminal_receipts_out,
        write_audits_out=write_audits_out,
    )
    _mark_replay_phase("replay_executor_init")
    terminal_by_input_index: dict[int, UKApplyTerminal] = {}
    input_ops = tuple(ops)
    accepted_input_indices = tuple(prepared_ops.accepted_input_indices)
    base_root = uk_statute_root_hash(base)

    for input_index, rejected_item in zip(
        prepared_ops.rejected_input_indices,
        prepared_ops.filter_result.rejected_items,
        strict=True,
    ):
        terminal_by_input_index[input_index] = UKApplyTerminal(
            input_index=input_index,
            op_id=input_ops[input_index].op_id,
            terminal_status=UKApplyTerminalStatus.REJECTED,
            before_root=base_root,
            after_root=base_root,
            reason_code=(
                rejected_item.reason_code
                or "uk_apply_terminal_preparation_rejected"
            ),
        )

    def _flush_apply_terminals() -> None:
        if apply_terminals_out is None:
            return
        missing = [
            index for index in range(len(input_ops))
            if index not in terminal_by_input_index
        ]
        if missing:
            raise RuntimeError(
                "UK apply terminal account is incomplete at normal replay exit: "
                + ",".join(str(index) for index in missing)
            )
        apply_terminals_out.extend(
            terminal_by_input_index[index] for index in range(len(input_ops))
        )

    def _apply_with_terminal(
        *,
        input_index: int,
        accepted_position: int,
        op: LegalOperation,
    ) -> AppliedOp[IRStatute]:
        before = executor.statute
        before_root = uk_statute_root_hash(before)
        receipt_start = (
            len(terminal_receipts_out)
            if terminal_receipts_out is not None
            else None
        )
        try:
            applied = executor.seam_apply_op(op)
        except Exception as exc:
            after = executor.statute
            after_root = uk_statute_root_hash(after)
            changed_paths = changed_paths_for_transition(before, after)
            terminal_by_input_index[input_index] = UKApplyTerminal(
                input_index=input_index,
                op_id=op.op_id,
                terminal_status=UKApplyTerminalStatus.EXCEPTION,
                before_root=before_root,
                after_root=after_root,
                changed_paths=changed_paths,
                reason_code="uk_apply_terminal_exception",
                exception_type=type(exc).__name__,
                exception_detail=(str(exc) or type(exc).__name__)[:400],
            )
            # Preserve total accounting for positions that the original fold
            # cannot reach after the exception.  They are typed rejections,
            # not silently absent operations; the original exception remains
            # authoritative and is re-raised below.
            for future_index in accepted_input_indices[accepted_position + 1 :]:
                terminal_by_input_index.setdefault(
                    future_index,
                    UKApplyTerminal(
                        input_index=future_index,
                        op_id=input_ops[future_index].op_id,
                        terminal_status=UKApplyTerminalStatus.REJECTED,
                        before_root=after_root,
                        after_root=after_root,
                        reason_code="uk_apply_terminal_not_attempted_after_exception",
                    ),
                )
            _flush_apply_terminals()
            raise

        after = executor.statute
        after_root = uk_statute_root_hash(after)
        changed_paths = changed_paths_for_transition(before, after)
        receipt = None
        if receipt_start is not None and terminal_receipts_out is not None:
            new_receipts = terminal_receipts_out[receipt_start:]
            if len(new_receipts) == 1:
                receipt = new_receipts[0]
            elif len(new_receipts) > 1:
                # The seam must emit at most one physical receipt per op. Keep
                # the replay result intact but surface the accounting defect as
                # a typed rejection rather than selecting one by list order.
                terminal_by_input_index[input_index] = UKApplyTerminal(
                    input_index=input_index,
                    op_id=op.op_id,
                    terminal_status=UKApplyTerminalStatus.REJECTED,
                    before_root=before_root,
                    after_root=after_root,
                    changed_paths=changed_paths,
                    reason_code="uk_apply_terminal_multiple_receipts",
                )
                return applied
        if applied.applied:
            if receipt is None:
                terminal_by_input_index[input_index] = UKApplyTerminal(
                    input_index=input_index,
                    op_id=op.op_id,
                    terminal_status=UKApplyTerminalStatus.REJECTED,
                    before_root=before_root,
                    after_root=after_root,
                    changed_paths=changed_paths,
                    reason_code="uk_apply_terminal_landed_receipt_missing",
                )
            else:
                terminal_by_input_index[input_index] = UKApplyTerminal(
                    input_index=input_index,
                    op_id=op.op_id,
                    terminal_status=UKApplyTerminalStatus.LANDED,
                    before_root=before_root,
                    after_root=after_root,
                    changed_paths=changed_paths,
                    write_receipt=receipt,
                )
        else:
            terminal_by_input_index[input_index] = UKApplyTerminal(
                input_index=input_index,
                op_id=op.op_id,
                terminal_status=UKApplyTerminalStatus.NO_WRITE,
                before_root=before_root,
                after_root=after_root,
                reason_code="uk_apply_terminal_no_write",
            )
        return applied

    # ── Seam loop (design §3.1, Wave 5): apply each prepared op through the
    # unified per-op kernel. ``executor.seam_apply_op`` wraps UK's verbatim
    # executor dispatch behind the core seam's :class:`Materializer`; the seam
    # owns the ``applied`` derivation and (here-disabled) receipt/coverage
    # outputs, while UK's warm-EID CoW, MutationEvent stream, ``lo_ops_out``
    # snapshots, and ``write_receipts_out`` sink stay the single producers inside
    # ``apply_op`` (byte-identical to the pre-cutover loop). The per-op boundary
    # adjudication is now the seam-observation DRAIN below (the in-fold probe is
    # retired). Op input order is preserved exactly (UK ordering is settled
    # upstream in ``prepared_ops.accepted_ops``; the seam loop does not re-order).
    if replay_phase_timings_out is None:
        for accepted_position, op in enumerate(prepared_ops.accepted_ops):
            input_index = accepted_input_indices[accepted_position]
            applied = _apply_with_terminal(
                input_index=input_index,
                accepted_position=accepted_position,
                op=op,
            )
            if applied_op_outcomes_out is not None:
                applied_op_outcomes_out.append(applied.applied)
            if applied.applied:
                if applied_op_ids_out is not None:
                    applied_op_ids_out.add(op.op_id)
                if applied_op_id_counts_out is not None:
                    applied_op_id_counts_out[op.op_id] += 1
            # ── B-enforcement (LS-01): drain the seam's OBSERVE lane. The seam's
            # always-on per-op mutation-boundary audit routes any
            # ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` escape witness to
            # ``AppliedOp.observations`` (NEVER ``findings`` while
            # ``boundary_mode="off"`` — production output is byte-identical). When
            # ``seam_observations_out`` is provided (the corpus boundary-clean
            # MEASUREMENT + block-promotion decision), they are appended verbatim.
            # Default ``None`` is a pure no-op (byte-identical).
            if seam_observations_out is not None and applied.observations:
                seam_observations_out.extend(applied.observations)
            # ── LS-01 cleanup: drain the boundary observation into the env-gated
            # UK adjudication (the retired in-fold probe's surface). The seam ran
            # the IDENTICAL core audit with the SAME ``declared_recovery_prefixes``
            # the probe used; default (env-off or ``adjudications_out is None``) is
            # a pure no-op → byte-identical production.
            _uk_drain_seam_boundary_observations(
                applied.observations,
                adjudications_out=adjudications_out,
                source_statute=base.statute_id,
                op_id=op.op_id,
            )
    else:
        for accepted_position, op in enumerate(prepared_ops.accepted_ops):
            op_t0 = time.perf_counter()
            input_index = accepted_input_indices[accepted_position]
            applied = _apply_with_terminal(
                input_index=input_index,
                accepted_position=accepted_position,
                op=op,
            )
            if applied_op_outcomes_out is not None:
                applied_op_outcomes_out.append(applied.applied)
            if applied.applied:
                if applied_op_ids_out is not None:
                    applied_op_ids_out.add(op.op_id)
                if applied_op_id_counts_out is not None:
                    applied_op_id_counts_out[op.op_id] += 1
            if seam_observations_out is not None and applied.observations:
                seam_observations_out.extend(applied.observations)
            _uk_drain_seam_boundary_observations(
                applied.observations,
                adjudications_out=adjudications_out,
                source_statute=base.statute_id,
                op_id=op.op_id,
            )
            action_name = legacy_text_action_value(op)
            key = f"replay_apply_{action_name}"
            replay_phase_timings_out[key] = replay_phase_timings_out.get(key, 0.0) + (
                time.perf_counter() - op_t0
            )
        replay_phase_t0 = time.perf_counter()

    _flush_apply_terminals()

    if adjudications_out is not None:
        append_replay_fold_text_duplication_adjudications(
            adjudications_out,
            frozen_statute=executor.statute,
            source_statute=base.statute_id,
        )
        _mark_replay_phase("replay_fold_text_duplication")

    replayed = executor.statute
    if migration_events_out is not None:
        from lawvm.uk_legislation.uk_migration_events import derive_uk_migration_events

        current_mutation_events = tuple(effective_mutation_events_out or ())[
            mutation_event_start:
        ]
        migration_events_out.extend(derive_uk_migration_events(current_mutation_events))
    try:
        _run_uk_fold_exit_guard_liveness(
            base=base,
            replayed=replayed,
            accepted_ops=prepared_ops.accepted_ops,
            mutation_events=effective_mutation_events_out,
            adjudications_out=adjudications_out,
            fold_exit_adjudication_start=fold_exit_adjudication_start,
            pit_date=_uk_fold_guard_pit_date(base, prepared_ops.accepted_ops),
            effect_records=effect_records,
            effect_diagnostics=effect_diagnostics or (),
            replay_snapshots=timeline_snapshot_sink,
        )
    finally:
        # Do not let an executor retained by a caller keep replay roots alive
        # after the fold's evidence has been consumed.
        executor.clear_state_head_memo()
    _mark_replay_phase("replay_to_ir")
    return replayed


def _run_uk_fold_exit_guard_liveness(
    *,
    base: IRStatute,
    replayed: IRStatute,
    accepted_ops: list[LegalOperation] | tuple[LegalOperation, ...],
    mutation_events: list[MutationEvent] | None,
    adjudications_out: list[CompileAdjudication] | None,
    pit_date: str = "",
    effect_records: Sequence[UKEffectRecord] | None = None,
    effect_diagnostics: Sequence[Mapping[str, Any]] = (),
    replay_snapshots: Sequence[LegalOperation] | None = None,
    fold_exit_adjudication_start: int = 0,
) -> None:
    """Run the opt-in UK fold-exit probes on the conserved production fold.

    ``UKReplayPipeline.apply_ops`` historically hosted these probes, while the
    benchmark's conserved wrapper used ``replay_uk_ops`` directly.  That left
    the guard-liveness tests disconnected from the real bench lane.  The
    explicit environment gate keeps ordinary output byte-stable; the strict
    source-first loop turns it on and receives one execution receipt plus any
    probe findings.
    """

    from lawvm.uk_legislation.strict_profile import active_uk_strict_profile

    strict_profile = active_uk_strict_profile()
    strict_dossier_enabled = bool(
        strict_profile is not None and strict_profile.enforces_uk_fold_exit_dossier
    )
    if (
        os.environ.get("LAWVM_UK_GUARD_LIVENESS", "").strip().lower()
        not in {
            "1",
            "true",
            "yes",
            "on",
        }
        and not strict_dossier_enabled
    ):
        return
    from lawvm.uk_legislation.materialization_totality_probe import (
        probe_uk_materialization_totality,
    )
    from lawvm.uk_legislation.identity_intrinsic_probe import probe_uk_identity_intrinsic
    from lawvm.uk_legislation.lineage_acyclic_probe import probe_uk_lineage_acyclic
    from lawvm.uk_legislation.commencement_effect_totality_probe import (
        probe_uk_commencement_effect_totality,
    )
    from lawvm.uk_legislation.overlay_authorization_probe import (
        probe_uk_overlay_authorization,
    )
    from lawvm.uk_legislation.observation_promoted_to_authority_probe import (
        probe_uk_observation_promoted_to_authority,
    )
    from lawvm.uk_legislation.unknown_attestation_policy_probe import (
        probe_uk_unknown_attestation_policy,
    )
    from lawvm.uk_legislation.timeline_invariants_probe import (
        probe_uk_timeline_invariants,
    )
    from lawvm.uk_legislation.target_placement_probe import (
        probe_uk_target_placement,
    )
    from lawvm.uk_legislation.citation_graph_totality_probe import (
        probe_uk_citation_graph_totality,
    )
    from lawvm.uk_legislation.temporal_extent_totality_probe import (
        probe_uk_temporal_extent_totality,
    )
    from lawvm.uk_legislation.uk_migration_events import derive_uk_migration_events

    source_statute = str(base.statute_id or "")
    if strict_dossier_enabled and adjudications_out is None:
        # Strict admission needs to preserve the complete probe ledger even
        # when the caller did not request the public observation sink. The
        # typed rejection below carries that preserved ledger.
        adjudications_out = []
    migration_events = derive_uk_migration_events(mutation_events or ())
    if adjudications_out is not None:
        adjudications_out.append(
            CompileAdjudication(
                kind="uk_replay_guard_liveness_executed",
                message=(
                    "UK fold-exit totality probes executed on the conserved "
                    "production replay lane. This receipt is evidence of guard "
                    "reachability, not replay authority."
                ),
                source_statute=source_statute,
                blocking=False,
                phase="replay",
                detail={
                    "owner_phase": uk_phase_owner_for_diagnostic(
                        {"rule_id": "uk_replay_guard_liveness_executed", "phase": "replay"}
                    ),
                    "guard_lane": "uk_conserved_replay_fold_exit",
                    "probe_count": 12,
                    "probe_mode": "observation_only",
                },
            )
        )
    probe_uk_materialization_totality(
        base=base,
        replayed=replayed,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
        mutation_events=mutation_events or (),
    )
    probe_uk_identity_intrinsic(
        replayed,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_lineage_acyclic(
        mutation_events,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_commencement_effect_totality(
        accepted_ops,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_overlay_authorization(
        replayed,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_observation_promoted_to_authority(
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_unknown_attestation_policy(
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_timeline_invariants(
        base,
        accepted_ops,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
        pit_date=pit_date,
        materialized_ir=replayed,
        migration_events=migration_events,
        replay_snapshots=replay_snapshots,
    )
    probe_uk_target_placement(
        mutation_events,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    probe_uk_citation_graph_totality(
        replayed,
        adjudications_out=adjudications_out,
        source_statute=source_statute,
    )
    # The source-effect ledger is available only to the source-first bench
    # caller.  Direct replay callers retain the historical guard surface; the
    # optional carrier prevents a missing acquisition lane from becoming an
    # invented temporal/extent default.
    if effect_records is not None:
        probe_uk_temporal_extent_totality(
            effect_records,
            effect_diagnostics,
            adjudications_out=adjudications_out,
            source_statute=source_statute,
        )
    if strict_dossier_enabled:
        from lawvm.uk_legislation.strict_fold_exit_gate import enforce_uk_strict_dossier

        if adjudications_out is None:
            raise AssertionError("invariant violated: adjudications_out is not None")
        enforce_uk_strict_dossier(
            adjudications_out,
            start_index=fold_exit_adjudication_start,
            source_statute=source_statute,
            profile_name=str(strict_profile.profile_name),
        )


def _uk_fold_guard_pit_date(
    base: IRStatute,
    accepted_ops: list[LegalOperation] | tuple[LegalOperation, ...],
) -> str:
    """Select the probe's as-of date from typed timeline evidence.

    The guard is an audit of the fold, not a legal-state selector.  Prefer an
    explicit PIT date carried by the parsed base; otherwise use the latest
    valid effective date carried by accepted source operations.  A malformed
    or absent date remains a typed probe skip (and therefore remains visible to
    the strict guard gate) rather than being replaced with wall-clock time.
    """

    metadata = base.metadata or {}
    explicit = str(metadata.get("pit_date") or "").strip()
    if explicit:
        try:
            return date.fromisoformat(explicit).isoformat()
        except ValueError:
            return ""
    candidates: list[str] = []
    candidates.extend(
        str(op.source.effective).strip()
        for op in accepted_ops
        if op.source is not None and str(op.source.effective).strip()
    )
    if not candidates:
        return ""
    valid: list[date] = []
    for candidate in candidates:
        try:
            valid.append(date.fromisoformat(candidate))
        except ValueError:
            # Leave the invalid source date visible through the probe's
            # ``pit_date_unavailable``/skip receipt; never guess a date.
            continue
    if not valid:
        return ""
    return max(valid).isoformat()
