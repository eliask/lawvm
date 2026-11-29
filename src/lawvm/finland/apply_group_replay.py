"""Apply-group snapshot and path-hint replay helpers for Finland."""

import datetime as dt
from dataclasses import dataclass, field, replace as dc_replace
from typing import TYPE_CHECKING

from lawvm.core import tree_ops as _tops
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_lineage import LineageBranchAmbiguityError
from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
    _resolve_canonical_receipt_path,
)
from lawvm.finland.apply_loop_state import ApplyGroupState
from lawvm.finland.apply_runtime_support import (
    _prefer_unique_substantive_section_path_over_placeholder,
    _resolved_destination_path_for_rop,
    _valid_target_group_path_hint,
)
from lawvm.finland.apply_payload_ops import _find_amend_paragraph
from lawvm.finland.migration_ledger import MigrationLedger, migration_lower_bound_for_op
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.promotion_apply_occurrence import (
    FiMutationBoundaryDisposition,
)
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    emit_granular_subsection_timeline_ops,
    emit_landed_exact_timeline_ops,
    emit_landed_migration_timeline_ops,
    emit_landed_recovery_timeline_ops,
    emit_source_complete_chapter_omission_timeline_ops,
    emit_uncovered_section_replace_member_captures,
)
from lawvm.finland.source_pathology import (
    build_timeline_export_authority_unresolved_pathology,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.timeline_export_plan import (
    TIMELINE_EXPORT_ADDRESS_IDENTITY_UNSUPPORTED_REASON,
    TimelineExportMode,
    classify_timeline_export_plan,
    partition_exact_descendant_and_renumber_members,
    partition_timeline_export_members,
)

if TYPE_CHECKING:
    from lawvm.core.compile_result import SourcePathology
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
    from lawvm.finland.source_model import AmendmentSourceModel

@dataclass(frozen=True, slots=True)
class ApplyGroupSnapshotRequest:
    """Replay state needed to decide whether an apply group emits a timeline snapshot."""

    state: ReplayState
    group: ApplyGroupState
    amendment_id: str
    source_title: str
    amendment_issue_date: dt.date | None
    amendment_effective_date: dt.date | None
    migration_ledger: MigrationLedger | None
    # Full amendment-local canonical op inventory.  The current apply group
    # is target-partitioned; projection proofs may consult this typed sibling
    # inventory for source-accounting only, never for target selection.
    amendment_rops: tuple[ResolvedOp, ...] = ()
    # The acquired source model carries the explicitly selected payload
    # expression.  Timeline export may use it only for an exact, binding-
    # proved landed-subtree witness; it never re-parses source text here.
    source_model: "AmendmentSourceModel | None" = None


@dataclass(frozen=True, slots=True)
class ApplyGroupSnapshotSinks:
    """Mutable output channels for apply-group snapshot emission."""

    lo_ops_out: list[LegalOperation] | None = None
    source_pathologies_out: list["SourcePathology"] | None = None
    same_effective_target_partitions_out: list[
        SameEffectiveTargetPartition
    ] = field(default_factory=list)
    member_emission_captures_out: list[FiAppliedMemberEmissionCapture] | None = None


@dataclass(frozen=True, slots=True)
class SameEffectiveTargetConflict:
    effective: str
    authority_layer: str
    legal_status: str
    branch_id: str
    scenario_id: str
    target_path: tuple[tuple[str, str], ...]
    rows: tuple[LegalOperation, ...]
    reason_code: str


@dataclass(frozen=True, slots=True)
class SameEffectiveTargetBenignDuplicate:
    effective: str
    authority_layer: str
    legal_status: str
    branch_id: str
    scenario_id: str
    target_path: tuple[tuple[str, str], ...]
    retained: LegalOperation
    duplicates: tuple[LegalOperation, ...]


@dataclass(frozen=True, slots=True)
class SameEffectiveTargetPartition:
    """Banked non-authorizing shape awaiting core temporal slot accounts."""

    accepted: tuple[LegalOperation, ...] = ()
    conflicts: tuple[SameEffectiveTargetConflict, ...] = ()
    benign_duplicates: tuple[SameEffectiveTargetBenignDuplicate, ...] = ()


IDEMPOTENT_CHILD_NOOP_RULE_ID = "fi.apply.idempotent_child_noop.v1"

# A source group may carry an exact descendant INSERT/REPLACE together with a
# separate typed RENUMBER member.  The two lanes have distinct proof owners:
# the descendant row is authorized by the exact landed subtree proof, while the
# renumber row (or its typed failure) is owned by the migration lane.  Keep this
# partition visible as provenance rather than letting the presence of the
# migration member demote the exact child to a broad receipt snapshot.
FI_MIXED_EXACT_DESCENDANT_RENUMBER_PARTITION_RULE_ID = (
    "fi.timeline.mixed_exact_descendant_renumber_partition.v1"
)


def _proves_exact_idempotent_child_noop(
    evidence: "AppliedGroupMemberEvidence",
) -> bool:
    """Prove a required child op was already present with its source payload.

    A required canonical op normally may not disappear merely because apply
    returned no tree write.  The one explicit exception is a same-effective
    child INSERT/REPLACE whose typed source payload is already exactly at the
    named child address.  The full before/after tree witness, canonical parse
    witness, and source-child equality make this an owned idempotent no-op;
    object identity or text-only equality is not sufficient.
    """

    rop = evidence.rop
    before = evidence.full_tree_before
    after = evidence.full_tree_after
    if rop is None or before is None or after is None or before != after:
        return False
    if evidence.disposition != "NO_APPLY_PASS":
        return False
    if evidence.boundary_account.disposition is not FiMutationBoundaryDisposition.CLEAR:
        return False
    address = rop.resolved_target_address
    if (
        address is None
        or rop.resolved_target_subitem_label is None
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or rop.op.lo is None
        or rop.op.lo.parse_witness is None
    ):
        return False
    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    if len(target_path) < 2 or target_path[-1][0] != "subparagraph":
        return False
    target_node = _resolve_canonical_receipt_path(after, target_path)
    if target_node is None or target_node.kind is not IRNodeKind.SUBPARAGRAPH:
        return False
    source_parent = _find_amend_paragraph(
        target_path[-2][1],
        rop.resolved_amend_sub_ir(),
        rop.muutos_ir,
    )
    if source_parent is None:
        return False
    matches = tuple(
        child
        for child in source_parent.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
        and child.label
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    return len(matches) == 1 and matches[0] == target_node


def _apply_group_member_subset(
    group: ApplyGroupState,
    members: tuple[ResolvedOp, ...],
) -> ApplyGroupState:
    """Retain one set-exact member subset with its phase-local evidence."""

    member_ids = {id(member) for member in members}
    evidence = [
        item for item in group.member_evidence if id(item.rop) in member_ids
    ]
    if len(evidence) != len(members):
        raise RuntimeError(
            "FI_TIMELINE_EXPORT_MEMBER_EVIDENCE_PARTITION_INCOMPLETE"
        )
    return ApplyGroupState(
        prev_group_key=group.prev_group_key,
        group_rops=list(members),
        group_path_hint=group.group_path_hint,
        audits=list(group.audits),
        member_evidence=evidence,
        next_apply_sequence=group.next_apply_sequence,
        amendment_op_id_account=group.amendment_op_id_account,
    )


def emit_apply_group_snapshot_if_allowed(
    request: ApplyGroupSnapshotRequest,
    sinks: ApplyGroupSnapshotSinks | None = None,
) -> SameEffectiveTargetPartition:
    """Emit a timeline snapshot for the current apply group when replay permits it."""
    state = request.state
    group = request.group
    lo_ops_out = sinks.lo_ops_out if sinks is not None else None
    source_pathologies_out = sinks.source_pathologies_out if sinks is not None else None
    amendment_id = request.amendment_id
    source_title = request.source_title
    amendment_issue_date = request.amendment_issue_date
    amendment_effective_date = request.amendment_effective_date
    migration_ledger = request.migration_ledger
    source_model = request.source_model
    scoped_commencement = (
        source_model.scoped_commencement_effective_overrides(amendment_id)
        if source_model is not None else None
    )

    def _capture_uncovered_rows(rows: list[LegalOperation]) -> None:
        captures_out = (
            sinks.member_emission_captures_out
            if sinks is not None
            else None
        )
        if captures_out is None:
            return
        emit_uncovered_section_replace_member_captures(
            tuple(group.member_evidence),
            rows,
            captures_out,
            scoped_commencement=scoped_commencement,
        )

    if (lo_ops_out is None) != (source_pathologies_out is None):
        raise RuntimeError(
            "FI_TIMELINE_EXPORT_SINK_PAIR_REQUIRED: timeline rows and "
            "timeline authority pathologies must be collected together"
        )
    if not group.group_rops:
        return SameEffectiveTargetPartition()
    if lo_ops_out is None:
        return SameEffectiveTargetPartition()
    amendment_identity = group.amendment_op_id_account
    if not amendment_identity.valid:
        identity_reasons = []
        if amendment_identity.blank_positions:
            identity_reasons.append("timeline_export_amendment_op_id_blank")
        if amendment_identity.duplicate_ids:
            identity_reasons.append(
                "timeline_export_amendment_op_id_duplicate"
            )
        for reason_code in identity_reasons:
            _emit_no_export_pathologies(
                group,
                source_pathologies_out,
                reason_code=reason_code,
            )
        return SameEffectiveTargetPartition()
    member_op_ids = tuple(rop.op_id or "" for rop in group.group_rops)
    identity_reasons: list[str] = []
    if any(not op_id.strip() for op_id in member_op_ids):
        identity_reasons.append("timeline_export_member_op_id_blank")
    if len(set(member_op_ids)) != len(member_op_ids):
        identity_reasons.append("timeline_export_member_op_id_duplicate")
    if identity_reasons:
        for reason_code in identity_reasons:
            _emit_no_export_pathologies(
                group,
                source_pathologies_out,
                reason_code=reason_code,
            )
        return SameEffectiveTargetPartition()
    first_rop = group.group_rops[0]
    group_key = first_rop.resolved_group_key_view
    omission_rows: list[LegalOperation] = []
    emit_source_complete_chapter_omission_timeline_ops(
        group.group_rops,
        tuple(group.member_evidence),
        omission_rows,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
        source_pathologies_out,
        amendment_rops=request.amendment_rops,
        path_hint=group.group_path_hint,
    )
    lo_ops_out.extend(omission_rows)

    def _with_omission_rows(
        partition: SameEffectiveTargetPartition,
    ) -> SameEffectiveTargetPartition:
        if not omission_rows:
            return partition
        return dc_replace(
            partition,
            accepted=(*omission_rows, *partition.accepted),
        )

    # An item-intro recovery has a valid typed merge witness, but its source
    # address carries the legacy ``item/.../johd`` facet which the generic
    # address-identity partition must reject.  Admit only the evidence-owned
    # recovery members through their dedicated exact-child projector before
    # partitioning the remaining group; unsupported ordinary item-intro ops stay
    # localized refusals.
    item_johd_recovery_rule = (
        RecoveryKind.ITEM_JOHD_CLAIMED_SUBPARAGRAPH_MERGE.value
    )
    item_johd_members = tuple(
        evidence.rop
        for evidence in group.member_evidence
        if evidence.write_receipt is not None
        and evidence.write_receipt.recovery_rule_ids == (item_johd_recovery_rule,)
    )
    pre_recovery_rows: list[LegalOperation] = []
    pre_recovery_owned: set[str] = set()
    if item_johd_members:
        item_johd_ids = {id(rop) for rop in item_johd_members}
        pre_recovery_owned.update(
            emit_landed_recovery_timeline_ops(
                list(item_johd_members),
                tuple(
                    evidence
                    for evidence in group.member_evidence
                    if id(evidence.rop) in item_johd_ids
                ),
                pre_recovery_rows,
                amendment_id,
                source_title,
                amendment_issue_date,
                amendment_effective_date,
                source_pathologies_out,
                path_hint=group.group_path_hint,
                defer_failed_exact_descendant=True,
            )
        )
        remaining_members = tuple(
            rop
            for rop in group.group_rops
            if (rop.op_id or "") not in pre_recovery_owned
        )
        if not remaining_members:
            lo_ops_out.extend(pre_recovery_rows)
            return _with_omission_rows(
                SameEffectiveTargetPartition(accepted=tuple(pre_recovery_rows))
            )
        group = _apply_group_member_subset(group, remaining_members)

    member_partition = partition_timeline_export_members(group.group_rops)
    unsupported_ids = {
        rop.op_id or ""
        for rop in member_partition.unsupported_address_identity
    }
    if unsupported_ids:
        _emit_no_export_pathologies(
            group,
            source_pathologies_out,
            reason_code=(
                TIMELINE_EXPORT_ADDRESS_IDENTITY_UNSUPPORTED_REASON
            ),
            only_op_ids=unsupported_ids,
        )
    supported_members = member_partition.supported
    if not supported_members:
        return _with_omission_rows(SameEffectiveTargetPartition())
    if len(supported_members) != len(group.group_rops):
        group = _apply_group_member_subset(
            group,
            supported_members,
        )

    # RENUMBER is a separate migration-family action, so it must not downgrade
    # otherwise exact descendant members to the receipt-directed parent lane.
    # This is a deterministic typed partition: every member must be either an
    # exact descendant INSERT/REPLACE/REPEAL or a RENUMBER.  Any third family
    # stays on the conservative mixed/receipt path below.  The migration member
    # is still passed through its normal emitter, which preserves a required
    # failed renumber as a typed residual; only the exact descendants are sent
    # to the exact subtree proof lane.
    mixed_partition = partition_exact_descendant_and_renumber_members(
        group.group_rops
    )
    if mixed_partition.is_mixed_exact_renumber:
        candidate_rows: list[LegalOperation] = list(pre_recovery_rows)
        pre_partition_row_count = len(candidate_rows)
        renumber_group = _apply_group_member_subset(
            group,
            mixed_partition.renumber,
        )
        emit_landed_migration_timeline_ops(
            renumber_group.group_rops,
            tuple(renumber_group.member_evidence),
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            path_hint=group.group_path_hint,
            migration_ledger=migration_ledger,
            source_pathologies_out=source_pathologies_out,
        )
        exact_group = _apply_group_member_subset(
            group,
            mixed_partition.exact_descendant,
        )
        exact_lane_owned = emit_granular_subsection_timeline_ops(
            state,
            exact_group.group_rops,
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            apply_evidence=tuple(exact_group.member_evidence),
            path_hint=group.group_path_hint,
            source_pathologies_out=source_pathologies_out,
            scoped_commencement=scoped_commencement,
        )
        if not exact_lane_owned:
            raise RuntimeError(
                "FI_TIMELINE_EXPORT_PLAN_PARITY: mixed exact-descendant "
                "partition was not accepted by its exact exporter"
            )
        # Rows created by the two partitioned lanes carry the seam witness;
        # pre-recovery rows were emitted by an earlier dedicated owner and are
        # intentionally left untouched.
        for index in range(pre_partition_row_count, len(candidate_rows)):
            candidate_rows[index] = dc_replace(
                candidate_rows[index],
                provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *candidate_rows[index].provenance_tags,
                            FI_MIXED_EXACT_DESCENDANT_RENUMBER_PARTITION_RULE_ID,
                        )
                    )
                ),
            )
        candidate_rows.sort(key=lambda row: row.sequence)
        _capture_uncovered_rows(lo_ops_out)
        lo_ops_out.extend(candidate_rows)
        return _with_omission_rows(
            SameEffectiveTargetPartition(accepted=tuple(candidate_rows))
        )

    export_plan = classify_timeline_export_plan(
        group.group_rops,
        target_unit_kind=group_key.unit_kind,
    )
    if export_plan.mode is TimelineExportMode.NO_EXPORT:
        _emit_no_export_pathologies(
            group,
            source_pathologies_out,
            reason_code=export_plan.reasons[0],
        )
        return SameEffectiveTargetPartition()
    if export_plan.mode is TimelineExportMode.EXACT_DESCENDANT_OPS:
        candidate_rows: list[LegalOperation] = list(pre_recovery_rows)
        recovery_projection_kinds = frozenset(
            {
                RecoveryKind.ITEM_REPLACE_TAIL_SUBSECTION_ABSORB.value,
                RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE.value,
                RecoveryKind.COMPOUND_ITEM_INSERT_APPEND.value,
            }
        )
        parent_recovery_members = tuple(
            evidence.rop
            for evidence in group.member_evidence
            if evidence.write_receipt is not None
            and any(
                rule_id in recovery_projection_kinds
                for rule_id in evidence.write_receipt.recovery_rule_ids
            )
        )
        parent_recovery_member_ids = {
            id(rop) for rop in parent_recovery_members
        }
        recovery_owned = (
            emit_landed_recovery_timeline_ops(
                list(parent_recovery_members),
                tuple(
                    evidence
                    for evidence in group.member_evidence
                    if id(evidence.rop) in parent_recovery_member_ids
                ),
                candidate_rows,
                amendment_id,
                source_title,
                amendment_issue_date,
                amendment_effective_date,
                source_pathologies_out,
                path_hint=group.group_path_hint,
                defer_failed_exact_descendant=True,
            )
            if parent_recovery_members
            else frozenset()
        )
        exact_members = tuple(
            rop
            for rop in group.group_rops
            if (rop.op_id or "") not in recovery_owned
        )
        exact_group = (
            group
            if len(exact_members) == len(group.group_rops)
            else (
                _apply_group_member_subset(group, exact_members)
                if exact_members
                else None
            )
        )
        exact_lane_owned = emit_granular_subsection_timeline_ops(
            state,
            exact_group.group_rops if exact_group is not None else [],
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            apply_evidence=(
                tuple(exact_group.member_evidence)
                if exact_group is not None
                else ()
            ),
            path_hint=group.group_path_hint,
            source_pathologies_out=source_pathologies_out,
            member_emission_captures_out=(
                sinks.member_emission_captures_out
                if sinks is not None
                else None
            ),
            scoped_commencement=scoped_commencement,
        )
        if exact_members and not exact_lane_owned:
            raise RuntimeError(
                "FI_TIMELINE_EXPORT_PLAN_PARITY: exact-descendant classifier "
                "and production exporter disagree"
            )
        candidate_rows.sort(key=lambda row: row.sequence)
        _capture_uncovered_rows(lo_ops_out)
        lo_ops_out.extend(candidate_rows)
        return _with_omission_rows(
            SameEffectiveTargetPartition(
                accepted=tuple(candidate_rows)
            )
        )
    candidate_rows = list(pre_recovery_rows)
    owned_op_ids = set(pre_recovery_owned)
    owned_op_ids.update(
        emit_landed_migration_timeline_ops(
            group.group_rops,
            tuple(group.member_evidence),
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            path_hint=group.group_path_hint,
            migration_ledger=migration_ledger,
            source_pathologies_out=source_pathologies_out,
        )
    )
    owned_op_ids.update(
        emit_landed_recovery_timeline_ops(
            group.group_rops,
            tuple(group.member_evidence),
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            source_pathologies_out,
            path_hint=group.group_path_hint,
            defer_failed_exact_descendant=True,
        )
    )
    owned_op_ids.update(_proved_no_apply_pass_op_ids(group))
    if owned_op_ids == {rop.op_id or "" for rop in group.group_rops}:
        _capture_uncovered_rows(lo_ops_out)
        lo_ops_out.extend(candidate_rows)
        return _with_omission_rows(
            SameEffectiveTargetPartition(
                accepted=tuple(candidate_rows)
            )
        )
    owned_op_ids.update(
        emit_landed_exact_timeline_ops(
            group.group_rops,
            tuple(group.member_evidence),
            candidate_rows,
            amendment_id,
            source_title,
            amendment_issue_date,
            amendment_effective_date,
            source_pathologies_out,
            path_hint=group.group_path_hint,
            skip_op_ids=frozenset(owned_op_ids),
            source_model=source_model,
            member_emission_captures_out=(
                sinks.member_emission_captures_out
                if sinks is not None
                else None
            ),
        )
    )
    unowned = {
        rop.op_id or "" for rop in group.group_rops
    } - owned_op_ids
    if unowned:
        _emit_no_export_pathologies(
            group,
            source_pathologies_out,
            reason_code="timeline_export_member_unaccounted",
            only_op_ids=unowned,
        )
    _capture_uncovered_rows(lo_ops_out)
    lo_ops_out.extend(candidate_rows)
    return _with_omission_rows(
        SameEffectiveTargetPartition(
            accepted=tuple(candidate_rows)
        )
    )


def _partition_same_effective_target_rows(
    rows: list[LegalOperation],
) -> SameEffectiveTargetPartition:
    """Partition every candidate row without using list order as precedence."""

    buckets: dict[
        tuple[
            str,
            str,
            str,
            str,
            str,
            tuple[tuple[str, str], ...],
        ],
        list[LegalOperation],
    ] = {}
    for row in rows:
        source = row.source
        key = (
            source.effective if source is not None else "",
            source.authority_layer if source is not None else "",
            source.legal_status if source is not None else "",
            source.branch_id if source is not None else "",
            source.scenario_id if source is not None else "",
            _normalize_receipt_path_for_comparison(
                tuple(row.target.path)
            ),
        )
        buckets.setdefault(key, []).append(row)

    accepted: list[LegalOperation] = []
    conflicts: list[SameEffectiveTargetConflict] = []
    benign_duplicates: list[SameEffectiveTargetBenignDuplicate] = []
    for (
        effective,
        authority_layer,
        legal_status,
        branch_id,
        scenario_id,
        target_path,
    ), candidates in sorted(
        buckets.items(),
        key=lambda item: item[0],
    ):
        ordered = tuple(sorted(candidates, key=lambda row: row.op_id))
        first = ordered[0]
        if any(candidate != first for candidate in ordered[1:]):
            semantically_equal_except_identity = all(
                dc_replace(candidate, op_id="")
                == dc_replace(first, op_id="")
                for candidate in ordered[1:]
            )
            conflicts.append(
                SameEffectiveTargetConflict(
                    effective=effective,
                    authority_layer=authority_layer,
                    legal_status=legal_status,
                    branch_id=branch_id,
                    scenario_id=scenario_id,
                    target_path=target_path,
                    rows=ordered,
                    reason_code=(
                        "distinct_operation_identity_unreconciled"
                        if semantically_equal_except_identity
                        else "incompatible_legal_semantics"
                    ),
                )
            )
            continue
        retained, *duplicates = ordered
        accepted.append(retained)
        if duplicates:
            benign_duplicates.append(
                SameEffectiveTargetBenignDuplicate(
                    effective=effective,
                    authority_layer=authority_layer,
                    legal_status=legal_status,
                    branch_id=branch_id,
                    scenario_id=scenario_id,
                    target_path=target_path,
                    retained=retained,
                    duplicates=tuple(duplicates),
                )
            )
    return SameEffectiveTargetPartition(
        accepted=tuple(accepted),
        conflicts=tuple(conflicts),
        benign_duplicates=tuple(benign_duplicates),
    )


def _account_and_emit_same_effective_target_rows(
    rows: list[LegalOperation],
    *,
    lo_ops_out: list[LegalOperation],
    source_pathologies_out: list["SourcePathology"] | None,
    partitions_out: list[SameEffectiveTargetPartition],
) -> SameEffectiveTargetPartition:
    """Emit accepted rows and return the complete same-slot disposition."""

    partition = _partition_same_effective_target_rows(rows)
    lo_ops_out.extend(partition.accepted)
    if partition.conflicts or partition.benign_duplicates:
        partitions_out.append(partition)
    if partition.conflicts and source_pathologies_out is not None:
        conflicting_rows = tuple(
            row
            for conflict in partition.conflicts
            for row in conflict.rows
        )
        source_pathologies_out.extend(
            build_timeline_export_authority_unresolved_pathology(
                source_statute=(
                    row.source.statute_id
                    if row.source is not None
                    else ""
                ),
                target_path=tuple(row.target.path),
                op_id=row.op_id,
                reason_code=(
                    "timeline_same_effective_target_precedence_unproved"
                ),
                source_clause=(
                    row.source.raw_text
                    if row.source is not None
                    else ""
                ),
                target_address=row.target,
                destination_address=row.destination,
            )
            for row in conflicting_rows
        )
    return partition


def admit_amendment_timeline_candidates(
    rows: list[LegalOperation],
    *,
    lo_ops_out: list[LegalOperation],
    source_pathologies_out: list["SourcePathology"],
    partitions_out: list[SameEffectiveTargetPartition],
) -> SameEffectiveTargetPartition:
    """Admit a complete temporally elaborated FI amendment candidate ledger."""

    return _account_and_emit_same_effective_target_rows(
        rows,
        lo_ops_out=lo_ops_out,
        source_pathologies_out=source_pathologies_out,
        partitions_out=partitions_out,
    )


def _emit_no_export_pathologies(
    group: ApplyGroupState,
    source_pathologies_out: list["SourcePathology"] | None,
    *,
    reason_code: str,
    only_op_ids: set[str] | None = None,
) -> None:
    if source_pathologies_out is None:
        return
    for rop in group.group_rops:
        if only_op_ids is not None and (rop.op_id or "") not in only_op_ids:
            continue
        source = rop.resolved_op_source
        address = rop.resolved_target_address
        source_pathologies_out.append(
            build_timeline_export_authority_unresolved_pathology(
                source_statute=(
                    source.statute_id if source is not None else rop.resolved_source_statute
                ),
                target_path=tuple(address.path) if address is not None else (),
                op_id=rop.op_id or "",
                reason_code=reason_code,
                source_clause=source.raw_text if source is not None else "",
                target_address=address,
                destination_address=rop.resolved_destination_address,
            )
        )


def _proved_no_apply_pass_op_ids(group: ApplyGroupState) -> set[str]:
    """Account only the apply seam's explicit, evidence-empty no-write result."""

    proved: set[str] = set()
    for rop in group.group_rops:
        matching = tuple(
            evidence for evidence in group.member_evidence if evidence.rop is rop
        )
        if (
            len(matching) == 1
            and matching[0].disposition == "NO_APPLY_PASS"
            and matching[0].write_receipt is None
            and matching[0].write_audit is None
            and not matching[0].path_states
            and matching[0].exact_target_state is None
            and not matching[0].migration_events
            and matching[0].boundary_account.disposition
            is FiMutationBoundaryDisposition.CLEAR
            and (
                not rop.replay_requires_apply_pass
                or _proves_exact_idempotent_child_noop(matching[0])
            )
        ):
            proved.add(rop.op_id or "")
    return proved


@dataclass(frozen=True, slots=True)
class RefreshGroupPathHintRequest:
    """Inputs for recomputing the live target path of the current apply group."""

    state: ReplayState
    target_unit_kind: TargetUnitKind
    target_norm: str
    target_chapter: str | None
    target_part: str | None
    path_hint: tuple[tuple[str, str], ...] | None
    rop: ResolvedOp | None
    migration_ledger: MigrationLedger | None
    # A production apply fold supplies this sink so an ambiguous migration
    # remains a typed finding instead of escaping as an unaccounted crash.
    # Direct resolver callers may omit it; in that case the named ambiguity
    # continues to raise, preserving the strict lineage contract.
    findings_out: list[Finding] | None = None


def refresh_group_path_hint(
    request: RefreshGroupPathHintRequest,
) -> tuple[tuple[str, str], ...] | None:
    """Refresh the apply group's live target path after a possible mutation."""
    state = request.state
    target_unit_kind = request.target_unit_kind
    target_norm = request.target_norm
    target_chapter = request.target_chapter
    target_part = request.target_part
    path_hint = request.path_hint
    rop = request.rop
    migration_ledger = request.migration_ledger
    findings_out = request.findings_out

    def _migrate_path_or_record_ambiguity(
        address: LegalAddress,
        *,
        not_before: str,
        ledger: MigrationLedger,
    ) -> LegalAddress | None:
        """Resolve one hint path, preserving an explicit branch witness.

        The path hint is an apply convenience, not legal authority.  A
        migration branch therefore cannot choose a successor by iteration
        order.  When the production fold has a finding sink, retain the exact
        ambiguity and return no migrated hint so the caller can use only the
        already-explicit/raw path fallback.  A direct helper call without a
        sink remains strict and re-raises the named lineage error.
        """

        try:
            return ledger.current_address_with_prefix_migrations(
                address,
                not_before=not_before,
            )
        except LineageBranchAmbiguityError as exc:
            if findings_out is None:
                raise
            source = rop.resolved_op_source if rop is not None else None
            findings_out.append(
                Finding(
                    kind="LINEAGE.BRANCH_AMBIGUITY",
                    role="violation",
                    stage="replay_apply",
                    source_statute=(
                        source.statute_id
                        if source is not None
                        else (rop.resolved_source_statute if rop is not None else "")
                    ),
                    blocking=True,
                    detail={
                        "rule_id": (
                            "fi.apply.lineage_branch_ambiguity_path_hint.v1"
                        ),
                        "message": (
                            "An ambiguous prefix migration was retained as a "
                            "lineage finding; no migrated path hint was admitted."
                        ),
                        "diagnostic_id": exc.diagnostic_id,
                        "error": str(exc),
                        "address": str(address),
                        "not_before": not_before,
                        "op_id": rop.op_id if rop is not None else "",
                    },
                )
            )
            return None

    valid_hint = _valid_target_group_path_hint(
        state,
        target_unit_kind,
        target_norm,
        target_chapter,
        target_part,
        path_hint,
    )
    if valid_hint is not None:
        return tuple(valid_hint)
    hint_op_effective = migration_lower_bound_for_op(rop) if rop is not None else ""
    if rop is not None:
        dest_path = _resolved_destination_path_for_rop(rop)
        if dest_path is not None:
            dest_path_tuple = tuple(dest_path)
            if migration_ledger is not None:
                migrated = _migrate_path_or_record_ambiguity(
                    LegalAddress(path=dest_path_tuple),
                    not_before=hint_op_effective,
                    ledger=migration_ledger,
                )
                if migrated is not None:
                    migrated_path = migrated.path
                    if _tops.resolve(state.ir, migrated_path) is not None:
                        return migrated_path
            if _tops.resolve(state.ir, dest_path_tuple) is not None:
                return dest_path_tuple
    if target_unit_kind == "part":
        return state.find("part", target_norm)
    if target_unit_kind == "chapter":
        return state.find("chapter", target_norm)
    if target_unit_kind == "section":
        raw_path = state.find_section_path(target_norm, target_chapter, target_part)
        raw_path = _prefer_unique_substantive_section_path_over_placeholder(
            state,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            raw_path=raw_path,
        )
        if raw_path is None and target_chapter is None and target_part is None:
            raw_path = _unique_global_section_path(state, target_norm)
        if raw_path is None and target_chapter is not None and target_part is None:
            # Cross-chapter/root-level unique global fallback for non-INSERT ops.
            # Finnish amendments sometimes group sections under a chapter heading
            # that differs from where the section lives in the live statute.
            is_non_insert = rop is None or rop.resolved_action_type != "INSERT"
            if is_non_insert:
                raw_path = _unique_global_section_path(state, target_norm)
        if raw_path is not None and migration_ledger is not None:
            migrated = _migrate_path_or_record_ambiguity(
                LegalAddress(path=tuple(raw_path)),
                not_before=hint_op_effective,
                ledger=migration_ledger,
            )
            if migrated is not None:
                migrated_path = migrated.path
                if _tops.resolve(state.ir, migrated_path) is not None:
                    return migrated_path
        return raw_path
    return None


def _unique_global_section_path(
    state: ReplayState,
    label: str,
) -> tuple[tuple[str, str], ...] | None:
    """Return a globally unique live section path for ``label``, if one exists."""
    idx = state.provision_index
    raw_path = _tops.find(state.ir, "section", label, label_index=idx)
    if raw_path is None:
        return None
    label_norm = normalized_label_key(label)
    if len(idx[("section", label_norm)] if ("section", label_norm) in idx else []) != 1:
        return None
    return raw_path
