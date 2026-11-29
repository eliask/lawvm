"""Replay-history LegalOperation emitters for Finland replay."""

import datetime as dt
from dataclasses import dataclass, field, replace as dc_replace
from typing import TYPE_CHECKING, Literal, assert_never, final

from lawvm.core.canonical_intent import (
    FacetTarget,
    Insert,
    Move,
    NodeTarget,
    Repeal,
    Replace,
)
from lawvm.core.branch_authority import branch_context_from_source
from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    OperationOccurrenceDerivation,
    OperationSource,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.observed_write_audit import (
    CONSUMED_CHILD_PARENT_HOST_RULE_ID,
    ObservedWriteAudit,
)
from lawvm.core.mutation_boundary import (
    diff_ir_paths_identity_pruned,
    paths_related,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.recovery_kind import RecoveryKind, coerce_recovery_kind
from lawvm.core.write_receipt import (
    DivergenceKind,
    WriteReceipt,
    _paths_consistent_under_prefix,
    receipt_address_string,
)
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.timeline_results import UnassignedSparseCarriedPreserveRow
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalEventBindingMode
from lawvm.core.timeline_temporal_events import (
    TemporalOperationSelectionInput,
    build_temporal_event_selection_account,
    matching_temporal_events_for_op,
    temporal_event_execution_date,
)
from lawvm.core.tree_ops import (
    build_provision_label_index,
    normalized_label_key,
)
from lawvm.finland.apply_loop_state import (
    AppliedGroupMemberEvidence,
    AppliedPathState,
)
from lawvm.finland.apply_resolved_op import (
    _complete_whole_section_payload,
    FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
    FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID,
    _part_container_scope_rebind_prefix,
    _proves_exact_full_tree_transition,
    _proves_exact_relabel_transition,
    _resolve_canonical_ir_path,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiExpiredTemporarySectionInsertProof,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.apply_ir_ops import (
    _relabel_paragraph_ir,
    _relabel_subsection_ir,
)
from lawvm.finland.apply_payload_ops import _find_amend_paragraph
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
    _resolve_canonical_receipt_path,
)
from lawvm.finland.apply_runtime_support import (
    _resolved_destination_path_for_rop,
    _snapshot_op_source,
    _valid_target_group_path_hint,
)
from lawvm.finland.compile_group_elaboration import (
    FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,
)
from lawvm.finland.ops import (
    POST_REPEAL_ITEM_SHIFT_RULE_ID,
    ResolvedOp,
    SectionPathResolutionReason,
)
from lawvm.finland.source_pathology import (
    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
    build_timeline_export_authority_unresolved_pathology,
)
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBindingStatus,
)
from lawvm.finland.source_normalize import (
    strip_fi_projection_markers,
    strip_native_source_positional_witnesses,
)
from lawvm.finland.source_normalization_kinds import (
    FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR,
    EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
    INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR,
)
from lawvm.finland.source_model import (
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR,
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
)
from lawvm.finland.sparse_omission_recovery_projection import (
    sparse_omission_item_merge_projection_failure_reason,
)
from lawvm.finland.timeline_export_plan import resolve_exact_descendant_target
from lawvm.finland.temporal_rewrites import _bind_scoped_commencement

if TYPE_CHECKING:
    from lawvm.core.compile_result import SourcePathology
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.metadata import ScopedCommencementOverrides
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.statute import ReplayState


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiLandedMemberPayloadProjection:
    """Exact whole-section payload projection retained at row construction."""

    payload_completeness: PayloadCompletenessWitness
    canonical_payload: IRNode
    target_path: tuple[tuple[str, str], ...]
    before_target: IRNode | None
    after_target: IRNode

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("payload completeness witness must be exact")
        if type(self.canonical_payload) is not IRNode:
            raise TypeError("canonical payload must be exact IRNode")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("member projection target path must be a non-empty tuple")
        if type(self.after_target) is not IRNode:
            raise TypeError("member projection after target must be exact IRNode")
        if self.before_target is not None and type(self.before_target) is not IRNode:
            raise TypeError("member projection before target must be exact when present")
        if self.canonical_payload != self.after_target:
            raise ValueError("exact payload projection must retain equal payloads")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiItemParagraphRemovalProjection:
    """Legal-PIT true removal of one item/paragraph host."""

    payload_completeness: PayloadCompletenessWitness
    target_path: tuple[tuple[str, str], ...]
    before_target: IRNode

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("item/paragraph removal witness must be exact")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("item/paragraph removal path must be a non-empty tuple")
        if self.target_path[-1][0] != "paragraph":
            raise ValueError("item/paragraph removal path must land on a paragraph")
        if type(self.before_target) is not IRNode:
            raise TypeError("item/paragraph removal requires the before target")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiSectionRemovalProjection:
    """Legal-PIT true removal of one whole section."""

    payload_completeness: PayloadCompletenessWitness
    target_path: tuple[tuple[str, str], ...]
    before_target: IRNode

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("section removal witness must be exact")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("section removal path must be a non-empty tuple")
        if self.target_path[-1][0] != "section":
            raise ValueError("section removal path must land on a section")
        if type(self.before_target) is not IRNode:
            raise TypeError("section removal requires the before target")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiCarriedHeadingProjection:
    """Typed inputs and carried heading checked for a complete section replace."""

    payload_completeness: PayloadCompletenessWitness
    canonical_payload: IRNode
    target_path: tuple[tuple[str, str], ...]
    before_target: IRNode
    after_target: IRNode
    heading_position: int
    heading_before: IRNode
    heading_after: IRNode

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("payload completeness witness must be exact")
        if type(self.canonical_payload) is not IRNode:
            raise TypeError("canonical payload must be exact IRNode")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("carried-heading target path must be a non-empty tuple")
        if type(self.before_target) is not IRNode or type(self.after_target) is not IRNode:
            raise TypeError("carried-heading targets must be exact IRNodes")
        if type(self.heading_position) is not int or self.heading_position < 0:
            raise ValueError("carried-heading position must be non-negative")
        if type(self.heading_before) is not IRNode or type(self.heading_after) is not IRNode:
            raise TypeError("carried headings must be exact IRNodes")
        if self.heading_before != self.heading_after:
            raise ValueError("carried heading must be unchanged")
        if (
            self.heading_position >= len(self.before_target.children)
            or self.heading_position >= len(self.after_target.children)
            or self.before_target.children[self.heading_position] != self.heading_before
            or self.after_target.children[self.heading_position] != self.heading_after
        ):
            raise ValueError("carried heading must retain its checked position")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiUnassignedSparsePreserveProjection:
    """Fragmentary subsection REPLACE with preserved unassigned-sparse siblings."""

    payload_completeness: PayloadCompletenessWitness
    before_target: IRNode
    after_target: IRNode
    target_path: tuple[tuple[str, str], ...]
    assigned_replacement: IRNode
    rows: tuple[UnassignedSparseCarriedPreserveRow, ...]
    preparation_revision: int
    validation_revision: int
    process_call_token: object | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("payload completeness witness must be exact")
        if type(self.before_target) is not IRNode or type(self.after_target) is not IRNode:
            raise TypeError("unassigned sparse targets must be exact IRNodes")
        if type(self.assigned_replacement) is not IRNode:
            raise TypeError("assigned replacement must be exact IRNode")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("unassigned sparse target path must be a non-empty tuple")
        if self.target_path[-1][0] != "subsection":
            raise ValueError("unassigned sparse preserve requires a subsection target")
        if type(self.rows) is not tuple or any(
            type(row) is not UnassignedSparseCarriedPreserveRow for row in self.rows
        ):
            raise TypeError("unassigned sparse preserve rows must be exact")
        if type(self.preparation_revision) is not int or self.preparation_revision < 0:
            raise ValueError("preparation revision must be non-negative")
        if type(self.validation_revision) is not int or self.validation_revision < 0:
            raise ValueError("validation revision must be non-negative")
        if self.assigned_replacement != self.after_target:
            raise ValueError("assigned replacement must equal the after target payload")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiAppliedMemberEmissionCapture:
    """Evidence-only capture of one applied member and its actual emitted row."""

    applied_member: AppliedGroupMemberEvidence
    source_operation: _LegalOperation
    normalized_operation: _LegalOperation
    emitted_operation: _LegalOperation
    projection: (
        FiLandedMemberPayloadProjection
        | FiItemParagraphRemovalProjection
        | FiSectionRemovalProjection
        | FiCarriedHeadingProjection
        | FiUnassignedSparsePreserveProjection
    )

    def __post_init__(self) -> None:
        if type(self.applied_member) is not AppliedGroupMemberEvidence:
            raise TypeError("emission capture requires exact applied-member evidence")
        if any(
            type(operation) is not _LegalOperation
            for operation in (
                self.source_operation,
                self.normalized_operation,
                self.emitted_operation,
            )
        ):
            raise TypeError("emission capture requires exact LegalOperation values")
        if type(self.projection) not in (
            FiLandedMemberPayloadProjection,
            FiItemParagraphRemovalProjection,
            FiSectionRemovalProjection,
            FiCarriedHeadingProjection,
            FiUnassignedSparsePreserveProjection,
        ):
            raise TypeError("emission capture requires a supported projection witness")
        if self.emitted_operation.action is not StructuralAction.REPEAL:
            if isinstance(
                self.projection,
                (FiItemParagraphRemovalProjection, FiSectionRemovalProjection),
            ):
                raise TypeError(
                    "removal projection requires a REPEAL emission"
                )
            if self.emitted_operation.payload != self.projection.after_target:
                raise ValueError(
                    "captured row payload must equal its retained after target"
                )
        if self.emitted_operation.target.path != self.projection.target_path:
            raise ValueError("captured row target must equal its retained target path")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiUnjoinedEmissionPopulationResidual:
    """Retain full populations without claiming a member-row join.

    These populations are context for unresolved crosswalk work, not the
    complement of the captured rows and not a fabricated occurrence pairing.
    """

    applied_members: tuple[AppliedGroupMemberEvidence, ...]
    emitted_operations: tuple[_LegalOperation, ...]

    def __post_init__(self) -> None:
        if type(self.applied_members) is not tuple or not all(
            type(member) is AppliedGroupMemberEvidence
            for member in self.applied_members
        ):
            raise TypeError("unjoined member population must be exact evidence")
        if type(self.emitted_operations) is not tuple or not all(
            type(operation) is _LegalOperation
            for operation in self.emitted_operations
        ):
            raise TypeError("unjoined emission population must be exact operations")


def _member_emission_capture(
    evidence: AppliedGroupMemberEvidence,
    emitted_operation: _LegalOperation,
    *,
    target_path: tuple[tuple[str, str], ...],
    canonical_payload: IRNode | None,
    path_state: AppliedPathState,
    carried_heading_projection: FiCarriedHeadingProjection | None,
    unassigned_sparse_projection: FiUnassignedSparsePreserveProjection | None = None,
) -> FiAppliedMemberEmissionCapture | None:
    """Retain exact or checked carried-heading section/subsection projections.

    Whole-unit section and whole-unit subsection REPLACE/INSERT are sibling
    closures. Carried-heading remains section-only (subsection carried-heading
    is a design STOP).
    """

    source_rop = evidence.source_rop
    source_operation = source_rop.op.lo if source_rop is not None else None
    normalized_operation = evidence.rop.op.lo
    payload_completeness = evidence.rop.payload_completeness
    leaf_kind = target_path[-1][0] if target_path else None
    intent = evidence.rop.intent
    intro_facet_ok = (
        type(intent) is Replace
        and type(intent.target) is FacetTarget
        and intent.target.facet is FacetKind.INTRO
        and leaf_kind == FacetKind.INTRO.value
        and evidence.rop.resolved_action_type == "REPLACE"
    )
    item_paragraph_ok = (
        leaf_kind == "paragraph"
        and normalized_operation is not None
        and normalized_operation.target.leaf_kind() == "item"
        and normalized_operation.target.path[:-1] == target_path[:-1]
        and normalized_operation.target.path[-1][1] == target_path[-1][1]
        and evidence.rop.resolved_action_type in {"REPLACE", "REPEAL"}
    )
    repeal_item_ok = item_paragraph_ok and evidence.rop.resolved_action_type == "REPEAL"
    item_paragraph_removal_ok = (
        repeal_item_ok
        and path_state.before_node is not None
        and path_state.after_node is None
    )
    section_repeal_ok = (
        leaf_kind == "section"
        and type(intent) is Repeal
        and evidence.rop.resolved_action_type == "REPEAL"
    )
    section_removal_ok = (
        section_repeal_ok
        and path_state.before_node is not None
        and path_state.after_node is None
    )
    repeal_landed_ok = repeal_item_ok or section_repeal_ok
    whole_unit_ok = (
        (leaf_kind == "section" and evidence.rop.targets_whole_unit("section"))
        or (
            leaf_kind == "subsection"
            and evidence.rop.targets_whole_unit("subsection")
            and carried_heading_projection is None
        )
        or intro_facet_ok
    )
    if (
        source_operation is None
        or normalized_operation is None
        or type(source_operation) is not _LegalOperation
        or type(normalized_operation) is not _LegalOperation
        or type(payload_completeness) is not PayloadCompletenessWitness
        or path_state.path != target_path
        or (
            path_state.after_node is None
            and not (item_paragraph_removal_ok or section_removal_ok)
        )
        or (
            emitted_operation.payload != path_state.after_node
            and not repeal_landed_ok
        )
        or (repeal_landed_ok and emitted_operation.payload is not None)
        or not target_path
        or not (whole_unit_ok or item_paragraph_ok)
        or (
            evidence.rop.resolved_action_type not in {"INSERT", "REPLACE"}
            and not repeal_landed_ok
        )
    ):
        return None

    if unassigned_sparse_projection is not None:
        projection = unassigned_sparse_projection
    elif carried_heading_projection is not None:
        projection: (
            FiLandedMemberPayloadProjection
            | FiItemParagraphRemovalProjection
            | FiSectionRemovalProjection
            | FiCarriedHeadingProjection
            | FiUnassignedSparsePreserveProjection
        ) = carried_heading_projection
    else:
        before_tree = evidence.full_tree_before
        after_tree = evidence.full_tree_after
        action = evidence.rop.resolved_action_type
        if item_paragraph_removal_ok or section_removal_ok:
            if canonical_payload is not None or path_state.after_node is not None:
                return None
        elif not repeal_landed_ok and (
            canonical_payload is None
            or canonical_payload != path_state.after_node
        ):
            return None
        if (
            before_tree is None
            or after_tree is None
            or not _proves_exact_full_tree_transition(
                before_tree,
                after_tree,
                target_path=target_path,
                action=action,
                repeal_placeholder_landed=(
                    repeal_landed_ok
                    and not (item_paragraph_removal_ok or section_removal_ok)
                ),
            )
        ):
            return None
        if item_paragraph_removal_ok or section_removal_ok:
            before_target = path_state.before_node
            if before_target is None:
                return None
            projection = (
                FiItemParagraphRemovalProjection(
                    payload_completeness=payload_completeness,
                    target_path=target_path,
                    before_target=before_target,
                )
                if item_paragraph_removal_ok
                else FiSectionRemovalProjection(
                    payload_completeness=payload_completeness,
                    target_path=target_path,
                    before_target=before_target,
                )
            )
        else:
            after_target = path_state.after_node
            if after_target is None:
                return None
            projection = FiLandedMemberPayloadProjection(
                payload_completeness=payload_completeness,
                canonical_payload=after_target,
                target_path=target_path,
                before_target=path_state.before_node,
                after_target=after_target,
            )

    return FiAppliedMemberEmissionCapture(
        applied_member=evidence,
        source_operation=source_operation,
        normalized_operation=normalized_operation,
        emitted_operation=emitted_operation,
        projection=projection,
    )


def emit_uncovered_section_replace_member_captures(
    member_evidence: tuple[AppliedGroupMemberEvidence, ...],
    rows: list[_LegalOperation],
    captures_out: list[FiAppliedMemberEmissionCapture],
    *,
    scoped_commencement: "ScopedCommencementOverrides | None" = None,
) -> None:
    """Bind uncovered whole-section recovery members to their snapshot rows."""

    from lawvm.finland.checked_transition_history_ingress_check import (
        finland_parent_uncovered_section_replace_member_emission_profile_supported,
    )

    for evidence in member_evidence:
        if any(capture.applied_member is evidence for capture in captures_out):
            continue
        if not (
            finland_parent_uncovered_section_replace_member_emission_profile_supported(
                evidence.source_rop
            )
            and finland_parent_uncovered_section_replace_member_emission_profile_supported(
                evidence.rop
            )
        ):
            continue
        exact_state = evidence.exact_target_state
        if exact_state is None or exact_state.after_node is None:
            continue
        source = (
            evidence.rop.op.lo.source
            if evidence.rop.op.lo is not None
            else None
        )
        matches = [
            (index, row)
            for index, row in enumerate(rows)
            if row.op_id.startswith("snapshot_")
            and row.target.path == exact_state.path
            and row.action is StructuralAction.REPLACE
            and row.payload == exact_state.after_node
            and (
                source is None
                or (
                    row.source is not None
                    and row.source.statute_id == source.statute_id
                )
            )
        ]
        if len(matches) != 1:
            continue
        index, draft = matches[0]
        emitted = _bind_scoped_commencement(draft, scoped_commencement)
        if emitted is not draft:
            rows[index] = emitted
        capture = _member_emission_capture(
            evidence,
            emitted,
            target_path=exact_state.path,
            canonical_payload=emitted.payload,
            path_state=exact_state,
            carried_heading_projection=None,
        )
        if capture is not None:
            captures_out.append(capture)


def _semantic_ir_equal(left: IRNode | None, right: IRNode | None) -> bool:
    """Compare payloads without treating source-only labels as legal state."""

    if left is None or right is None:
        return left is right
    return strip_native_source_positional_witnesses(left) == (
        strip_native_source_positional_witnesses(right)
    )


def _walk_ir_nodes(node: IRNode) -> tuple[IRNode, ...]:
    """Return one immutable depth-first witness walk for local proof checks."""

    return (
        node,
        *(
            descendant
            for child in node.children
            for descendant in _walk_ir_nodes(child)
        ),
    )


def _timeline_semantic_rop(rop: ResolvedOp) -> ResolvedOp:
    """Carry only semantic IR into timeline publication.

    Apply/recovery keeps the source-facing IR witnesses on ``ResolvedOp`` so
    named source-pathology rules can inspect them.  Timeline rows are legal
    state, however, and must not make parser-order labels part of their
    payload identity.  The apply evidence lookup is completed before this
    projection, so the resulting copy is only used by the publication seam.
    """

    return dc_replace(
        rop,
        muutos_ir=(
            strip_native_source_positional_witnesses(rop.muutos_ir)
            if rop.muutos_ir is not None
            else None
        ),
        cross_ir=(
            strip_native_source_positional_witnesses(rop.cross_ir)
            if rop.cross_ir is not None
            else None
        ),
        amend_sub_ir=(
            strip_native_source_positional_witnesses(rop.amend_sub_ir)
            if rop.amend_sub_ir is not None
            else None
        ),
    )


@dataclass(frozen=True, slots=True)
class _TimelineExportFailure:
    op_id: str
    target_path: tuple[tuple[str, str], ...]
    source: OperationSource
    reason_code: str


FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID = (
    "fi.timeline.source_complete_chapter_omission_repeal.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_OMISSION_CHILD_ACCOUNT_RULE_ID = (
    "fi.timeline.source_complete_chapter_omission_child_account_comparable.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_ACCOUNT_RULE_ID = (
    "fi.timeline.source_complete_chapter_member_inventory_account.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_DUPLICATE_REASON = (
    "source_complete_chapter_omission_child_account_duplicate_member"
)
FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_INCOMPLETE_REASON = (
    "source_complete_chapter_omission_child_account_incomplete_member_inventory"
)
FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_FRAGMENTARY_REASON = (
    "source_complete_chapter_omission_child_account_fragmentary_member"
)
_FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_PROVED = "proved"
FI_BODY_CHAPTER_DECLARED_MOVE_REPLACE_RULE_ID = (
    "fi.body.chapter_declared_move_replace.v1"
)
FI_BODY_CHAPTER_DECLARED_MOVE_REPLACE_TAG = "body_chapter_declared_move_replace"
FI_SAME_DESTINATION_MOVE_REPLACE_RIDER_RULE_ID = (
    "fi.same_destination_move_replace_rider.v1"
)
FI_SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG = (
    "same_destination_move_replace_rider"
)
FI_CROSS_VERB_MOVE_RETARGET_PROJECTION_RULE_ID = (
    "fi.timeline.cross_verb_move_retarget_projection.v1"
)
_FI_CROSS_VERB_MOVE_RETARGET_RESOLUTION_RULE_ID = (
    "fi.surface_resolution.cross_verb_move_retarget.v1"
)
FI_PERMANENT_SECTION_REINSERT_PROOF_RULE_ID = (
    "fi.section_insert.permanent_reinsert_tombstone.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_INSERT_PARENT_LANDING_RULE_ID = (
    "fi.timeline.source_complete_chapter_insert_parent_landing.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_INSERT_BASE_MERGE_RULE_ID = (
    "fi.timeline.source_complete_chapter_insert_base_merge.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_INSERT_OCCUPIED_REPLACEMENT_RULE_ID = (
    "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_REPLACE_PARENT_LANDING_RULE_ID = (
    "fi.timeline.source_complete_chapter_replace_parent_landing.v1"
)
FI_UNSCOPED_CHAPTER_REPEAL_PARENT_LANDING_RULE_ID = (
    "fi.timeline.unscoped_chapter_repeal_parent_landing.v1"
)
FI_PART_REBOUND_SECTION_REPEAL_PROJECTION_RULE_ID = (
    "fi.timeline.part_rebound_section_repeal_projection.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_REPLACE_OMISSION_REPEAL_RULE_ID = (
    "fi.timeline.source_complete_chapter_replace_omission_repeal.v1"
)
FI_VTS_REPEAL_PLACEHOLDER_PARSE_RULE_ID = "fi.repeal_vts_voimaantulo"
FI_MIXED_SCOPE_IDEMPOTENT_CHILD_PROJECTION_RULE_ID = (
    "fi.timeline.mixed_scope_idempotent_child_projection.v1"
)
FI_SECTION_INSERT_CHAPTER_MERGE_ABSORB_PROJECTION_RULE_ID = (
    "fi.timeline.section_insert_chapter_merge_absorb_projection.v1"
)
FI_ROOT_REPARENT_HEADING_PROJECTION_RULE_ID = (
    "fi.timeline.root_reparent_heading_projection.v1"
)
FI_COMPLETE_SECTION_FACET_NOOP_ACCOUNT_RULE_ID = (
    "fi.timeline.complete_section_facet_noop_account.v1"
)
FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID = (
    "fi.timeline.fragmentary_section_shell_projection.v1"
)
FI_FRAGMENTARY_SECTION_FACET_NOOP_ACCOUNT_RULE_ID = (
    "fi.timeline.fragmentary_section_facet_noop_account.v1"
)
FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID = (
    "fi.timeline.part_rebound_heading_projection.v1"
)
FI_SUBSECTION_REPLACE_UNASSIGNED_SPARSE_PRESERVE_EMISSION_RULE_ID = (
    "fi.timeline.subsection_replace_unassigned_sparse_preserve_emission.v1"
)

FI_COMPLETE_SECTION_CARRIED_HEADING_RULE_ID = (
    "fi.timeline.complete_section_carried_heading.v1"
)
FI_PAIRED_SOURCE_PAYLOAD_EXACT_TIMELINE_RULE_ID = (
    "fi.timeline.paired_source_payload_exact.v1"
)
FI_TIMELINE_SOURCE_POSITIONAL_WITNESS_PROJECTION_RULE_ID = (
    "fi.timeline.source_positional_witness_projection.v1"
)
FI_TIMELINE_EXPRESSION_PAYLOAD_PROJECTION_MARKER_STRIP_RULE_ID = (
    "fi.timeline.expression_payload_projection_marker_strip.v1"
)
FI_SUFFIX_MIGRATION_PARENT_EFFECT_DERIVATION_RULE_ID = (
    "fi.timeline.item_insert_suffix.parent_effect_derivation.v1"
)
_EXPRESSION_PAYLOAD_PROJECTION_ATTR = (
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR
)


def sanitize_timeline_projection_operation(
    operation: _LegalOperation,
) -> _LegalOperation:
    """Remove native parser-order labels before replay-history publication.

    ``lawvm_source_positional_label`` is source evidence attached by the XML
    parser.  It may be carried through an exact paired-expression payload only
    when that payload has the explicit expression-lane witness; a native FI
    payload must not let the lossy parser coordinate become legal-state
    metadata.  The sanitizer is deliberately placed at the operation/state
    seam so source evidence remains available to extraction and receipts while
    the replay fold consumes only the projected payload.
    """

    payload = operation.payload
    if payload is None:
        return operation
    projection = strip_fi_projection_markers(payload)
    sanitized_payload = projection.node
    if sanitized_payload is payload:
        return operation
    provenance_tags = list(operation.provenance_tags)
    if projection.native_changed:
        provenance_tags.append(
            FI_TIMELINE_SOURCE_POSITIONAL_WITNESS_PROJECTION_RULE_ID
        )
    if projection.expression_changed:
        provenance_tags.append(
            FI_TIMELINE_EXPRESSION_PAYLOAD_PROJECTION_MARKER_STRIP_RULE_ID
        )
    return dc_replace(
        operation,
        payload=sanitized_payload,
        provenance_tags=tuple(
            dict.fromkeys(provenance_tags)
        ),
    )


def _paired_source_payload_exact_timeline_rule_id(
    source_model: "AmendmentSourceModel | None",
    *,
    target_path: tuple[tuple[str, str], ...],
    landed_payload: IRNode | None,
) -> str | None:
    """Return the proof rule for one exact paired-source payload landing.

    The ordinary exact exporter compares a landed subtree with the canonical
    operation payload.  In an explicit expression lane those are deliberately
    different carriers: the Finnish source owns the operation while the
    selected payload expression owns body text.  This helper admits the
    difference only when the typed source model resolves the exact target to a
    unique, binding-proved payload IR and that IR is byte-for-structure equal to
    the landed subtree.  No rendered text, language name, or similarity score
    participates in the proof.
    """

    if (
        source_model is None
        or source_model.payload_tree is None
        or source_model.payload_language is None
        or landed_payload is None
    ):
        return None
    leaf_index = max(
        (
            index
            for index, (kind, _label) in enumerate(target_path)
            if kind in {"part", "chapter", "section"}
        ),
        default=-1,
    )
    if leaf_index < 0:
        return None
    target_kind, target_label = target_path[leaf_index]
    target_chapter = next(
        (
            label
            for kind, label in target_path[: leaf_index + 1]
            if kind == "chapter"
        ),
        None,
    )
    target_part = next(
        (
            label
            for kind, label in target_path[: leaf_index + 1]
            if kind == "part"
        ),
        None,
    )
    if target_kind == "chapter":
        target_chapter = None
    elif target_kind == "part":
        target_part = None
        target_chapter = None
    lookup = source_model.lookup_payload_ir(
        target_kind,
        target_label,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    binding = lookup.payload_binding
    if (
        lookup.lookup_status != "unique"
        or lookup.payload_ir is None
        or lookup.payload_ir != landed_payload
        or binding is None
        or binding.binding_status is not PayloadRealizationBindingStatus.PROVED
    ):
        return None
    return FI_PAIRED_SOURCE_PAYLOAD_EXACT_TIMELINE_RULE_ID


def _timeline_bound_target_matches(
    rop: ResolvedOp,
    *,
    bound_path: tuple[tuple[str, str], ...] | None,
    expected_path: tuple[tuple[str, str], ...],
) -> bool:
    """Accept one typed enclosing-part projection at the timeline waist.

    FI source targets commonly name ``chapter/section`` while the immutable
    IR receipt records the enclosing ``part`` selected by the live index.  The
    part is a document container, not an alternative legal target.  A derived
    timeline row may use the full landed path only when the receipt proves
    that the full path is exactly the bound suffix and the lowering carried a
    non-fallback scope witness.  No string or rendered/oracle text is used to
    manufacture this relationship.
    """

    if bound_path is None:
        return False
    if bound_path == expected_path:
        return True
    scope = rop.resolved_scope_confidence
    if (
        len(expected_path) == len(bound_path) + 1
        and expected_path[0][0] == "part"
        and bool(expected_path[0][1])
        and expected_path[1:] == bound_path
        and scope is not None
        and scope.rung_id != "fallback"
    ):
        return True

    # A source operation may carry an explicit chapter wrapper while the
    # timeline key is section-relative.  Consume that wrapper only when the
    # apply receipt is exactly the source-owned target and its section suffix
    # is the expected path.  This is the typed source-address proof for the
    # projection; it is not a live-unique or rendered-label fallback.
    source_address = rop.resolved_target_address
    source_path = (
        _normalize_receipt_path_for_comparison(tuple(source_address.path))
        if source_address is not None and source_address.path
        else ()
    )
    if source_path != bound_path:
        return False
    first_section = next(
        (index for index, (kind, _label) in enumerate(bound_path) if kind == "section"),
        None,
    )
    if first_section is None or bound_path[first_section:] != expected_path:
        return False
    wrapper = bound_path[:first_section]
    return bool(wrapper) and all(kind == "chapter" for kind, _label in wrapper)


def _typed_part_container_rebind_prefix(
    evidence: AppliedGroupMemberEvidence,
    receipt: WriteReceipt,
) -> tuple[tuple[str, str], ...] | None:
    """Carry the apply-owned part-wrapper proof into exact export.

    The apply waist owns the wrapper witness.  Exact export may consume that
    typed evidence, but must not rediscover it from rendered/oracle text.  The
    path states are the producer's declared footprint and the resolver scope is
    the source-backed witness already attached to the resolved operation.
    """

    bound_path = receipt.bound_target_path
    if bound_path is None:
        return None
    return _part_container_scope_rebind_prefix(
        evidence.rop,
        target_path=bound_path,
        observed_paths=tuple(state.path for state in evidence.path_states),
    )


@dataclass(frozen=True, slots=True)
class _SourceCompleteChapterOmissionProof:
    """Exact child paths omitted by one source-complete chapter carrier."""

    container_path: tuple[tuple[str, str], ...]
    omitted_child_paths: tuple[tuple[tuple[str, str], ...], ...]
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int
    account_rule_id: str = FI_SOURCE_COMPLETE_CHAPTER_OMISSION_CHILD_ACCOUNT_RULE_ID


def _source_complete_chapter_member_inventory_result(
    rop: ResolvedOp,
    amendment_rops: tuple[ResolvedOp, ...],
    *,
    source_child_labels: set[str],
    container_path: tuple[tuple[str, str], ...],
) -> str | None:
    """Prove a flattened chapter carrier's children are group-owned.

    A source-complete heading payload may contain section children from
    several chapters because the source body is flattened before the
    canonical FI operations are partitioned.  The only safe way to interpret
    that inventory is through the already-typed sibling operations: every
    source label must have a unique section-targeted sibling, and at least one
    sibling must belong to this chapter while another belongs elsewhere.
    This emits no child mutation; it only prevents an invented omission.
    """

    if not source_child_labels or not amendment_rops:
        return None
    parents_by_label: dict[str, set[tuple[tuple[str, str], ...]]] = {}
    sibling_counts: dict[str, int] = {}
    fragmentary_labels: set[str] = set()
    for member in amendment_rops:
        if member is rop:
            continue
        address = member.resolved_target_address
        payload = member.muutos_ir
        section_steps = tuple(
            (index, pair)
            for index, pair in enumerate(address.path)
            if pair[0] == "section"
        ) if address is not None else ()
        if (
            address is None
            or address.special is not None
            or member.target_unit_kind != "section"
            or not section_steps
        ):
            continue
        section_index, (_section_kind, target_section_label) = section_steps[-1]
        target_label = normalized_label_key(target_section_label)
        if (
            target_label in source_child_labels
            and section_index < len(address.path) - 1
        ):
            # The source child is represented only by a descendant operation
            # (for example section/17/subsection/2).  That is not a complete
            # section member and cannot prove a chapter snapshot/omission set.
            fragmentary_labels.add(target_label)
        if (
            member.resolved_action_type not in {"INSERT", "REPLACE"}
            or payload is None
            or payload.kind is not IRNodeKind.SECTION
            or not payload.label
            or member.op.lo is None
            or member.op.lo.parse_witness is None
        ):
            continue
        label = normalized_label_key(payload.label)
        if not label or label != target_label:
            continue
        parent = _normalize_receipt_path_for_comparison(
            tuple(address.path[:section_index])
        )
        parents_by_label.setdefault(label, set()).add(parent)
        sibling_counts[label] = sibling_counts.get(label, 0) + 1
    if fragmentary_labels:
        return FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_FRAGMENTARY_REASON
    if any(
        sibling_counts.get(label, 0) > 1 for label in source_child_labels
    ):
        return FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_DUPLICATE_REASON
    matched_labels = source_child_labels.intersection(parents_by_label)
    if not matched_labels:
        return FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_INCOMPLETE_REASON
    if matched_labels != source_child_labels or any(
        len(parents_by_label[label] if label in parents_by_label else set()) != 1
        or sibling_counts.get(label) != 1
        for label in source_child_labels
    ):
        return FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_INCOMPLETE_REASON
    parents = {
        next(iter(parents_by_label[label])) for label in source_child_labels
    }
    if container_path not in parents:
        return FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_INCOMPLETE_REASON
    if not any(parent != container_path for parent in parents):
        return None
    return _FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_PROVED


@dataclass(frozen=True, slots=True)
class _SectionInsertChapterMergeAbsorbProof:
    """Proof that one complete section was inserted into a covering chapter."""

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_SECTION_INSERT_CHAPTER_MERGE_ABSORB_PROJECTION_RULE_ID


@dataclass(frozen=True, slots=True)
class _PartReboundSectionProjectionProof:
    """Proof for a complete section write observed through one child leaf.

    A FI section replacement can be applied under an explicitly resolved part
    while the receipt's identity-pruned diff records only the changed content
    leaf.  This carrier keeps the projection at the source-owned section
    address only when the full before/after trees prove that exact replacement
    and the landed section is byte-identical to the complete source payload.
    """

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode


@dataclass(frozen=True, slots=True)
class _PartReboundDescendantProjectionProof:
    """Proof for one exact descendant write observed through a part wrapper.

    Some subsection replacements carry their authored payload on the typed
    resolved-subsection carrier while the lowered ``LegalOperation`` keeps a
    deliberately empty payload.  The part-wrapper receipt is enough to
    publish that payload only when the landed descendant and full-tree delta
    prove the exact source transition.
    """

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode


@dataclass(frozen=True, slots=True)
class _PartReboundHeadingProjectionProof:
    """Proof for one typed heading write observed through a part wrapper."""

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode


@dataclass(frozen=True, slots=True)
class _SourceCompleteChapterInsertOccupiedProof:
    """Proof that a complete chapter INSERT replaced one occupied slot."""

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_SOURCE_COMPLETE_CHAPTER_INSERT_OCCUPIED_REPLACEMENT_RULE_ID


@dataclass(frozen=True, slots=True)
class _PermanentSectionReinsertProof:
    """Typed proof that an INSERT consumed an existing repeal tombstone."""

    target_path: tuple[tuple[str, str], ...]
    incoming_op_id: str
    incoming_source_statute: str
    incoming_effective: str
    incoming_payload_hash: str
    consumed_placeholder_hash: str

    rule_id: str = FI_PERMANENT_SECTION_REINSERT_PROOF_RULE_ID


@dataclass(frozen=True, slots=True)
class _SourceCompleteChapterInsertProof:
    """Typed proof that a complete chapter INSERT landed through its part."""

    target_path: tuple[tuple[str, str], ...]
    parent_path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_SOURCE_COMPLETE_CHAPTER_INSERT_PARENT_LANDING_RULE_ID


@dataclass(frozen=True, slots=True)
class _SourceCompleteChapterInsertBaseMergeProof:
    """Typed proof that an unscoped chapter INSERT replaced its base slot."""

    target_path: tuple[tuple[str, str], ...]
    parent_path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_SOURCE_COMPLETE_CHAPTER_INSERT_BASE_MERGE_RULE_ID


@dataclass(frozen=True, slots=True)
class _SourceCompleteChapterReplaceProof:
    """Typed proof that a complete chapter REPLACE landed exactly or via a part."""

    target_path: tuple[tuple[str, str], ...]
    parent_path: tuple[tuple[str, str], ...]
    omitted_child_paths: tuple[tuple[tuple[str, str], ...], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_SOURCE_COMPLETE_CHAPTER_REPLACE_PARENT_LANDING_RULE_ID


@dataclass(frozen=True, slots=True)
class _UnscopedChapterRepealProof:
    """Typed proof that an unscoped chapter repeal landed through its part."""

    target_path: tuple[tuple[str, str], ...]
    parent_path: tuple[tuple[str, str], ...]
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_UNSCOPED_CHAPTER_REPEAL_PARENT_LANDING_RULE_ID


@dataclass(frozen=True, slots=True)
class _PartReboundSectionRepealProjectionProof:
    """Typed proof for a whole-section repeal observed at its part host."""

    target_path: tuple[tuple[str, str], ...]
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = FI_PART_REBOUND_SECTION_REPEAL_PROJECTION_RULE_ID


def _stamp_complete_chapter_payload(payload: IRNode) -> IRNode:
    """Return the payload unchanged.

    Complete-subtree ownership is named on the emitted ``LegalOperation``.
    """

    return payload


def _named_history_export_snapshot_ownership(
    payload: IRNode | None,
    rop: ResolvedOp,
    *,
    named_ownership: str = "unresolved",
) -> str:
    """Name export ownership from the typed completeness witness.

    Occupied new-chapter inserts are left unresolved even when the witness
    says complete: their payload can omit members that later arrive by
    migration (2011/948 chapter 5a omits §44).
    """

    from lawvm.core.timeline_occurrence import name_timeline_snapshot_ownership

    witness = rop.payload_completeness
    if payload is None or witness is None:
        return named_ownership
    return name_timeline_snapshot_ownership(
        content=payload,
        completeness_kind=str(witness.kind or ""),
        tail_policy=str(witness.tail_policy or ""),
        named_ownership=named_ownership,
    ).value


def _stamp_complete_container_payload_from_witness(
    payload: IRNode,
    rop: ResolvedOp,
) -> IRNode:
    """Return the payload unchanged.

    Ownership is named on the timeline ``LegalOperation``, not stamped onto
    the landed node.
    """

    del rop
    return payload


def _mutation_boundary_failure_reason(
    evidence: AppliedGroupMemberEvidence,
) -> str | None:
    if (
        evidence.boundary_account.disposition
        is FiMutationBoundaryDisposition.CLEAR
    ):
        return None
    return "landed_mutation_boundary_violation"


def _typed_divergence_failure_reason(receipt: WriteReceipt) -> str | None:
    """Require the producer-owned divergence carrier to match its path relation."""

    bound = receipt.bound_target_path
    landed = receipt.landed_primary_path
    if bound is None or landed is None:
        return "landed_write_divergence_paths_missing"
    expected = (
        DivergenceKind.EXACT_MATCH
        if bound == landed
        else (
            DivergenceKind.EXPLAINED_BY_RULE
            if receipt.named_rule_ids()
            else (
                DivergenceKind.PREFIX_OF_LANDED
                if _paths_consistent_under_prefix(bound, landed)
                else None
            )
        )
    )
    if expected is None or receipt.divergence_kind is not expected:
        return "landed_write_divergence_carrier_inconsistent"
    return None


def _landed_state_hash_account_failure_reason(
    receipt: WriteReceipt,
    evidence: AppliedGroupMemberEvidence,
    *,
    allow_exact_target_covering_direct_write: bool = False,
) -> str | None:
    """Bind every captured path state to the producer receipt hash account."""

    paths = receipt.declared_footprint()
    states = evidence.path_states
    if (
        len(states) != len(paths)
        or len({state.path for state in states}) != len(states)
        or {state.path for state in states} != set(paths)
    ):
        return "landed_write_path_state_account_invalid"
    expected_keys = {receipt_address_string(path) for path in paths}
    if set(receipt.pre_hashes) != expected_keys:
        return "landed_write_pre_hash_account_invalid"
    if set(receipt.post_hashes) != expected_keys:
        return "landed_write_post_hash_account_invalid"
    for state in states:
        key = receipt_address_string(state.path)
        if (
            receipt.pre_hashes[key]
            != structural_subtree_hash(state.before_node)
        ):
            return "landed_write_pre_hash_mismatch"
        if (
            receipt.post_hashes[key]
            != structural_subtree_hash(state.after_node)
        ):
            return "landed_write_post_hash_mismatch"
    exact = evidence.exact_target_state
    if exact is not None:
        matching = tuple(
            state for state in states if state.path == exact.path
        )
        if matching:
            if len(matching) != 1 or matching[0] != exact:
                return "landed_write_exact_target_state_mismatch"
        else:
            direct_target_state = (
                states[0]
                if allow_exact_target_covering_direct_write
                and len(states) == 1
                and states[0].path[: len(exact.path)] == exact.path
                and len(states[0].path) > len(exact.path)
                else None
            )
            direct_write_proved = (
                direct_target_state is not None
                and evidence.full_tree_before is not None
                and evidence.full_tree_after is not None
                and _proves_exact_full_tree_transition(
                    evidence.full_tree_before,
                    evidence.full_tree_after,
                    # The legacy source tree may encode the old intro as a
                    # CONTENT node while the replacement is INTRO.  Prove the
                    # containing subsection transition (whose sibling/tail
                    # conservation is still exact) rather than asking the
                    # canonical path resolver to find an ``intro`` node in the
                    # pre-state.
                    target_path=direct_target_state.path[:-1],
                    action=receipt.action.upper(),
                )
            )
            if not direct_write_proved and not _exact_target_matches_unique_covering_state(
                exact,
                states,
                allow_omission_removal=(
                    receipt.recovery_rule_ids
                    == (RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value,)
                ),
            ):
                return "landed_write_exact_target_state_mismatch"
    category_reason = _landed_write_category_failure_reason(
        receipt,
        evidence,
    )
    if category_reason is not None:
        return category_reason
    return None


def _full_tree_evidence_account_failure_reason(
    evidence: AppliedGroupMemberEvidence,
) -> str | None:
    """Cross-bind captured path states to the producer's full-tree snapshots."""

    before = evidence.full_tree_before
    after = evidence.full_tree_after
    if before is None or after is None:
        return "full_tree_state_missing"
    states = (
        *evidence.path_states,
        *((evidence.exact_target_state,) if evidence.exact_target_state else ()),
    )
    for state in states:
        if (
            _resolve_canonical_receipt_path(before, state.path)
            != state.before_node
            or _resolve_canonical_receipt_path(after, state.path)
            != state.after_node
        ):
            return "full_tree_path_state_mismatch"
    return None


def _landed_write_category_failure_reason(
    receipt: WriteReceipt,
    evidence: AppliedGroupMemberEvidence,
) -> str | None:
    """Bind mutation categories to the attrs-complete occupancy transition."""

    raw_categories = (
        receipt.created_paths,
        receipt.replaced_paths,
        receipt.removed_paths,
        receipt.consumed_paths,
        receipt.placeholder_created_paths,
        receipt.placeholder_consumed_paths,
    )
    if (
        any(len(paths) != len(set(paths)) for paths in raw_categories)
        or len(receipt.renumbered_paths)
        != len(set(receipt.renumbered_paths))
    ):
        return "landed_write_category_multiplicity_invalid"
    if receipt.renumbered_paths:
        # Renumber waves have multi-leg occupancy semantics owned by their
        # dedicated exact hash-chain validators.
        return None
    categories = tuple(set(paths) for paths in raw_categories[:4])
    if receipt.placeholder_created_paths:
        placeholder_paths = receipt.placeholder_created_paths
        if (
            receipt.placeholder_consumed_paths
            or any(categories)
            or len(placeholder_paths) != 1
            or len(evidence.path_states) != 1
            or evidence.path_states[0].path != placeholder_paths[0]
            or evidence.path_states[0].before_node is None
            or evidence.path_states[0].after_node is None
        ):
            return "landed_write_placeholder_category_account_invalid"
        return None
    if (
        receipt.placeholder_consumed_paths
        or sum(len(paths) for paths in categories)
        != len(set().union(*categories))
    ):
        return "landed_write_category_account_invalid"
    for state in evidence.path_states:
        memberships = tuple(state.path in paths for paths in categories)
        expected = (
            (True, False, False, False)
            if state.before_node is None and state.after_node is not None
            else (
                (False, True, False, False)
                if state.before_node is not None
                and state.after_node is not None
                else (
                    memberships
                    if (
                        state.before_node is not None
                        and state.after_node is None
                        and memberships
                        in {
                            (False, False, True, False),
                            (False, False, False, True),
                        }
                    )
                    else ()
                )
            )
        )
        if not expected or memberships != expected:
            return "landed_write_category_occupancy_mismatch"
    return None


def _landed_audit_account_failure_reason(
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    *,
    authorized_rule_ids: frozenset[str],
) -> str | None:
    path_account_holds = (
        bool(audit.observed_changed_paths)
        and bool(receipt.declared_footprint())
        and all(
            any(
                paths_related(observed, declared)
                for declared in receipt.declared_footprint()
            )
            for observed in audit.observed_changed_paths
        )
        and all(
            any(
                paths_related(declared, observed)
                for observed in audit.observed_changed_paths
            )
            for declared in receipt.declared_footprint()
        )
    )
    if (
        audit.audit_status == "violation"
        or audit.receipt_declared_paths != receipt.declared_footprint()
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or (
            audit.audit_status == "clean"
            and audit.observed_changed_paths
            != receipt.declared_footprint()
        )
        or (
            audit.audit_status == "qualified"
            and not path_account_holds
        )
    ):
        return "landed_write_audit_account_invalid"
    if audit.audit_status == "clean":
        return (
            "landed_write_audit_rule_account_invalid"
            if audit.matched_rule_ids
            else None
        )
    if audit.audit_status == "qualified":
        return (
            None
            if set(audit.matched_rule_ids) == set(authorized_rule_ids)
            and bool(authorized_rule_ids)
            else "landed_write_audit_rule_account_invalid"
        )
    return "landed_write_audit_status_invalid"


def _exact_target_matches_unique_covering_state(
    exact: AppliedPathState,
    states: tuple[AppliedPathState, ...],
    *,
    allow_omission_removal: bool = False,
) -> bool:
    """Bind an exact capture to its complete producer snapshot account.

    Native parser-order labels are source witnesses, not legal-state fields.
    The reconstruction proof therefore compares the witness-projected nodes;
    raw nodes remain on ``AppliedPathState`` for the independent hash/account
    ledger.
    """

    covering = tuple(
        state
        for state in states
        if len(state.path) < len(exact.path)
        and exact.path[: len(state.path)] == state.path
    )
    if len(covering) == 1:
        parent = covering[0]
        suffix = exact.path[len(parent.path) :]
        before_resolved, before = _resolve_unique_relative_ir(
            strip_native_source_positional_witnesses(parent.before_node)
            if parent.before_node is not None
            else None,
            suffix,
        )
        after_resolved, after = _resolve_unique_relative_ir(
            strip_native_source_positional_witnesses(parent.after_node)
            if parent.after_node is not None
            else None,
            suffix,
        )
        return (
            before_resolved
            and after_resolved
            and before
            == (
                strip_native_source_positional_witnesses(exact.before_node)
                if exact.before_node is not None
                else None
            )
            and after
            == (
                strip_native_source_positional_witnesses(exact.after_node)
                if exact.after_node is not None
                else None
            )
        )
    if covering:
        return False

    # Some exact legal targets land on structural facets below that target
    # (for example an item's ``content`` child, or a subsection intro and its
    # item contents). The receipt hashes those landed facets, while apply
    # captures the containing node as ``exact_target_state``. Authorize the
    # containing snapshot only when the descendant paths are unique,
    # non-overlapping, individually agree with both exact snapshots, and
    # reconstruct the entire exact after-node. This proves that no unaccounted
    # sibling or parent content entered the timeline payload.
    contained = tuple(
        state
        for state in states
        if len(state.path) > len(exact.path)
        and state.path[: len(exact.path)] == exact.path
    )
    if not contained or len(contained) != len(states):
        return False
    relative_states = tuple(
        (state.path[len(exact.path) :], state)
        for state in contained
    )
    if len({path for path, _state in relative_states}) != len(relative_states):
        return False
    if any(
        first[: len(second)] == second or second[: len(first)] == first
        for index, (first, _first_state) in enumerate(relative_states)
        for second, _second_state in relative_states[index + 1 :]
    ):
        return False

    projected_exact_before = (
        strip_native_source_positional_witnesses(exact.before_node)
        if exact.before_node is not None
        else None
    )
    projected_exact_after = (
        strip_native_source_positional_witnesses(exact.after_node)
        if exact.after_node is not None
        else None
    )
    reconstructed_after = projected_exact_before
    for suffix, child in relative_states:
        before_resolved, before = _resolve_unique_relative_ir(
            projected_exact_before,
            suffix,
        )
        after_resolved, after = _resolve_unique_relative_ir(
            projected_exact_after,
            suffix,
        )
        reconstructed, reconstructed_after = _replace_unique_relative_ir(
            reconstructed_after,
            suffix,
            (
                strip_native_source_positional_witnesses(child.after_node)
                if child.after_node is not None
                else None
            ),
        )
        if (
            not before_resolved
            or not after_resolved
            or not reconstructed
            or before
            != (
                strip_native_source_positional_witnesses(child.before_node)
                if child.before_node is not None
                else None
            )
            or after
            != (
                strip_native_source_positional_witnesses(child.after_node)
                if child.after_node is not None
                else None
            )
        ):
            return False
    if reconstructed_after == projected_exact_after:
        return True
    if not allow_omission_removal:
        return False

    def _without_omission_markers(node: IRNode | None) -> IRNode | None:
        if node is None:
            return None
        return dc_replace(
            node,
            children=tuple(
                _without_omission_markers(child)
                for child in node.children
                if child.kind is not IRNodeKind.OMISSION
            ),
        )

    def _omission_paths(
        node: IRNode | None,
        prefix: tuple[tuple[str, str], ...] = (),
    ) -> tuple[tuple[tuple[str, str], ...], ...]:
        if node is None:
            return ()
        paths: list[tuple[tuple[str, str], ...]] = []
        for child in node.children:
            child_path = prefix + ((child.kind.value, child.label or ""),)
            if child.kind is IRNodeKind.OMISSION:
                paths.append(child_path)
            else:
                paths.extend(_omission_paths(child, child_path))
        return tuple(paths)

    # The omission-merge recovery explicitly removes source omission markers
    # while replacing the authored descendants.  Authorize only that exact
    # marker-removal delta; a changed or missing legal sibling still fails the
    # full subtree reconstruction.
    before_omissions = _omission_paths(projected_exact_before)
    after_omissions = _omission_paths(projected_exact_after)
    return (
        bool(before_omissions)
        and not after_omissions
        and _without_omission_markers(reconstructed_after)
        == _without_omission_markers(projected_exact_after)
    )


def _resolve_unique_relative_ir(
    root: IRNode | None,
    relative_path: tuple[tuple[str, str], ...],
) -> tuple[bool, IRNode | None]:
    if root is None:
        return True, None
    current = root
    kind_aliases = {
        "item": IRNodeKind.PARAGRAPH,
        "paragraph": IRNodeKind.PARAGRAPH,
        "subparagraph": IRNodeKind.SUBPARAGRAPH,
        "subsection": IRNodeKind.SUBSECTION,
        "section": IRNodeKind.SECTION,
        "chapter": IRNodeKind.CHAPTER,
        "part": IRNodeKind.PART,
        "content": IRNodeKind.CONTENT,
        "intro": IRNodeKind.INTRO,
        "heading": IRNodeKind.HEADING,
        "num": IRNodeKind.NUM,
    }
    for kind, label in relative_path:
        expected_kind = kind_aliases.get(kind)
        if expected_kind is None:
            return False, None
        matches = tuple(
            child
            for child in current.children
            if child.kind is expected_kind
            and normalized_label_key(child.label)
            == normalized_label_key(label)
        )
        if not matches:
            return True, None
        if len(matches) != 1:
            return False, None
        current = matches[0]
    return True, current


def _replace_unique_relative_ir(
    root: IRNode | None,
    relative_path: tuple[tuple[str, str], ...],
    replacement: IRNode | None,
) -> tuple[bool, IRNode | None]:
    """Replace one uniquely resolved descendant without widening its path."""

    if not relative_path:
        return True, replacement
    if root is None or replacement is None:
        return False, None
    kind, label = relative_path[0]
    kind_aliases = {
        "item": IRNodeKind.PARAGRAPH,
        "paragraph": IRNodeKind.PARAGRAPH,
        "subparagraph": IRNodeKind.SUBPARAGRAPH,
        "subsection": IRNodeKind.SUBSECTION,
        "section": IRNodeKind.SECTION,
        "chapter": IRNodeKind.CHAPTER,
        "part": IRNodeKind.PART,
        "content": IRNodeKind.CONTENT,
        "intro": IRNodeKind.INTRO,
        "heading": IRNodeKind.HEADING,
        "num": IRNodeKind.NUM,
    }
    expected_kind = kind_aliases.get(kind)
    if expected_kind is None:
        return False, None
    matching_indexes = tuple(
        index
        for index, child in enumerate(root.children)
        if child.kind is expected_kind
        and normalized_label_key(child.label) == normalized_label_key(label)
    )
    if len(matching_indexes) != 1:
        return False, None
    index = matching_indexes[0]
    replaced, new_child = _replace_unique_relative_ir(
        root.children[index],
        relative_path[1:],
        replacement,
    )
    if not replaced or new_child is None:
        return False, None
    children = list(root.children)
    children[index] = new_child
    return True, dc_replace(root, children=tuple(children))


LANDED_MIGRATION_RULE_ID = "fi.timeline.landed_migration_event.v1"
EXACT_INTRO_NODE_PROJECTION_RULE_ID = (
    "fi.timeline.exact_intro_node_projection.v1"
)
EXACT_ITEM_NODE_PROJECTION_RULE_ID = (
    "fi.timeline.exact_item_node_projection.v1"
)
EXACT_SUBITEM_NODE_PROJECTION_RULE_ID = (
    "fi.timeline.exact_subitem_node_projection.v1"
)
EXACT_SECTION_INTRO_CARRIER_PROJECTION_RULE_ID = (
    "fi.timeline.exact_section_intro_carrier_projection.v1"
)
EXACT_HEADING_NODE_PROJECTION_RULE_ID = (
    "fi.timeline.exact_heading_node_projection.v1"
)
_COMPLETE_PAYLOAD_PROJECTION_ATTRS = frozenset(
    {
        "lawvm_tail_policy",
        "lawvm_payload_completeness_kind",
        "lawvm_materialization_policy",
    }
)
_SECTION_INTRO_PRESERVED_CARRIER_CHILD_KINDS = frozenset(
    {IRNodeKind.BLOCK, IRNodeKind.HCONTAINER, IRNodeKind.TABLE}
)
_EXACT_LANDING_RECOVERY_RULES = frozenset(
    {
        "subsection_insert_repeal_placeholder_replace",
        "subsection_replace_omission_merge_fallback",
        "subsection_replace_sparse_omission_item_merge",
        "subsection_replace_standalone_tail_append",
        "section_insert_chapter_merge_absorb",
        RecoveryKind.SECTION_INSERT_SAME_LABEL_REPLACE.value,
        RecoveryKind
        .SECTION_INSERT_UNSCOPED_CHAPTER_EVENT_LANDING
        .value,
        SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
        SectionPathResolutionReason
        .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
        .value,
    }
)
SUPPORTED_SUBSECTION_LANDING_WITNESS_RULE_IDS = frozenset(
    kind.value for kind in RecoveryKind if kind.value.startswith("subsection_")
)
_EXACT_DESCENDANT_RECOVERY_KINDS: frozenset[RecoveryKind] = frozenset(
    {
        RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
        RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT,
        RecoveryKind.SUBSECTION_INSERT_RENUMBER,
        RecoveryKind.SUBSECTION_INSERT_EXPIRED_TEMPORARY_SLOT_REPLACE,
        RecoveryKind.SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE,
        RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK,
        RecoveryKind.SUBSECTION_REPLACE_PREDECESSOR_TAIL_EXTRACT_INSERT,
        RecoveryKind.SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE,
        RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND,
        RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_SIBLING_PRUNE,
        RecoveryKind.SHARED_TAIL_ITEM_REPLACE_SANITIZE,
    }
)
_EXACT_ANCESTOR_PROJECTION_RECOVERY_KINDS: frozenset[RecoveryKind] = frozenset(
    {
        RecoveryKind.SUBSECTION_INSERT_RENUMBER,
        RecoveryKind.SUBSECTION_REPLACE_PREDECESSOR_TAIL_EXTRACT_INSERT,
        RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_SIBLING_PRUNE,
    }
)
# The core receipt boundary may legitimately report the immutable tree root as
# the observed footprint.  A generic descendant recovery exporter cannot turn
# that root replacement into a LegalAddress target: doing so would widen a
# subsection operation to the whole statute.  Keep the operation in the
# source/apply account and emit a named timeline residual instead.
FI_TIMELINE_ROOT_ANCESTOR_PROJECTION_REFUSAL_RULE_ID = (
    "fi.timeline.root_ancestor_projection_refusal.v1"
)

# These two recovery families can land through a parent paragraph because the
# FI apply helper preserves the sparse sibling tail.  The parent write is not
# itself timeline authority for a child-targeted operation: only the exact
# source-owned subparagraph, once its before/after state is independently
# proved, may be projected.  Keeping this allow-list here makes the migration
# explicit and prevents the generic recovery exporter from widening the target.
_EXACT_SUBPARAGRAPH_RECOVERY_RULES: frozenset[str] = frozenset(
    {
        RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE.value,
        RecoveryKind.COMPOUND_ITEM_INSERT_APPEND.value,
    }
)

EXACT_SUBPARAGRAPH_RECOVERY_PROJECTION_RULE_ID = (
    "fi.timeline.exact_subparagraph_recovery_projection.v1"
)
ITEM_JOHD_RECOVERY_PROJECTION_RULE_ID = (
    "fi.timeline.item_johd_recovery_projection.v1"
)
FI_SECTION_MOVE_INSERT_DESTINATION_REBIND_PROJECTION_RULE_ID = (
    "fi.timeline.section_move_insert_destination_rebind_projection.v1"
)


@dataclass(frozen=True, slots=True)
class _ExactSubparagraphRecoveryProjection:
    """Proof-carrying child row for a sparse FI recovery write."""

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode
    action: StructuralAction
    recovery_rule_id: str


@dataclass(frozen=True, slots=True)
class _SectionMoveInsertDestinationRebindProof:
    """Proof for a complete section INSERT whose apply write is a typed move.

    Some historical FI base trees keep a section at the document root while
    the source johto clause inserts that same section under a cited chapter.
    The apply seam performs the necessary move and records a root-footprint
    receipt plus a ``MigrationEvent``.  The timeline waist may project the
    source-owned INSERT at the qualified destination only when the full-tree
    move, receipt, audit, and canonical payload all agree.
    """

    target_path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: OperationSource
    template: _LegalOperation
    apply_sequence: int

    rule_id: str = (
        FI_SECTION_MOVE_INSERT_DESTINATION_REBIND_PROJECTION_RULE_ID
    )


def _path_has_suffix(
    whole: tuple[tuple[str, str], ...],
    suffix: tuple[tuple[str, str], ...],
) -> bool:
    return bool(suffix) and len(whole) >= len(suffix) and (
        whole[-len(suffix) :] == suffix
    )


def _scoped_path_matches(
    candidate: tuple[tuple[str, str], ...],
    resolved: tuple[tuple[str, str], ...],
    *,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> bool:
    """Reconcile an unscoped canonical target only inside its validated group."""

    candidate = _normalize_receipt_path_for_comparison(candidate)
    resolved = _normalize_receipt_path_for_comparison(resolved)
    if candidate == resolved:
        return True
    if not candidate or not resolved or not path_hint:
        return False
    group_path = _normalize_receipt_path_for_comparison(path_hint)
    return (
        bool(group_path)
        and (
            candidate[: len(group_path)] == group_path
            or group_path[: len(candidate)] == candidate
        )
        and _path_has_suffix(candidate, resolved)
    )


def _qualify_resolved_path_with_group(
    resolved: tuple[tuple[str, str], ...],
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[tuple[str, str], ...]:
    """Attach only the validated group's leading scope to a child target."""

    if not resolved or not path_hint or len(resolved) < 2:
        return resolved
    group_path = _normalize_receipt_path_for_comparison(path_hint)
    resolved_parent = resolved[:-1]
    if _path_has_suffix(group_path, resolved_parent):
        return group_path + (resolved[-1],)
    return resolved


def _qualify_descendant_path_with_group(
    resolved: tuple[tuple[str, str], ...],
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[tuple[str, str], ...]:
    """Attach a validated group prefix to an unscoped descendant target."""

    if not resolved or not path_hint:
        return resolved
    section_index = next(
        (
            index
            for index, (kind, _label) in enumerate(resolved)
            if kind == "section"
        ),
        None,
    )
    if section_index is None:
        return resolved
    resolved_host = resolved[: section_index + 1]
    group_path = _normalize_receipt_path_for_comparison(path_hint)
    if _path_has_suffix(group_path, resolved_host):
        return group_path + resolved[section_index + 1 :]
    return resolved


def _vts_item_subsection_rebound_target_matches(
    rop: ResolvedOp,
    *,
    expected_target_path: tuple[tuple[str, str], ...],
    template_target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Match one typed VTS bare-item target after FI subsection recovery.

    ``fi.repeal_vts_voimaantulo`` may carry ``section/item`` in the canonical
    source operation while the FI apply recovery proves the unique live
    ``section/subsection/paragraph`` slot.  The receipt/event proof owns the
    rebinding; this helper only checks that the projected target differs from
    the canonical target by exactly that one typed subsection coordinate.
    """

    template = rop.op.lo
    parse_witness = template.parse_witness if template is not None else None
    if (
        parse_witness is None
        or parse_witness.rule_id != "fi.repeal_vts_voimaantulo"
        or len(expected_target_path) != len(template_target_path) + 1
        or not expected_target_path
        or not template_target_path
        or expected_target_path[-2][0] != "subsection"
        or expected_target_path[-1][0] != "paragraph"
        or template_target_path[-1][0] != "paragraph"
        or expected_target_path[:-2] != template_target_path[:-1]
        or expected_target_path[-1] != template_target_path[-1]
    ):
        return False
    return True


def _timeline_source_for_rop(
    rop: ResolvedOp,
    group_source: OperationSource,
) -> OperationSource:
    """Fill missing per-op publication dates from the normalized group source."""

    source = rop.resolved_op_source
    if source is None:
        return group_source
    return dc_replace(
        source,
        statute_id=source.statute_id or group_source.statute_id,
        title=source.title or group_source.title,
        enacted=source.enacted or group_source.enacted,
        effective=source.effective or group_source.effective,
    )


def _canonical_lo_binding_failure_reason(
    rop: ResolvedOp,
    *,
    expected_target_path: tuple[tuple[str, str], ...],
    source: OperationSource,
    expected_amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
    expected_destination: LegalAddress | None = None,
    expected_target_special: FacetKind | None = None,
    expected_template_action: StructuralAction | None = None,
    allow_declared_move_replace: bool = False,
    allow_represented_cross_verb_move_retarget: bool = False,
    allow_vts_item_subsection_rebound: bool = False,
) -> str | None:
    """Bind the reused canonical operation to resolved target and source."""

    template = rop.op.lo
    if template is None:
        return "canonical_operation_missing"
    if template.op_id != (rop.op_id or ""):
        return "canonical_operation_op_id_mismatch"
    expected_action = expected_template_action or {
        "INSERT": StructuralAction.INSERT,
        "REPLACE": StructuralAction.REPLACE,
        "REPEAL": StructuralAction.REPEAL,
        "RENUMBER": StructuralAction.RENUMBER,
    }.get(str(rop.resolved_action_type))
    if expected_action is None or template.action is not expected_action:
        return "canonical_operation_action_mismatch"
    target = template.target
    if target.root is not None or target.ordinals:
        return "canonical_operation_target_identity_unsupported"
    if target.special is not expected_target_special:
        return (
            "canonical_operation_target_identity_unsupported"
            if expected_target_special is None
            else "canonical_operation_target_facet_mismatch"
        )
    template_target_path = _normalize_receipt_path_for_comparison(
        tuple(target.path)
    )
    target_matches = _scoped_path_matches(
        expected_target_path,
        template_target_path,
        path_hint=path_hint,
    )
    if (
        not target_matches
        and allow_vts_item_subsection_rebound
        and _vts_item_subsection_rebound_target_matches(
            rop,
            expected_target_path=expected_target_path,
            template_target_path=template_target_path,
        )
    ):
        target_matches = True
    if not target_matches and not _root_level_descendant_fallback_target_matches(
        rop,
        expected_target_path=expected_target_path,
        template_target_path=template_target_path,
        path_hint=path_hint,
    ):
        return "canonical_operation_target_identity_mismatch"

    resolved_source = rop.resolved_op_source
    template_source = template.source
    if resolved_source is None or template_source is None:
        return "canonical_operation_source_identity_missing"
    if (
        not resolved_source.statute_id
        or resolved_source.statute_id != expected_amendment_id
        or template_source != resolved_source
    ):
        return "canonical_operation_source_identity_mismatch"
    expected_emitted_source = dc_replace(
        resolved_source,
        title=resolved_source.title or source.title,
        enacted=resolved_source.enacted or source.enacted,
        effective=resolved_source.effective or source.effective,
    )
    if source != expected_emitted_source:
        return "canonical_operation_source_fill_mismatch"

    if expected_destination is None and (
        template.destination is not None
        or template.move_destination is not None
        or template.text_patch is not None
    ):
        represented_cross_verb_move_retarget = (
            allow_represented_cross_verb_move_retarget
            and _cross_verb_move_retarget_is_represented(
                rop,
                expected_target_path=expected_target_path,
            )
        )
        if not allow_declared_move_replace and not represented_cross_verb_move_retarget:
            return "canonical_operation_unowned_semantic_rider"
    if expected_destination is not None:
        typed_move = (
            rop.intent
            if isinstance(rop.intent, Move)
            else None
        )
        if template.text_patch is not None:
            return "canonical_operation_unowned_semantic_rider"
        if typed_move is None and template.move_destination is not None:
            return "canonical_operation_unowned_semantic_rider"
        if typed_move is not None and (
            template.move_destination
            != typed_move.destination_parent
        ):
            return "canonical_operation_move_destination_identity_mismatch"
        template_destination = template.destination
        if template_destination is None:
            return "canonical_operation_destination_missing"
        if (
            template_destination.special is not None
            or template_destination.root is not None
            or template_destination.ordinals
        ):
            return "canonical_operation_destination_identity_unsupported"
        if (
            _normalize_receipt_path_for_comparison(
                tuple(template_destination.path)
            )
            != _normalize_receipt_path_for_comparison(
                tuple(expected_destination.path)
            )
        ):
            return "canonical_operation_destination_identity_mismatch"
    return None


def _cross_verb_move_retarget_is_represented(
    rop: ResolvedOp,
    *,
    expected_target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Prove that a cross-verb move rider is already represented in the target.

    FI's ``muutetaan ... §`` / ``siirretään muutettu ... § ... lukuun``
    construction is lowered to one section replacement.  The second verb's
    typed resolution witness patches the canonical target to the destination
    chapter, while ``move_destination`` remains as an evidence rider.  The
    timeline projection may strip that rider only when the parent and target
    paths agree exactly and the named resolution witness binds the same
    section label.  A bare or mismatched rider remains an unowned semantic
    change.
    """

    template = rop.op.lo
    if (
        template is None
        or template.action is not StructuralAction.REPLACE
        or template.destination is not None
        or template.move_destination is None
        or len(expected_target_path) < 2
        or tuple(template.target.path) != expected_target_path
        or tuple(template.move_destination.path) != expected_target_path[:-1]
    ):
        return False
    parse_witness = template.parse_witness
    if parse_witness is None or parse_witness.resolution is None:
        return False
    resolution = parse_witness.resolution
    if resolution.resolver_rule_id != _FI_CROSS_VERB_MOVE_RETARGET_RESOLUTION_RULE_ID:
        return False
    context = resolution.context
    if context is None:
        return False
    return (
        context.get("resolution_kind") == "cross_verb_move_retarget"
        and context.get("resolution_detail") == expected_target_path[-1][1]
    )


def _root_level_descendant_fallback_target_matches(
    rop: ResolvedOp,
    *,
    expected_target_path: tuple[tuple[str, str], ...],
    template_target_path: tuple[tuple[str, str], ...],
    path_hint: tuple[tuple[str, str], ...] | None,
) -> bool:
    """Match a source chapter target to a proved root-level child landing."""

    scope = rop.resolved_scope_confidence
    if (
        scope is None
        or scope.is_explicit
        or not path_hint
        or not expected_target_path
        or not template_target_path
        or any(kind == "chapter" for kind, _label in expected_target_path)
        or not any(kind == "chapter" for kind, _label in template_target_path)
        or len(expected_target_path) < 2
        or template_target_path[-len(expected_target_path) :] != expected_target_path
    ):
        return False
    section_index = next(
        (
            index
            for index, (kind, _label) in enumerate(expected_target_path)
            if kind == "section"
        ),
        None,
    )
    if section_index is None or section_index == len(expected_target_path) - 1:
        return False
    normalized_hint = _normalize_receipt_path_for_comparison(path_hint)
    expected_host = expected_target_path[: section_index + 1]
    return bool(normalized_hint) and (
        normalized_hint == expected_host
        or _path_has_suffix(expected_host, normalized_hint)
    )


def _declared_move_replace_payload(rop: ResolvedOp) -> IRNode | None:
    """Return a typed payload for a source-declared chapter move+replace.

    Finland's ``... muutetaan 19 § ... ja samalla siirretään ...`` form is
    lowered as a REPLACE whose canonical operation carries the destination
    chapter as a structural rider while the typed ``Replace`` intent owns the
    section payload.  The rider is admissible only with the frontend's named
    declaration tag, an exact destination-parent match, and a complete
    section payload; otherwise the ordinary canonical binding rejects it.
    """

    template = rop.op.lo
    intent = rop.intent
    if (
        template is None
        or template.action is not StructuralAction.REPLACE
        or template.destination is not None
        or template.move_destination is None
        or template.text_patch is not None
        or not {
            FI_BODY_CHAPTER_DECLARED_MOVE_REPLACE_TAG,
            FI_SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG,
        }.intersection(template.provenance_tags)
        or not isinstance(intent, Replace)
        or not isinstance(intent.payload, IRNode)
        or intent.payload.kind is not IRNodeKind.SECTION
        or template.target.path[:-1] != template.move_destination.path
        or not isinstance(intent.target, NodeTarget)
        or intent.target.address != template.target
    ):
        return None
    return intent.payload


def _declared_move_replace_proof_rule_id(rop: ResolvedOp) -> str | None:
    """Return the typed projection rule that owns a move+replace rider."""

    template = rop.op.lo
    if template is None:
        return None
    if FI_SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG in template.provenance_tags:
        return FI_SAME_DESTINATION_MOVE_REPLACE_RIDER_RULE_ID
    if FI_BODY_CHAPTER_DECLARED_MOVE_REPLACE_TAG in template.provenance_tags:
        return FI_BODY_CHAPTER_DECLARED_MOVE_REPLACE_RULE_ID
    return None


def _prove_permanent_section_reinsert_tombstone(
    *,
    evidence: AppliedGroupMemberEvidence,
    rop: ResolvedOp,
    target_path: tuple[tuple[str, str], ...],
    path_state: AppliedPathState,
    canonical_payload: IRNode | None,
    source: OperationSource,
) -> _PermanentSectionReinsertProof | None:
    """Authorize a permanent whole-section INSERT over a repeal placeholder.

    The proof is deliberately local to the apply boundary: exact target
    identity, complete source payload, typed INSERT occupancy policy,
    placeholder-before/substantive-after state, and a clean full-tree hash
    transition are all required.  No source-text scan or inferred repeal
    history is used as authority.
    """

    template = rop.op.lo
    intent = rop.intent
    before = path_state.before_node
    after = path_state.after_node
    if (
        rop.resolved_action_type != "INSERT"
        or template is None
        or template.action is not StructuralAction.INSERT
        or template.applicability
        or template.anchor is not None
        or template.destination is not None
        or template.move_destination is not None
        or template.text_patch is not None
        or template.target_version_dependency is not None
        or template.target != LegalAddress(path=target_path)
        or target_path[-1][0] != "section"
        or not isinstance(intent, Insert)
        or intent.target.address != template.target
        or OccupancyClass.TOMBSTONE
        not in intent.contract.occupancy.allowed_from
        or intent.contract.occupancy.result is not OccupancyClass.SUBSTANTIVE
        or source.expires
        or not source.effective
        or not branch_context_from_source(source).is_enacted_default()
        or evidence.disposition != "APPLIED"
        or evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
        or evidence.write_receipt is None
        or evidence.write_audit is None
        or evidence.write_receipt.action != "insert"
        or evidence.write_receipt.bound_target_path != target_path
        or evidence.write_receipt.declared_footprint() != (target_path,)
        or evidence.write_audit.audit_status != "clean"
        or evidence.write_audit.matched_rule_ids
        or before is None
        or before.kind is not IRNodeKind.SECTION
        or before.attrs.get("lawvm_repeal_placeholder") != "1"
        or after is None
        or after.kind is not IRNodeKind.SECTION
        or canonical_payload is None
        or canonical_payload.kind is not IRNodeKind.SECTION
        or (
            after != canonical_payload
            and not _complete_payload_marker_delta_is_proved(rop, after)
        )
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or not _proves_exact_full_tree_transition(
            evidence.full_tree_before,
            evidence.full_tree_after,
            target_path=target_path,
            action="REPLACE",
        )
    ):
        return None
    return _PermanentSectionReinsertProof(
        target_path=target_path,
        incoming_op_id=rop.op_id or "",
        incoming_source_statute=source.statute_id,
        incoming_effective=source.effective,
        incoming_payload_hash=structural_subtree_hash(canonical_payload),
        consumed_placeholder_hash=structural_subtree_hash(before),
    )


def _granular_subsection_target_label(rop: ResolvedOp) -> str:
    label = str(rop.resolved_target_subsection_label or "").strip()
    if label:
        return label
    paragraph = rop.effective_target_paragraph
    return str(paragraph) if paragraph is not None else ""


def _canonical_exact_subsection_payload(
    rop: ResolvedOp,
    target_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Resolve one subsection payload from the canonical structured parse."""

    exact_target = resolve_exact_descendant_target(rop)
    if (
        exact_target is None
        or exact_target.kind != "subsection"
        or not target_path
        or target_path[-1][0] != "subsection"
        or exact_target.subsection_label != target_path[-1][1]
    ):
        return None
    payload = rop.resolved_amend_sub_ir()
    if payload is None:
        return None
    return (
        payload
        if payload.label == target_path[-1][1]
        else _relabel_subsection_ir(payload, target_path[-1][1])
    )


def _canonical_exact_item_payload(
    rop: ResolvedOp,
    target_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Resolve one source-owned item payload for exact timeline emission.

    Item operations carry their source subsection through ``ResolvedOp`` while
    their timeline target is the individual paragraph.  The generic subsection
    resolver intentionally does not authorize that granularity; this resolver
    keeps the proof at the named item and returns only the canonical parsed
    paragraph for the exact target.
    """

    exact_target = resolve_exact_descendant_target(rop)
    resolved_address = rop.resolved_target_address
    if (
        exact_target is None
        or exact_target.kind != "item"
        or resolved_address is None
        or resolved_address.special is not None
        or not target_path
        or target_path[-1][0] != "paragraph"
        or target_path[-1][1] != exact_target.item_label
    ):
        return None
    payload = _find_amend_paragraph(
        exact_target.item_label,
        rop.resolved_amend_sub_ir(),
        None,
    )
    if payload is None or payload.kind is not IRNodeKind.PARAGRAPH:
        return None
    return (
        payload
        if payload.label == exact_target.item_label
        else _relabel_paragraph_ir(payload, exact_target.item_label)
    )


def _canonical_exact_subitem_payload(
    rop: ResolvedOp,
    target_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Resolve one source-owned subitem payload for exact timeline export.

    A dotted FI target has two legal descendants (``item`` and ``subitem``),
    while the IR stores them as ``paragraph`` and ``subparagraph``.  The
    canonical source payload is therefore resolved through the typed parent
    paragraph and never by splitting the legacy combined item projection.
    """

    exact_target = resolve_exact_descendant_target(rop)
    if (
        exact_target is None
        or exact_target.kind != "subitem"
        or not target_path
        or target_path[-1][0] != "subparagraph"
        or target_path[-1][1] != exact_target.subitem_label
    ):
        return None
    parent = _find_amend_paragraph(
        exact_target.item_label,
        rop.resolved_amend_sub_ir(),
        None,
    )
    if parent is None or parent.kind is not IRNodeKind.PARAGRAPH:
        return None
    matches = tuple(
        child
        for child in parent.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
        and child.label
        and normalized_label_key(child.label)
        == normalized_label_key(exact_target.subitem_label)
    )
    if len(matches) != 1:
        return None
    payload = matches[0]
    return (
        payload
        if payload.label == exact_target.subitem_label
        else dc_replace(payload, label=exact_target.subitem_label)
    )


def _canonical_exact_intro_payload(rop: ResolvedOp) -> IRNode | None:
    """Resolve one source-owned intro from the canonical structured payload."""

    payload = rop.resolved_amend_sub_ir()
    if payload is None:
        return None
    matches = tuple(
        child for child in payload.children
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT}
    )
    if len(matches) != 1:
        return None
    match = matches[0]
    if match.kind is IRNodeKind.INTRO:
        return match
    return IRNode(
        kind=IRNodeKind.INTRO,
        label=match.label,
        text=match.text,
        attrs=dict(match.attrs),
        children=tuple(match.children),
    )


def _canonical_exact_section_intro_payload(
    rop: ResolvedOp,
) -> IRNode | None:
    """Resolve a section-level intro from its one structured source carrier."""

    payload = rop.muutos_ir
    if payload is None or payload.kind is not IRNodeKind.SECTION:
        return None
    carriers = tuple(
        child
        for child in payload.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    if len(carriers) != 1:
        return None
    matches = tuple(
        child
        for child in carriers[0].children
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT}
    )
    if len(matches) != 1:
        return None
    match = matches[0]
    if match.kind is IRNodeKind.INTRO:
        return match
    return IRNode(
        kind=IRNodeKind.INTRO,
        label=match.label,
        text=match.text,
        attrs=dict(match.attrs),
        children=tuple(match.children),
    )


def _canonical_exact_section_intro_direct_payload(
    rop: ResolvedOp,
    target_state: AppliedPathState,
) -> IRNode | None:
    """Build the direct intro leaf, retaining an unowned structural tail.

    The source expression owns the new intro text, while the apply seam may
    preserve source/document children (for example a table) below the old
    CONTENT carrier.  Carry that tail only when the exact landed before-state
    witnesses it; do not project a whole subsection from the source payload.
    """

    canonical = _canonical_exact_section_intro_payload(rop)
    before = target_state.before_node
    if canonical is None or before is None:
        return None
    if before.kind not in {IRNodeKind.INTRO, IRNodeKind.CONTENT}:
        return None
    if not before.children:
        return canonical
    return dc_replace(
        canonical,
        children=(*canonical.children, *before.children),
    )


def _section_intro_carrier_target_path(
    host_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
) -> tuple[tuple[str, str], ...]:
    """Return the exact physical section-intro landing named by evidence.

    The FI IR normally stores a section-level ``johd`` inside the first
    subsection.  Older apply paths replaced the whole subsection carrier,
    while the typed facet dispatcher can prove a narrower direct
    ``.../subsection:N/intro`` write.  Both are source-owned physical
    representations; never widen the latter back to its carrier.
    """

    if len(matching_evidence) != 1:
        return host_path
    receipt = matching_evidence[0].write_receipt
    if receipt is None or receipt.landed_primary_path is None:
        return host_path
    landed = receipt.landed_primary_path
    if (
        len(landed) not in {len(host_path) + 1, len(host_path) + 2}
        or landed[: len(host_path)] != host_path
        or landed[len(host_path)][0] != "subsection"
        or not landed[len(host_path)][1]
        or (
            len(landed) == len(host_path) + 2
            and landed[-1] != ("intro", "")
        )
    ):
        return host_path
    return landed


def _canonical_exact_section_intro_carrier_payload(
    rop: ResolvedOp,
    target_state: AppliedPathState,
) -> IRNode | None:
    """Build the only physical carrier authorized by the section-intro claim."""

    before = target_state.before_node
    canonical_payload = _canonical_exact_section_intro_payload(rop)
    if (
        before is None
        or canonical_payload is None
        or before.kind is not IRNodeKind.SUBSECTION
    ):
        return None
    before_carriers = tuple(
        index
        for index, child in enumerate(before.children)
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT}
    )
    if len(before_carriers) != 1:
        return None
    carrier_index = before_carriers[0]
    before_carrier = before.children[carrier_index]
    if any(
        child.kind not in _SECTION_INTRO_PRESERVED_CARRIER_CHILD_KINDS
        for child in before_carrier.children
    ):
        return None
    expected_carrier = dc_replace(
        canonical_payload,
        children=(
            *tuple(canonical_payload.children),
            *tuple(before_carrier.children),
        ),
    )
    expected_children = list(before.children)
    expected_children[carrier_index] = expected_carrier
    return dc_replace(
        before,
        children=tuple(expected_children),
    )


def _canonical_exact_heading_payload(rop: ResolvedOp) -> IRNode | None:
    """Resolve one source-owned heading from the canonical structured payload."""

    payload = rop.muutos_ir
    if payload is None:
        return None
    matches = tuple(
        child for child in payload.children
        if child.kind is IRNodeKind.HEADING
    )
    return matches[0] if len(matches) == 1 else None


FI_EXACT_IDEMPOTENT_SUBSECTION_NOOP_RULE_ID = (
    "fi.timeline.exact_idempotent_subsection_noop.v1"
)
FI_EXACT_IDEMPOTENT_HEADING_NOOP_RULE_ID = (
    "fi.timeline.exact_idempotent_heading_noop.v1"
)
FI_EXACT_IDEMPOTENT_FACET_NOOP_RULE_ID = (
    "fi.timeline.exact_idempotent_facet_noop.v1"
)


def _exact_idempotent_facet_noop_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    target_path: tuple[tuple[str, str], ...],
    *,
    node_kind: Literal[IRNodeKind.SUBSECTION, IRNodeKind.HEADING],
) -> bool:
    """Prove a typed intrinsic-facet INSERT/REPLACE was already present.

    A required canonical operation may legitimately produce no write when the
    named subsection or heading already equals its parser-owned payload.  This
    proof is deliberately narrower than the normal exact-write lane: it
    requires the complete before/after root to be identical, an explicit
    no-write receipt shape, a parse witness, a plain canonical address, and
    exact IR equality.  The caller selects the one supported intrinsic node
    kind; this keeps the proof shared without turning a generic facet address
    into a semantic fallback.
    It authorizes accounting of the operation only; it does not invent a
    timeline row for a transition that did not occur.
    """

    if (
        evidence.disposition != "NO_APPLY_PASS"
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or evidence.full_tree_before != evidence.full_tree_after
        or evidence.write_receipt is not None
        or evidence.write_audit is not None
        or evidence.path_states
        or evidence.exact_target_state is not None
        or evidence.migration_events
        or evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or rop.op.lo is None
        or rop.op.lo.parse_witness is None
    ):
        return False
    address = rop.resolved_target_address
    if address is None or address.root is not None or address.ordinals:
        return False
    match node_kind:
        case IRNodeKind.SUBSECTION:
            if (
                len(target_path) < 2
                or target_path[-1][0] != "subsection"
                or tuple(address.path) != target_path
                or address.special is not None
            ):
                return False
            payload = rop.resolved_amend_sub_ir()
            if payload is None or payload.kind is not IRNodeKind.SUBSECTION:
                payload = rop.muutos_ir
            if payload is None or payload.kind is not IRNodeKind.SUBSECTION:
                return False
            if normalized_label_key(payload.label) != normalized_label_key(
                target_path[-1][1]
            ):
                return False
        case IRNodeKind.HEADING:
            if (
                len(target_path) < 2
                or target_path[-1] != ("heading", "")
                or tuple(address.path) != target_path[:-1]
                or address.special is not FacetKind.HEADING
                or target_path[-2][0] != "section"
                or not target_path[-2][1]
            ):
                return False
            payload = _canonical_exact_heading_payload(rop)
            if payload is None or payload.kind is not IRNodeKind.HEADING:
                return False
        case unreachable:
            assert_never(unreachable)
    landed = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        target_path,
    )
    return landed is not None and landed.kind is node_kind and landed == payload


def _exact_idempotent_subsection_noop_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Prove a typed subsection INSERT/REPLACE was already present."""

    return _exact_idempotent_facet_noop_is_proved(
        rop,
        evidence,
        target_path,
        node_kind=IRNodeKind.SUBSECTION,
    )


def _exact_idempotent_heading_noop_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Prove a typed heading INSERT/REPLACE was already present."""

    return _exact_idempotent_facet_noop_is_proved(
        rop,
        evidence,
        target_path,
        node_kind=IRNodeKind.HEADING,
    )


def _heading_insert_transition_failure_reason(
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: tuple[tuple[str, str], ...],
    canonical_payload: IRNode | None,
) -> str | None:
    """Prove a heading-facet INSERT changed only its section heading.

    The apply helper snapshots the containing section for an explicit heading
    INSERT.  A timeline row may therefore carry the whole post-write section,
    but only after the before/after section pair proves one previously absent
    heading was inserted and every other child (including NUM order) was
    conserved.
    """

    if canonical_payload is None or canonical_payload.kind is not IRNodeKind.HEADING:
        return "landed_exact_heading_insert_payload_missing"
    state = _exact_target_state(evidence, target_path)
    if (
        state is None
        or state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not IRNodeKind.SECTION
        or state.after_node.kind is not IRNodeKind.SECTION
    ):
        return "landed_exact_heading_insert_section_state_missing"
    before = state.before_node
    after = state.after_node
    before_headings = tuple(
        child for child in before.children if child.kind is IRNodeKind.HEADING
    )
    after_headings = tuple(
        (index, child)
        for index, child in enumerate(after.children)
        if child.kind is IRNodeKind.HEADING
    )
    if before_headings or len(after_headings) != 1:
        return "landed_exact_heading_insert_occupancy_mismatch"
    heading_index, landed_heading = after_headings[0]
    if landed_heading != canonical_payload:
        return "landed_exact_heading_insert_payload_mismatch"
    num_indices = tuple(
        index for index, child in enumerate(after.children)
        if child.kind is IRNodeKind.NUM
    )
    if num_indices and heading_index != num_indices[0] + 1:
        return "landed_exact_heading_insert_order_mismatch"
    without_heading = dc_replace(
        after,
        children=tuple(
            child
            for index, child in enumerate(after.children)
            if index != heading_index
        ),
    )
    if without_heading != before:
        return "landed_exact_heading_insert_sibling_delta_invalid"
    return None


def emit_granular_subsection_timeline_ops(
    state: "ReplayState",
    group_rops: list[ResolvedOp],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...] = (),
    path_hint: tuple[tuple[str, str], ...] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    member_emission_captures_out: list[FiAppliedMemberEmissionCapture] | None = None,
    *,
    scoped_commencement: "ScopedCommencementOverrides | None" = None,
) -> bool:
    """Own pure descendant groups with exact rows or a typed non-emission.

    ``True`` means this exact-descendant lane owned the group. It may have
    emitted no rows when validation failed; callers must never replace that
    failure with a composite parent snapshot.
    """
    if not group_rops:
        return False

    first = group_rops[0]
    first_group = first.resolved_group_key_view
    if first_group.unit_kind != "section":
        return False

    for rop in group_rops:
        if (
            rop.resolved_group_key_view.unit_kind != "section"
            or resolve_exact_descendant_target(rop) is None
            or rop.resolved_action_type not in {"REPLACE", "INSERT", "REPEAL"}
        ):
            return False

    group_source = _snapshot_op_source(
        group_rops,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
    )
    sec_path = _valid_target_group_path_hint(
        state,
        first_group.unit_kind,
        first_group.target_norm,
        first_group.target_chapter,
        first_group.target_part,
        path_hint,
    )
    if sec_path is None:
        sec_path = state.find_section_path(
            first_group.target_norm,
            first_group.target_chapter,
            first_group.target_part,
        )
    if (
        sec_path is None
        and first_group.target_chapter
        and path_hint
        and first.resolved_scope_confidence is not None
        and not first.resolved_scope_confidence.is_explicit
    ):
        # Apply already proved a carried chapter scope fallback and refreshed
        # the group hint to the live root-level section.  Reuse that typed hint
        # for publication; re-running the stale chapter-scoped lookup here
        # would discard an authorized write and manufacture a refusal.
        sec_path = _valid_target_group_path_hint(
            state,
            first_group.unit_kind,
            first_group.target_norm,
            None,
            first_group.target_part,
            path_hint,
        )
    if sec_path is None:
        if source_pathologies_out is not None:
            source_pathologies_out.extend(
                build_timeline_export_authority_unresolved_pathology(
                    source_statute=(
                        _timeline_source_for_rop(rop, group_source)
                    ).statute_id,
                    target_path=(),
                    op_id=rop.op.op_id,
                    reason_code="exact_section_path_unresolved",
                    source_clause=(
                        _timeline_source_for_rop(rop, group_source)
                    ).raw_text,
                )
                for rop in group_rops
            )
        return True

    tl_sec_path = tuple((k, v) for k, v in sec_path if v)
    if not tl_sec_path:
        if source_pathologies_out is not None:
            source_pathologies_out.extend(
                build_timeline_export_authority_unresolved_pathology(
                    source_statute=(
                        _timeline_source_for_rop(rop, group_source)
                    ).statute_id,
                    target_path=(),
                    op_id=rop.op.op_id,
                    reason_code="exact_section_path_empty",
                    source_clause=(
                        _timeline_source_for_rop(rop, group_source)
                    ).raw_text,
                )
                for rop in group_rops
            )
        return True

    rows: list[_LegalOperation] = []
    failures: list[_TimelineExportFailure] = []
    action_by_name = {
        "REPLACE": StructuralAction.REPLACE,
        "INSERT": StructuralAction.INSERT,
        "REPEAL": StructuralAction.REPEAL,
    }

    def _row_from_rop(
        rop: ResolvedOp,
        *,
        op_id: str,
        sequence: int,
        action: StructuralAction,
        target: LegalAddress,
        payload: IRNode | None,
        source: OperationSource,
    ) -> _LegalOperation:
        template = rop.op.lo
        if template is None:
            raise RuntimeError(
                "FI_TIMELINE_EXPORT_CANONICAL_TEMPLATE_VALIDATION_LOST"
            )
        draft = dc_replace(
            template,
            op_id=op_id,
            sequence=sequence,
            action=action,
            target=target,
            payload=payload,
            anchor=None,
            destination=None,
            source=source,
            group_id=f"finland-johto:{amendment_id}",
            witness_rule_id=template.witness_rule_id,
            execution_authorization=template.execution_authorization,
            parse_witness=template.parse_witness,
        )
        return _bind_scoped_commencement(draft, scoped_commencement)

    for rop in group_rops:
        exact_target = resolve_exact_descendant_target(rop)
        if exact_target is None:
            raise RuntimeError(
                "FI_TIMELINE_EXPORT_PLAN_PARITY: validated exact group lost its target"
            )
        descendant_kind = exact_target.kind
        subsection_label = exact_target.subsection_label
        item_label = exact_target.item_label
        subitem_label = exact_target.subitem_label
        target_path = tl_sec_path
        if descendant_kind not in {"heading", "section_intro"}:
            target_path += (("subsection", subsection_label),)
        if descendant_kind == "item":
            # FI's semantic ``item`` target is stored as an IR PARAGRAPH node.
            # Timeline addresses follow the IR node kind explicitly.
            target_path += (("paragraph", item_label),)
        elif descendant_kind == "subitem":
            # A dotted legal target is stored as paragraph + subparagraph in
            # the FI IR.  Keep both typed segments; do not reconstruct the
            # parent from the legacy combined item label.
            target_path += (
                ("paragraph", item_label),
                ("subparagraph", subitem_label),
            )
        elif descendant_kind == "intro":
            target_path += (("intro", ""),)
        elif descendant_kind == "heading":
            target_path += (("heading", ""),)
        source = _timeline_source_for_rop(rop, group_source)
        matching_evidence = tuple(
            evidence for evidence in apply_evidence if evidence.rop is rop
        )
        if descendant_kind == "section_intro":
            target_path = _section_intro_carrier_target_path(
                tl_sec_path,
                matching_evidence,
            )
        if (
            len(matching_evidence) == 1
            and matching_evidence[0].disposition == "NO_APPLY_PASS"
        ):
            exact_noop_proved = (
                _exact_idempotent_heading_noop_is_proved(
                    rop,
                    matching_evidence[0],
                    target_path,
                )
                if descendant_kind == "heading"
                else _exact_idempotent_subsection_noop_is_proved(
                    rop,
                    matching_evidence[0],
                    target_path,
                )
                if descendant_kind == "subsection"
                else False
            )
            if exact_noop_proved:
                # The canonical source payload is already present in an
                # unchanged full tree.  Account the typed no-op without
                # fabricating a duplicate timeline transition.
                continue
        evidence_reason = (
            _exact_section_intro_carrier_export_evidence_failure_reason(
                rop,
                host_path=tl_sec_path,
                target_path=target_path,
                matching_evidence=matching_evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
            if descendant_kind == "section_intro"
            else
            _exact_intro_export_evidence_failure_reason(
                rop,
                host_path=target_path[:-1],
                target_path=target_path,
                matching_evidence=matching_evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
            if descendant_kind == "intro"
            else _exact_heading_export_evidence_failure_reason(
                rop,
                host_path=target_path[:-1],
                target_path=target_path,
                matching_evidence=matching_evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
            if descendant_kind == "heading"
            else _exact_export_evidence_failure_reason(
                rop,
                target_path=target_path,
                matching_evidence=matching_evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if evidence_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op.op_id,
                    target_path=target_path,
                    source=source,
                    reason_code=evidence_reason,
                )
            )
            continue
        if (
            (
                descendant_kind not in {"heading", "section_intro"}
                and not subsection_label
            )
            or (
                descendant_kind in {"item", "subitem"}
                and not item_label
            )
            or not source.statute_id
        ):
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op.op_id,
                    target_path=target_path,
                    source=source,
                    reason_code=(
                        "exact_subsection_label_missing"
                        if (
                            descendant_kind
                            not in {"heading", "section_intro"}
                            and not subsection_label
                        )
                        else "exact_item_label_missing"
                        if descendant_kind in {"item", "subitem"}
                        and not item_label
                        else "exact_operation_source_missing"
                    ),
                )
            )
            continue
        amend_sub = rop.resolved_amend_sub_ir()
        payload = None
        if not rop.is_repeal_action:
            if descendant_kind == "subsection":
                payload = amend_sub
            elif descendant_kind == "intro":
                payload = _canonical_exact_intro_payload(rop)
            elif descendant_kind == "section_intro":
                payload = None
            elif descendant_kind == "heading":
                payload = _canonical_exact_heading_payload(rop)
            elif descendant_kind == "subitem":
                payload = _canonical_exact_subitem_payload(
                    rop,
                    target_path,
                )
            else:
                payload = _find_amend_paragraph(
                    item_label,
                    amend_sub,
                    None,
                )
            if payload is None and descendant_kind != "section_intro":
                failures.append(
                    _TimelineExportFailure(
                        op_id=rop.op.op_id,
                        target_path=target_path,
                        source=source,
                        reason_code=f"exact_{descendant_kind}_payload_missing",
                    )
                )
                continue
            if (
                descendant_kind == "subsection"
                and payload is not None
                and payload.label != subsection_label
            ):
                payload = _relabel_subsection_ir(payload, subsection_label)
        evidence = matching_evidence[0]
        receipt = evidence.write_receipt
        if receipt is None:
            raise RuntimeError(
                "FI_TIMELINE_EXPORT_PLAN_PARITY: validated evidence lost receipt"
            )
        target_state = _exact_target_state(evidence, target_path)
        if target_state is None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op.op_id,
                    target_path=target_path,
                    source=source,
                    reason_code="exact_landed_target_state_missing",
                )
            )
            continue
        if descendant_kind == "section_intro":
            payload = target_state.after_node
        ancestor_projection_state = (
            None
            if receipt.recovery_rule_ids
            == (
                SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
            )
            else _exact_ancestor_recovery_projection_state(
                evidence,
                receipt,
                target_path,
            )
        )
        is_recovery = bool(receipt.recovery_rule_ids)
        is_post_repeal_item_shift = (
            rop.resolved_post_repeal_item_shift_effect is not None
        )
        if not rop.is_repeal_action:
            source_owned_sparse_subsection_projection = (
                _source_owned_sparse_subsection_insert_is_proved(
                    rop,
                    payload,
                )
                if payload is not None
                else False
            )
            expression_payload_projection_proved = (
                _expression_payload_projection_is_proved(rop, payload)
                if payload is not None
                else False
            )
            if is_recovery:
                payload = target_state.after_node
                if payload is None:
                    failures.append(
                        _TimelineExportFailure(
                            op_id=rop.op.op_id,
                            target_path=target_path,
                            source=source,
                            reason_code="exact_recovery_post_state_absent",
                        )
                    )
                    continue
            elif payload != target_state.after_node:
                failures.append(
                    _TimelineExportFailure(
                        op_id=rop.op.op_id,
                        target_path=target_path,
                        source=source,
                        reason_code="exact_export_payload_not_landed_value",
                    )
                )
                continue
            elif (
                payload is not None
                and not source_owned_sparse_subsection_projection
                and not expression_payload_projection_proved
                and _has_unproved_semantic_projection_attrs(payload)
            ):
                failures.append(
                    _TimelineExportFailure(
                        op_id=rop.op.op_id,
                        target_path=target_path,
                        source=source,
                        reason_code="exact_semantic_projection_attrs_unproved",
                    )
                )
                continue
        elif (
            not is_post_repeal_item_shift
            and not _receipt_proves_exact_repeal_landing(
                receipt,
                target_state,
                target_path,
            )
        ):
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op.op_id,
                    target_path=target_path,
                    source=source,
                    reason_code="exact_repeal_landing_account_mismatch",
                )
            )
            continue
        exact_row = _row_from_rop(
            rop,
            op_id=(
                f"exact_recovery_ancestor_timeline_{rop.op.op_id}"
                if ancestor_projection_state is not None
                else f"exact_descendant_timeline_{rop.op.op_id}"
            ),
            sequence=evidence.apply_sequence,
            action=(
                StructuralAction.REPLACE
                if ancestor_projection_state is not None
                else StructuralAction.INSERT
                if (
                    receipt.recovery_rule_ids
                    == (
                        RecoveryKind
                        .NUMERIC_ITEM_REPLACE_AS_INSERT.value,
                    )
                )
                else action_by_name[rop.resolved_action_type]
            ),
            target=LegalAddress(
                path=(
                    ancestor_projection_state.path
                    if ancestor_projection_state is not None
                    else target_path
                )
            ),
            payload=(
                ancestor_projection_state.after_node
                if ancestor_projection_state is not None
                else payload
            ),
            source=source,
        )
        if descendant_kind == "item":
            # The granular lane owns the exact parsed paragraph directly.  A
            # coarse section witness would hide that child projection from
            # the fold/timeline authority audit and make the parent look
            # stale even though the child timeline is source-authorized.
            exact_row = dc_replace(
                exact_row,
                witness_rule_id=EXACT_ITEM_NODE_PROJECTION_RULE_ID,
            )
        elif descendant_kind == "intro":
            exact_row = dc_replace(
                exact_row,
                witness_rule_id=EXACT_INTRO_NODE_PROJECTION_RULE_ID,
            )
        elif descendant_kind == "section_intro":
            exact_row = dc_replace(
                exact_row,
                witness_rule_id=(
                    EXACT_SECTION_INTRO_CARRIER_PROJECTION_RULE_ID
                ),
            )
        elif descendant_kind == "heading":
            exact_row = dc_replace(
                exact_row,
                witness_rule_id=EXACT_HEADING_NODE_PROJECTION_RULE_ID,
            )
        if receipt.recovery_rule_ids:
            recovery_id = receipt.recovery_rule_ids[0]
            # Sparse subsection preserve captures are later joined by Core
            # member-emission transport against the apply-time normalized LO.
            # Retargeting ``witness_rule_id`` onto the recovery id breaks that
            # equality without a proved transport rule; keep the normalized
            # witness and carry the recovery id in provenance only.
            from lawvm.finland.checked_transition_history_ingress_check import (
                finland_parent_unassigned_sparse_subsection_member_emission_profile_supported,
            )
            from lawvm.finland.subsection_context_account import (
                domain_candidate_for_resolved_op,
            )

            preserve_normalized_witness = (
                domain_candidate_for_resolved_op(evidence.rop)
                and finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
                    evidence.rop
                )
            )
            normalized_lo = evidence.rop.op.lo
            exact_row = dc_replace(
                exact_row,
                witness_rule_id=(
                    normalized_lo.witness_rule_id
                    if preserve_normalized_witness and normalized_lo is not None
                    else recovery_id
                ),
                provenance_tags=tuple(
                    dict.fromkeys((*exact_row.provenance_tags, recovery_id))
                ),
                execution_authorization=None,
            )
        bound_expected_path = (
            target_path[:-1]
            if descendant_kind in {"heading", "intro"}
            else target_path
        )
        if _timeline_bound_target_matches(
            rop,
            bound_path=receipt.bound_target_path,
            expected_path=bound_expected_path,
        ) and receipt.bound_target_path != bound_expected_path:
            exact_row = dc_replace(
                exact_row,
                provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *exact_row.provenance_tags,
                            FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                        )
                    )
                ),
            )
        if receipt.recovery_rule_ids == (
            RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value,
        ):
            parent_identity = project_operation_identity(exact_row)
            if not parent_identity.effect_id:
                raise RuntimeError(
                    "FI_SUFFIX_MIGRATION_PARENT_EFFECT_ID_UNRESOLVED"
                )
            occurrence_derivation = OperationOccurrenceDerivation(
                rule_id=(
                    FI_SUFFIX_MIGRATION_PARENT_EFFECT_DERIVATION_RULE_ID
                ),
                parent_effect_id=parent_identity.effect_id,
                parent_action=exact_row.action,
                parent_target=exact_row.target,
            )
            # Renumber sources must be observed before the same-wave INSERT
            # enters the target slot; otherwise the first migration would
            # capture the newly inserted item instead of the prior occupant.
            for migration_index, event in enumerate(evidence.migration_events):
                rows.append(
                    dc_replace(
                        exact_row,
                        op_id=(
                            f"exact_item_suffix_migration_"
                            f"{rop.op_id or ''}_{migration_index}"
                        ),
                        action=StructuralAction.RENUMBER,
                        target=LegalAddress(
                            path=_normalize_receipt_path_for_comparison(
                                tuple(event.from_address.path)
                            )
                        ),
                        payload=None,
                        anchor=None,
                        destination=LegalAddress(
                            path=_normalize_receipt_path_for_comparison(
                                tuple(event.to_address.path)
                            )
                        ),
                        move_destination=None,
                        text_patch=None,
                        witness_rule_id=(
                            RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value
                        ),
                        parse_witness=exact_row.parse_witness,
                        provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *exact_row.provenance_tags,
                                    RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value,
                                )
                            )
                        ),
                        execution_authorization=None,
                        producer_occurrence_derivation=(
                            occurrence_derivation
                        ),
                    )
                )
        rows.append(exact_row)
        if member_emission_captures_out is not None:
            from lawvm.finland.checked_transition_history_ingress_check import (
                finland_parent_original_intro_facet_member_emission_profile_supported,
                finland_parent_original_item_paragraph_member_emission_profile_supported,
                finland_parent_original_section_repeal_member_emission_profile_supported,
                finland_parent_original_subsection_member_emission_profile_supported,
                finland_parent_uncovered_section_replace_member_emission_profile_supported,
                finland_parent_unassigned_sparse_subsection_member_emission_profile_supported,
            )
            from lawvm.finland.subsection_context_account import (
                domain_candidate_for_resolved_op,
            )

            if (
                finland_parent_original_intro_facet_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_original_intro_facet_member_emission_profile_supported(
                    evidence.rop
                )
            ):
                facet_state = next(
                    (
                        state
                        for state in evidence.path_states
                        if state.path == target_path
                    ),
                    None,
                )
                operation = evidence.rop.op.lo
                if facet_state is not None and operation is not None:
                    capture = _member_emission_capture(
                        evidence,
                        exact_row,
                        target_path=facet_state.path,
                        canonical_payload=payload,
                        path_state=facet_state,
                        carried_heading_projection=None,
                    )
                    if capture is not None:
                        member_emission_captures_out.append(capture)
            elif (
                finland_parent_original_subsection_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_original_subsection_member_emission_profile_supported(
                    evidence.rop
                )
            ):
                exact_state = evidence.exact_target_state
                operation = evidence.rop.op.lo
                if exact_state is not None and operation is not None:
                    capture = _member_emission_capture(
                        evidence,
                        exact_row,
                        target_path=target_path,
                        canonical_payload=payload,
                        path_state=exact_state,
                        carried_heading_projection=None,
                    )
                    if capture is not None:
                        member_emission_captures_out.append(capture)
            elif (
                finland_parent_original_item_paragraph_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_original_item_paragraph_member_emission_profile_supported(
                    evidence.rop
                )
            ):
                exact_state = evidence.exact_target_state
                operation = evidence.rop.op.lo
                if exact_state is not None and operation is not None:
                    capture = _member_emission_capture(
                        evidence,
                        exact_row,
                        target_path=target_path,
                        canonical_payload=(
                            None
                            if evidence.rop.resolved_action_type == "REPEAL"
                            else payload
                        ),
                        path_state=exact_state,
                        carried_heading_projection=None,
                    )
                    if capture is not None:
                        member_emission_captures_out.append(capture)
            elif (
                finland_parent_original_section_repeal_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_original_section_repeal_member_emission_profile_supported(
                    evidence.rop
                )
            ):
                exact_state = evidence.exact_target_state
                operation = evidence.rop.op.lo
                if exact_state is not None and operation is not None:
                    capture = _member_emission_capture(
                        evidence,
                        exact_row,
                        target_path=target_path,
                        canonical_payload=None,
                        path_state=exact_state,
                        carried_heading_projection=None,
                    )
                    if capture is not None:
                        member_emission_captures_out.append(capture)
            elif (
                finland_parent_uncovered_section_replace_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_uncovered_section_replace_member_emission_profile_supported(
                    evidence.rop
                )
            ):
                exact_state = evidence.exact_target_state
                operation = evidence.rop.op.lo
                if exact_state is not None and operation is not None:
                    capture = _member_emission_capture(
                        evidence,
                        exact_row,
                        target_path=target_path,
                        canonical_payload=payload,
                        path_state=exact_state,
                        carried_heading_projection=None,
                    )
                    if capture is not None:
                        member_emission_captures_out.append(capture)
            elif domain_candidate_for_resolved_op(evidence.rop):
                sparse_profile = (
                    finland_parent_unassigned_sparse_subsection_member_emission_profile_supported
                )
                capture_reason = "sparse_member_emission_profile_unsupported"
                capture = None
                if sparse_profile(evidence.source_rop) and sparse_profile(evidence.rop):
                    capture_reason = "sparse_member_emission_projection_unproved"
                    exact_state = evidence.exact_target_state
                    projection = (
                        _unassigned_sparse_preserve_projection_is_proved(
                            evidence.rop,
                            evidence,
                            target_path=target_path,
                            path_state=exact_state,
                        )
                        if exact_state is not None
                        else None
                    )
                    operation = evidence.rop.op.lo
                    if (
                        projection is not None
                        and exact_state is not None
                        and operation is not None
                    ):
                        capture_reason = "sparse_member_emission_occurrence_unavailable"
                        capture = _member_emission_capture(
                            evidence,
                            exact_row,
                            target_path=target_path,
                            canonical_payload=operation.payload,
                            path_state=exact_state,
                            carried_heading_projection=None,
                            unassigned_sparse_projection=projection,
                        )
                if capture is not None:
                    member_emission_captures_out.append(capture)
                elif source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_timeline_export_authority_unresolved_pathology(
                            source_statute=source.statute_id,
                            target_path=target_path,
                            op_id=rop.op_id,
                            reason_code=capture_reason,
                            source_clause=source.raw_text,
                        )
                    )
        if is_post_repeal_item_shift:
            effect = rop.resolved_post_repeal_item_shift_effect
            if effect is None:
                raise RuntimeError(
                    "FI_EXACT_ITEM_SHIFT_PROJECTION_VALIDATION_LOST"
                )
            for migration_index, event in enumerate(
                evidence.migration_events,
            ):
                rows.append(
                    dc_replace(
                        exact_row,
                        op_id=(
                            f"exact_item_migration_"
                            f"{rop.op_id or ''}_{migration_index}"
                        ),
                        action=StructuralAction.RENUMBER,
                        target=LegalAddress(
                            path=_normalize_receipt_path_for_comparison(
                                tuple(event.from_address.path)
                            )
                        ),
                        payload=None,
                        anchor=None,
                        destination=LegalAddress(
                            path=_normalize_receipt_path_for_comparison(
                                tuple(event.to_address.path)
                            )
                        ),
                        move_destination=None,
                        text_patch=None,
                        witness_rule_id=effect.rule_id,
                        parse_witness=effect.parse_witness,
                        provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *exact_row.provenance_tags,
                                    effect.rule_id,
                                )
                            )
                        ),
                        execution_authorization=None,
                    )
                )

    if failures:
        if source_pathologies_out is not None:
            source_pathologies_out.extend(
                build_timeline_export_authority_unresolved_pathology(
                    source_statute=failure.source.statute_id,
                    target_path=failure.target_path,
                    op_id=failure.op_id,
                    reason_code=failure.reason_code,
                    source_clause=failure.source.raw_text,
                )
                for failure in failures
            )
    lo_ops_out.extend(rows)
    return True


def _placeholder_shadow_recovery_failure_reason(
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...],
) -> str | None:
    """Independently prove an unscoped target has one substantive owner."""

    if (
        len(resolved_path) != 1
        or resolved_path[0][0] != "section"
        or len(target_path) < 2
        or target_path[-1][0] != "section"
        or normalized_label_key(resolved_path[0][1])
        != normalized_label_key(target_path[-1][1])
    ):
        return "placeholder_shadow_target_shape_invalid"
    before = evidence.full_tree_before
    if before is None:
        return "placeholder_shadow_full_tree_before_missing"
    full_tree_reason = _full_tree_evidence_account_failure_reason(evidence)
    if full_tree_reason is not None:
        return f"placeholder_shadow_{full_tree_reason}"
    index = build_provision_label_index(before)
    candidates = tuple(
        _normalize_receipt_path_for_comparison(tuple(path))
        for path in (index[("section", normalized_label_key(resolved_path[0][1]))] if ("section", normalized_label_key(resolved_path[0][1])) in index else ())
    )
    if len(candidates) < 2 or target_path not in candidates:
        return "placeholder_shadow_candidate_account_invalid"
    substantive_paths: list[tuple[tuple[str, str], ...]] = []
    for path in candidates:
        node = _resolve_canonical_receipt_path(before, path)
        if node is None or node.kind is not IRNodeKind.SECTION:
            return "placeholder_shadow_candidate_account_invalid"
        if node.attrs.get("lawvm_repeal_placeholder") != "1":
            substantive_paths.append(path)
    if substantive_paths != [target_path]:
        return "placeholder_shadow_substantive_owner_not_unique"
    return None


def _exact_subparagraph_recovery_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_ExactSubparagraphRecoveryProjection | None, str | None]:
    """Prove one exact child row for a sparse FI recovery.

    ``sparse_alakohta_replace_merge`` and ``compound_item_insert_append`` are
    intentionally not accepted by the generic landed-recovery lane: their
    physical write may be a paragraph replacement even though the legal target
    is one subparagraph.  This helper keeps the legal operation at the named
    child address and requires all of the evidence the generic lane would
    otherwise use (receipt identity, audit account, source binding, and a full
    before/after tree witness).  It never derives payload from rendered text.
    """

    receipt = evidence.write_receipt
    audit = evidence.write_audit
    recovery_rule_ids = () if receipt is None else receipt.recovery_rule_ids
    if not recovery_rule_ids or not any(
        rule_id in _EXACT_SUBPARAGRAPH_RECOVERY_RULES
        for rule_id in recovery_rule_ids
    ):
        return None, None
    address = rop.resolved_target_address
    template = rop.op.lo
    target_subitem = str(rop.resolved_target_subitem_label or "").strip()
    if (
        receipt is None
        or audit is None
        or len(recovery_rule_ids) != 1
        or recovery_rule_ids[0] not in _EXACT_SUBPARAGRAPH_RECOVERY_RULES
        or address is None
        or not address.path
        or not target_subitem
        or template is None
        or template.parse_witness is None
    ):
        return None, "exact_subparagraph_recovery_shape_invalid"
    recovery_rule_id = recovery_rule_ids[0]
    target_path = _qualify_descendant_path_with_group(
        _normalize_receipt_path_for_comparison(tuple(address.path)),
        path_hint,
    )
    if (
        not target_path
        or target_path[-1][0] != "subparagraph"
        or len(target_path) < 2
        or target_path[-2][0] != "paragraph"
        or not _scoped_path_matches(
            target_path,
            target_path,
            path_hint=path_hint,
        )
    ):
        return None, "exact_subparagraph_recovery_target_shape_invalid"
    target_item = target_path[-2][1]
    if evidence.disposition != "APPLIED":
        return None, "exact_subparagraph_recovery_apply_not_applied"
    if receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
        return None, "exact_subparagraph_recovery_write_identity_mismatch"
    if receipt.action != str(rop.resolved_action_type).lower():
        return None, "exact_subparagraph_recovery_receipt_action_mismatch"
    if receipt.bound_target_path is None:
        return None, "exact_subparagraph_recovery_bound_target_missing"
    bound_target_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.bound_target_path)
    )
    if not _scoped_path_matches(
        target_path,
        bound_target_path,
        path_hint=path_hint,
    ):
        return None, "exact_subparagraph_recovery_bound_target_mismatch"
    if receipt.landed_primary_path is None:
        return None, "exact_subparagraph_recovery_landed_target_missing"
    landed_path = receipt.landed_primary_path
    if not (
        landed_path == target_path
        or (
            len(landed_path) == len(target_path) + 1
            and landed_path[: len(target_path)] == target_path
        )
        or (
            len(landed_path) == len(target_path) - 1
            and target_path[:-1] == landed_path
        )
    ):
        return None, "exact_subparagraph_recovery_landed_target_mismatch"
    if receipt.migration_rule_ids or receipt.fallback_rule_ids:
        return None, "exact_subparagraph_recovery_unowned_migration_or_fallback"
    if audit.audit_status not in {"clean", "qualified"}:
        return None, "exact_subparagraph_recovery_audit_not_authorized"
    if audit.undeclared_paths or audit.unobserved_declared_paths:
        return None, "exact_subparagraph_recovery_audit_account_mismatch"
    if evidence.boundary_account.disposition is not FiMutationBoundaryDisposition.CLEAR:
        return None, "exact_subparagraph_recovery_mutation_boundary_violation"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return None, f"exact_subparagraph_recovery_{binding_reason}"
    if (
        set(receipt.pre_hashes)
        != {receipt_address_string(path) for path in receipt.declared_footprint()}
        or set(receipt.post_hashes)
        != {receipt_address_string(path) for path in receipt.declared_footprint()}
    ):
        return None, "exact_subparagraph_recovery_hash_account_shape_invalid"
    if evidence.full_tree_before is not None and evidence.full_tree_after is not None:
        for declared_path in receipt.declared_footprint():
            before_declared = _resolve_canonical_receipt_path(
                evidence.full_tree_before,
                declared_path,
            )
            after_declared = _resolve_canonical_receipt_path(
                evidence.full_tree_after,
                declared_path,
            )
            key = receipt_address_string(declared_path)
            if (
                before_declared is None
                or after_declared is None
                or receipt.pre_hashes[key]
                != structural_subtree_hash(before_declared)
                or receipt.post_hashes[key]
                != structural_subtree_hash(after_declared)
            ):
                return None, "exact_subparagraph_recovery_hash_account_mismatch"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset({recovery_rule_id}),
    )
    if audit_reason is not None:
        return None, f"exact_subparagraph_recovery_{audit_reason}"

    amend_sub = rop.resolved_amend_sub_ir()
    paragraph = _find_amend_paragraph(target_item, amend_sub, rop.muutos_ir)
    if paragraph is None:
        return None, "exact_subparagraph_recovery_source_paragraph_missing"
    payload_matches = tuple(
        child
        for child in paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
        and normalized_label_key(child.label) == normalized_label_key(target_subitem)
    )
    if len(payload_matches) == 1:
        payload = payload_matches[0]
    else:
        # One known FI parser shape stores an alakohta as a labelled PARAGRAPH
        # carrier when the amendment names multiple alakohtas in one sparse
        # clause.  It is still a typed source node, and the full-tree witness
        # below authorizes this kind-only coordinate normalization.
        direct_sources = (
            tuple(amend_sub.children)
            if amend_sub is not None
            else ()
        ) + (
            tuple(rop.muutos_ir.children)
            if rop.muutos_ir is not None
            else ()
        )
        direct_matches = tuple(
            child
            for child in direct_sources
            if child.kind is IRNodeKind.PARAGRAPH
            and normalized_label_key(child.label)
            == normalized_label_key(target_subitem)
        )
        if len(direct_matches) != 1:
            return None, "exact_subparagraph_recovery_source_child_ambiguous"
        direct = direct_matches[0]
        payload = dc_replace(
            direct,
            kind=IRNodeKind.SUBPARAGRAPH,
            label=target_subitem,
        )
    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    if before_tree is None or after_tree is None:
        return None, "exact_subparagraph_recovery_full_tree_witness_missing"
    before_node = _resolve_canonical_receipt_path(before_tree, target_path)
    after_node = _resolve_canonical_receipt_path(after_tree, target_path)
    action = {
        "REPLACE": StructuralAction.REPLACE,
        "INSERT": StructuralAction.INSERT,
    }.get(str(rop.resolved_action_type))
    if action is None:
        return None, "exact_subparagraph_recovery_action_unsupported"
    if action is StructuralAction.INSERT:
        if before_node is not None or after_node != payload:
            return None, "exact_subparagraph_recovery_insert_transition_mismatch"
    elif before_node is None or after_node != payload:
        return None, "exact_subparagraph_recovery_replace_transition_mismatch"
    return (
        _ExactSubparagraphRecoveryProjection(
            target_path=target_path,
            payload=payload,
            action=action,
            recovery_rule_id=recovery_rule_id,
        ),
        None,
    )


def _exact_item_johd_recovery_projections(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[tuple[_ExactSubparagraphRecoveryProjection, ...], str | None]:
    """Project the direct children carried by an item-intro recovery.

    FI's item-intro apply helper can receive a source paragraph snapshot that
    contains both the replacement intro and newly authored alakohtas.  The
    physical write is the containing paragraph, but a paragraph snapshot is
    not safe timeline authority: preserved siblings would be overwritten by a
    PIT overlay.  This proof therefore reconstructs the helper's named merge
    from the typed before/after trees and emits one exact child row per changed
    intro/subparagraph.  The later explicit child operations in a compound
    amendment are then correctly accounted as no-write passes when their
    payload is already present.
    """

    recovery_rule = RecoveryKind.ITEM_JOHD_CLAIMED_SUBPARAGRAPH_MERGE.value
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    address = rop.resolved_target_address
    template = rop.op.lo
    if receipt is None or receipt.recovery_rule_ids != (recovery_rule,):
        return (), None
    if (
        audit is None
        or address is None
        or address.special is not FacetKind.INTRO
        or rop.resolved_target_subitem_label is not None
        or template is None
        or template.parse_witness is None
    ):
        return (), "exact_item_johd_recovery_shape_invalid"
    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    if not target_path or target_path[-1][0] != "paragraph":
        return (), "exact_item_johd_recovery_target_shape_invalid"
    if evidence.disposition != "APPLIED":
        return (), "exact_item_johd_recovery_apply_not_applied"
    if receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
        return (), "exact_item_johd_recovery_write_identity_mismatch"
    if receipt.action != "replace" or receipt.bound_target_path != target_path:
        return (), "exact_item_johd_recovery_receipt_target_mismatch"
    if receipt.landed_primary_path != target_path:
        return (), "exact_item_johd_recovery_landed_target_mismatch"
    if (
        receipt.declared_footprint() != (target_path,)
        or receipt.replaced_paths != (target_path,)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
    ):
        return (), "exact_item_johd_recovery_receipt_shape_invalid"
    if audit.audit_status not in {"clean", "qualified"}:
        return (), "exact_item_johd_recovery_audit_not_authorized"
    if audit.undeclared_paths or audit.unobserved_declared_paths:
        return (), "exact_item_johd_recovery_audit_account_mismatch"
    if evidence.boundary_account.disposition is not FiMutationBoundaryDisposition.CLEAR:
        return (), "exact_item_johd_recovery_mutation_boundary_violation"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_target_special=FacetKind.INTRO,
    )
    if binding_reason is not None:
        return (), f"exact_item_johd_recovery_{binding_reason}"
    if (
        set(receipt.pre_hashes)
        != {receipt_address_string(path) for path in receipt.declared_footprint()}
        or set(receipt.post_hashes)
        != {receipt_address_string(path) for path in receipt.declared_footprint()}
    ):
        return (), "exact_item_johd_recovery_hash_account_shape_invalid"
    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    if before_tree is None or after_tree is None:
        return (), "exact_item_johd_recovery_full_tree_witness_missing"
    before_parent = _resolve_canonical_receipt_path(before_tree, target_path)
    after_parent = _resolve_canonical_receipt_path(after_tree, target_path)
    if before_parent is None or after_parent is None:
        return (), "exact_item_johd_recovery_parent_state_missing"
    if before_parent.kind is not IRNodeKind.PARAGRAPH or after_parent.kind is not IRNodeKind.PARAGRAPH:
        return (), "exact_item_johd_recovery_parent_kind_invalid"

    source_parent = _find_amend_paragraph(
        target_path[-1][1],
        rop.resolved_amend_sub_ir(),
        rop.muutos_ir,
    )
    if source_parent is None:
        return (), "exact_item_johd_recovery_source_parent_missing"
    source_children: dict[tuple[str, str], IRNode] = {}
    for child in source_parent.children:
        if child.kind is IRNodeKind.SUBPARAGRAPH and child.label:
            source_children[(child.kind.value, normalized_label_key(child.label))] = child
        elif child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT} and child.label is None:
            intro = (
                child
                if child.kind is IRNodeKind.INTRO
                else dc_replace(child, kind=IRNodeKind.INTRO)
            )
            source_children[(IRNodeKind.INTRO.value, "")] = intro
    before_children = {
        (child.kind.value, normalized_label_key(child.label or "")): child
        for child in before_parent.children
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT, IRNodeKind.SUBPARAGRAPH}
    }
    changed_keys = tuple(
        (child.kind.value, normalized_label_key(child.label or ""))
        for child in after_parent.children
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT, IRNodeKind.SUBPARAGRAPH}
        and before_children.get((child.kind.value, normalized_label_key(child.label or ""))) != child
    )
    if not changed_keys:
        return (), "exact_item_johd_recovery_changed_child_account_empty"
    expected_children = list(before_parent.children)
    for key, payload in source_children.items():
        matching_index = next(
            (
                index
                for index, child in enumerate(expected_children)
                if child.kind.value == key[0]
                and normalized_label_key(child.label or "") == key[1]
            ),
            None,
        )
        if matching_index is None:
            expected_children.append(payload)
        else:
            expected_children[matching_index] = payload
    expected_parent = dc_replace(before_parent, children=tuple(expected_children))
    if after_parent != expected_parent:
        return (), "exact_item_johd_recovery_full_tree_transition_mismatch"

    projections: list[_ExactSubparagraphRecoveryProjection] = []
    for child in after_parent.children:
        if child.kind not in {IRNodeKind.INTRO, IRNodeKind.CONTENT, IRNodeKind.SUBPARAGRAPH}:
            continue
        key = (child.kind.value, normalized_label_key(child.label or ""))
        if key not in changed_keys:
            continue
        payload = source_children.get(key)
        if payload is None or payload != child:
            return (), "exact_item_johd_recovery_source_child_mismatch"
        child_path = target_path + ((child.kind.value, child.label or ""),)
        projections.append(
            _ExactSubparagraphRecoveryProjection(
                target_path=child_path,
                payload=payload,
                action=(
                    StructuralAction.INSERT
                    if key not in before_children
                    else StructuralAction.REPLACE
                ),
                recovery_rule_id=recovery_rule,
            )
        )
    if not projections:
        return (), "exact_item_johd_recovery_projection_account_empty"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset({recovery_rule}),
    )
    if audit_reason is not None:
        return (), f"exact_item_johd_recovery_{audit_reason}"
    return tuple(projections), None


def _exact_sparse_parent_child_recovery_projections(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[tuple[_ExactSubparagraphRecoveryProjection, ...], str | None]:
    """Project every explicitly changed child of a sparse parent replacement.

    A sparse ``kohta`` replacement names several alakohtas while the physical
    helper rewrites their containing paragraph.  The paragraph snapshot is not
    safe timeline authority because it may omit preserved siblings.  This lane
    instead emits one child row per receipt-owned direct child and proves that
    every omitted sibling is unchanged in the full-tree transition.
    """

    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if (
        receipt is None
        or len(receipt.recovery_rule_ids) != 1
        or receipt.recovery_rule_ids[0]
        != RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE.value
    ):
        return (), None
    address = rop.resolved_target_address
    template = rop.op.lo
    if (
        audit is None
        or address is None
        or not address.path
        or template is None
        or template.parse_witness is None
    ):
        return (), "exact_sparse_parent_recovery_shape_invalid"
    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    if (
        not target_path
        or target_path[-1][0] != "paragraph"
        or rop.resolved_target_subitem_label is not None
    ):
        return (), None
    if evidence.disposition != "APPLIED":
        return (), "exact_sparse_parent_recovery_apply_not_applied"
    if receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
        return (), "exact_sparse_parent_recovery_write_identity_mismatch"
    if receipt.action != "replace" or receipt.bound_target_path != target_path:
        return (), "exact_sparse_parent_recovery_receipt_target_mismatch"
    landed_path = receipt.landed_primary_path
    if (
        landed_path is None
        or len(landed_path) < len(target_path)
        or landed_path[: len(target_path)] != target_path
    ):
        return (), "exact_sparse_parent_recovery_landed_target_mismatch"
    if receipt.migration_rule_ids or receipt.fallback_rule_ids:
        return (), "exact_sparse_parent_recovery_unowned_migration_or_fallback"
    if audit.audit_status not in {"clean", "qualified"}:
        return (), "exact_sparse_parent_recovery_audit_not_authorized"
    if audit.undeclared_paths or audit.unobserved_declared_paths:
        return (), "exact_sparse_parent_recovery_audit_account_mismatch"
    if evidence.boundary_account.disposition is not FiMutationBoundaryDisposition.CLEAR:
        return (), "exact_sparse_parent_recovery_mutation_boundary_violation"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return (), f"exact_sparse_parent_recovery_{binding_reason}"
    if evidence.full_tree_before is None or evidence.full_tree_after is None:
        return (), "exact_sparse_parent_recovery_full_tree_witness_missing"

    parent_before = _resolve_canonical_receipt_path(
        evidence.full_tree_before,
        target_path,
    )
    parent_after = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        target_path,
    )
    if parent_before is None or parent_after is None:
        return (), "exact_sparse_parent_recovery_parent_state_missing"
    if (
        parent_before.kind is not IRNodeKind.PARAGRAPH
        or parent_after.kind is not IRNodeKind.PARAGRAPH
    ):
        return (), "exact_sparse_parent_recovery_parent_kind_invalid"

    # The merge helper replaces the containing paragraph as one physical
    # write.  A receipt path equal to that parent is therefore expected; any
    # descendant path remains a useful witness but must stay inside it.
    receipt_child_keys: set[tuple[str, str]] = set()
    for raw_path in receipt.replaced_paths:
        path = _normalize_receipt_path_for_comparison(tuple(raw_path))
        if path == target_path:
            continue
        if len(path) <= len(target_path) or path[: len(target_path)] != target_path:
            return (), "exact_sparse_parent_recovery_changed_path_outside_parent"
        receipt_child_keys.add((path[len(target_path)][0], path[len(target_path)][1]))

    semantic_kinds = {
        IRNodeKind.INTRO,
        IRNodeKind.CONTENT,
        IRNodeKind.SUBPARAGRAPH,
    }
    before_children = {
        (child.kind.value, normalized_label_key(child.label or "")): child
        for child in parent_before.children
        if child.kind in semantic_kinds
    }
    after_children = {
        (child.kind.value, normalized_label_key(child.label or "")): child
        for child in parent_after.children
        if child.kind in semantic_kinds
    }
    before_keys = [
        (child.kind.value, normalized_label_key(child.label or ""))
        for child in parent_before.children
        if child.kind in semantic_kinds
    ]
    after_keys = [
        (child.kind.value, normalized_label_key(child.label or ""))
        for child in parent_after.children
        if child.kind in semantic_kinds
    ]
    if len(set(before_keys)) != len(before_keys) or len(set(after_keys)) != len(after_keys):
        return (), "exact_sparse_parent_recovery_duplicate_child_key"
    changed_steps = {
        key
        for key in before_children.keys() | after_children.keys()
        if before_children.get(key) != after_children.get(key)
    }
    if not changed_steps:
        return (), "exact_sparse_parent_recovery_changed_child_account_empty"
    if receipt_child_keys and not receipt_child_keys <= changed_steps:
        return (), "exact_sparse_parent_recovery_receipt_child_not_changed"

    # No wrapper metadata is an implicit recovery permission: NUM/OMISSION,
    # parent attributes, and parent text must remain unchanged.
    if (
        dc_replace(parent_before, children=())
        != dc_replace(parent_after, children=())
        or tuple(
            child
            for child in parent_before.children
            if child.kind in {IRNodeKind.NUM, IRNodeKind.OMISSION}
        )
        != tuple(
            child
            for child in parent_after.children
            if child.kind in {IRNodeKind.NUM, IRNodeKind.OMISSION}
        )
    ):
        return (), "exact_sparse_parent_recovery_parent_metadata_changed"

    amend_sub = rop.resolved_amend_sub_ir()
    source_parent = _find_amend_paragraph(
        target_path[-1][1],
        amend_sub,
        rop.muutos_ir,
    )
    if source_parent is None:
        return (), "exact_sparse_parent_recovery_source_parent_missing"
    source_children = tuple(source_parent.children)
    source_by_key = {
        (child.kind.value, normalized_label_key(child.label or "")): child
        for child in source_children
        if child.kind is IRNodeKind.SUBPARAGRAPH and child.label
    }
    source_inline = tuple(
        child
        for child in source_children
        if child.kind in {IRNodeKind.CONTENT, IRNodeKind.INTRO}
        and child.label is None
        and child.text
    )
    if len(source_inline) > 1:
        return (), "exact_sparse_parent_recovery_source_inline_ambiguous"
    projections: list[_ExactSubparagraphRecoveryProjection] = []
    for kind, label in sorted(changed_steps):
        source_child = source_by_key.get((kind, label))
        child_path = target_path + ((kind, label),)
        if kind == "intro":
            if source_inline == ():
                return (), "exact_sparse_parent_recovery_source_intro_missing"
            source_child = source_inline[0]
            after_child = _resolve_canonical_receipt_path(
                evidence.full_tree_after,
                child_path,
            )
            if after_child is not None and source_child.kind is not after_child.kind:
                source_child = dc_replace(source_child, kind=after_child.kind)
        if source_child is None:
            return (), "exact_sparse_parent_recovery_source_child_missing"
        before_child = _resolve_canonical_receipt_path(
            evidence.full_tree_before,
            child_path,
        )
        after_child = _resolve_canonical_receipt_path(
            evidence.full_tree_after,
            child_path,
        )
        if after_child is None or after_child != source_child:
            return (), "exact_sparse_parent_recovery_child_transition_mismatch"
        projections.append(
            _ExactSubparagraphRecoveryProjection(
                target_path=child_path,
                payload=source_child,
                action=(
                    StructuralAction.INSERT
                    if before_child is None
                    else StructuralAction.REPLACE
                ),
                recovery_rule_id=receipt.recovery_rule_ids[0],
            )
        )

    changed_labels = set(changed_steps)
    for key, before_child in before_children.items():
        if key in changed_labels:
            continue
        if after_children.get(key) != before_child:
            return (), "exact_sparse_parent_recovery_unclaimed_sibling_delta"
    return tuple(projections), None


def _section_insert_chapter_merge_absorb_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SectionInsertChapterMergeAbsorbProof | None, str | None]:
    """Prove one complete section INSERT hidden by a chapter merge write.

    The apply helper deliberately rewrites the containing chapter when a
    section INSERT is absorbed into an existing chapter.  The covering
    chapter receipt is not itself timeline authority for the section target.
    This proof admits the child row only when the typed complete payload is
    the sole child insertion and every other chapter child is byte-identical.
    """

    target_address = rop.resolved_target_address
    template = rop.op.lo
    payload = _complete_whole_section_payload(rop)
    target_path = (
        _normalize_receipt_path_for_comparison(tuple(target_address.path))
        if target_address is not None and target_address.path
        else ()
    )
    landed_path = (
        _normalize_receipt_path_for_comparison(
            tuple(receipt.landed_primary_path)
        )
        if receipt.landed_primary_path is not None
        else ()
    )
    candidate = (
        rop.resolved_action_type == "INSERT"
        and rop.targets_whole_unit("section")
        and target_address is not None
        and target_address.special is None
        and target_address.root is None
        and not target_address.ordinals
        and len(target_path) >= 2
        and target_path[-1][0] == "section"
        and target_path[-2][0] == "chapter"
        and payload is not None
        and template is not None
        and template.action is StructuralAction.INSERT
        and template.parse_witness is not None
        and receipt.recovery_rule_ids
        == (RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value,)
        and len(landed_path) == len(target_path) - 1
        and target_path[: len(landed_path)] == landed_path
        and landed_path[-1][0] == "chapter"
    )
    if not candidate:
        return None, None

    witness = rop.payload_completeness
    if (
        witness is None
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or payload.kind is not IRNodeKind.SECTION
        or normalized_label_key(payload.label)
        != normalized_label_key(target_path[-1][1])
        or rop.muutos_ir != payload
    ):
        return None, "section_insert_chapter_merge_absorb_payload_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.INSERT,
    )
    if binding_reason is not None:
        return None, f"section_insert_chapter_merge_absorb_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or _mutation_boundary_failure_reason(evidence) is not None
    ):
        return None, "section_insert_chapter_merge_absorb_apply_evidence_missing"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or receipt.bound_target_path != target_path
        or receipt.landed_primary_path != landed_path
        or receipt.declared_footprint() != (landed_path,)
        or receipt.created_paths
        or receipt.replaced_paths != (landed_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.divergence_kind is not DivergenceKind.PREFIX_OF_LANDED
    ):
        return None, "section_insert_chapter_merge_absorb_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(receipt, evidence)
    if state_reason is not None:
        return None, f"section_insert_chapter_merge_absorb_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
    )
    if audit_reason is not None:
        return None, f"section_insert_chapter_merge_absorb_{audit_reason}"
    if audit.audit_status not in {"clean", "qualified"}:
        return None, "section_insert_chapter_merge_absorb_audit_not_authorized"
    if len(evidence.path_states) != 1:
        return None, "section_insert_chapter_merge_absorb_state_invalid"
    state = evidence.path_states[0]
    if (
        state.path != landed_path
        or state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not IRNodeKind.CHAPTER
        or state.after_node.kind is not IRNodeKind.CHAPTER
        or normalized_label_key(state.before_node.label)
        != normalized_label_key(landed_path[-1][1])
        or normalized_label_key(state.after_node.label)
        != normalized_label_key(landed_path[-1][1])
    ):
        return None, "section_insert_chapter_merge_absorb_state_invalid"
    before_children = state.before_node.children
    after_children = state.after_node.children
    before_target = _resolve_canonical_receipt_path(
        evidence.full_tree_before,
        target_path,
    )
    after_target = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        target_path,
    )
    if before_target is not None or after_target != payload:
        return None, "section_insert_chapter_merge_absorb_target_transition_invalid"
    target_matches = tuple(
        child
        for child in after_children
        if child.kind is IRNodeKind.SECTION
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    if len(target_matches) != 1 or target_matches[0] != payload:
        return None, "section_insert_chapter_merge_absorb_target_transition_invalid"
    before_non_sections = tuple(
        child for child in before_children if child.kind is not IRNodeKind.SECTION
    )
    after_non_sections = tuple(
        child for child in after_children if child.kind is not IRNodeKind.SECTION
    )
    before_sections = {
        normalized_label_key(child.label): child
        for child in before_children
        if child.kind is IRNodeKind.SECTION and child.label
    }
    after_sections = {
        normalized_label_key(child.label): child
        for child in after_children
        if child.kind is IRNodeKind.SECTION and child.label
    }
    after_sections_without_target = {
        label: child
        for label, child in after_sections.items()
        if label != normalized_label_key(target_path[-1][1])
    }
    if (
        after_non_sections != before_non_sections
        or len(before_sections)
        != sum(
            child.kind is IRNodeKind.SECTION and bool(child.label)
            for child in before_children
        )
        or len(after_sections)
        != sum(
            child.kind is IRNodeKind.SECTION and bool(child.label)
            for child in after_children
        )
        or after_sections_without_target != before_sections
    ):
        return None, "section_insert_chapter_merge_absorb_sibling_delta_invalid"
    return (
        _SectionInsertChapterMergeAbsorbProof(
            target_path=target_path,
            payload=payload,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _section_move_insert_destination_rebind_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[
    _SectionMoveInsertDestinationRebindProof | None,
    str | None,
]:
    """Prove a complete section INSERT represented by one typed section move.

    The FI apply helper can move a uniquely located section into the cited
    chapter when the source tree and the amendment tree use different wrapper
    layouts.  That write necessarily has a root/ancestor receipt footprint,
    but the source operation still owns a section INSERT at the migration
    destination.  Consume the apply-owned migration and full-tree witness here;
    never infer the destination from rendered text or the oracle.
    """

    address = rop.resolved_target_address
    template = rop.op.lo
    payload = _complete_whole_section_payload(rop)
    target_path = (
        _normalize_receipt_path_for_comparison(tuple(address.path))
        if address is not None and address.path
        else ()
    )
    candidate = (
        rop.resolved_action_type == "INSERT"
        and rop.targets_whole_unit("section")
        and address is not None
        and address.special is None
        and address.root is None
        and not address.ordinals
        and len(target_path) >= 2
        and target_path[-1][0] == "section"
        and target_path[-2][0] == "chapter"
        and payload is not None
        and template is not None
        and template.action is StructuralAction.INSERT
        and template.parse_witness is not None
        and receipt.recovery_rule_ids
        == (RecoveryKind.SECTION_MOVE_INSERT_DESTINATION_REBIND.value,)
    )
    if not candidate:
        return None, None

    witness = rop.payload_completeness
    if (
        witness is None
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or payload.kind is not IRNodeKind.SECTION
        or normalized_label_key(payload.label)
        != normalized_label_key(target_path[-1][1])
        or rop.muutos_ir != payload
    ):
        return None, "section_move_insert_destination_rebind_payload_invalid"

    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.INSERT,
    )
    if binding_reason is not None:
        return None, f"section_move_insert_destination_rebind_{binding_reason}"

    if (
        evidence.disposition != "APPLIED"
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or _mutation_boundary_failure_reason(evidence) is not None
    ):
        return None, "section_move_insert_destination_rebind_apply_evidence_missing"

    bound_path = (
        _normalize_receipt_path_for_comparison(
            tuple(receipt.bound_target_path)
        )
        if receipt.bound_target_path is not None
        else ()
    )
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or bound_path != target_path
        or receipt.landed_primary_path != ()
        or receipt.declared_footprint() != ((),)
        or receipt.created_paths
        or receipt.replaced_paths != ((),)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.divergence_kind is not DivergenceKind.EXPLAINED_BY_RULE
    ):
        return None, "section_move_insert_destination_rebind_receipt_invalid"

    state_reason = _landed_state_hash_account_failure_reason(receipt, evidence)
    if state_reason is not None:
        return None, f"section_move_insert_destination_rebind_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
    )
    if audit_reason is not None:
        return None, f"section_move_insert_destination_rebind_{audit_reason}"
    if audit.audit_status not in {"clean", "qualified"}:
        return None, "section_move_insert_destination_rebind_audit_not_authorized"

    if len(evidence.migration_events) != 1:
        return None, "section_move_insert_destination_rebind_migration_account_invalid"
    migration = evidence.migration_events[0]
    from_path = _normalize_receipt_path_for_comparison(
        tuple(migration.from_address.path)
    )
    destination_path = _normalize_receipt_path_for_comparison(
        tuple(migration.to_address.path)
    )
    if (
        migration.kind != "move"
        or migration.source_statute != amendment_id
        or not from_path
        or from_path[-1][0] != "section"
        or not bound_path
        or not _path_has_suffix(destination_path, bound_path)
        or len(destination_path) < 2
        or destination_path[-1][0] != "section"
        or destination_path[-2][0] != "chapter"
        or normalized_label_key(from_path[-1][1])
        != normalized_label_key(destination_path[-1][1])
    ):
        return None, "section_move_insert_destination_rebind_migration_mismatch"

    before = evidence.full_tree_before
    after = evidence.full_tree_after
    if not _proves_exact_relabel_transition(
        before,
        after,
        source_path=from_path,
        destination_path=destination_path,
    ):
        return None, "section_move_insert_destination_rebind_full_tree_move_unproved"
    destination_after = _resolve_canonical_receipt_path(after, destination_path)
    if (
        destination_after is None
        or destination_after.kind is not IRNodeKind.SECTION
        or destination_after != payload
    ):
        return None, "section_move_insert_destination_rebind_target_transition_invalid"

    return (
        _SectionMoveInsertDestinationRebindProof(
            target_path=destination_path,
            payload=destination_after,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _source_complete_chapter_insert_occupied_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SourceCompleteChapterInsertOccupiedProof | None, str | None]:
    """Prove a complete chapter INSERT over one occupied canonical slot.

    Some FI source editions carry an ``INSERT`` action for a complete chapter
    that already occupies the base checkpoint slot.  Apply correctly keeps the
    authored action while replacing that one chapter node.  This projection is
    allowed only when the typed complete payload equals the landed chapter and
    the full-tree identity-pruned diff contains no other changed address.
    """

    address = rop.resolved_target_address
    template = rop.op.lo
    target_path = (
        _normalize_receipt_path_for_comparison(tuple(address.path))
        if address is not None and address.path
        else ()
    )
    payload = template.payload if template is not None else None
    if payload is None:
        payload = rop.muutos_ir
    candidate = (
        rop.resolved_action_type == "INSERT"
        and rop.target_unit_kind == "chapter"
        and address is not None
        and address.special is None
        and address.root is None
        and not address.ordinals
        and len(target_path) == 1
        and target_path[0][0] == "chapter"
        and payload is not None
        and payload.kind is IRNodeKind.CHAPTER
        and template is not None
        and template.action is StructuralAction.INSERT
        and template.parse_witness is not None
        and rop.payload_completeness is not None
        and rop.payload_completeness.kind == "complete"
        and rop.payload_completeness.tail_policy
        == "replace_if_target_scope_requires"
        and receipt.action == "insert"
        and receipt.bound_target_path == target_path
        and receipt.landed_primary_path == target_path
        and not receipt.created_paths
        and receipt.replaced_paths == (target_path,)
        and not receipt.recovery_rule_ids
        and not receipt.migration_rule_ids
        and not receipt.fallback_rule_ids
        and not receipt.named_rule_ids()
        and receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    )
    if not candidate:
        return None, None
    if (
        normalized_label_key(payload.label)
        != normalized_label_key(target_path[0][1])
        or rop.muutos_ir != payload
    ):
        return None, "source_complete_chapter_insert_occupied_payload_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.INSERT,
    )
    if binding_reason is not None:
        return None, f"source_complete_chapter_insert_occupied_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or _mutation_boundary_failure_reason(evidence) is not None
    ):
        return None, "source_complete_chapter_insert_occupied_apply_evidence_missing"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or receipt.bound_target_path != target_path
        or receipt.landed_primary_path != target_path
        or receipt.declared_footprint() != (target_path,)
        or receipt.created_paths
        or receipt.replaced_paths != (target_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.named_rule_ids()
        or receipt.divergence_kind is not DivergenceKind.EXACT_MATCH
    ):
        return None, "source_complete_chapter_insert_occupied_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(receipt, evidence)
    if state_reason is not None:
        return None, f"source_complete_chapter_insert_occupied_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"source_complete_chapter_insert_occupied_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return None, "source_complete_chapter_insert_occupied_audit_not_clean"
    if len(evidence.path_states) != 1:
        return None, "source_complete_chapter_insert_occupied_state_invalid"
    state = evidence.path_states[0]
    if (
        state.path != target_path
        or state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not IRNodeKind.CHAPTER
        or state.after_node.kind is not IRNodeKind.CHAPTER
        or normalized_label_key(state.after_node.label)
        != normalized_label_key(target_path[0][1])
        or state.after_node != payload
    ):
        return None, "source_complete_chapter_insert_occupied_target_transition_invalid"
    changed_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in diff_ir_paths_identity_pruned(
            evidence.full_tree_before,
            evidence.full_tree_after,
        )
    )
    if changed_paths != (target_path,):
        return None, "source_complete_chapter_insert_occupied_full_tree_delta_invalid"
    return (
        _SourceCompleteChapterInsertOccupiedProof(
            target_path=target_path,
            payload=payload,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _part_rebound_complete_section_projection_proof(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> _PartReboundSectionProjectionProof | None:
    """Prove one complete section replacement hidden by a part wrapper.

    This is deliberately narrower than a generic ancestor recovery: it accepts
    only a whole-section REPLACE with the dedicated part-container scope rule,
    one source-complete payload, and an exact full-tree transition at the
    typed part-qualified section path. The observed child footprint remains in
    the receipt; the projection is promoted to the section only by this proof.
    """

    if (
        receipt is None
        or audit is None
        or rop.resolved_action_type != "REPLACE"
        or not rop.targets_whole_unit("section")
        or rop.op.lo is None
        or rop.op.lo.action is not StructuralAction.REPLACE
        or rop.op.lo.parse_witness is None
        or receipt.recovery_rule_ids
        != (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
        or receipt.action != "replace"
        or receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or evidence.disposition != "APPLIED"
        or evidence.migration_events
        or _mutation_boundary_failure_reason(evidence) is not None
        or receipt.bound_target_path is None
        or receipt.landed_primary_path is None
        or not receipt.declared_footprint()
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None
    target_path = _typed_part_container_rebind_prefix(evidence, receipt)
    if target_path is None or not target_path or target_path[-1][0] != "section":
        return None
    if any(
        _normalize_receipt_path_for_comparison(path)[: len(target_path)]
        != target_path
        for path in (
            receipt.landed_primary_path,
            *receipt.declared_footprint(),
        )
    ):
        return None
    resolved_path = (
        _normalize_receipt_path_for_comparison(
            tuple(rop.resolved_target_address.path)
        )
        if rop.resolved_target_address is not None
        else ()
    )
    if not resolved_path or resolved_path[-1][0] != "section":
        return None
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=resolved_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return None
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=target_path,
        action="REPLACE",
    ):
        return None
    payload = _complete_whole_section_payload(rop)
    landed = _resolve_canonical_ir_path(evidence.full_tree_after, target_path)
    if payload is None or landed is None:
        return None
    if landed != payload and not _complete_payload_marker_delta_is_proved(
        rop,
        landed,
    ):
        return None
    if _landed_state_hash_account_failure_reason(receipt, evidence) is not None:
        return None
    if _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
    ) is not None:
        return None
    if audit.audit_status not in {"clean", "qualified"}:
        return None
    return _PartReboundSectionProjectionProof(
        target_path=target_path,
        payload=payload,
    )


def _part_rebound_exact_subsection_projection_proof(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> _PartReboundDescendantProjectionProof | None:
    """Prove one source-owned subsection REPLACE through an enclosing part.

    This is intentionally a subsection-only seam.  It does not turn a
    section-shaped carrier into a section operation and it does not infer a
    payload from rendered text: the payload must come from
    ``resolved_amend_sub_ir`` and match the exact landed subtree.
    """

    if (
        receipt is None
        or audit is None
        or rop.resolved_action_type != "REPLACE"
        or rop.op.lo is None
        or rop.op.lo.action is not StructuralAction.REPLACE
        or rop.op.lo.parse_witness is None
        or receipt.recovery_rule_ids
        != (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
        or receipt.action != "replace"
        or receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or evidence.disposition != "APPLIED"
        or evidence.migration_events
        or _mutation_boundary_failure_reason(evidence) is not None
        or receipt.bound_target_path is None
        or receipt.landed_primary_path is None
        or not receipt.declared_footprint()
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None

    target_path = _typed_part_container_rebind_prefix(evidence, receipt)
    if target_path is None or not target_path or target_path[-1][0] != "subsection":
        return None
    if any(
        _normalize_receipt_path_for_comparison(path)[: len(target_path)]
        != target_path
        for path in (receipt.landed_primary_path, *receipt.declared_footprint())
    ):
        return None

    resolved_path = (
        _normalize_receipt_path_for_comparison(
            tuple(rop.resolved_target_address.path)
        )
        if rop.resolved_target_address is not None
        else ()
    )
    if not resolved_path or resolved_path[-1][0] != "subsection":
        return None
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=resolved_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return None
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=target_path,
        action="REPLACE",
    ):
        return None

    payload = rop.resolved_amend_sub_ir()
    if payload is None or payload.kind is not IRNodeKind.SUBSECTION:
        return None
    if payload.label != target_path[-1][1]:
        payload = _relabel_subsection_ir(payload, target_path[-1][1])
    landed = _resolve_canonical_ir_path(evidence.full_tree_after, target_path)
    if landed is None or landed != payload:
        return None
    if _landed_state_hash_account_failure_reason(receipt, evidence) is not None:
        return None
    if _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
    ) is not None:
        return None
    if audit.audit_status not in {"clean", "qualified"}:
        return None
    return _PartReboundDescendantProjectionProof(
        target_path=target_path,
        payload=payload,
    )


def _complete_section_facet_noop_member_ids(
    section_rop: ResolvedOp,
    section_evidence: AppliedGroupMemberEvidence,
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    *,
    section_path: tuple[tuple[str, str], ...],
) -> frozenset[str]:
    """Account explicit facet no-ops already covered by a section replace.

    FI johtolause clauses may emit both a complete section replacement and an
    explicit heading replacement for that same section.  Apply quite
    correctly treats the latter as ``NO_APPLY_PASS`` after the complete section
    has supplied the heading.  The timeline must account the member without
    emitting a second section row (which would create a same-slot conflict).
    This helper consumes only the typed full-tree continuity, source-owned
    heading payload, and no-write disposition; it never infers a sibling from
    rendered text.
    """

    if (
        section_evidence.disposition != "APPLIED"
        or section_evidence.full_tree_before is None
        or section_evidence.full_tree_after is None
        or section_evidence.write_receipt is None
        or section_evidence.write_audit is None
        or section_evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
    ):
        return frozenset()
    landed_section = _resolve_canonical_receipt_path(
        section_evidence.full_tree_after,
        section_path,
    )
    if (
        landed_section is None
        or landed_section.kind is not IRNodeKind.SECTION
        or not _complete_payload_marker_delta_is_proved(
            section_rop,
            landed_section,
        )
    ):
        return frozenset()

    owned: set[str] = set()
    for facet_rop in group_rops:
        if facet_rop is section_rop:
            continue
        matching = tuple(
            evidence
            for evidence in apply_evidence
            if evidence.rop is facet_rop
        )
        if len(matching) != 1:
            continue
        evidence = matching[0]
        address = facet_rop.resolved_target_address
        if (
            evidence.disposition != "NO_APPLY_PASS"
            or not facet_rop.replay_requires_apply_pass
            or evidence.full_tree_before is None
            or evidence.full_tree_after is None
            or evidence.full_tree_before != evidence.full_tree_after
            or evidence.full_tree_before != section_evidence.full_tree_after
            or evidence.boundary_account.disposition
            is not FiMutationBoundaryDisposition.CLEAR
            or evidence.apply_sequence <= section_evidence.apply_sequence
            or facet_rop.resolved_action_type != "REPLACE"
            or facet_rop.op.lo is None
            or facet_rop.op.lo.parse_witness is None
            or address is None
            or not isinstance(facet_rop.intent, Replace)
            or not isinstance(facet_rop.intent.target, FacetTarget)
            or facet_rop.intent.target.facet is not FacetKind.HEADING
            or not address.path
            or address.path[-1][0] != "section"
            or not _path_has_suffix(section_path, tuple(address.path))
        ):
            continue
        canonical_heading = _canonical_exact_heading_payload(facet_rop)
        after_headings = tuple(
            child
            for child in landed_section.children
            if child.kind is IRNodeKind.HEADING
        )
        if canonical_heading is None or after_headings != (canonical_heading,):
            continue
        owned.add(facet_rop.op_id or "")
    return frozenset(owned)


def _shell_child_occurrence_key(child: IRNode) -> tuple[str, str] | None:
    """Identity of one immediate section child for the shell frame.

    ``NUM`` and ``HEADING`` are singular header kinds.  Every other child
    needs a normalized label.  ``None`` means the frame cannot name it.
    """

    if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}:
        return (child.kind.name, "")
    label = normalized_label_key(child.label) if child.label else ""
    if not label:
        return None
    return (child.kind.name, label)


def _preserved_shell_children(
    before_children: tuple[IRNode, ...],
    source_children: tuple[IRNode, ...],
) -> tuple[IRNode, ...] | None:
    """Prestate children outside the source occurrence footprint.

    Order is the prestate order.  ``None`` means an identity is missing
    or repeated, so the count of source children is not a substitute.
    """

    source_keys: list[tuple[str, str]] = []
    for child in source_children:
        key = _shell_child_occurrence_key(child)
        if key is None or key in source_keys:
            return None
        source_keys.append(key)
    written = set(source_keys)
    preserved: list[IRNode] = []
    seen: set[tuple[str, str]] = set()
    for child in before_children:
        key = _shell_child_occurrence_key(child)
        if key is None or key in seen:
            return None
        seen.add(key)
        if key not in written:
            preserved.append(child)
    return tuple(preserved)


def _expected_shell_landing(
    before_children: tuple[IRNode, ...],
    source_children: tuple[IRNode, ...],
    preserved: tuple[IRNode, ...],
) -> tuple[IRNode, ...] | None:
    """Landing apply builds for this shell: source headers, then live order.

    Non-subsection source children stay in source order.  Subsections follow
    the prestate sequence, and a written label uses the source node, only
    when the source subsection list is strictly shorter than the prestate
    list.  Otherwise apply returns the source unchanged and drops the
    unstated children.  An empty preserved population is the source
    children themselves.
    """

    if not preserved:
        return source_children
    source_subsections = tuple(
        child
        for child in source_children
        if child.kind is IRNodeKind.SUBSECTION
    )
    before_subsections = tuple(
        child
        for child in before_children
        if child.kind is IRNodeKind.SUBSECTION
    )
    # Apply returns the source unchanged unless the shell is a strictly
    # shorter subsection list. A new label is not a carried tail.
    if (
        not source_subsections
        or len(source_subsections) >= len(before_subsections)
    ):
        return source_children
    prefix = tuple(
        child
        for child in source_children
        if child.kind is not IRNodeKind.SUBSECTION
    )
    by_label: dict[str, IRNode] = {}
    for child in source_subsections:
        label = normalized_label_key(child.label) if child.label else ""
        if not label or label in by_label:
            return None
        by_label[label] = child
    merged: list[IRNode] = []
    used: set[str] = set()
    for child in before_subsections:
        label = normalized_label_key(child.label) if child.label else ""
        if not label:
            return None
        replacement = by_label.get(label)
        if replacement is not None:
            merged.append(replacement)
            used.add(label)
        else:
            merged.append(child)
    for child in source_subsections:
        label = normalized_label_key(child.label) if child.label else ""
        if label not in used:
            merged.append(child)
    return prefix + tuple(merged)


def _fragmentary_section_shell_delta_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: tuple[tuple[str, str], ...],
    landed_payload: IRNode,
    bound_target_path: tuple[tuple[str, str], ...] | None = None,
) -> bool:
    """Prove the one typed fragmentary section-shell projection.

    A Finnish johtolause may carry a whole-section shell with one changed
    subsection while a same-group descendant operation names the remaining
    facet.  Apply deliberately preserves the live trailing subsections under
    the ``preserve_unstated_tail`` witness.  The timeline source waist must
    account that carried tail from the typed payload/completeness witness and
    the full before/after tree, not from rendered text or a guessed canonical
    payload.

    This proof is intentionally narrower than a general section merge.
    The preserved population is the prestate semantic children whose
    occurrence identity is not in the source payload.  Identity is the
    node kind for ``NUM`` and ``HEADING``, and the kind plus normalized
    label for every other child.  A repeated or unlabelled identity is
    not proved.  Source-child count is not that correspondence: a new
    heading can make the counts equal while an old subsection remains.
    Landed semantic children must be the source's non-subsection children
    followed by the prestate subsection order, with a written label taking
    the source node.  Gluing every preserved child after the whole source
    block is not that order: an unwritten earlier subsection would move
    behind a later written sibling.  Every preserved node must be a
    labelled subsection.  A shorter, gapped, or reordered landing is not
    proved.  A subsection carrying the typed
    ``lawvm_repeal_placeholder`` marker is admissible only when that same
    preserved child already carries the marker at its identity position.
    A marker inside the source block, or a tombstone moved off that
    position, remains unresolved.  Other fragmentary shapes continue to
    emit the existing authority finding.
    """

    template = rop.op.lo
    witness = rop.payload_completeness
    source_payload = rop.muutos_ir
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    expected_bound_target_path = (
        target_path if bound_target_path is None else bound_target_path
    )
    if (
        template is None
        or template.parse_witness is None
        or source_payload is None
        or source_payload.kind is not IRNodeKind.SECTION
        or landed_payload.kind is not IRNodeKind.SECTION
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or not rop.targets_whole_unit("section")
        or witness is None
        or witness.kind != "fragmentary"
        or witness.tail_policy != "preserve_unstated_tail"
        or "same_group_descendant_scoped_single_subsection_shell"
        not in witness.reasons
        or not target_path
        or target_path[-1][0] != "section"
        or normalized_label_key(source_payload.label)
        != normalized_label_key(target_path[-1][1])
        or receipt is None
        or audit is None
        or evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
        or audit.audit_status not in {"clean", "qualified"}
    ):
        return False
    if (
        receipt.op_id != (rop.op_id or "")
        or receipt.action != rop.resolved_action_type.lower()
        or receipt.bound_target_path != expected_bound_target_path
        or receipt.landed_primary_path != target_path
        or _typed_divergence_failure_reason(receipt) is not None
        or _landed_state_hash_account_failure_reason(receipt, evidence)
        is not None
        or _landed_audit_account_failure_reason(
            receipt,
            audit,
            authorized_rule_ids=frozenset(
                (*receipt.recovery_rule_ids, *receipt.migration_rule_ids)
            ),
        )
        is not None
        or _full_tree_evidence_account_failure_reason(evidence) is not None
    ):
        return False

    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    if before_tree is None or after_tree is None:
        return False
    if not _proves_exact_full_tree_transition(
        before_tree,
        after_tree,
        target_path=target_path,
        action=rop.resolved_action_type,
    ):
        return False
    before = _resolve_canonical_receipt_path(before_tree, target_path)
    after = _resolve_canonical_receipt_path(after_tree, target_path)
    if (
        before is None
        or after is None
        or before.kind is not IRNodeKind.SECTION
        or after.kind is not IRNodeKind.SECTION
        # The apply receipt retains native parser-order labels as source
        # witnesses.  This helper is called from the semantic timeline seam;
        # compare the landed state semantically while retaining the raw node
        # as the returned evidence-bearing payload.
        or not _semantic_ir_equal(after, landed_payload)
    ):
        return False
    def without_projection_markers(node: IRNode) -> IRNode:
        return dc_replace(
            node,
            attrs={
                key: value
                for key, value in node.attrs.items()
                if key not in _COMPLETE_PAYLOAD_PROJECTION_ATTRS
            },
        )

    landed_markers = {
        key: landed_payload.attrs[key]
        for key in _COMPLETE_PAYLOAD_PROJECTION_ATTRS
        if key in landed_payload.attrs
    }
    if landed_markers:
        return False
    if not _payload_normalization_markers_are_proved(landed_payload):
        return False

    source_without_markers = without_projection_markers(source_payload)
    before_without_markers = without_projection_markers(before)
    landed_without_markers = without_projection_markers(landed_payload)
    source_semantic = strip_native_source_positional_witnesses(
        source_without_markers
    )
    before_semantic = strip_native_source_positional_witnesses(
        before_without_markers
    )
    landed_semantic = strip_native_source_positional_witnesses(
        landed_without_markers
    )
    fragmentary_proved_attrs = frozenset(
        {*_COMPLETE_PAYLOAD_SOURCE_NORMALIZATION_ATTRS, "lawvm_repeal_placeholder"}
    )
    if (
        dc_replace(source_semantic, children=())
        != dc_replace(landed_semantic, children=())
        or any(
            "lawvm_repeal_placeholder" in current.attrs
            for current in _walk_ir_nodes(source_payload)
        )
        or _has_unproved_semantic_projection_attrs(
            source_without_markers,
            proved_attrs=fragmentary_proved_attrs,
        )
        or _has_unproved_semantic_projection_attrs(
            landed_without_markers,
            proved_attrs=fragmentary_proved_attrs,
        )
    ):
        return False

    source_children = source_semantic.children
    landed_children = landed_semantic.children
    preserved = _preserved_shell_children(before_semantic.children, source_children)
    expected = (
        None
        if preserved is None
        else _expected_shell_landing(
            before_semantic.children,
            source_children,
            preserved,
        )
    )
    if preserved is None or expected is None or landed_children != expected:
        return False
    if not preserved:
        # Candidate-equals-source is proved only when nothing remains to carry.
        return bool(
            tuple(
                child
                for child in source_children
                if child.kind is IRNodeKind.SUBSECTION
            )
        )
    tail = preserved
    if any(
        child.kind is not IRNodeKind.SUBSECTION
        or not child.label
        or child.attrs.get("lawvm_repeal_placeholder") not in {None, "1"}
        for child in tail
    ):
        return False
    preserved_by_key: dict[tuple[str, str], IRNode] = {}
    for preserved_child in preserved:
        preserved_key = _shell_child_occurrence_key(preserved_child)
        if preserved_key is None:
            return False
        preserved_by_key[preserved_key] = preserved_child
    for child in landed_children:
        marker = child.attrs.get("lawvm_repeal_placeholder")
        if marker is None:
            continue
        child_key = _shell_child_occurrence_key(child)
        preserved_child = (
            preserved_by_key.get(child_key) if child_key is not None else None
        )
        if (
            preserved_child is None
            or marker != "1"
            or child.kind is not IRNodeKind.SUBSECTION
            or child.label is None
            or preserved_child.attrs.get("lawvm_repeal_placeholder") != "1"
            or any(
                "lawvm_repeal_placeholder" in descendant.attrs
                for descendant in _walk_ir_nodes(child)
                if descendant is not child
            )
        ):
            return False
    source_subsections = tuple(
        child
        for child in source_children
        if child.kind is IRNodeKind.SUBSECTION
    )
    if not source_subsections:
        return False
    source_labels = tuple(
        normalized_label_key(child.label) for child in source_subsections
    )
    tail_labels = tuple(normalized_label_key(child.label) for child in tail)
    if (
        any(not label for label in source_labels + tail_labels)
        or len(set(source_labels)) != len(source_labels)
        or len(set(tail_labels)) != len(tail_labels)
        or set(source_labels) & set(tail_labels)
    ):
        return False
    return True


def _part_rebound_fragmentary_section_projection_proof(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> _PartReboundSectionProjectionProof | None:
    """Prove a fragmentary section shell landed under an enclosing part.

    The source-owned target remains ``chapter/section`` while apply records the
    exact section beneath a physical ``part`` wrapper.  The fragmentary shell
    proof owns the carried tail and projection markers; this helper only binds
    that proof to the typed part-container receipt.  It never broadens a target
    from a raw path or from rendered text.
    """

    if (
        receipt is None
        or audit is None
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or not rop.targets_whole_unit("section")
        or rop.op.lo is None
        or rop.op.lo.parse_witness is None
        or receipt.recovery_rule_ids
        != (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
        or receipt.action != rop.resolved_action_type.lower()
        or receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or evidence.disposition != "APPLIED"
        or evidence.migration_events
        or _mutation_boundary_failure_reason(evidence) is not None
        or receipt.bound_target_path is None
        or receipt.landed_primary_path is None
        or receipt.declared_footprint() != (receipt.landed_primary_path,)
        or receipt.replaced_paths != (receipt.landed_primary_path,)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.receipt_declared_paths != receipt.declared_footprint()
        or audit.observed_changed_paths != receipt.declared_footprint()
        or audit.audit_status not in {"clean", "qualified"}
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None

    target_path = _typed_part_container_rebind_prefix(evidence, receipt)
    landed_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.landed_primary_path)
    )
    if (
        target_path is None
        or not target_path
        or target_path[-1][0] != "section"
        or landed_path != target_path
        or len(evidence.path_states) != 1
        or evidence.path_states[0].path != target_path
    ):
        return None

    address = rop.resolved_target_address
    resolved_path = (
        _normalize_receipt_path_for_comparison(tuple(address.path))
        if address is not None
        else ()
    )
    if not resolved_path or resolved_path[-1][0] != "section":
        return None
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=resolved_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return None

    landed = _resolve_canonical_ir_path(
        evidence.full_tree_after,
        target_path,
    )
    if landed is None or landed.kind is not IRNodeKind.SECTION:
        return None
    if not _fragmentary_section_shell_delta_is_proved(
        rop,
        evidence,
        target_path=target_path,
        landed_payload=landed,
        bound_target_path=receipt.bound_target_path,
    ):
        return None
    if _landed_state_hash_account_failure_reason(receipt, evidence) is not None:
        return None
    if _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
    ) is not None:
        return None
    return _PartReboundSectionProjectionProof(
        target_path=target_path,
        payload=landed,
    )


def _part_rebound_heading_projection_proof(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> _PartReboundHeadingProjectionProof | None:
    """Prove one source-owned heading replacement through a part wrapper."""

    address = rop.resolved_target_address
    template = rop.op.lo
    if (
        receipt is None
        or audit is None
        or address is None
        or address.special not in (None, FacetKind.HEADING)
        or not address.path
        or address.path[-1][0] != "section"
        or rop.resolved_action_type != "REPLACE"
        or template is None
        or template.action is not StructuralAction.HEADING_REPLACE
        or template.parse_witness is None
        or receipt.recovery_rule_ids
        != (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
        or receipt.action != "replace"
        or receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or evidence.disposition != "APPLIED"
        or evidence.migration_events
        or _mutation_boundary_failure_reason(evidence) is not None
        or receipt.bound_target_path is None
        or receipt.landed_primary_path is None
        or receipt.declared_footprint() != (receipt.landed_primary_path,)
        or receipt.replaced_paths != (receipt.landed_primary_path,)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or audit.receipt_declared_paths != receipt.declared_footprint()
        or audit.observed_changed_paths != receipt.declared_footprint()
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.audit_status not in {"clean", "qualified"}
    ):
        return None

    target_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.landed_primary_path)
    )
    part_prefix = _typed_part_container_rebind_prefix(evidence, receipt)
    if (
        part_prefix is None
        or len(target_path) != len(part_prefix) + 1
        or target_path[:-1] != part_prefix
        or target_path[-1] != ("heading", "")
        or _normalize_receipt_path_for_comparison(
            tuple(receipt.bound_target_path)
        )
        != _normalize_receipt_path_for_comparison(tuple(address.path))
        or len(evidence.path_states) != 1
        or evidence.path_states[0].path != target_path
    ):
        return None

    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=_normalize_receipt_path_for_comparison(
            tuple(address.path)
        ),
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_target_special=FacetKind.HEADING,
        expected_template_action=StructuralAction.HEADING_REPLACE,
    )
    if binding_reason is not None:
        return None
    state = evidence.path_states[0]
    if (
        state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not IRNodeKind.HEADING
        or state.after_node.kind is not IRNodeKind.HEADING
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or _canonical_exact_heading_payload(rop) != state.after_node
        or not _proves_exact_full_tree_transition(
            evidence.full_tree_before,
            evidence.full_tree_after,
            target_path=target_path,
            action="REPLACE",
        )
        or _landed_state_hash_account_failure_reason(receipt, evidence)
        is not None
        or _landed_audit_account_failure_reason(
            receipt,
            audit,
            authorized_rule_ids=frozenset(receipt.recovery_rule_ids),
        )
        is not None
    ):
        return None
    return _PartReboundHeadingProjectionProof(
        target_path=target_path,
        payload=state.after_node,
    )


def _fragmentary_section_facet_noop_member_ids(
    section_rop: ResolvedOp,
    section_evidence: AppliedGroupMemberEvidence,
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    *,
    section_path: tuple[tuple[str, str], ...],
) -> frozenset[str]:
    """Account a heading no-op owned by a fragmentary section shell."""

    if (
        section_evidence.disposition != "APPLIED"
        or section_evidence.full_tree_before is None
        or section_evidence.full_tree_after is None
        or section_evidence.write_receipt is None
        or section_evidence.write_audit is None
        or section_evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
    ):
        return frozenset()
    landed_section = _resolve_canonical_receipt_path(
        section_evidence.full_tree_after,
        section_path,
    )
    if (
        landed_section is None
        or landed_section.kind is not IRNodeKind.SECTION
        or not _fragmentary_section_shell_delta_is_proved(
            section_rop,
            section_evidence,
            target_path=section_path,
            landed_payload=landed_section,
        )
    ):
        return frozenset()
    source_payload = section_rop.muutos_ir
    if source_payload is None:
        return frozenset()
    source_headings = tuple(
        child for child in source_payload.children if child.kind is IRNodeKind.HEADING
    )
    after_headings = tuple(
        child for child in landed_section.children if child.kind is IRNodeKind.HEADING
    )
    if len(source_headings) != 1 or source_headings != after_headings:
        return frozenset()

    owned: set[str] = set()
    for facet_rop in group_rops:
        if facet_rop is section_rop:
            continue
        matching = tuple(
            evidence
            for evidence in apply_evidence
            if evidence.rop is facet_rop
        )
        if len(matching) != 1:
            continue
        evidence = matching[0]
        address = facet_rop.resolved_target_address
        if (
            evidence.disposition != "NO_APPLY_PASS"
            or not facet_rop.replay_requires_apply_pass
            or evidence.full_tree_before is None
            or evidence.full_tree_after is None
            or evidence.full_tree_before != evidence.full_tree_after
            or evidence.full_tree_before != section_evidence.full_tree_after
            or evidence.boundary_account.disposition
            is not FiMutationBoundaryDisposition.CLEAR
            or evidence.apply_sequence <= section_evidence.apply_sequence
            or facet_rop.resolved_action_type != "REPLACE"
            or facet_rop.op.lo is None
            or facet_rop.op.lo.parse_witness is None
            or address is None
            or not isinstance(facet_rop.intent, Replace)
            or not isinstance(facet_rop.intent.target, FacetTarget)
            or facet_rop.intent.target.facet is not FacetKind.HEADING
            or not address.path
            or address.path[-1][0] != "section"
            or not _path_has_suffix(section_path, tuple(address.path))
        ):
            continue
        canonical_heading = _canonical_exact_heading_payload(facet_rop)
        if canonical_heading is None or after_headings != (canonical_heading,):
            continue
        if facet_rop.op_id:
            owned.add(facet_rop.op_id)
    return frozenset(owned)


def emit_landed_recovery_timeline_ops(
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
    source_pathologies_out: list[SourcePathology] | None = None,
    *,
    path_hint: tuple[tuple[str, str], ...] | None = None,
    defer_failed_exact_descendant: bool = False,
) -> frozenset[str]:
    """Emit a covering snapshot or exact repeal from a proved recovery receipt."""

    group_source = _snapshot_op_source(
        group_rops,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
    )
    owned: set[str] = set()
    for group_sequence, rop in enumerate(group_rops, start=1):
        matching = tuple(
            evidence for evidence in apply_evidence if evidence.rop is rop
        )
        if not _is_landed_recovery_projection_candidate(matching):
            continue
        evidence = matching[0]
        receipt = evidence.write_receipt
        audit = evidence.write_audit
        if receipt is None:
            continue
        # Apply/recovery retains source-only positional witnesses on the
        # carrier; recovery timeline publication consumes the semantic copy.
        rop = _timeline_semantic_rop(rop)
        defer_exact_descendant = (
            defer_failed_exact_descendant
            and resolve_exact_descendant_target(rop) is not None
            and rop.resolved_action_type in {"REPLACE", "INSERT", "REPEAL"}
        )
        if rop.op_id and not defer_exact_descendant:
            # The recovery lane owns a refused projection by default: its
            # typed pathology is the terminal account for receipt-directed
            # groups.  Exact-descendant callers may explicitly defer this
            # ownership so their narrower exporter can prove the same op.
            owned.add(rop.op_id)
        source = _timeline_source_for_rop(rop, group_source)
        part_rebound_subsection = _part_rebound_exact_subsection_projection_proof(
            rop,
            evidence,
            receipt=receipt,
            audit=audit,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
        )
        if part_rebound_subsection is not None:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_PART_REBOUND_SUBSECTION_EXPORT_TEMPLATE_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "part_rebound_subsection_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=evidence.apply_sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=part_rebound_subsection.target_path),
                    payload=part_rebound_subsection.payload,
                    anchor=None,
                    destination=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                            )
                        )
                    ),
                    witness_rule_id=FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                    execution_authorization=None,
                )
            )
            if rop.op_id:
                owned.add(rop.op_id)
            continue
        part_rebound_heading = _part_rebound_heading_projection_proof(
            rop,
            evidence,
            receipt=receipt,
            audit=audit,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
        )
        if part_rebound_heading is not None:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_PART_REBOUND_HEADING_EXPORT_TEMPLATE_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "part_rebound_heading_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=evidence.apply_sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=part_rebound_heading.target_path),
                    payload=part_rebound_heading.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                                FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID,
                            )
                        )
                    ),
                    witness_rule_id=FI_PART_REBOUND_HEADING_PROJECTION_RULE_ID,
                    execution_authorization=None,
                )
            )
            if rop.op_id:
                owned.add(rop.op_id)
            continue
        part_rebound_section_repeal, part_rebound_section_repeal_reason = (
            _part_rebound_section_repeal_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if part_rebound_section_repeal_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            receipt.landed_primary_path or ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=part_rebound_section_repeal_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if part_rebound_section_repeal is not None:
            proof = part_rebound_section_repeal
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_PART_REBOUND_SECTION_REPEAL_EXPORT_TEMPLATE_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "part_rebound_section_repeal_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    # Preserve the canonical source operation order.  The
                    # apply sequence is local to one replay group and cannot
                    # order effects across the amendment's groups.
                    sequence=template.sequence,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=proof.target_path),
                    payload=None,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                                proof.rule_id,
                            )
                        )
                    ),
                    witness_rule_id=proof.rule_id,
                    execution_authorization=None,
                    target_version_dependency=None,
                )
            )
            if rop.op_id:
                owned.add(rop.op_id)
            continue
        part_rebound_section = _part_rebound_complete_section_projection_proof(
            rop,
            evidence,
            receipt=receipt,
            audit=audit,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
        )
        if part_rebound_section is not None:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_PART_REBOUND_SECTION_EXPORT_TEMPLATE_LOST"
                )
            paired_facet_ids = _complete_section_facet_noop_member_ids(
                rop,
                evidence,
                group_rops,
                apply_evidence,
                section_path=part_rebound_section.target_path,
            )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "part_rebound_section_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=evidence.apply_sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=part_rebound_section.target_path),
                    payload=part_rebound_section.payload,
                    anchor=None,
                    destination=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                                *(
                                    (FI_COMPLETE_SECTION_FACET_NOOP_ACCOUNT_RULE_ID,)
                                    if paired_facet_ids
                                    else ()
                                ),
                            )
                        )
                    ),
                    witness_rule_id=FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                    execution_authorization=None,
                )
            )
            if rop.op_id:
                owned.add(rop.op_id)
            owned.update(paired_facet_ids)
            continue
        part_rebound_fragmentary_section = (
            _part_rebound_fragmentary_section_projection_proof(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if part_rebound_fragmentary_section is not None:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_PART_REBOUND_FRAGMENTARY_SECTION_EXPORT_TEMPLATE_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "part_rebound_fragmentary_section_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=evidence.apply_sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(
                        path=part_rebound_fragmentary_section.target_path
                    ),
                    payload=part_rebound_fragmentary_section.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                                FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID,
                            )
                        )
                    ),
                    witness_rule_id=FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID,
                    execution_authorization=None,
                )
            )
            if rop.op_id:
                owned.add(rop.op_id)
            continue
        root_reparent_heading, root_reparent_reason = (
            _root_reparent_heading_projection(
                rop,
                evidence,
                source=source,
                amendment_id=amendment_id,
            )
        )
        if root_reparent_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=root_reparent_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if root_reparent_heading is not None:
            lo_ops_out.append(root_reparent_heading)
            owned.add(rop.op_id or "")
            continue
        item_johd_projections, item_johd_reason = (
            _exact_item_johd_recovery_projections(
                rop,
                evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if item_johd_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=item_johd_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if item_johd_projections:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_ITEM_JOHD_RECOVERY_EXPORT_TEMPLATE_VALIDATION_LOST"
                )
            for child_index, projection in enumerate(
                item_johd_projections,
                start=1,
            ):
                lo_ops_out.append(
                    dc_replace(
                        template,
                        op_id=(
                            "item_johd_recovery_timeline_"
                            f"{rop.op_id or group_sequence}_{child_index}"
                        ),
                        sequence=evidence.apply_sequence,
                        action=projection.action,
                        target=LegalAddress(path=projection.target_path),
                        payload=projection.payload,
                        anchor=None,
                        destination=None,
                        move_destination=None,
                        text_patch=None,
                        source=source,
                        group_id=f"finland-johto:{amendment_id}",
                        provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *template.provenance_tags,
                                    projection.recovery_rule_id,
                                    ITEM_JOHD_RECOVERY_PROJECTION_RULE_ID,
                                )
                            )
                        ),
                        witness_rule_id=ITEM_JOHD_RECOVERY_PROJECTION_RULE_ID,
                        execution_authorization=None,
                    )
                )
            owned.add(rop.op_id or "")
            continue
        sparse_parent_projections, sparse_parent_reason = (
            _exact_sparse_parent_child_recovery_projections(
                rop,
                evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if sparse_parent_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=sparse_parent_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if sparse_parent_projections:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_EXACT_SPARSE_PARENT_RECOVERY_TEMPLATE_VALIDATION_LOST"
                )
            for child_index, projection in enumerate(
                sparse_parent_projections,
                start=1,
            ):
                lo_ops_out.append(
                    dc_replace(
                        template,
                        op_id=(
                            "exact_sparse_parent_recovery_timeline_"
                            f"{rop.op_id or group_sequence}_{child_index}"
                        ),
                        sequence=evidence.apply_sequence,
                        action=projection.action,
                        target=LegalAddress(path=projection.target_path),
                        payload=projection.payload,
                        anchor=None,
                        destination=None,
                        move_destination=None,
                        text_patch=None,
                        source=source,
                        group_id=f"finland-johto:{amendment_id}",
                        provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *template.provenance_tags,
                                    projection.recovery_rule_id,
                                    EXACT_SUBPARAGRAPH_RECOVERY_PROJECTION_RULE_ID,
                                )
                            )
                        ),
                        witness_rule_id=(
                            EXACT_SUBPARAGRAPH_RECOVERY_PROJECTION_RULE_ID
                        ),
                        execution_authorization=None,
                    )
                )
            owned.add(rop.op_id or "")
            continue
        exact_subparagraph, exact_subparagraph_reason = (
            _exact_subparagraph_recovery_projection(
                rop,
                evidence,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if exact_subparagraph_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=exact_subparagraph_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if exact_subparagraph is not None:
            template = rop.op.lo
            if template is None:
                raise RuntimeError(
                    "FI_EXACT_SUBPARAGRAPH_RECOVERY_TEMPLATE_VALIDATION_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=(
                        "exact_subparagraph_recovery_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=evidence.apply_sequence,
                    action=exact_subparagraph.action,
                    target=LegalAddress(
                        path=exact_subparagraph.target_path
                    ),
                    payload=exact_subparagraph.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *template.provenance_tags,
                                exact_subparagraph.recovery_rule_id,
                                EXACT_SUBPARAGRAPH_RECOVERY_PROJECTION_RULE_ID,
                            )
                        )
                    ),
                    witness_rule_id=(
                        EXACT_SUBPARAGRAPH_RECOVERY_PROJECTION_RULE_ID
                    ),
                    execution_authorization=None,
                )
            )
            owned.add(rop.op_id or "")
            continue
        if receipt is not None and audit is not None:
            section_merge_projection, section_merge_reason = (
                _section_insert_chapter_merge_absorb_projection(
                    rop,
                    evidence,
                    receipt=receipt,
                    audit=audit,
                    source=source,
                    amendment_id=amendment_id,
                    path_hint=path_hint,
                )
            )
        else:
            section_merge_projection, section_merge_reason = (None, None)
        if section_merge_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=section_merge_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if section_merge_projection is not None:
            proof = section_merge_projection
            lo_ops_out.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "section_insert_chapter_merge_absorb_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value,
                                proof.rule_id,
                            )
                        )
                    ),
                    execution_authorization=None,
                )
            )
            owned.add(rop.op_id or "")
            continue
        if receipt is not None and audit is not None:
            section_move_projection, section_move_reason = (
                _section_move_insert_destination_rebind_projection(
                    rop,
                    evidence,
                    receipt=receipt,
                    audit=audit,
                    source=source,
                    amendment_id=amendment_id,
                    path_hint=path_hint,
                )
            )
        else:
            section_move_projection, section_move_reason = (None, None)
        if section_move_reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=(
                            _normalize_receipt_path_for_comparison(
                                tuple(rop.resolved_target_address.path)
                            )
                            if rop.resolved_target_address is not None
                            else ()
                        ),
                        op_id=rop.op_id or "",
                        reason_code=section_move_reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if section_move_projection is not None:
            proof = section_move_projection
            lo_ops_out.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "section_move_insert_destination_rebind_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                RecoveryKind.SECTION_MOVE_INSERT_DESTINATION_REBIND.value,
                                proof.rule_id,
                            )
                        )
                    ),
                    execution_authorization=None,
                )
            )
            owned.add(rop.op_id or "")
            continue
        resolved_address = rop.resolved_target_address
        resolved_path = (
            _normalize_receipt_path_for_comparison(
                tuple(resolved_address.path)
            )
            if resolved_address is not None and resolved_address.path
            else ()
        )
        scoped_resolved_path = _qualify_resolved_path_with_group(
            resolved_path,
            path_hint,
        )
        bootstrap_rule = RecoveryKind.SECTION_REPLACE_BOOTSTRAP_GAP_ESTABLISH.value
        if (
            receipt is not None
            and receipt.recovery_rule_ids == (bootstrap_rule,)
        ):
            bootstrap_reason = _section_replace_bootstrap_projection_failure_reason(
                rop,
                evidence=evidence,
                receipt=receipt,
                audit=audit,
                resolved_path=resolved_path,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
            if bootstrap_reason is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_timeline_export_authority_unresolved_pathology(
                            source_statute=source.statute_id,
                            target_path=resolved_path,
                            op_id=rop.op_id or "",
                            reason_code=bootstrap_reason,
                            source_clause=source.raw_text,
                        )
                    )
                continue
            template = rop.op.lo
            exact_state = evidence.exact_target_state
            if (
                template is None
                or exact_state is None
                or exact_state.after_node is None
            ):
                raise RuntimeError(
                    "FI_SECTION_REPLACE_BOOTSTRAP_EXPORT_VALIDATION_LOST"
                )
            lo_ops_out.append(
                dc_replace(
                    template,
                    op_id=f"landed_recovery_timeline_{rop.op_id or group_sequence}",
                    sequence=evidence.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=resolved_path),
                    payload=exact_state.after_node,
                    anchor=None,
                    destination=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=bootstrap_rule,
                    execution_authorization=None,
                )
            )
            owned.add(rop.op_id or "")
            continue
        boundary_reason = _mutation_boundary_failure_reason(evidence)
        reason = (
            f"landed_recovery_{boundary_reason}"
            if boundary_reason is not None
            else None
        )
        if receipt is None or audit is None:
            reason = "landed_recovery_write_proof_missing"
            target_path = ()
        else:
            target_path = receipt.landed_primary_path or ()
            if evidence.disposition != "APPLIED":
                reason = "landed_recovery_apply_not_applied"
            elif evidence.migration_events:
                reason = "landed_recovery_unowned_migration_events"
            elif (
                receipt.op_id != (rop.op_id or "")
                or audit.op_id != receipt.op_id
            ):
                reason = "landed_recovery_write_identity_mismatch"
            elif receipt.action != str(rop.resolved_action_type).lower():
                reason = "landed_recovery_receipt_action_mismatch"
            elif (
                not target_path
                or receipt.bound_target_path is None
                or not receipt.declared_footprint()
                or target_path not in receipt.declared_footprint()
                or len(receipt.recovery_rule_ids) != 1
                or receipt.migration_rule_ids
                or receipt.fallback_rule_ids
            ):
                reason = "landed_recovery_receipt_shape_invalid"
            elif (
                divergence_reason := _typed_divergence_failure_reason(receipt)
            ) is not None:
                reason = f"landed_recovery_{divergence_reason}"
            elif (
                receipt.recovery_rule_ids[0]
                not in _EXACT_LANDING_RECOVERY_RULES
                and not (
                    receipt.recovery_rule_ids
                    == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
                    and (
                        (part_rebind_prefix := _typed_part_container_rebind_prefix(
                            evidence,
                            receipt,
                        ))
                        == target_path
                        or (
                            rop.targets_whole_unit("section")
                            and evidence.exact_target_state is not None
                            and evidence.exact_target_state.path
                            == part_rebind_prefix
                        )
                    )
                )
            ):
                reason = "landed_recovery_rule_not_projectable"
            elif audit.audit_status not in {"clean", "qualified"}:
                reason = "landed_recovery_audit_not_authorized"
            elif (
                audit.receipt_declared_paths != receipt.declared_footprint()
                or audit.undeclared_paths
                or audit.unobserved_declared_paths
                or (
                    audit.audit_status == "clean"
                    and audit.observed_changed_paths
                    != receipt.declared_footprint()
                )
            ):
                reason = "landed_recovery_audit_account_mismatch"
            elif (
                audit.audit_status == "qualified"
                and set(audit.matched_rule_ids)
                != set(receipt.recovery_rule_ids)
            ):
                reason = "landed_recovery_audit_rule_mismatch"
            elif rop.op.lo is None or rop.op.lo.parse_witness is None:
                reason = "landed_recovery_parse_witness_missing"
            elif (
                not resolved_path
                or receipt.bound_target_path is None
                or not (
                    _scoped_path_matches(
                        receipt.bound_target_path,
                        resolved_path,
                        path_hint=path_hint,
                    )
                    or (
                        receipt.recovery_rule_ids
                        in {
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_GLOBAL_FALLBACK.value,
                            ),
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
                                .value,
                            ),
                        }
                        and _path_has_suffix(
                            receipt.bound_target_path,
                            resolved_path,
                        )
                    )
                )
            ):
                reason = "landed_recovery_bound_target_mismatch"
            elif path_hint and not (
                _scoped_path_matches(
                    target_path,
                    _normalize_receipt_path_for_comparison(path_hint),
                    path_hint=path_hint,
                )
                or _normalize_receipt_path_for_comparison(target_path)[
                    : len(_normalize_receipt_path_for_comparison(path_hint))
                ]
                == _normalize_receipt_path_for_comparison(path_hint)
            ):
                reason = "landed_recovery_landed_path_outside_group"
            elif (
                len(evidence.path_states)
                != len(receipt.declared_footprint())
                or {state.path for state in evidence.path_states}
                != set(receipt.declared_footprint())
            ):
                reason = "landed_recovery_path_state_account_incomplete"
            if reason is None:
                binding_reason = _canonical_lo_binding_failure_reason(
                    rop,
                    expected_target_path=resolved_path,
                    source=source,
                    expected_amendment_id=amendment_id,
                    path_hint=path_hint,
                )
                if binding_reason is not None:
                    reason = f"landed_recovery_{binding_reason}"
            if reason is None:
                state_hash_reason = (
                    _landed_state_hash_account_failure_reason(
                        receipt,
                        evidence,
                    )
                )
                if state_hash_reason is not None:
                    reason = f"landed_recovery_{state_hash_reason}"
            if (
                reason is None
                and receipt.recovery_rule_ids
                == (
                    SectionPathResolutionReason
                    .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
                    .value,
                )
            ):
                placeholder_reason = (
                    _placeholder_shadow_recovery_failure_reason(
                        evidence,
                        target_path=target_path,
                        resolved_path=resolved_path,
                    )
                )
                if placeholder_reason is not None:
                    reason = f"landed_recovery_{placeholder_reason}"
            if reason is None:
                audit_reason = _landed_audit_account_failure_reason(
                    receipt,
                    audit,
                    authorized_rule_ids=frozenset(
                        (
                            *receipt.recovery_rule_ids,
                            *receipt.migration_rule_ids,
                        )
                    ),
                )
                if audit_reason is not None:
                    reason = f"landed_recovery_{audit_reason}"
        path_states = tuple(
            _unique_path_state(evidence, path)
            for path in (
                receipt.declared_footprint() if receipt is not None else ()
            )
        )
        if reason is None and any(state is None for state in path_states):
            reason = "landed_recovery_target_state_missing"
        exact_source_state: AppliedPathState | None = None
        exact_source_payload: IRNode | None = None
        if (
            reason is None
            and receipt is not None
            and receipt.recovery_rule_ids in {
                (
                    RecoveryKind
                    .SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND.value,
                ),
                (
                    RecoveryKind
                    .SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK.value,
                ),
            }
        ):
            exact_source_state = evidence.exact_target_state
            if exact_source_state is None:
                reason = "landed_recovery_exact_target_state_missing"
            else:
                recovery_kind = RecoveryKind(receipt.recovery_rule_ids[0])
                semantic_reason = _exact_recovery_semantic_failure_reason(
                    rop,
                    recovery_kind=recovery_kind,
                    target_state=exact_source_state,
                    # Native parser-order labels are carried source
                    # witnesses on the apply state.  This recovery exporter
                    # is already on the semantic timeline seam, where those
                    # labels are projected out rather than treated as a
                    # blocking legal-state difference.
                    reject_native_positional_witness=False,
                )
                if semantic_reason is not None:
                    reason = f"landed_recovery_{semantic_reason}"
                else:
                    exact_source_payload = _canonical_exact_subsection_payload(
                        rop,
                        exact_source_state.path,
                    )
                    path_states = (exact_source_state,)
                    target_path = exact_source_state.path
        if (
            reason is None
            and receipt is not None
            and receipt.recovery_rule_ids
            == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
            and rop.resolved_action_type != "REPEAL"
            and rop.targets_subsection_only()
            and len(path_states) == 1
            and path_states[0] is not None
        ):
            # The recovery proves only an enclosing FI part wrapper; it does
            # not alter the legal target or payload.  Resolve the granular
            # payload from the canonical typed source carrier exactly as the
            # no-wrapper export lane does, then require byte-identical landed
            # state before granting timeline authority.
            exact_source_state = path_states[0]
            exact_source_payload = _canonical_exact_subsection_payload(
                rop,
                exact_source_state.path,
            )
            if exact_source_payload is None:
                reason = (
                    "landed_recovery_part_rebind_exact_subsection_"
                    "source_payload_missing"
                )
            elif exact_source_state.after_node != exact_source_payload:
                reason = (
                    "landed_recovery_part_rebind_exact_subsection_"
                    "payload_mismatch"
                )
        if (
            reason is None
            and receipt is not None
            and receipt.recovery_rule_ids
            == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
            and rop.resolved_action_type != "REPEAL"
            and rop.targets_whole_unit("section")
            and len(path_states) > 1
        ):
            # A complete section replace may be applied as several exact leaf
            # writes after the enclosing part is resolved.  The write receipt
            # and audit above still account every leaf.  Export one section
            # row only when apply also captured the exact containing state and
            # it is byte-identical to the parser-owned section payload.
            exact_source_state = evidence.exact_target_state
            exact_source_payload = (
                rop.op.lo.payload if rop.op.lo is not None else None
            )
            part_rebind_prefix = _typed_part_container_rebind_prefix(
                evidence,
                receipt,
            )
            if (
                exact_source_state is None
                or exact_source_state.path != part_rebind_prefix
                or exact_source_state.after_node is None
            ):
                reason = (
                    "landed_recovery_part_rebind_exact_section_state_missing"
                )
            elif exact_source_payload is None:
                reason = (
                    "landed_recovery_part_rebind_exact_section_"
                    "source_payload_missing"
                )
            elif exact_source_state.after_node != exact_source_payload:
                reason = (
                    "landed_recovery_part_rebind_exact_section_"
                    "payload_mismatch"
                )
            else:
                path_states = (exact_source_state,)
                target_path = exact_source_state.path
        is_repeal = rop.resolved_action_type == "REPEAL"
        event_landed_unscoped_section_insert = (
            receipt is not None
            and receipt.recovery_rule_ids
            == (
                RecoveryKind
                .SECTION_INSERT_UNSCOPED_CHAPTER_EVENT_LANDING
                .value,
            )
            and rop.resolved_action_type == "INSERT"
            and rop.muutos_ir is not None
            and rop.muutos_ir.kind is IRNodeKind.SECTION
            and target_path
            and target_path[-1][0] == "section"
            and normalized_label_key(rop.muutos_ir.label)
            == normalized_label_key(target_path[-1][1])
        )
        complete_payload_marker_delta_proved = False
        source_owned_payload_normalization_proved = False
        expression_payload_projection_proved = False
        if (
            reason is None
            and len(path_states) == 1
            and path_states[0] is not None
            and path_states[0].after_node is not None
        ):
            complete_payload_marker_delta_proved = (
                _complete_payload_marker_delta_is_proved(
                    rop,
                    path_states[0].after_node,
                )
            )
            expression_payload_projection_proved = (
                _expression_payload_projection_is_proved(
                    rop,
                    path_states[0].after_node,
                )
            )
            if (
                receipt is not None
                and receipt.recovery_rule_ids
                == (RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value,)
            ):
                source_owned_payload_normalization_proved = (
                    _source_owned_payload_normalization_is_proved(
                        rop,
                        path_states[0].after_node,
                    )
                )
            if (
                not source_owned_payload_normalization_proved
                and exact_source_state is not None
                and exact_source_payload is not None
                and receipt is not None
                and receipt.recovery_rule_ids
                == (
                    RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK
                    .value,
                )
            ):
                # The omission-merge semantic proof above authorizes only the
                # source-owned omission markers to disappear.  The landed
                # subsection is therefore not byte-identical to the sparse
                # source carrier, but it is still a canonical source payload
                # after that typed, witnessed normalization.  Do not let the
                # generic raw-equality check erase this proof.
                source_owned_payload_normalization_proved = (
                    _omission_merge_source_payload_matches_landed(
                        exact_source_payload,
                        path_states[0].after_node,
                    )
                )
        if (
            reason is None
            and any(
                state is not None
                and state.after_node is not None
                and not complete_payload_marker_delta_proved
                and not source_owned_payload_normalization_proved
                and not expression_payload_projection_proved
                and (
                    _has_unproved_semantic_projection_attrs(state.after_node)
                )
                for state in path_states
            )
        ):
            reason = "landed_recovery_semantic_attrs_unproved"
        if (
            reason is None
            and not is_repeal
            and (
                rop.op.lo is None
                or len(path_states) != 1
                or path_states[0] is None
                or (
                    not _semantic_ir_equal(
                        (
                            exact_source_payload
                            if exact_source_state is not None
                            else (
                                rop.muutos_ir
                                if event_landed_unscoped_section_insert
                                else rop.op.lo.payload
                            )
                        ),
                        path_states[0].after_node,
                    )
                    and not (
                    (
                        exact_source_state is None
                        and not event_landed_unscoped_section_insert
                        and complete_payload_marker_delta_proved
                    )
                    or source_owned_payload_normalization_proved
                    )
                )
            )
        ):
            reason = "landed_recovery_payload_not_canonical_source"
        if reason is None and is_repeal and len(path_states) != 1:
            reason = "landed_recovery_repeal_requires_one_exact_path"
        if reason is None:
            for path_state in path_states:
                if path_state is None:
                    raise RuntimeError(
                        "FI_LANDED_RECOVERY_PATH_STATE_VALIDATION_LOST"
                    )
                if is_repeal and (
                    path_state.before_node is None
                    or path_state.after_node is not None
                    or receipt is None
                    or receipt.consumed_paths != (path_state.path,)
                    or receipt.created_paths
                    or receipt.replaced_paths
                    or receipt.removed_paths
                ):
                    reason = "landed_recovery_repeal_occupancy_account_invalid"
                    break
                if not is_repeal and path_state.after_node is None:
                    reason = "landed_recovery_after_state_missing"
                    break
                if (
                    scoped_resolved_path
                    and path_state.path[: len(scoped_resolved_path)]
                    != scoped_resolved_path
                    and not (
                        target_path
                        and scoped_resolved_path[: len(target_path)]
                        == target_path
                        and path_state.path[: len(target_path)]
                        == target_path
                    )
                    and not _scoped_path_matches(
                        path_state.path,
                        resolved_path,
                        path_hint=path_hint,
                    )
                    and not (
                        receipt is not None
                        and receipt.recovery_rule_ids
                        in {
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_GLOBAL_FALLBACK.value,
                            ),
                            (
                                SectionPathResolutionReason
                                .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
                                .value,
                            ),
                        }
                        and _path_has_suffix(path_state.path, resolved_path)
                    )
                ):
                    reason = "landed_recovery_footprint_outside_bound_target"
                    break
        if reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=target_path,
                        op_id=rop.op_id or "",
                        reason_code=reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        if (
            receipt is None
            or rop.op.lo is None
        ):
            raise RuntimeError("FI_LANDED_RECOVERY_EXPORT_VALIDATION_LOST")
        for path_index, path_state in enumerate(path_states, start=1):
            if (
                path_state is None
                or (
                    rop.resolved_action_type != "REPEAL"
                    and path_state.after_node is None
                )
            ):
                raise RuntimeError(
                    "FI_LANDED_RECOVERY_ROW_VALIDATION_LOST"
                )
            action = (
                StructuralAction.REPEAL
                if rop.resolved_action_type == "REPEAL"
                else (
                    StructuralAction.INSERT
                    if path_state.before_node is None
                    else StructuralAction.REPLACE
                )
            )
            recovery_id = receipt.recovery_rule_ids[0]
            from lawvm.finland.checked_transition_history_ingress_check import (
                finland_parent_unassigned_sparse_subsection_member_emission_profile_supported,
            )
            from lawvm.finland.subsection_context_account import (
                domain_candidate_for_resolved_op,
            )

            preserve_normalized_witness = (
                domain_candidate_for_resolved_op(evidence.rop)
                and finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
                    evidence.source_rop
                )
                and finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
                    evidence.rop
                )
            )
            lo_ops_out.append(
                dc_replace(
                    rop.op.lo,
                    op_id=(
                        f"landed_recovery_timeline_"
                        f"{rop.op_id or group_sequence}_{path_index}"
                        if len(path_states) > 1
                        else (
                            f"landed_recovery_timeline_"
                            f"{rop.op_id or group_sequence}"
                        )
                    ),
                    sequence=evidence.apply_sequence,
                    action=action,
                    target=LegalAddress(path=path_state.path),
                    payload=(
                        None
                        if action is StructuralAction.REPEAL
                        else path_state.after_node
                    ),
                    anchor=None,
                    destination=None,
                    source=source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=(
                        rop.op.lo.witness_rule_id
                        if preserve_normalized_witness
                        else recovery_id
                    ),
                    provenance_tags=tuple(
                        dict.fromkeys((*rop.op.lo.provenance_tags, recovery_id))
                    ),
                    execution_authorization=None,
                )
            )
        if rop.op_id:
            owned.add(rop.op_id)
    return frozenset(owned)


def _migration_landed_proof_failure_reason(
    evidence: AppliedGroupMemberEvidence,
    event: MigrationEvent,
    *,
    op_id: str,
) -> str | None:
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if receipt is None or audit is None:
        return "landed_migration_write_proof_missing"
    if receipt.op_id != op_id or audit.op_id != op_id:
        return "landed_migration_write_identity_mismatch"
    if receipt.action != "renumber":
        return "landed_migration_write_action_mismatch"
    absent_source_rule = (
        FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
    )
    is_absent_source_payload = receipt.recovery_rule_ids == (
        absent_source_rule,
    )
    permitted_scope_fallback = (
        SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
    )
    if (
        (
            receipt.recovery_rule_ids
            and not is_absent_source_payload
        )
        or receipt.fallback_rule_ids not in {(), permitted_scope_fallback}
        or not receipt.migration_rule_ids
    ):
        return "landed_migration_rule_account_invalid"
    event_from_path = _normalize_receipt_path_for_comparison(
        tuple(event.from_address.path)
    )
    event_to_path = _normalize_receipt_path_for_comparison(
        tuple(event.to_address.path)
    )
    if (
        receipt.bound_target_path != event_from_path
        or receipt.landed_primary_path != event_to_path
        or receipt.renumbered_paths
        != ((event_from_path, event_to_path),)
    ):
        return "landed_migration_write_path_account_mismatch"
    if is_absent_source_payload and (
        receipt.migration_rule_ids
        != ("subsection_relabel_renumber",)
        or receipt.fallback_rule_ids
        or receipt.created_paths != (event_to_path,)
        or receipt.replaced_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or event.witness != absent_source_rule
    ):
        return "landed_migration_absent_source_rule_account_invalid"
    divergence_reason = _typed_divergence_failure_reason(receipt)
    if divergence_reason is not None:
        return f"landed_migration_{divergence_reason}"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        evidence,
    )
    if state_reason is not None:
        return f"landed_migration_{state_reason}"
    if is_absent_source_payload:
        source_state = _unique_path_state(evidence, event_from_path)
        destination_state = _unique_path_state(evidence, event_to_path)
        if (
            source_state is None
            or destination_state is None
            or source_state.before_node is not None
            or source_state.after_node is not None
            or destination_state.before_node is not None
            or destination_state.after_node is None
        ):
            return "landed_migration_absent_source_occupancy_account_invalid"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(
            (
                *receipt.recovery_rule_ids,
                *receipt.migration_rule_ids,
                *receipt.fallback_rule_ids,
            )
        ),
    )
    return (
        f"landed_migration_{audit_reason}"
        if audit_reason is not None
        else None
    )


def emit_landed_migration_timeline_ops(
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
    *,
    path_hint: tuple[tuple[str, str], ...] | None,
    migration_ledger: "MigrationLedger | None" = None,
    source_pathologies_out: list[SourcePathology] | None = None,
) -> frozenset[str]:
    """Project only canonical renumbers proved by one matching migration event."""

    owned: set[str] = set()
    group_source = _snapshot_op_source(
        group_rops,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
    )
    for rop in group_rops:
        if not rop.is_renumber_action:
            continue
        is_typed_move = isinstance(rop.intent, Move)
        op_id = rop.op_id or ""
        owned.add(op_id)
        matching_evidence = tuple(
            evidence for evidence in apply_evidence if evidence.rop is rop
        )
        source = _timeline_source_for_rop(rop, group_source)
        resolved = rop.resolved_target_address
        destination = rop.resolved_destination_address
        resolved_destination_path = _resolved_destination_path_for_rop(rop)
        resolved_path = (
            _normalize_receipt_path_for_comparison(tuple(resolved.path))
            if resolved is not None
            else ()
        )
        reason = None
        matches = tuple[MigrationEvent, ...]()
        if migration_ledger is None:
            reason = "landed_migration_ledger_missing"
        elif len(matching_evidence) != 1:
            reason = "landed_migration_apply_evidence_missing_or_ambiguous"
        elif (
            boundary_reason := _mutation_boundary_failure_reason(
                matching_evidence[0]
            )
        ) is not None:
            reason = f"landed_migration_{boundary_reason}"
        elif matching_evidence[0].disposition != "APPLIED":
            reason = "landed_migration_apply_not_applied"
        elif len(matching_evidence[0].migration_events) != 1:
            reason = "landed_migration_event_slice_not_single"
        elif not resolved_path:
            reason = "landed_migration_source_target_missing"
        elif (
            destination is None
            or not destination.path
            or resolved_destination_path is None
        ):
            reason = "landed_migration_destination_missing"
        elif (
            resolved is None
            or resolved.special is not None
            or resolved.root is not None
            or resolved.ordinals
            or destination.special is not None
            or destination.root is not None
            or destination.ordinals
        ):
            reason = "landed_migration_address_identity_unsupported"
        elif not _path_has_suffix(
            _normalize_receipt_path_for_comparison(
                tuple(resolved_destination_path)
            ),
            _normalize_receipt_path_for_comparison(
                tuple(destination.path)
            ),
        ):
            reason = "landed_migration_destination_scope_mismatch"
        elif rop.op.lo is None or rop.op.lo.parse_witness is None:
            reason = "landed_migration_parse_witness_missing"
        else:
            apply_migration_event = matching_evidence[0].migration_events[0]
            event_address_identity_supported = not (
                apply_migration_event.from_address.special is not None
                or apply_migration_event.from_address.root is not None
                or apply_migration_event.from_address.ordinals
                or apply_migration_event.to_address.special is not None
                or apply_migration_event.to_address.root is not None
                or apply_migration_event.to_address.ordinals
            )
            source_matches = tuple(
                event
                for event in matching_evidence[0].migration_events
                if event.kind == (
                    "move" if is_typed_move else "renumber"
                )
                and event.source_statute == amendment_id
                and event.source_statute == source.statute_id
                and _path_has_suffix(
                    _normalize_receipt_path_for_comparison(
                        tuple(event.from_address.path)
                    ),
                    resolved_path,
                )
                and bool(source.effective)
                and event.effective == source.effective
            )
            apply_event_from_path = _normalize_receipt_path_for_comparison(
                tuple(apply_migration_event.from_address.path)
            )
            apply_event_to_path = _normalize_receipt_path_for_comparison(
                tuple(apply_migration_event.to_address.path)
            )
            endpoint_scope_mismatch = (
                _path_has_suffix(apply_event_from_path, resolved_path)
                and (
                    apply_event_from_path[:-1]
                    == apply_event_to_path[:-1]
                    if is_typed_move
                    else apply_event_from_path[:-1]
                    != apply_event_to_path[:-1]
                )
            )
            if not event_address_identity_supported:
                reason = (
                    "landed_migration_event_address_identity_unsupported"
                )
            elif endpoint_scope_mismatch:
                reason = "landed_migration_endpoint_scope_mismatch"
            elif not source_matches:
                reason = "landed_migration_event_missing"
            elif len(source_matches) != 1:
                reason = "landed_migration_event_ambiguous"
            elif not _path_has_suffix(
                _normalize_receipt_path_for_comparison(
                    tuple(source_matches[0].to_address.path)
                ),
                _normalize_receipt_path_for_comparison(
                    tuple(resolved_destination_path)
                ),
            ):
                reason = "landed_migration_destination_mismatch"
            elif sum(
                event.event_id == source_matches[0].event_id
                and event.kind == source_matches[0].kind
                and event.from_address == source_matches[0].from_address
                and event.to_address == source_matches[0].to_address
                and event.effective == source_matches[0].effective
                and event.source_statute == source_matches[0].source_statute
                for event in migration_ledger.events
            ) != 1:
                reason = "landed_migration_global_ledger_crosscheck_failed"
            else:
                matches = source_matches
            if reason is None:
                reason = _migration_landed_proof_failure_reason(
                    matching_evidence[0],
                    source_matches[0],
                    op_id=op_id,
                )
            if reason is None:
                binding_reason = _canonical_lo_binding_failure_reason(
                    rop,
                    expected_target_path=resolved_path,
                    source=source,
                    expected_amendment_id=amendment_id,
                    path_hint=path_hint,
                    expected_destination=destination,
                )
                if binding_reason is not None:
                    reason = f"landed_migration_{binding_reason}"
            if reason is None and len(matches) != 1:
                reason = (
                    "landed_migration_event_missing"
                    if not matches
                    else "landed_migration_event_ambiguous"
                )
        if reason is not None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_timeline_export_authority_unresolved_pathology(
                        source_statute=source.statute_id,
                        target_path=resolved_path,
                        op_id=op_id,
                        reason_code=reason,
                        source_clause=source.raw_text,
                    )
                )
            continue
        event = next(iter(matches), None)
        if event is None:
            raise RuntimeError("FI_LANDED_MIGRATION_EVENT_VALIDATION_LOST")
        if rop.op.lo is None:
            raise RuntimeError("FI_LANDED_MIGRATION_VALIDATION_LOST")
        timeline_from = LegalAddress(
            path=_normalize_receipt_path_for_comparison(
                tuple(event.from_address.path)
            )
        )
        timeline_to = LegalAddress(
            path=_normalize_receipt_path_for_comparison(
                tuple(event.to_address.path)
            )
        )
        receipt = matching_evidence[0].write_receipt
        is_absent_source_payload = (
            receipt is not None
            and receipt.recovery_rule_ids
            == (
                FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
            )
        )
        destination_payload = None
        if is_absent_source_payload:
            destination_state = _unique_path_state(
                matching_evidence[0],
                tuple(timeline_to.path),
            )
            if (
                destination_state is None
                or destination_state.after_node is None
            ):
                raise RuntimeError(
                    "FI_LANDED_MIGRATION_ABSENT_SOURCE_STATE_LOST"
                )
            destination_payload = destination_state.after_node
        lo_ops_out.append(
            dc_replace(
                rop.op.lo,
                op_id=f"landed_migration_timeline_{op_id}",
                sequence=matching_evidence[0].apply_sequence,
                action=(
                    StructuralAction.INSERT
                    if is_absent_source_payload
                    else StructuralAction.RENUMBER
                ),
                target=(
                    timeline_to
                    if is_absent_source_payload
                    else timeline_from
                ),
                payload=destination_payload,
                anchor=None,
                destination=(
                    None
                    if is_absent_source_payload
                    else timeline_to
                ),
                move_destination=(
                    rop.op.lo.move_destination
                    if is_typed_move
                    else None
                ),
                text_patch=None,
                source=source,
                group_id=f"finland-johto:{amendment_id}",
                witness_rule_id=(
                    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID
                    if is_absent_source_payload
                    else LANDED_MIGRATION_RULE_ID
                ),
                provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *rop.op.lo.provenance_tags,
                            LANDED_MIGRATION_RULE_ID,
                            *(
                                (
                                    FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
                                )
                                if is_absent_source_payload
                                else ()
                            ),
                        )
                    )
                ),
                execution_authorization=None,
            )
        )
    return frozenset(owned)


def _is_landed_recovery_projection_candidate(
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
) -> bool:
    if (
        len(matching_evidence) != 1
        or matching_evidence[0].write_receipt is None
    ):
        return False
    receipt = matching_evidence[0].write_receipt
    return (
        bool(receipt.recovery_rule_ids)
        and not (
            receipt.action == "renumber"
            and receipt.recovery_rule_ids
            == (
                FI_RENUMBER_DESTINATION_PAYLOAD_ABSENT_SOURCE_RULE_ID,
            )
        )
    )


def _is_part_rebound_section_repeal_candidate(
    rop: ResolvedOp,
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
) -> bool:
    """Identify the exact section-repeal recovery lane owned below."""

    if len(matching_evidence) != 1:
        return False
    receipt = matching_evidence[0].write_receipt
    address = rop.resolved_target_address
    return bool(
        receipt is not None
        and receipt.recovery_rule_ids
        == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
        and rop.resolved_action_type == "REPEAL"
        and address is not None
        and address.special is None
        and bool(address.path)
        and address.path[-1][0] == "section"
    )


def _section_replace_bootstrap_projection_failure_reason(
    rop: ResolvedOp,
    *,
    evidence: AppliedGroupMemberEvidence,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit | None,
    resolved_path: tuple[tuple[str, str], ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Prove one absent exact section was the coarse parent write's only delta."""

    rule = RecoveryKind.SECTION_REPLACE_BOOTSTRAP_GAP_ESTABLISH.value
    template = rop.op.lo
    completeness = rop.payload_completeness
    parent_path = resolved_path[:-1]
    covering_path = receipt.landed_primary_path
    covering_is_ancestor = (
        covering_path is not None
        and len(covering_path) < len(resolved_path)
        and resolved_path[: len(covering_path)] == covering_path
    )
    if (
        evidence.disposition != "APPLIED"
        or audit is None
        or template is None
        or template.parse_witness is None
    ):
        return "landed_bootstrap_write_proof_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return f"landed_bootstrap_{boundary_reason}"
    if (
        rop.resolved_action_type != "REPLACE"
        or not resolved_path
        or resolved_path[-1][0] != "section"
    ):
        return "landed_bootstrap_exact_section_target_invalid"
    if (
        completeness is None
        or completeness.kind != "complete"
        or completeness.tail_policy != "replace_if_target_scope_requires"
    ):
        return "landed_bootstrap_complete_payload_witness_missing"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=resolved_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return f"landed_bootstrap_{binding_reason}"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "replace"
    ):
        return "landed_bootstrap_write_identity_or_action_mismatch"
    if (
        receipt.bound_target_path != resolved_path
        or not covering_is_ancestor
        or receipt.declared_footprint() != (covering_path,)
        or receipt.created_paths
        or receipt.replaced_paths != (covering_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids != (rule,)
        or receipt.fallback_rule_ids
        or receipt.migration_rule_ids
        or evidence.migration_events
        or receipt.divergence_kind is not DivergenceKind.EXPLAINED_BY_RULE
    ):
        return "landed_bootstrap_parent_receipt_account_invalid"
    state_reason = _landed_state_hash_account_failure_reason(receipt, evidence)
    if state_reason is not None:
        return f"landed_bootstrap_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset({rule}),
    )
    if audit_reason is not None:
        return f"landed_bootstrap_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return "landed_bootstrap_parent_audit_not_clean"
    if len(evidence.path_states) != 1:
        return "landed_bootstrap_parent_state_account_invalid"
    parent_state = evidence.path_states[0]
    exact_state = evidence.exact_target_state
    if (
        parent_state.path != covering_path
        or parent_state.before_node is None
        or parent_state.after_node is None
        or exact_state is None
        or exact_state.path != resolved_path
    ):
        return "landed_bootstrap_exact_target_state_missing"
    if exact_state.before_node is not None or exact_state.after_node is None:
        return "landed_bootstrap_exact_target_occupancy_invalid"
    projected_template_payload = (
        strip_native_source_positional_witnesses(template.payload)
        if template.payload is not None
        else None
    )
    projected_landed_payload = strip_native_source_positional_witnesses(
        exact_state.after_node
    )
    if (
        projected_template_payload is None
        or projected_template_payload != projected_landed_payload
        or _has_unproved_semantic_projection_attrs(exact_state.after_node)
    ):
        return "landed_bootstrap_payload_not_canonical_source"
    if covering_path != parent_path:
        if (
            evidence.full_tree_before is None
            or evidence.full_tree_after is None
        ):
            return "landed_bootstrap_full_tree_state_missing"
        if not _proves_exact_full_tree_transition(
            evidence.full_tree_before,
            evidence.full_tree_after,
            target_path=resolved_path,
            action="INSERT",
        ):
            return "landed_bootstrap_full_tree_delta_not_exact"
        return None
    matching_after_indices = tuple(
        index
        for index, child in enumerate(parent_state.after_node.children)
        if child.kind is IRNodeKind.SECTION
        and normalized_label_key(child.label)
        == normalized_label_key(resolved_path[-1][1])
    )
    if len(matching_after_indices) != 1:
        return "landed_bootstrap_exact_target_multiplicity_invalid"
    target_index = matching_after_indices[0]
    if parent_state.after_node.children[target_index] != exact_state.after_node:
        return "landed_bootstrap_payload_not_canonical_source"
    parent_after_target_removed = dc_replace(
        parent_state.after_node,
        children=(
            parent_state.after_node.children[:target_index]
            + parent_state.after_node.children[target_index + 1 :]
        ),
    )
    if parent_after_target_removed != parent_state.before_node:
        return "landed_bootstrap_parent_reconstruction_mismatch"
    return None


def _expired_temporary_section_insert_proof_failure_reason(
    evidence: AppliedGroupMemberEvidence,
    rop: ResolvedOp,
    *,
    target_path: tuple[tuple[str, str], ...],
    path_state: AppliedPathState,
    canonical_payload: IRNode | None,
    source: OperationSource,
) -> str | None:
    """Validate the apply-owned exception to physical INSERT vacancy."""

    proof = evidence.expired_temporary_section_insert_proof
    if proof is None:
        return "missing"
    if type(proof) is not FiExpiredTemporarySectionInsertProof:
        return "carrier_type"
    if proof.target_path != target_path:
        return "target_mismatch"
    if (
        rop.resolved_action_type != "INSERT"
        or rop.op.lo is None
        or rop.op.lo.action is not StructuralAction.INSERT
        or rop.op.lo.applicability
        or rop.op.lo.anchor is not None
        or rop.op.lo.destination is not None
        or rop.op.lo.move_destination is not None
        or rop.op.lo.text_patch is not None
        or rop.op.lo.target_version_dependency is not None
        or source.expires
        or proof.incoming_op_id != (rop.op_id or "")
        or proof.incoming_source_statute != source.statute_id
        or proof.incoming_effective != source.effective
        or not branch_context_from_source(source).is_enacted_default()
    ):
        return "incoming_operation_mismatch"
    temporal_events_frame = evidence.expired_temporary_section_temporal_events_frame
    temporal_selection_account = (
        evidence.expired_temporary_section_temporal_selection_account
    )
    if temporal_events_frame is None or temporal_selection_account is None:
        return "temporal_authority_frame_missing"
    if (
        path_state.before_node is None
        or path_state.before_node.kind is not IRNodeKind.SECTION
        or structural_subtree_hash(path_state.before_node)
        != proof.temporary_owner_payload_hash
    ):
        return "temporary_payload_mismatch"
    if (
        canonical_payload is None
        or canonical_payload.kind is not IRNodeKind.SECTION
        or structural_subtree_hash(canonical_payload)
        != proof.incoming_payload_hash
        or (
            path_state.after_node != canonical_payload
            and (
                path_state.after_node is None
                or not _complete_payload_marker_delta_is_proved(
                    rop,
                    path_state.after_node,
                )
            )
        )
    ):
        return "incoming_payload_mismatch"
    if (
        evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or not _proves_exact_full_tree_transition(
            evidence.full_tree_before,
            evidence.full_tree_after,
            target_path=target_path,
            action="REPLACE",
        )
    ):
        return "full_tree_transition_mismatch"

    history_frame = evidence.expired_temporary_section_history_frame
    base_frame = evidence.expired_temporary_section_base_frame
    migration_frame = evidence.expired_temporary_section_migration_frame
    if (
        history_frame is None
        or base_frame is None
        or migration_frame is None
    ):
        return "live_frame_missing"
    base_index = build_provision_label_index(base_frame)
    base_matches = tuple(
        normalized
        for raw_path in (base_index[("section", normalized_label_key(target_path[-1][1]))] if ("section", normalized_label_key(target_path[-1][1])) in base_index else ())
        if (
            normalized := _normalize_receipt_path_for_comparison(
                tuple(raw_path)
            )
        )
        == target_path
    )
    if base_matches != (target_path,):
        return "base_target_not_unique"

    related_rows: list[_LegalOperation] = []
    for row in history_frame:
        if not row.target.path:
            return "pathless_related_history"
        row_target = (
            _normalize_receipt_path_for_comparison(tuple(row.target.path))
            if row.target.path
            else ()
        )
        row_destination = (
            _normalize_receipt_path_for_comparison(
                tuple(row.destination.path)
            )
            if row.destination is not None and row.destination.path
            else ()
        )
        if not (
            (row_target and paths_related(row_target, target_path))
            or (
                row_destination
                and paths_related(row_destination, target_path)
            )
        ):
            continue
        if (
            row.target.special is not None
            or row.target.root is not None
            or row.target.ordinals
            or row_target != target_path
            or row_destination
            or row.applicability
            or row.anchor is not None
            or row.destination is not None
            or row.move_destination is not None
            or row.text_patch is not None
            or row.target_version_dependency is not None
        ):
            return "related_history_not_exact"
        related_rows.append(row)
    if len(related_rows) != 2:
        return "related_history_population_mismatch"
    underlying_repeal, temporary_owner = related_rows
    underlying_source = underlying_repeal.source
    temporary_source = temporary_owner.source
    if (
        underlying_source is None
        or temporary_source is None
        or underlying_repeal.action is not StructuralAction.REPEAL
        or underlying_repeal.payload is not None
        or underlying_source.expires
        or underlying_repeal.op_id != proof.underlying_repeal_op_id
        or underlying_source.statute_id
        != proof.underlying_repeal_source_statute
        or underlying_source.effective
        != proof.underlying_repeal_effective
        or temporary_owner.op_id != proof.temporary_owner_op_id
        or temporary_owner.action is not proof.temporary_owner_action
        or temporary_source.statute_id
        != proof.temporary_owner_source_statute
        or temporary_source.effective
        != proof.temporary_owner_effective
        or temporary_source.expires != proof.temporary_owner_expires
        or temporary_owner.payload != path_state.before_node
        or not underlying_repeal.op_id.strip()
        or not temporary_owner.op_id.strip()
        or underlying_repeal.op_id == temporary_owner.op_id
        or not branch_context_from_source(
            underlying_source
        ).is_enacted_default()
        or not branch_context_from_source(
            temporary_source
        ).is_enacted_default()
    ):
        return "history_owner_mismatch"
    current_operation = rop.op.lo
    if current_operation is None:
        return "incoming_operation_missing"
    if (
        current_operation.target.path != target_path
        or current_operation.target.special is not None
        or current_operation.target.root is not None
        or current_operation.target.ordinals
    ):
        return "incoming_target_mismatch"

    def _selection_input(operation: _LegalOperation) -> TemporalOperationSelectionInput:
        touched = [operation.target]
        if operation.destination is not None and operation.destination not in touched:
            touched.append(operation.destination)
        return TemporalOperationSelectionInput(
            operation=operation,
            touched_addresses=tuple(touched),
        )

    temporal_selection_operations = (
        underlying_repeal,
        temporary_owner,
        current_operation,
    )
    relevant_temporal_events: dict[str, TemporalEvent] = {}
    for operation in temporal_selection_operations:
        for event in matching_temporal_events_for_op(
            operation,
            tuple(temporal_events_frame),
            target_statute=proof.temporal_target_statute,
            touched_addresses=(operation.target,),
        ):
            relevant_temporal_events[event.event_id] = event
    for event in temporal_events_frame:
        if (
            event.binding_mode is TemporalEventBindingMode.SCOPE_STANDALONE
            and event.scope.target_statute == proof.temporal_target_statute
            and target_path in tuple(
                address.path for address in event.scope.exact_addresses
            )
        ):
            relevant_temporal_events[event.event_id] = event
    rebuilt_temporal_selection_account = build_temporal_event_selection_account(
        tuple(_selection_input(operation) for operation in temporal_selection_operations),
        tuple(relevant_temporal_events.values()),
        target_statute=proof.temporal_target_statute,
    )
    if (
        rebuilt_temporal_selection_account.identity_diagnostics
        or rebuilt_temporal_selection_account.selection_diagnostics
        or rebuilt_temporal_selection_account != temporal_selection_account
    ):
        return "temporal_selection_frame_mismatch"

    def _row_for(operation: _LegalOperation):
        matches = tuple(
            row
            for row in rebuilt_temporal_selection_account.operation_rows
            if row.operation is operation
        )
        return matches[0] if len(matches) == 1 else None

    def _unique_commence(operation: _LegalOperation) -> TemporalEvent | None:
        row = _row_for(operation)
        if row is None or row.invalid_event_ids:
            return None
        matches = tuple(
            event
            for event in row.selected_events
            if event.kind in {"commence", "revive"}
            and event.source is not None
            and operation.source is not None
            and event.source.statute_id == operation.source.statute_id
        )
        return matches[0] if len(matches) == 1 else None

    repeal_commence_event = _unique_commence(underlying_repeal)
    temporary_commence_event = _unique_commence(temporary_owner)
    incoming_commence_event = _unique_commence(current_operation)
    if (
        repeal_commence_event is None
        or temporary_commence_event is None
        or incoming_commence_event is None
    ):
        return "temporal_commencement_not_unique"
    temporary_row = _row_for(temporary_owner)
    if temporary_row is None:
        return "temporal_owner_row_missing"
    expiry_matches = tuple(
        event
        for event in (
            *temporary_row.selected_events,
            *(standalone.event for standalone in rebuilt_temporal_selection_account.standalone_events),
        )
        if event.kind == "expire"
        and event.source is not None
        and event.source.statute_id == temporary_source.statute_id
        and event.scope.exact_addresses == (temporary_owner.target,)
    )
    if len(expiry_matches) != 1:
        return "temporal_expiry_not_unique"
    temporary_expiry_event = expiry_matches[0]
    canonical_repeal_effective = temporal_event_execution_date(
        repeal_commence_event
    )
    canonical_temporary_effective = temporal_event_execution_date(
        temporary_commence_event
    )
    canonical_incoming_effective = temporal_event_execution_date(
        incoming_commence_event
    )
    canonical_temporary_expires = temporal_event_execution_date(
        temporary_expiry_event
    )
    if (
        not canonical_repeal_effective
        or not canonical_temporary_effective
        or not canonical_incoming_effective
        or not canonical_temporary_expires
        or canonical_repeal_effective != underlying_source.effective
        or canonical_temporary_effective != temporary_source.effective
        or canonical_incoming_effective != source.effective
        or canonical_temporary_expires != temporary_source.expires
        or proof.underlying_repeal_effective != canonical_repeal_effective
        or proof.temporary_owner_effective != canonical_temporary_effective
        or proof.incoming_effective != canonical_incoming_effective
        or proof.temporary_owner_expires != canonical_temporary_expires
    ):
        return "temporal_authority_stamp_mismatch"
    try:
        repeal_effective = dt.date.fromisoformat(canonical_repeal_effective)
        temporary_effective = dt.date.fromisoformat(canonical_temporary_effective)
        temporary_expires = dt.date.fromisoformat(canonical_temporary_expires)
        incoming_effective = dt.date.fromisoformat(canonical_incoming_effective)
    except ValueError:
        return "date_invalid"
    if not (
        repeal_effective
        < temporary_effective
        < temporary_expires
        <= incoming_effective
    ):
        return "temporary_window_not_expired"
    if any(
        not event.from_address.path
        or not event.to_address.path
        or
        (
            event.from_address.path
            and paths_related(
                _normalize_receipt_path_for_comparison(
                    tuple(event.from_address.path)
                ),
                target_path,
            )
        )
        or (
            event.to_address.path
            and paths_related(
                _normalize_receipt_path_for_comparison(
                    tuple(event.to_address.path)
                ),
                target_path,
            )
        )
        for event in migration_frame
    ):
        return "related_migration_present"
    return None


def _source_complete_chapter_omission_proof(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    amendment_rops: tuple[ResolvedOp, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SourceCompleteChapterOmissionProof | None, str | None]:
    """Prove the exact direct children omitted by a re-headed chapter source.

    Finland XML wraps a re-headed chapter and every source-owned replacement
    section in one chapter payload even though the canonical operations remain
    a heading facet plus exact section members.  Elaboration records that raw
    source child set in ``PayloadCompletenessWitness``.  This proof consumes
    that typed owner together with the heading member's clean, attrs-complete
    before/after tree account; it never scans the operative formula again.
    """

    witness = rop.payload_completeness
    address = rop.resolved_target_address
    template = rop.op.lo
    if (
        witness is None
        or FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID
        not in witness.reasons
        or rop.resolved_action_type != "REPLACE"
        or rop.target_unit_kind != "chapter"
        or rop.resolved_target_special != "otsikko"
        or address is None
        or address.special is not FacetKind.HEADING
        or address.root is not None
        or address.ordinals
        or not address.path
        or address.path[-1][0] != "chapter"
    ):
        return None, "source_complete_chapter_omission_shape_invalid"
    container_path = _normalize_receipt_path_for_comparison(
        tuple(address.path)
    )
    if (
        witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or template is None
        or template.parse_witness is None
    ):
        return None, "source_complete_chapter_omission_witness_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=container_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_target_special=FacetKind.HEADING,
        expected_template_action=StructuralAction.HEADING_REPLACE,
    )
    if binding_reason is not None:
        return None, f"source_complete_chapter_omission_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "source_complete_chapter_omission_apply_evidence_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return None, f"source_complete_chapter_omission_{boundary_reason}"
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if receipt is None or audit is None:
        return None, "source_complete_chapter_omission_write_proof_missing"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "replace"
        or receipt.bound_target_path != container_path
        or receipt.landed_primary_path is None
        or len(receipt.landed_primary_path) != len(container_path) + 1
        or receipt.landed_primary_path[: len(container_path)]
        != container_path
        or receipt.landed_primary_path[-1][0] != "heading"
        or receipt.declared_footprint() != (receipt.landed_primary_path,)
        or receipt.divergence_kind is not DivergenceKind.PREFIX_OF_LANDED
        or receipt.named_rule_ids()
        or receipt.recovery_rule_ids
        or receipt.fallback_rule_ids
        or receipt.migration_rule_ids
    ):
        return None, "source_complete_chapter_omission_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        evidence,
    )
    if state_reason is not None:
        return None, f"source_complete_chapter_omission_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"source_complete_chapter_omission_{audit_reason}"
    tree_reason = _full_tree_evidence_account_failure_reason(evidence)
    if tree_reason is not None:
        return None, f"source_complete_chapter_omission_{tree_reason}"

    source_payload = rop.muutos_ir
    if (
        source_payload is None
        or source_payload.kind is not IRNodeKind.CHAPTER
        or (
            source_payload.label
            and normalized_label_key(source_payload.label)
            != normalized_label_key(address.path[-1][1])
        )
    ):
        return None, "source_complete_chapter_omission_source_payload_invalid"
    source_child_labels_value = witness.detail.get("source_child_labels")
    if (
        type(source_child_labels_value) is not tuple
        or not source_child_labels_value
        or any(
            type(label) is not str or not label.strip()
            for label in source_child_labels_value
        )
    ):
        return None, "source_complete_chapter_omission_child_account_invalid"
    source_child_labels = {
        normalized_label_key(label)
        for label in source_child_labels_value
    }
    payload_child_labels = {
        normalized_label_key(child.label)
        for child in source_payload.children
        if child.kind is IRNodeKind.SECTION and child.label
    }
    if (
        len(source_child_labels) != len(source_child_labels_value)
        or not payload_child_labels
        or not payload_child_labels.issubset(source_child_labels)
    ):
        return None, "source_complete_chapter_omission_child_account_mismatch"

    before_container = _resolve_canonical_receipt_path(
        evidence.full_tree_before,
        container_path,
    )
    after_container = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        container_path,
    )
    if (
        before_container is None
        or after_container is None
        or before_container.kind is not IRNodeKind.CHAPTER
        or after_container.kind is not IRNodeKind.CHAPTER
    ):
        return None, "source_complete_chapter_omission_container_state_missing"

    def _direct_sections(
        container: IRNode,
    ) -> dict[str, tuple[str, IRNode]] | None:
        result: dict[str, tuple[str, IRNode]] = {}
        for child in container.children:
            if child.kind is not IRNodeKind.SECTION or not child.label:
                continue
            normalized = normalized_label_key(child.label)
            if not normalized or normalized in result:
                return None
            result[normalized] = (child.label, child)
        return result

    before_children = _direct_sections(before_container)
    after_children = _direct_sections(after_container)
    if before_children is None or after_children is None:
        return None, "source_complete_chapter_omission_live_child_identity_invalid"
    # The carrier operation is heading-only.  Its independently captured tree
    # transition must leave every direct section byte-for-byte unchanged; the
    # later exact section groups own the replacement section writes.
    if before_children != after_children:
        return None, "source_complete_chapter_omission_heading_write_touched_children"
    before_child_labels = set(before_children)
    member_inventory_result = _source_complete_chapter_member_inventory_result(
        rop,
        amendment_rops,
        source_child_labels=source_child_labels,
        container_path=container_path,
    )
    if member_inventory_result in {
        FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_DUPLICATE_REASON,
        FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_INCOMPLETE_REASON,
        FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_FRAGMENTARY_REASON,
    }:
        return None, member_inventory_result
    if member_inventory_result == _FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_PROVED:
        return (
            _SourceCompleteChapterOmissionProof(
                container_path=container_path,
                omitted_child_paths=(),
                source=source,
                template=template,
                apply_sequence=evidence.apply_sequence,
                account_rule_id=(
                    FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_ACCOUNT_RULE_ID
                ),
            ),
            None,
        )
    # The source-complete witness can describe either the source-owned
    # replacement subset (old children omitted from the live chapter) or the
    # complete source container (new children not live yet).  Accept only the
    # comparable-set cases.  A mixed overlap would require deciding whether an
    # unmentioned child is a source insertion, repeal, or a separately-owned
    # operation, so it remains a typed refusal rather than a guessed omission.
    if not (
        source_child_labels.issubset(before_child_labels)
        or before_child_labels.issubset(source_child_labels)
    ):
        return None, "source_complete_chapter_omission_child_account_mismatch"
    omitted = tuple(
        (
            *container_path,
            ("section", before_children[label][0]),
        )
        for label in sorted(set(before_children) - source_child_labels)
    )
    return (
        _SourceCompleteChapterOmissionProof(
            container_path=container_path,
            omitted_child_paths=omitted,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def emit_source_complete_chapter_omission_timeline_ops(
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
    source_pathologies_out: list[SourcePathology] | None = None,
    *,
    amendment_rops: tuple[ResolvedOp, ...] = (),
    path_hint: tuple[tuple[str, str], ...] | None = None,
) -> None:
    """Emit exact child repeals proved by a source-complete chapter carrier."""

    if not group_rops:
        return
    group_source = _snapshot_op_source(
        group_rops,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
    )
    evidence_by_rop = {
        id(rop): tuple(
            evidence for evidence in apply_evidence if evidence.rop is rop
        )
        for rop in group_rops
    }
    failures: list[_TimelineExportFailure] = []
    for rop in group_rops:
        witness = rop.payload_completeness
        if (
            witness is None
            or FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID
            not in witness.reasons
            or rop.target_unit_kind != "chapter"
            or rop.resolved_target_special != "otsikko"
        ):
            continue
        source = _timeline_source_for_rop(rop, group_source)
        address = rop.resolved_target_address
        target_path = (
            _normalize_receipt_path_for_comparison(tuple(address.path))
            if address is not None and address.path
            else ()
        )
        matching = evidence_by_rop[id(rop)]
        if len(matching) != 1:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=target_path,
                    source=source,
                    reason_code=(
                        "source_complete_chapter_omission_member_evidence_"
                        "missing_or_ambiguous"
                    ),
                )
            )
            continue
        proof, reason = _source_complete_chapter_omission_proof(
            rop,
            matching[0],
            # An omitted amendment-local inventory is distinct from an
            # explicitly supplied, incomplete inventory.  Preserve the empty
            # value here so the proof helper can retain the legacy typed path
            # only when no census was supplied; falling back to group_rops
            # would make a heading-only group look like a partial census.
            amendment_rops=amendment_rops,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
        )
        if reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=target_path,
                    source=source,
                    reason_code=reason,
                )
            )
            continue
        if proof is None:
            raise RuntimeError(
                "FI_SOURCE_COMPLETE_CHAPTER_OMISSION_PROOF_LOST"
            )
        for child_path in proof.omitted_child_paths:
            child_label = child_path[-1][1]
            lo_ops_out.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "source_complete_chapter_omission_timeline_"
                        f"{rop.op_id or 'unknown'}_section_{child_label}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=child_path),
                    payload=None,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=(
                        FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
                    ),
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,
                                proof.account_rule_id,
                                FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID,
                            )
                        )
                    ),
                    execution_authorization=None,
                    target_version_dependency=None,
                )
            )
    if source_pathologies_out is not None:
        source_pathologies_out.extend(
            build_timeline_export_authority_unresolved_pathology(
                source_statute=failure.source.statute_id,
                target_path=failure.target_path,
                op_id=failure.op_id,
                reason_code=failure.reason_code,
                source_clause=failure.source.raw_text,
            )
            for failure in failures
        )


def _source_complete_chapter_insert_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SourceCompleteChapterInsertProof | None, str | None]:
    """Prove a complete unscoped chapter INSERT landed through one part.

    The Finland structural apply helper may receive a scope-less new chapter
    and merge it into the unique part, so its receipt is bound to
    ``chapter:<label>`` while the observed write is the containing ``part``.
    This proof qualifies that one parent landing from the full before/after
    trees.  It is intentionally narrow: a complete source chapter must be the
    sole new child, the canonical payload must be byte-identical, and every
    sibling must be conserved by the independent tree-transition proof.
    """

    address = rop.resolved_target_address
    witness = rop.payload_completeness
    template = rop.op.lo
    source_payload = rop.muutos_ir
    candidate = (
        rop.resolved_action_type == "INSERT"
        and rop.target_unit_kind == "chapter"
        and address is not None
        and address.special is None
        and len(address.path) == 1
        and address.path[0][0] == "chapter"
        and witness is not None
        and witness.kind == "complete"
        and witness.tail_policy == "replace_if_target_scope_requires"
        and template is not None
        and template.action is StructuralAction.INSERT
        and template.parse_witness is not None
        and source_payload is not None
        and source_payload.kind is IRNodeKind.CHAPTER
        # A complete chapter INSERT that already landed at its exact chapter
        # address belongs to the ordinary exact lane.  This specialized proof
        # owns only the structural-apply shape where the write landed through
        # the containing part and therefore needs a qualified parent path.
        and receipt.landed_primary_path is not None
        and bool(receipt.landed_primary_path)
        and receipt.landed_primary_path[-1][0] == "part"
    )
    if not candidate:
        return None, None

    target_path = _normalize_receipt_path_for_comparison(
        tuple(address.path)
    )
    if (
        not source_payload.label
        or normalized_label_key(source_payload.label)
        != normalized_label_key(target_path[-1][1])
        or not _semantic_ir_equal(template.payload, source_payload)
    ):
        return None, "source_complete_chapter_insert_payload_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.INSERT,
    )
    if binding_reason is not None:
        return None, f"source_complete_chapter_insert_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "source_complete_chapter_insert_apply_evidence_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return None, f"source_complete_chapter_insert_{boundary_reason}"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or receipt.bound_target_path != target_path
        or receipt.landed_primary_path is None
        or not receipt.landed_primary_path
        or receipt.landed_primary_path[-1][0] != "part"
        or receipt.declared_footprint() != (receipt.landed_primary_path,)
        or receipt.created_paths
        or receipt.replaced_paths != (receipt.landed_primary_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.named_rule_ids()
        or receipt.divergence_kind is not DivergenceKind.UNEXPLAINED_DIVERGENCE
    ):
        return None, "source_complete_chapter_insert_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        dc_replace(evidence, exact_target_state=None),
    )
    if state_reason is not None:
        return None, f"source_complete_chapter_insert_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"source_complete_chapter_insert_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return None, "source_complete_chapter_insert_audit_not_clean"
    if len(evidence.path_states) != 1:
        return None, "source_complete_chapter_insert_parent_state_invalid"
    parent_state = evidence.path_states[0]
    parent_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.landed_primary_path)
    )
    if (
        parent_state.path != parent_path
        or parent_state.before_node is None
        or parent_state.after_node is None
        or parent_state.before_node.kind is not IRNodeKind.PART
        or parent_state.after_node.kind is not IRNodeKind.PART
    ):
        return None, "source_complete_chapter_insert_parent_state_invalid"
    before_matches = tuple(
        child
        for child in parent_state.before_node.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    after_matches = tuple(
        child
        for child in parent_state.after_node.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    if before_matches or len(after_matches) != 1:
        return None, "source_complete_chapter_insert_parent_occupancy_invalid"
    qualified_path = (*parent_path, target_path[-1])
    payload = after_matches[0]
    if not _semantic_ir_equal(payload, source_payload) or not _semantic_ir_equal(
        payload,
        template.payload,
    ):
        return None, "source_complete_chapter_insert_payload_mismatch"
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=qualified_path,
        action="INSERT",
    ):
        return None, "source_complete_chapter_insert_full_tree_delta_invalid"
    return (
        _SourceCompleteChapterInsertProof(
            target_path=qualified_path,
            parent_path=parent_path,
            payload=payload,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _source_complete_chapter_insert_base_merge_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SourceCompleteChapterInsertBaseMergeProof | None, str | None]:
    """Prove a complete chapter INSERT replaced one occupied base slot.

    Some Finnish whole-chapter INSERT clauses target an unscoped chapter that
    already exists in the base statute.  The structural apply helper performs
    the named ``container_insert_base_chapter_merge`` transition at the
    unique part-qualified chapter path.  The ordinary exact lane cannot emit
    that row because its canonical target is the bare chapter address.  This
    proof admits only the occupied-slot transition witnessed by the canonical
    complete payload, one clean chapter receipt, and an independent full-tree
    REPLACE proof; it never turns an absent or ambiguous target into an INSERT.
    """

    address = rop.resolved_target_address
    witness = rop.payload_completeness
    template = rop.op.lo
    source_payload = rop.muutos_ir
    landed = (
        _normalize_receipt_path_for_comparison(
            tuple(receipt.landed_primary_path)
        )
        if receipt.landed_primary_path is not None
        else ()
    )
    candidate = (
        rop.resolved_action_type == "INSERT"
        and rop.target_unit_kind == "chapter"
        and address is not None
        and address.special is None
        and not address.root
        and not address.ordinals
        and len(address.path) == 1
        and address.path[0][0] == "chapter"
        and witness is not None
        and witness.kind == "complete"
        and witness.tail_policy == "replace_if_target_scope_requires"
        and template is not None
        and template.action is StructuralAction.INSERT
        and template.parse_witness is not None
        and source_payload is not None
        and source_payload.kind is IRNodeKind.CHAPTER
        and len(landed) == 2
        and landed[-2][0] == "part"
        and landed[-1][0] == "chapter"
    )
    if not candidate:
        return None, None

    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    parent_path = landed[:-1]
    if landed[-1][1] != target_path[-1][1]:
        return None, "source_complete_chapter_insert_base_merge_target_invalid"
    if (
        not source_payload.label
        or normalized_label_key(source_payload.label)
        != normalized_label_key(target_path[-1][1])
        or not _semantic_ir_equal(template.payload, source_payload)
    ):
        return None, "source_complete_chapter_insert_base_merge_payload_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.INSERT,
    )
    if binding_reason is not None:
        return None, f"source_complete_chapter_insert_base_merge_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "source_complete_chapter_insert_base_merge_apply_evidence_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return None, f"source_complete_chapter_insert_base_merge_{boundary_reason}"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or receipt.bound_target_path != target_path
        or receipt.landed_primary_path != landed
        or receipt.declared_footprint() != (landed,)
        or receipt.created_paths
        or receipt.replaced_paths != (landed,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.named_rule_ids()
        or receipt.divergence_kind is not DivergenceKind.UNEXPLAINED_DIVERGENCE
    ):
        return None, "source_complete_chapter_insert_base_merge_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        dc_replace(evidence, exact_target_state=None),
    )
    if state_reason is not None:
        return None, f"source_complete_chapter_insert_base_merge_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"source_complete_chapter_insert_base_merge_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return None, "source_complete_chapter_insert_base_merge_audit_not_clean"
    if len(evidence.path_states) != 1:
        return None, "source_complete_chapter_insert_base_merge_state_invalid"
    state = evidence.path_states[0]
    if (
        state.path != landed
        or state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not IRNodeKind.CHAPTER
        or state.after_node.kind is not IRNodeKind.CHAPTER
        or normalized_label_key(state.before_node.label)
        != normalized_label_key(target_path[-1][1])
        or normalized_label_key(state.after_node.label)
        != normalized_label_key(target_path[-1][1])
    ):
        return None, "source_complete_chapter_insert_base_merge_state_invalid"
    before_parent = _resolve_canonical_receipt_path(
        evidence.full_tree_before,
        parent_path,
    )
    after_parent = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        parent_path,
    )
    if (
        before_parent is None
        or after_parent is None
        or before_parent.kind is not IRNodeKind.PART
        or after_parent.kind is not IRNodeKind.PART
    ):
        return None, "source_complete_chapter_insert_base_merge_parent_invalid"
    before_matches = tuple(
        child
        for child in before_parent.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    after_matches = tuple(
        child
        for child in after_parent.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label)
        == normalized_label_key(target_path[-1][1])
    )
    if len(before_matches) != 1 or len(after_matches) != 1:
        return None, "source_complete_chapter_insert_base_merge_occupancy_invalid"
    payload = after_matches[0]
    if not _semantic_ir_equal(payload, source_payload) or not _semantic_ir_equal(
        payload,
        template.payload,
    ):
        return None, "source_complete_chapter_insert_base_merge_payload_mismatch"
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=landed,
        # INSERT is the authored action, but the named base-merge helper
        # replaces an occupied chapter slot.  Prove that replacement without
        # changing the emitted operation family.
        action="REPLACE",
    ):
        return None, "source_complete_chapter_insert_base_merge_full_tree_delta_invalid"
    return (
        _SourceCompleteChapterInsertBaseMergeProof(
            target_path=landed,
            parent_path=parent_path,
            payload=_stamp_complete_chapter_payload(payload),
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _source_complete_chapter_replace_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_SourceCompleteChapterReplaceProof | None, str | None]:
    """Prove a complete chapter REPLACE landed exactly or through one part.

    A source-complete chapter replacement may be authored at the unqualified
    ``chapter:<label>`` address.  The live statute may store that chapter at
    that exact address or under a unique ``part:<label>`` parent.  The normal
    exact lane handles the former state transition but previously failed to
    account direct children omitted by the complete payload.  This proof
    qualifies both shapes only from the write receipt, the source-complete
    payload witness, and an independent full-tree replacement proof.
    """

    address = rop.resolved_target_address
    witness = rop.payload_completeness
    template = rop.op.lo
    source_payload = rop.muutos_ir
    landed_path = (
        _normalize_receipt_path_for_comparison(
            tuple(receipt.landed_primary_path)
        )
        if receipt.landed_primary_path is not None
        else ()
    )
    target_path = (
        _normalize_receipt_path_for_comparison(tuple(address.path))
        if address is not None
        else ()
    )
    exact_landing = landed_path == target_path
    part_landing = (
        bool(landed_path)
        and landed_path[-1][0] == "chapter"
        and len(landed_path) >= 2
        and landed_path[-2][0] == "part"
    )
    candidate = (
        rop.resolved_action_type == "REPLACE"
        and rop.target_unit_kind == "chapter"
        and address is not None
        and address.special is None
        and len(address.path) == 1
        and address.path[0][0] == "chapter"
        and witness is not None
        and witness.kind == "complete"
        and witness.tail_policy == "replace_if_target_scope_requires"
        and template is not None
        and template.action is StructuralAction.REPLACE
        and template.parse_witness is not None
        and source_payload is not None
        and source_payload.kind is IRNodeKind.CHAPTER
        and receipt.landed_primary_path is not None
        and bool(receipt.landed_primary_path)
        and receipt.landed_primary_path[-1][0] == "chapter"
        and (exact_landing or part_landing)
    )
    if not candidate:
        return None, None

    parent_path = landed_path[:-1]
    if (
        not source_payload.label
        or normalized_label_key(source_payload.label)
        != normalized_label_key(target_path[-1][1])
        or template.payload != source_payload
    ):
        return None, "source_complete_chapter_replace_payload_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.REPLACE,
    )
    if binding_reason is not None:
        return None, f"source_complete_chapter_replace_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "source_complete_chapter_replace_apply_evidence_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return None, f"source_complete_chapter_replace_{boundary_reason}"
    landed_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.landed_primary_path)
    )
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "replace"
        or receipt.bound_target_path != target_path
        or receipt.landed_primary_path != landed_path
        or receipt.declared_footprint() != (receipt.landed_primary_path,)
        or receipt.created_paths
        or receipt.replaced_paths != (receipt.landed_primary_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.named_rule_ids()
        or receipt.divergence_kind
        is not (
            DivergenceKind.EXACT_MATCH
            if exact_landing
            else DivergenceKind.UNEXPLAINED_DIVERGENCE
        )
    ):
        return None, "source_complete_chapter_replace_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        dc_replace(evidence, exact_target_state=None),
    )
    if state_reason is not None:
        return None, f"source_complete_chapter_replace_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"source_complete_chapter_replace_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return None, "source_complete_chapter_replace_audit_not_clean"
    if len(evidence.path_states) != 1:
        return None, "source_complete_chapter_replace_parent_state_invalid"
    source_child_labels_value = witness.detail.get("source_child_labels")
    if (
        type(source_child_labels_value) is not tuple
        or not source_child_labels_value
        or any(
            type(label) is not str or not label.strip()
            for label in source_child_labels_value
        )
    ):
        return None, "source_complete_chapter_replace_child_account_invalid"
    source_child_labels = {
        normalized_label_key(label) for label in source_child_labels_value
    }
    payload_child_labels = {
        normalized_label_key(child.label)
        for child in source_payload.children
        if child.kind is IRNodeKind.SECTION and child.label
    }
    if (
        len(source_child_labels) != len(source_child_labels_value)
        or payload_child_labels != source_child_labels
    ):
        return None, "source_complete_chapter_replace_child_account_mismatch"
    parent_state = evidence.path_states[0]
    if (
        parent_state.path != landed_path
        or parent_state.before_node is None
        or parent_state.after_node is None
        or parent_state.before_node.kind is not IRNodeKind.CHAPTER
        or parent_state.after_node.kind is not IRNodeKind.CHAPTER
        or normalized_label_key(parent_state.before_node.label)
        != normalized_label_key(target_path[-1][1])
        or normalized_label_key(parent_state.after_node.label)
        != normalized_label_key(target_path[-1][1])
    ):
        return None, "source_complete_chapter_replace_parent_state_invalid"
    if exact_landing:
        before_node = parent_state.before_node
        after_node = parent_state.after_node
        qualified_path = target_path
    else:
        before_parent = _resolve_canonical_receipt_path(
            evidence.full_tree_before,
            parent_path,
        )
        after_parent = _resolve_canonical_receipt_path(
            evidence.full_tree_after,
            parent_path,
        )
        if (
            before_parent is None
            or after_parent is None
            or before_parent.kind is not IRNodeKind.PART
            or after_parent.kind is not IRNodeKind.PART
        ):
            return None, "source_complete_chapter_replace_parent_state_invalid"
        before_matches = tuple(
            child
            for child in before_parent.children
            if child.kind is IRNodeKind.CHAPTER
            and normalized_label_key(child.label)
            == normalized_label_key(target_path[-1][1])
        )
        after_matches = tuple(
            child
            for child in after_parent.children
            if child.kind is IRNodeKind.CHAPTER
            and normalized_label_key(child.label)
            == normalized_label_key(target_path[-1][1])
        )
        if len(before_matches) != 1 or len(after_matches) != 1:
            return None, "source_complete_chapter_replace_parent_occupancy_invalid"
        qualified_path = (*parent_path, target_path[-1])
        before_node = before_matches[0]
        after_node = after_matches[0]
    payload = after_node
    if payload != source_payload or payload != template.payload:
        return None, "source_complete_chapter_replace_payload_mismatch"
    omitted_child_paths = tuple(
        (
            *qualified_path,
            ("section", child.label),
        )
        for child in before_node.children
        if child.kind is IRNodeKind.SECTION
        and child.label
        and normalized_label_key(child.label) not in source_child_labels
    )
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=qualified_path,
        action="REPLACE",
    ):
        return None, "source_complete_chapter_replace_full_tree_delta_invalid"
    return (
        _SourceCompleteChapterReplaceProof(
            target_path=qualified_path,
            parent_path=parent_path,
            omitted_child_paths=omitted_child_paths,
            payload=_stamp_complete_chapter_payload(payload),
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _unscoped_chapter_repeal_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_UnscopedChapterRepealProof | None, str | None]:
    """Prove an unscoped whole-chapter REPEAL landed through one part.

    Container repeal is a legitimate parent landing: deleting a chapter changes
    the containing part's child sequence, so the identity-pruned diff reports
    only that part.  The canonical operation still owns the unscoped chapter
    target.  Admit the qualified chapter row only when the receipt/audit account
    is clean, the parent has exactly one matching chapter before and none after,
    and an independent whole-tree transition proves that exact repeal.
    """

    address = rop.resolved_target_address
    template = rop.op.lo
    candidate = (
        rop.resolved_action_type == "REPEAL"
        and rop.target_unit_kind == "chapter"
        and address is not None
        and address.special is None
        and not address.root
        and not address.ordinals
        and len(address.path) == 1
        and address.path[0][0] == "chapter"
        and template is not None
        and template.action is StructuralAction.REPEAL
        and template.parse_witness is not None
        and receipt.landed_primary_path is not None
        and bool(receipt.landed_primary_path)
        and receipt.landed_primary_path[-1][0] == "part"
    )
    if not candidate:
        return None, None

    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    parent_path = _normalize_receipt_path_for_comparison(
        tuple(receipt.landed_primary_path)
    )
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.REPEAL,
    )
    if binding_reason is not None:
        return None, f"unscoped_chapter_repeal_{binding_reason}"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "unscoped_chapter_repeal_apply_evidence_missing"
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return None, f"unscoped_chapter_repeal_{boundary_reason}"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "repeal"
        or receipt.bound_target_path != target_path
        or receipt.declared_footprint() != (parent_path,)
        or receipt.landed_primary_path != parent_path
        or receipt.created_paths
        or receipt.replaced_paths != (parent_path,)
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.named_rule_ids()
        or receipt.divergence_kind is not DivergenceKind.UNEXPLAINED_DIVERGENCE
    ):
        return None, "unscoped_chapter_repeal_receipt_invalid"
    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        dc_replace(evidence, exact_target_state=None),
    )
    if state_reason is not None:
        return None, f"unscoped_chapter_repeal_{state_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return None, f"unscoped_chapter_repeal_{audit_reason}"
    if audit.audit_status != "clean" or audit.matched_rule_ids:
        return None, "unscoped_chapter_repeal_audit_not_clean"
    if len(evidence.path_states) != 1:
        return None, "unscoped_chapter_repeal_parent_state_invalid"
    parent_state = evidence.path_states[0]
    if (
        parent_state.path != parent_path
        or parent_state.before_node is None
        or parent_state.after_node is None
        or parent_state.before_node.kind is not IRNodeKind.PART
        or parent_state.after_node.kind is not IRNodeKind.PART
    ):
        return None, "unscoped_chapter_repeal_parent_state_invalid"
    chapter_label = normalized_label_key(target_path[-1][1])
    before_matches = tuple(
        child
        for child in parent_state.before_node.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label) == chapter_label
    )
    after_matches = tuple(
        child
        for child in parent_state.after_node.children
        if child.kind is IRNodeKind.CHAPTER
        and normalized_label_key(child.label) == chapter_label
    )
    if len(before_matches) != 1 or after_matches:
        return None, "unscoped_chapter_repeal_parent_occupancy_invalid"
    qualified_path = (*parent_path, target_path[-1])
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=qualified_path,
        action="REPEAL",
    ):
        return None, "unscoped_chapter_repeal_full_tree_delta_invalid"
    return (
        _UnscopedChapterRepealProof(
            target_path=qualified_path,
            parent_path=parent_path,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _part_rebound_section_repeal_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    receipt: WriteReceipt | None,
    audit: ObservedWriteAudit | None,
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> tuple[_PartReboundSectionRepealProjectionProof | None, str | None]:
    """Prove a whole-section REPEAL whose apply diff is its part/chapter host.

    The canonical FI operation remains the unscoped chapter/section address.
    Apply owns the explicit-scope part-container rebind marker; this projector
    consumes that marker plus the exact before/after tree transition to publish
    the qualified physical target.  No target is recovered from Swedish text,
    the oracle, or the remaining parent node.
    """

    if receipt is None or audit is None:
        return None, "part_rebound_section_repeal_apply_evidence_invalid"
    address = rop.resolved_target_address
    template = rop.op.lo
    candidate = (
        rop.resolved_action_type == "REPEAL"
        and rop.targets_whole_unit("section")
        and address is not None
        and address.special is None
        and bool(address.path)
        and address.path[-1][0] == "section"
        and template is not None
        and template.action is StructuralAction.REPEAL
        and template.parse_witness is not None
        and receipt.recovery_rule_ids
        == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
    )
    if not candidate:
        return None, None

    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    qualified_path = receipt.bound_target_path
    if (
        qualified_path is None
        or len(qualified_path) != len(target_path) + 1
        or qualified_path[0][0] != "part"
        or not qualified_path[0][1]
        or qualified_path[1:] != target_path
    ):
        return None, "part_rebound_section_repeal_target_binding_invalid"
    if (
        evidence.disposition != "APPLIED"
        or evidence.migration_events
        or _mutation_boundary_failure_reason(evidence) is not None
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
    ):
        return None, "part_rebound_section_repeal_apply_evidence_invalid"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
        expected_template_action=StructuralAction.REPEAL,
    )
    if binding_reason is not None:
        return None, f"part_rebound_section_repeal_{binding_reason}"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "repeal"
        or receipt.bound_target_path != qualified_path
        or receipt.landed_primary_path != qualified_path
        or receipt.declared_footprint() != (qualified_path,)
        or receipt.created_paths
        or receipt.replaced_paths
        or receipt.removed_paths
        or (
            receipt.consumed_paths != (qualified_path,)
            and receipt.placeholder_created_paths != (qualified_path,)
        )
        or (
            receipt.consumed_paths == (qualified_path,)
            and receipt.placeholder_created_paths
        )
        or receipt.renumbered_paths
        or receipt.placeholder_consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or audit.observed_changed_paths != (qualified_path,)
        or audit.receipt_declared_paths != (qualified_path,)
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
        or audit.audit_status != "clean"
    ):
        return None, "part_rebound_section_repeal_receipt_account_invalid"
    if _landed_state_hash_account_failure_reason(receipt, evidence) is not None:
        return None, "part_rebound_section_repeal_state_hash_invalid"
    if _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset({FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID}),
    ) is not None:
        return None, "part_rebound_section_repeal_audit_account_invalid"
    placeholder_landed = receipt.placeholder_created_paths == (qualified_path,)
    after_target = _resolve_canonical_ir_path(
        evidence.full_tree_after,
        qualified_path,
    )
    if placeholder_landed and (
        after_target is None
        or after_target.attrs.get("lawvm_repeal_placeholder") != "1"
    ):
        return None, "part_rebound_section_repeal_placeholder_witness_invalid"
    if not _proves_exact_full_tree_transition(
        evidence.full_tree_before,
        evidence.full_tree_after,
        target_path=qualified_path,
        action="REPEAL",
        repeal_placeholder_landed=placeholder_landed,
    ):
        return None, "part_rebound_section_repeal_full_tree_delta_invalid"
    return (
        _PartReboundSectionRepealProjectionProof(
            target_path=qualified_path,
            source=source,
            template=template,
            apply_sequence=evidence.apply_sequence,
        ),
        None,
    )


def _root_reparent_heading_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    source: OperationSource,
    amendment_id: str,
) -> tuple[_LegalOperation | None, str | None]:
    """Project a source-owned heading after a proven root-to-chapter move.

    A historical flat base can keep a commencement section at the body root
    while a later source body places that same section under a chapter.  The
    apply seam records the structural move as a root replacement, so the
    ordinary recovery emitter cannot safely use its empty landed path.  This
    proof binds the authored heading, exact target state, root replacement
    receipt, and full-tree occupancy before emitting a timeline section
    replacement.  It never creates a heading from oracle text.
    """

    address = rop.resolved_target_address
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    exact = evidence.exact_target_state
    template = rop.op.lo
    if (
        rop.resolved_action_type != "INSERT"
        or address is None
        or address.special is not FacetKind.HEADING
        or not address.path
        or address.path[-1][0] != "section"
        or receipt is None
        or audit is None
        or template is None
        or template.parse_witness is None
        or exact is None
        or evidence.disposition != "APPLIED"
        or evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "insert"
        or receipt.bound_target_path
        != _normalize_receipt_path_for_comparison(tuple(address.path))
        or receipt.landed_primary_path != ()
        or receipt.declared_footprint() != ((),)
        or receipt.replaced_paths != ((),)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or receipt.recovery_rule_ids
        != (RecoveryKind.SECTION_MATERIALIZATION_ROOT_MOVE_DESTINATION_REBIND.value,)
        or audit.audit_status != "clean"
        or audit.receipt_declared_paths != receipt.declared_footprint()
        or audit.observed_changed_paths != receipt.declared_footprint()
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
        or exact.path
        != _normalize_receipt_path_for_comparison(tuple(address.path))
        or exact.before_node is not None
        or exact.after_node is None
        or exact.after_node.kind is not IRNodeKind.SECTION
    ):
        return None, None

    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    before = evidence.full_tree_before
    after = evidence.full_tree_after
    if len(evidence.migration_events) != 1:
        return None, "root_reparent_heading_migration_event_account_invalid"
    migration = evidence.migration_events[0]
    if (
        migration.kind != "move"
        or _normalize_receipt_path_for_comparison(tuple(migration.to_address.path))
        != target_path
        or normalized_label_key(migration.from_address.path[-1][1])
        != normalized_label_key(target_path[-1][1])
        or migration.source_statute != amendment_id
    ):
        return None, "root_reparent_heading_migration_event_mismatch"
    if (
        _resolve_canonical_receipt_path(before, target_path) is not None
        or _resolve_canonical_receipt_path(after, target_path) != exact.after_node
    ):
        return None, "root_reparent_heading_target_state_mismatch"

    target_label = normalized_label_key(target_path[-1][1])

    def section_count(tree: IRNode) -> int:
        count = (
            1
            if tree.kind is IRNodeKind.SECTION
            and normalized_label_key(tree.label) == target_label
            else 0
        )
        return count + sum(section_count(child) for child in tree.children)

    if section_count(before) != 1 or section_count(after) != 1:
        return None, "root_reparent_heading_occupancy_not_unique"
    canonical_heading = _canonical_exact_heading_payload(rop)
    after_headings = tuple(
        child
        for child in exact.after_node.children
        if child.kind is IRNodeKind.HEADING
    )
    if canonical_heading is None or after_headings != (canonical_heading,):
        return None, "root_reparent_heading_payload_mismatch"

    return (
        dc_replace(
            template,
            op_id=(
                "root_reparent_heading_timeline_"
                f"{rop.op_id or 'unknown'}"
            ),
            sequence=evidence.apply_sequence,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target_path),
            payload=exact.after_node,
            anchor=None,
            destination=None,
            move_destination=None,
            text_patch=None,
            source=source,
            group_id=f"finland-johto:{amendment_id}",
            witness_rule_id=FI_ROOT_REPARENT_HEADING_PROJECTION_RULE_ID,
            provenance_tags=tuple(
                dict.fromkeys(
                    (
                        *template.provenance_tags,
                        FI_ROOT_REPARENT_HEADING_PROJECTION_RULE_ID,
                    )
                )
            ),
            execution_authorization=None,
            target_version_dependency=None,
        ),
        None,
    )


def _mixed_scope_idempotent_child_projection(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    group_rops: list[ResolvedOp],
    evidence_by_rop: dict[int, tuple[AppliedGroupMemberEvidence, ...]],
    source: OperationSource,
    amendment_id: str,
) -> tuple[_LegalOperation | None, str | None]:
    """Project a typed same-wave child no-op without inventing a write.

    FI clauses can carry one sparse section payload together with explicit
    heading/subsection INSERT members.  The parent member lands the child
    first; the explicit child then correctly returns ``NO_APPLY_PASS``.  A
    no-op is not enough to authorize a timeline row by itself, so this helper
    requires an earlier applied sibling whose before/after roots prove that it
    introduced the exact source-owned child.  The emitted row is a projection
    of that already-landed state and retains the authored action/provenance.
    """

    if (
        evidence.disposition != "NO_APPLY_PASS"
        or evidence.full_tree_before is None
        or evidence.full_tree_after is None
        or evidence.full_tree_before != evidence.full_tree_after
        or evidence.boundary_account.disposition
        is not FiMutationBoundaryDisposition.CLEAR
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or rop.op.lo is None
        or rop.op.lo.parse_witness is None
    ):
        return None, None

    address = rop.resolved_target_address
    if (
        address is None
        or address.root is not None
        or address.ordinals
        or not address.path
    ):
        return None, None
    target_path = _normalize_receipt_path_for_comparison(tuple(address.path))
    section_index = next(
        (
            index
            for index, (kind, _label) in enumerate(target_path)
            if kind == "section"
        ),
        None,
    )
    if section_index is None:
        return None, None
    section_path = target_path[: section_index + 1]
    is_heading = (
        address.special is FacetKind.HEADING
        and rop.resolved_target_special == "otsikko"
        and target_path[-1][0] == "section"
    )
    is_subsection = (
        address.special is None
        and target_path[-1][0] == "subsection"
        and rop.resolved_target_subsection_label is not None
    )
    if not (is_heading or is_subsection):
        return None, None

    after_section = _resolve_canonical_receipt_path(
        evidence.full_tree_after,
        section_path,
    )
    if (
        after_section is None
        or after_section.kind is not IRNodeKind.SECTION
    ):
        return None, "mixed_scope_noop_section_state_missing"

    if is_heading:
        canonical_payload = _canonical_exact_heading_payload(rop)
        after_headings = tuple(
            child
            for child in after_section.children
            if child.kind is IRNodeKind.HEADING
        )
        if (
            canonical_payload is None
            or len(after_headings) != 1
            or after_headings[0] != canonical_payload
        ):
            return None, "mixed_scope_noop_heading_payload_mismatch"
        target_payload = after_section
        projected_target = section_path
    else:
        canonical_payload = rop.amend_sub_ir
        if (
            canonical_payload is None
            or canonical_payload.kind is not IRNodeKind.SUBSECTION
            or _norm_num_token(str(canonical_payload.label or ""))
            != _norm_num_token(target_path[-1][1])
        ):
            return None, "mixed_scope_noop_subsection_payload_missing"
        landed_child = _resolve_canonical_receipt_path(
            evidence.full_tree_after,
            target_path,
        )
        if landed_child != canonical_payload:
            return None, "mixed_scope_noop_subsection_payload_mismatch"
        target_payload = landed_child
        projected_target = target_path

    owner_found = False
    owner_before_target: IRNode | None = None
    for owner in group_rops:
        if owner is rop:
            continue
        owner_evidence_items = (evidence_by_rop[id(owner)] if id(owner) in evidence_by_rop else ())
        if len(owner_evidence_items) != 1:
            continue
        owner_evidence = owner_evidence_items[0]
        if (
            owner_evidence.disposition != "APPLIED"
            or owner_evidence.apply_sequence >= evidence.apply_sequence
            or owner_evidence.full_tree_before is None
            or owner_evidence.full_tree_after is None
            or owner_evidence.full_tree_after != evidence.full_tree_before
            or owner_evidence.boundary_account.disposition
            is not FiMutationBoundaryDisposition.CLEAR
        ):
            continue
        owner_address = owner.resolved_target_address
        if owner_address is None or not owner_address.path:
            continue
        owner_path = _normalize_receipt_path_for_comparison(
            tuple(owner_address.path)
        )
        if owner_path != section_path and not (
            len(owner_path) > len(section_path)
            and owner_path[: len(section_path)] == section_path
        ):
            continue
        owner_before_section = _resolve_canonical_receipt_path(
            owner_evidence.full_tree_before,
            section_path,
        )
        owner_after_section = _resolve_canonical_receipt_path(
            owner_evidence.full_tree_after,
            section_path,
        )
        if (
            owner_before_section is None
            or owner_after_section is None
            or owner_before_section.kind is not IRNodeKind.SECTION
            or owner_after_section.kind is not IRNodeKind.SECTION
        ):
            continue
        if is_heading:
            before_headings = tuple(
                child
                for child in owner_before_section.children
                if child.kind is IRNodeKind.HEADING
            )
            after_headings = tuple(
                child
                for child in owner_after_section.children
                if child.kind is IRNodeKind.HEADING
            )
            if before_headings or after_headings != (canonical_payload,):
                continue
            owner_before_target = owner_before_section
        else:
            owner_before_target = _resolve_canonical_receipt_path(
                owner_evidence.full_tree_before,
                target_path,
            )
            owner_after_target = _resolve_canonical_receipt_path(
                owner_evidence.full_tree_after,
                target_path,
            )
            if owner_after_target != canonical_payload:
                continue
            if owner_before_target == canonical_payload:
                continue
        owner_found = True
        break
    if not owner_found:
        return None, "mixed_scope_noop_owner_transition_unproved"

    template = rop.op.lo
    projected_action = (
        StructuralAction.REPLACE
        if is_heading or owner_before_target is not None
        else StructuralAction.INSERT
    )
    return (
        dc_replace(
            template,
            op_id=(
                "mixed_scope_idempotent_child_timeline_"
                f"{rop.op_id or 'unknown'}"
            ),
            sequence=evidence.apply_sequence,
            action=projected_action,
            target=LegalAddress(path=projected_target),
            payload=target_payload,
            anchor=None,
            destination=None,
            move_destination=None,
            text_patch=None,
            source=source,
            group_id=f"finland-johto:{amendment_id}",
            witness_rule_id=FI_MIXED_SCOPE_IDEMPOTENT_CHILD_PROJECTION_RULE_ID,
            provenance_tags=tuple(
                dict.fromkeys(
                    (
                        *template.provenance_tags,
                        FI_MIXED_SCOPE_IDEMPOTENT_CHILD_PROJECTION_RULE_ID,
                    )
                )
            ),
            execution_authorization=None,
        ),
        None,
    )


def _exact_true_removal_audit_authorizes(
    *,
    resolved_action_type: str,
    target: LegalAddress | None,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    target_state: AppliedPathState | None,
    target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Authorize the parent-host audit mapping only for exact true removals.

    The passive audit observes the changed parent host; its named rule maps
    that observation back to the consumed child.  The exporter may consume
    that qualified audit only when the receipt, the retained target state and
    the canonical target all describe the same payloadless whole-target
    removal.  A subsection or tombstone-consuming repeal never qualifies.
    """

    if resolved_action_type != "REPEAL" or target is None or not target_path:
        return False
    if target.special is not None:
        return False
    leaf_kind = target_path[-1][0]
    if leaf_kind == "section":
        pass
    elif leaf_kind == "paragraph" and target.leaf_kind() == "item":
        pass
    else:
        return False
    if (
        receipt.action != "repeal"
        or receipt.bound_target_path != target_path
        or receipt.consumed_paths != (target_path,)
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.created_paths
        or receipt.replaced_paths
        or receipt.removed_paths
        or receipt.renumbered_paths
    ):
        return False
    if (
        target_state is None
        or target_state.path != target_path
        or target_state.before_node is None
        or target_state.after_node is not None
    ):
        return False
    return (
        audit.audit_status == "qualified"
        and audit.matched_rule_ids == (CONSUMED_CHILD_PARENT_HOST_RULE_ID,)
    )


def emit_landed_exact_timeline_ops(
    group_rops: list[ResolvedOp],
    apply_evidence: tuple[AppliedGroupMemberEvidence, ...],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
    source_pathologies_out: list[SourcePathology] | None = None,
    *,
    path_hint: tuple[tuple[str, str], ...] | None = None,
    skip_op_ids: frozenset[str] = frozenset(),
    source_model: "AmendmentSourceModel | None" = None,
    member_emission_captures_out: list[FiAppliedMemberEmissionCapture] | None = None,
) -> frozenset[str]:
    """Project exact landed writes whose receipt path is their whole mutation."""

    if not group_rops:
        return frozenset()
    scoped_commencement = (
        source_model.scoped_commencement_effective_overrides(amendment_id)
        if source_model is not None else None
    )
    group_source = _snapshot_op_source(
        group_rops,
        amendment_id,
        source_title,
        amendment_issue_date,
        amendment_effective_date,
    )
    rows: list[_LegalOperation] = []
    failures: list[_TimelineExportFailure] = []
    action_by_name = {
        "REPLACE": StructuralAction.REPLACE,
        "INSERT": StructuralAction.INSERT,
        "REPEAL": StructuralAction.REPEAL,
    }
    evidence_by_rop = {
        id(rop): tuple(
            evidence for evidence in apply_evidence if evidence.rop is rop
        )
        for rop in group_rops
    }
    paired_facet_rules_by_parent: dict[str, tuple[str, ...]] = {}
    paired_facet_ids: set[str] = set()
    for section_rop in group_rops:
        section_id = section_rop.op_id or ""
        if not section_id or section_id in skip_op_ids:
            continue
        section_address = section_rop.resolved_target_address
        if (
            section_address is None
            or section_address.special is not None
            or not section_address.path
            or section_address.path[-1][0] != "section"
        ):
            continue
        matching = evidence_by_rop[id(section_rop)]
        if len(matching) != 1:
            continue
        section_evidence = matching[0]
        section_path = _normalize_receipt_path_for_comparison(
            tuple(section_address.path)
        )
        complete_ids = _complete_section_facet_noop_member_ids(
            section_rop,
            section_evidence,
            group_rops,
            apply_evidence,
            section_path=section_path,
        )
        fragmentary_ids = _fragmentary_section_facet_noop_member_ids(
            section_rop,
            section_evidence,
            group_rops,
            apply_evidence,
            section_path=section_path,
        )
        owned_facet_ids = frozenset(
            op_id
            for op_id in (*complete_ids, *fragmentary_ids)
            if op_id and op_id not in skip_op_ids
        )
        if not owned_facet_ids:
            continue
        paired_facet_ids.update(owned_facet_ids)
        paired_rules: list[str] = []
        if complete_ids & owned_facet_ids:
            paired_rules.append(FI_COMPLETE_SECTION_FACET_NOOP_ACCOUNT_RULE_ID)
        if fragmentary_ids & owned_facet_ids:
            paired_rules.append(FI_FRAGMENTARY_SECTION_FACET_NOOP_ACCOUNT_RULE_ID)
        paired_facet_rules_by_parent[section_id] = tuple(paired_rules)
    effective_skip_op_ids = frozenset(
        (*skip_op_ids, *paired_facet_ids)
    )
    lane_applicable = any(
        (rop.op_id or "") not in effective_skip_op_ids
        and
        len(matching) == 1
        and (
            (
                matching[0].write_receipt is not None
                and matching[0].write_audit is not None
                and not matching[0].write_receipt.recovery_rule_ids
            )
            or (
                matching[0].write_receipt is not None
                and matching[0].write_audit is not None
                and matching[0].write_receipt.recovery_rule_ids
                == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
                and rop.resolved_action_type == "REPEAL"
                and rop.resolved_target_address is not None
                and rop.resolved_target_address.special is None
                and rop.resolved_target_address.path
                and rop.resolved_target_address.path[-1][0] == "section"
            )
            or (
                matching[0].disposition == "NO_APPLY_PASS"
                and matching[0].full_tree_before is not None
                and matching[0].full_tree_after is not None
                and matching[0].full_tree_before == matching[0].full_tree_after
                and rop.resolved_target_address is not None
                and (
                    rop.resolved_target_address.special is FacetKind.HEADING
                    or (
                        rop.resolved_target_address.special is None
                        and rop.resolved_target_address.path
                        and rop.resolved_target_address.path[-1][0]
                        == "subsection"
                    )
                )
            )
        )
        for rop, matching in (
            (rop, evidence_by_rop[id(rop)]) for rop in group_rops
        )
    )
    if not lane_applicable:
        return frozenset()
    owned: set[str] = set(paired_facet_ids)
    for group_sequence, rop in enumerate(group_rops, start=1):
        op_id = rop.op_id or ""
        if op_id in effective_skip_op_ids:
            continue
        owned.add(op_id)
        matching = evidence_by_rop[id(rop)]
        source = _timeline_source_for_rop(rop, group_source)
        address = rop.resolved_target_address
        resolved_path = (
            _normalize_receipt_path_for_comparison(tuple(address.path))
            if address is not None and address.path
            else ()
        )
        if _is_landed_recovery_projection_candidate(matching) and not (
            _is_part_rebound_section_repeal_candidate(rop, matching)
        ):
            continue
        if len(matching) != 1:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=resolved_path,
                    source=source,
                    reason_code=(
                        "landed_exact_member_evidence_missing_or_ambiguous"
                    ),
                )
            )
            continue
        evidence = matching[0]
        mixed_scope_projection, mixed_scope_reason = (
            _mixed_scope_idempotent_child_projection(
                rop,
                evidence,
                group_rops=group_rops,
                evidence_by_rop=evidence_by_rop,
                source=source,
                amendment_id=amendment_id,
            )
        )
        if mixed_scope_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=resolved_path,
                    source=source,
                    reason_code=mixed_scope_reason,
                )
            )
            continue
        if mixed_scope_projection is not None:
            rows.append(mixed_scope_projection)
            continue
        # Evidence has been matched against the original apply carrier.  From
        # this point onward the timeline seam consumes a semantic-only copy;
        # source witnesses remain available to the apply/recovery account but
        # cannot influence legal-state payload identity.
        rop = _timeline_semantic_rop(rop)
        receipt = evidence.write_receipt
        audit = evidence.write_audit
        if receipt is None or audit is None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=resolved_path,
                    source=source,
                    reason_code="landed_exact_member_write_proof_missing",
                )
            )
            continue
        part_rebound_section_repeal_proof, part_rebound_section_repeal_reason = (
            _part_rebound_section_repeal_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if part_rebound_section_repeal_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path or resolved_path
                    ),
                    source=source,
                    reason_code=part_rebound_section_repeal_reason,
                )
            )
            continue
        if part_rebound_section_repeal_proof is not None:
            proof = part_rebound_section_repeal_proof
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "part_rebound_section_repeal_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    # Preserve the canonical source operation order.  The
                    # apply sequence is local to one replay group and cannot
                    # order effects across the amendment's groups.
                    sequence=proof.template.sequence,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=proof.target_path),
                    payload=None,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
                                proof.rule_id,
                            )
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                    target_version_dependency=None,
                )
            )
            continue
        source_complete_chapter_proof, source_complete_chapter_reason = (
            _source_complete_chapter_insert_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if source_complete_chapter_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path
                        or _normalize_receipt_path_for_comparison(
                            tuple(rop.resolved_target_address.path)
                        )
                        if rop.resolved_target_address is not None
                        else ()
                    ),
                    source=source,
                    reason_code=source_complete_chapter_reason,
                )
            )
            continue
        if source_complete_chapter_proof is not None:
            proof = source_complete_chapter_proof
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "source_complete_chapter_insert_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    snapshot_ownership=_named_history_export_snapshot_ownership(
                        proof.payload,
                        rop,
                    ),
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                proof.rule_id,
                            )
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                )
            )
            continue
        source_complete_chapter_base_merge_proof, source_complete_chapter_base_merge_reason = (
            _source_complete_chapter_insert_base_merge_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if source_complete_chapter_base_merge_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path
                        or _normalize_receipt_path_for_comparison(
                            tuple(rop.resolved_target_address.path)
                        )
                        if rop.resolved_target_address is not None
                        else ()
                    ),
                    source=source,
                    reason_code=source_complete_chapter_base_merge_reason,
                )
            )
            continue
        if source_complete_chapter_base_merge_proof is not None:
            proof = source_complete_chapter_base_merge_proof
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "source_complete_chapter_insert_base_merge_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    snapshot_ownership=_named_history_export_snapshot_ownership(
                        proof.payload,
                        rop,
                    ),
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (*proof.template.provenance_tags, proof.rule_id)
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                )
            )
            continue
        source_complete_chapter_occupied_proof, source_complete_chapter_occupied_reason = (
            _source_complete_chapter_insert_occupied_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if source_complete_chapter_occupied_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path
                        or _normalize_receipt_path_for_comparison(
                            tuple(rop.resolved_target_address.path)
                        )
                        if rop.resolved_target_address is not None
                        else ()
                    ),
                    source=source,
                    reason_code=source_complete_chapter_occupied_reason,
                )
            )
            continue
        if source_complete_chapter_occupied_proof is not None:
            proof = source_complete_chapter_occupied_proof
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "source_complete_chapter_insert_occupied_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.INSERT,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (*proof.template.provenance_tags, proof.rule_id)
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                )
            )
            continue
        source_complete_chapter_replace_proof, source_complete_chapter_replace_reason = (
            _source_complete_chapter_replace_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if source_complete_chapter_replace_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path
                        or _normalize_receipt_path_for_comparison(
                            tuple(rop.resolved_target_address.path)
                        )
                        if rop.resolved_target_address is not None
                        else ()
                    ),
                    source=source,
                    reason_code=source_complete_chapter_replace_reason,
                )
            )
            continue
        if source_complete_chapter_replace_proof is not None:
            proof = source_complete_chapter_replace_proof
            omission_rule_id = (
                FI_SOURCE_COMPLETE_CHAPTER_REPLACE_OMISSION_REPEAL_RULE_ID
                if proof.parent_path
                else FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
            )
            for child_path in proof.omitted_child_paths:
                child_label = child_path[-1][1]
                rows.append(
                    dc_replace(
                        proof.template,
                        op_id=(
                            "source_complete_chapter_replace_omission_timeline_"
                            f"{rop.op_id or group_sequence}_section_{child_label}"
                        ),
                        sequence=proof.apply_sequence,
                        action=StructuralAction.REPEAL,
                        target=LegalAddress(path=child_path),
                        payload=None,
                        anchor=None,
                        destination=None,
                        move_destination=None,
                        text_patch=None,
                        source=proof.source,
                        group_id=f"finland-johto:{amendment_id}",
                        witness_rule_id=omission_rule_id,
                        provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *proof.template.provenance_tags,
                                    proof.rule_id,
                                    omission_rule_id,
                                )
                            )
                        ),
                        execution_authorization=None,
                        target_version_dependency=None,
                    )
                )
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "source_complete_chapter_replace_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.REPLACE,
                    target=LegalAddress(path=proof.target_path),
                    payload=proof.payload,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    snapshot_ownership=_named_history_export_snapshot_ownership(
                        proof.payload,
                        rop,
                    ),
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *proof.template.provenance_tags,
                                proof.rule_id,
                            )
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                )
            )
            continue
        unscoped_chapter_repeal_proof, unscoped_chapter_repeal_reason = (
            _unscoped_chapter_repeal_projection(
                rop,
                evidence,
                receipt=receipt,
                audit=audit,
                source=source,
                amendment_id=amendment_id,
                path_hint=path_hint,
            )
        )
        if unscoped_chapter_repeal_reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=(
                        receipt.bound_target_path
                        or _normalize_receipt_path_for_comparison(
                            tuple(rop.resolved_target_address.path)
                        )
                        if rop.resolved_target_address is not None
                        else ()
                    ),
                    source=source,
                    reason_code=unscoped_chapter_repeal_reason,
                )
            )
            continue
        if unscoped_chapter_repeal_proof is not None:
            proof = unscoped_chapter_repeal_proof
            rows.append(
                dc_replace(
                    proof.template,
                    op_id=(
                        "unscoped_chapter_repeal_timeline_"
                        f"{rop.op_id or group_sequence}"
                    ),
                    sequence=proof.apply_sequence,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=proof.target_path),
                    payload=None,
                    anchor=None,
                    destination=None,
                    move_destination=None,
                    text_patch=None,
                    source=proof.source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=proof.rule_id,
                    provenance_tags=tuple(
                        dict.fromkeys(
                            (*proof.template.provenance_tags, proof.rule_id)
                        )
                    ),
                    execution_authorization=proof.template.execution_authorization,
                    target_version_dependency=None,
                )
            )
            continue
        target_path = receipt.bound_target_path or resolved_path
        # A legal-PIT true removal deletes the exact target, so the passive
        # audit observes the parent's child-sequence change.  The core builder
        # maps that single observation back to the consumed child under its
        # named rule; this lane may consume the qualified audit only for that
        # exact payloadless whole-target repeal shape.
        true_removal_audit_ok = _exact_true_removal_audit_authorizes(
            resolved_action_type=rop.resolved_action_type,
            target=rop.op.lo.target if rop.op.lo is not None else None,
            receipt=receipt,
            audit=audit,
            target_state=_exact_target_state(evidence, target_path),
            target_path=target_path,
        )
        vts_item_subsection_rebound = (
            receipt.fallback_rule_ids
            == (FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID,)
            and receipt.bound_target_path == target_path
            and receipt.landed_primary_path == target_path
            and receipt.consumed_paths == (target_path,)
            and not receipt.placeholder_created_paths
            and _vts_item_subsection_rebound_target_matches(
                rop,
                expected_target_path=target_path,
                template_target_path=(
                    _normalize_receipt_path_for_comparison(
                        tuple(rop.op.lo.target.path)
                    )
                    if rop.op.lo is not None
                    else ()
                ),
            )
        )
        authorized_exact_rule_ids = (
            frozenset({FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID})
            if (
                rop.resolved_action_type == "REPEAL"
                and rop.op.lo is not None
                and rop.op.lo.parse_witness is not None
                and rop.op.lo.parse_witness.rule_id
                == FI_VTS_REPEAL_PLACEHOLDER_PARSE_RULE_ID
                and receipt.fallback_rule_ids
                == (FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID,)
                and receipt.bound_target_path == target_path
                and receipt.landed_primary_path == target_path
                and receipt.placeholder_created_paths == (target_path,)
            )
            or vts_item_subsection_rebound
            else frozenset()
        )
        authorized_audit_rule_ids = (
            frozenset(
                (
                    *authorized_exact_rule_ids,
                    CONSUMED_CHILD_PARENT_HOST_RULE_ID,
                )
            )
            if true_removal_audit_ok
            else authorized_exact_rule_ids
        )
        exact_target_contained_landing = (
            receipt.divergence_kind is DivergenceKind.PREFIX_OF_LANDED
            and receipt.bound_target_path == target_path
            and receipt.landed_primary_path is not None
            and len(receipt.landed_primary_path) > len(target_path)
            and receipt.landed_primary_path[: len(target_path)] == target_path
            and bool(receipt.declared_footprint())
            and all(
                len(path) > len(target_path)
                and path[: len(target_path)] == target_path
                for path in receipt.declared_footprint()
            )
        )
        boundary_reason = _mutation_boundary_failure_reason(evidence)
        reason = (
            f"landed_exact_{boundary_reason}"
            if boundary_reason is not None
            else None
        )
        if evidence.disposition != "APPLIED":
            reason = f"landed_exact_disposition_{evidence.disposition.lower()}"
        elif evidence.migration_events:
            reason = "landed_exact_unowned_migration_events"
        elif receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
            reason = "landed_exact_write_identity_mismatch"
        elif receipt.action != str(rop.resolved_action_type).lower():
            reason = "landed_exact_receipt_action_mismatch"
        else:
            declared_move_replace_payload = _declared_move_replace_payload(rop)
            heading_facet_insert_candidate = (
                rop.resolved_action_type == "INSERT"
                and address is not None
                and address.special is FacetKind.HEADING
            )
            binding_reason = _canonical_lo_binding_failure_reason(
                rop,
                expected_target_path=target_path,
                source=source,
                expected_amendment_id=amendment_id,
                path_hint=path_hint,
                expected_target_special=(
                    FacetKind.HEADING
                    if heading_facet_insert_candidate
                    else None
                ),
                allow_declared_move_replace=(
                    declared_move_replace_payload is not None
                ),
                allow_represented_cross_verb_move_retarget=True,
                allow_vts_item_subsection_rebound=vts_item_subsection_rebound,
            )
            if binding_reason is not None:
                reason = f"landed_exact_{binding_reason}"
        if reason is None:
            state_hash_reason = _landed_state_hash_account_failure_reason(
                receipt,
                evidence,
            )
            if state_hash_reason is not None:
                reason = f"landed_exact_{state_hash_reason}"
        if reason is None:
            audit_reason = _landed_audit_account_failure_reason(
                receipt,
                audit,
                authorized_rule_ids=authorized_audit_rule_ids,
            )
            if audit_reason is not None:
                reason = f"landed_exact_{audit_reason}"
        if reason is None and not (
            _scoped_path_matches(
                target_path,
                resolved_path,
                path_hint=path_hint,
            )
            or (
                vts_item_subsection_rebound
                and _vts_item_subsection_rebound_target_matches(
                    rop,
                    expected_target_path=target_path,
                    template_target_path=resolved_path,
                )
            )
        ):
            reason = "landed_exact_resolved_target_mismatch"
        elif reason is None and (
            not target_path
            or not _timeline_bound_target_matches(
                rop,
                bound_path=receipt.bound_target_path,
                expected_path=target_path,
            )
            or (
                receipt.landed_primary_path != target_path
                and not exact_target_contained_landing
            )
        ):
            reason = "landed_exact_target_mismatch"
        elif (
            reason is None
            and receipt.declared_footprint() != (target_path,)
            and not exact_target_contained_landing
        ):
            reason = "landed_exact_footprint_not_single_target"
        elif reason is None and (
            len(evidence.path_states) != 1
            or evidence.path_states[0].path != target_path
        ) and not exact_target_contained_landing:
            reason = "landed_exact_path_state_account_incomplete"
        elif (
            reason is None
            and audit.audit_status != "clean"
            and not true_removal_audit_ok
        ):
            reason = "landed_exact_audit_not_clean"
        elif reason is None and (
            audit.receipt_declared_paths != receipt.declared_footprint()
            or audit.observed_changed_paths != receipt.declared_footprint()
            or audit.undeclared_paths
            or audit.unobserved_declared_paths
            or (
                audit.matched_rule_ids
                and not true_removal_audit_ok
            )
        ):
            reason = "landed_exact_audit_account_mismatch"
        elif (
            reason is None
            and (
                divergence_reason := _typed_divergence_failure_reason(receipt)
            )
            is not None
        ):
            reason = f"landed_exact_{divergence_reason}"
        elif reason is None and (
            set(receipt.named_rule_ids()) - set(authorized_exact_rule_ids)
        ):
            reason = "landed_exact_named_recovery_or_migration"
        elif (
            reason is None
            and (rop.op.lo is None or rop.op.lo.parse_witness is None)
        ):
            reason = "landed_exact_canonical_operation_parse_witness_missing"
        path_state = _exact_target_state(evidence, target_path)
        if reason is None and path_state is None:
            reason = "landed_exact_target_state_missing"
        action = action_by_name.get(rop.resolved_action_type)
        if reason is None and action is None:
            reason = "landed_exact_action_unsupported"
        expired_slot_proof_valid = False
        permanent_reinsert_proof: _PermanentSectionReinsertProof | None = None
        carried_heading_projection: FiCarriedHeadingProjection | None = None
        unassigned_sparse_projection: FiUnassignedSparsePreserveProjection | None = None
        fragmentary_tail_proof = False
        paired_source_payload_rule_id: str | None = None
        canonical_payload: IRNode | None = None
        declared_move_replace_authorized = (
            _declared_move_replace_payload(rop) is not None
        )
        declared_move_replace_proof_rule_id = (
            _declared_move_replace_proof_rule_id(rop)
            if declared_move_replace_authorized
            else None
        )
        heading_facet_insert = (
            action is StructuralAction.INSERT
            and address is not None
            and address.special is FacetKind.HEADING
            and path_state is not None
            and path_state.before_node is not None
            and path_state.after_node is not None
        )
        if reason is None and path_state is not None:
            exact_subitem_payload = _canonical_exact_subitem_payload(
                rop,
                target_path,
            )
            exact_item_payload = _canonical_exact_item_payload(
                rop,
                target_path,
            )
            canonical_payload = (
                rop.op.lo.payload
                if rop.op.lo is not None
                else None
            )
            if canonical_payload is None:
                canonical_payload = _declared_move_replace_payload(rop)
            if canonical_payload is None:
                canonical_payload = exact_subitem_payload
            if canonical_payload is None:
                canonical_payload = exact_item_payload
            if canonical_payload is None:
                canonical_payload = _canonical_exact_subsection_payload(
                    rop,
                    target_path,
                )
            if canonical_payload is None and (
                address is not None and address.special is FacetKind.HEADING
            ):
                canonical_payload = _canonical_exact_heading_payload(rop)
            if (
                action in {StructuralAction.INSERT, StructuralAction.REPLACE}
                and path_state.after_node is not None
                and not _semantic_ir_equal(canonical_payload, path_state.after_node)
            ):
                paired_source_payload_rule_id = (
                    _paired_source_payload_exact_timeline_rule_id(
                        source_model,
                        target_path=target_path,
                        landed_payload=path_state.after_node,
                    )
                )
            if (
                action is StructuralAction.REPLACE
                and path_state.after_node is not None
                and target_path
                and target_path[-1][0] == "subsection"
            ):
                unassigned_sparse_projection = _unassigned_sparse_preserve_projection_is_proved(
                    rop,
                    evidence,
                    target_path=target_path,
                    path_state=path_state,
                )
            if (
                action is StructuralAction.REPLACE
                and path_state.after_node is not None
                and unassigned_sparse_projection is None
                and not _semantic_ir_equal(canonical_payload, path_state.after_node)
            ):
                carried_heading_projection = (
                    _complete_payload_carried_heading_delta_is_proved(
                        rop,
                        evidence,
                        target_path=target_path,
                        landed_payload=path_state.after_node,
                    )
                )
                if carried_heading_projection is None:
                    fragmentary_tail_proof = (
                        _fragmentary_section_shell_delta_is_proved(
                            rop,
                            evidence,
                            target_path=target_path,
                            landed_payload=path_state.after_node,
                        )
                    )
            if heading_facet_insert:
                reason = _heading_insert_transition_failure_reason(
                    evidence,
                    target_path=target_path,
                    canonical_payload=canonical_payload,
                )
            if (
                reason is None
                and
                action is StructuralAction.INSERT
                and path_state.before_node is not None
                and path_state.after_node is not None
                and not heading_facet_insert
            ):
                permanent_reinsert_proof = (
                    _prove_permanent_section_reinsert_tombstone(
                        evidence=evidence,
                        rop=rop,
                        target_path=target_path,
                        path_state=path_state,
                        canonical_payload=canonical_payload,
                        source=source,
                    )
                )
                if permanent_reinsert_proof is None:
                    expired_slot_reason = (
                        _expired_temporary_section_insert_proof_failure_reason(
                            evidence,
                            rop,
                            target_path=target_path,
                            path_state=path_state,
                            canonical_payload=canonical_payload,
                            source=source,
                        )
                    )
                else:
                    expired_slot_reason = None
                if permanent_reinsert_proof is None and expired_slot_reason == "missing":
                    reason = "landed_exact_insert_occupancy_mismatch"
                elif permanent_reinsert_proof is None and expired_slot_reason is not None:
                    reason = (
                        "landed_exact_expired_temporary_section_insert_proof_"
                        f"{expired_slot_reason}"
                    )
                elif permanent_reinsert_proof is None:
                    expired_slot_proof_valid = True
                elif permanent_reinsert_proof is not None:
                    expired_slot_proof_valid = False
            elif (
                action is StructuralAction.INSERT
                and path_state.after_node is None
                and not heading_facet_insert
            ):
                reason = "landed_exact_insert_occupancy_mismatch"
            elif action is StructuralAction.REPLACE and (
                path_state.before_node is None
                or path_state.after_node is None
            ):
                reason = "landed_exact_replace_occupancy_mismatch"
            elif (
                action is StructuralAction.REPEAL
                and not _receipt_proves_exact_repeal_landing(
                    receipt,
                    path_state,
                    target_path,
                )
            ):
                reason = "landed_exact_repeal_occupancy_mismatch"
            elif (
                action in {
                    StructuralAction.INSERT,
                    StructuralAction.REPLACE,
                }
                and not _semantic_ir_equal(canonical_payload, path_state.after_node)
                and not (
                    path_state.after_node is not None
                    and _complete_payload_marker_delta_is_proved(
                        rop,
                        path_state.after_node,
                    )
                )
                and carried_heading_projection is None
                and not fragmentary_tail_proof
                and not heading_facet_insert
                and paired_source_payload_rule_id is None
            ):
                reason = "landed_exact_payload_not_canonical_source"
        if reason is not None:
            failures.append(
                _TimelineExportFailure(
                    op_id=rop.op_id or "",
                    target_path=target_path,
                    source=source,
                    reason_code=reason,
                )
            )
            continue
        if path_state is None or action is None or rop.op.lo is None:
            raise RuntimeError("FI_LANDED_EXACT_EXPORT_VALIDATION_LOST")
        timeline_payload = (
            path_state.after_node
            if action in {
                StructuralAction.INSERT,
                StructuralAction.REPLACE,
            }
            else None
        )
        if (
            timeline_payload is not None
            and _semantic_ir_equal(canonical_payload, timeline_payload)
        ):
            timeline_payload = _stamp_complete_container_payload_from_witness(
                timeline_payload,
                rop,
            )
        named_export_ownership = (
            _named_history_export_snapshot_ownership(
                timeline_payload,
                rop,
                named_ownership=rop.op.lo.snapshot_ownership,
            )
            if (
                timeline_payload is not None
                and rop.target_unit_kind in {"chapter", "part"}
                and _semantic_ir_equal(canonical_payload, timeline_payload)
            )
            else rop.op.lo.snapshot_ownership
        )
        emitted_row = dc_replace(
                rop.op.lo,
                op_id=(
                    f"landed_exact_timeline_"
                    f"{rop.op_id or group_sequence}"
                ),
                sequence=evidence.apply_sequence,
                action=(
                    StructuralAction.REPLACE
                    if heading_facet_insert
                    else action
                ),
                target=LegalAddress(path=target_path),
                payload=timeline_payload,
                anchor=None,
                destination=None,
                move_destination=None,
                text_patch=None,
                source=source,
                group_id=f"finland-johto:{amendment_id}",
                provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *rop.op.lo.provenance_tags,
                            *(
                                (
                                    FiExpiredTemporarySectionInsertProof
                                    .rule_id,
                                )
                                if expired_slot_proof_valid
                                else ()
                            ),
                            *(
                                (declared_move_replace_proof_rule_id,)
                                if declared_move_replace_proof_rule_id is not None
                                else ()
                            ),
                            *(
                                (
                                    FI_CROSS_VERB_MOVE_RETARGET_PROJECTION_RULE_ID,
                                )
                                if _cross_verb_move_retarget_is_represented(
                                    rop,
                                    expected_target_path=target_path,
                                )
                                else ()
                            ),
                            *(
                                (FI_PERMANENT_SECTION_REINSERT_PROOF_RULE_ID,)
                                if permanent_reinsert_proof is not None
                                else ()
                            ),
                            *(
                                (FI_COMPLETE_SECTION_CARRIED_HEADING_RULE_ID,)
                                if carried_heading_projection is not None
                                else ()
                            ),
                            *(
                                (FI_SUBSECTION_REPLACE_UNASSIGNED_SPARSE_PRESERVE_EMISSION_RULE_ID,)
                                if unassigned_sparse_projection is not None
                                else ()
                            ),
                            *(
                                (FI_FRAGMENTARY_SECTION_SHELL_PROJECTION_RULE_ID,)
                                if fragmentary_tail_proof
                                else ()
                            ),
                            *(
                                (paired_source_payload_rule_id,)
                                if paired_source_payload_rule_id is not None
                                else ()
                            ),
                            *(paired_facet_rules_by_parent[op_id] if op_id in paired_facet_rules_by_parent else ()),
                        )
                    )
                ),
                witness_rule_id=(
                    EXACT_SUBITEM_NODE_PROJECTION_RULE_ID
                    if _canonical_exact_subitem_payload(rop, target_path)
                    is not None
                    else (
                        EXACT_ITEM_NODE_PROJECTION_RULE_ID
                        if _canonical_exact_item_payload(rop, target_path)
                        is not None
                        else rop.op.lo.witness_rule_id
                    )
                ),
                snapshot_ownership=named_export_ownership,
                execution_authorization=rop.op.lo.execution_authorization,
            )
        emitted_row = _bind_scoped_commencement(emitted_row, scoped_commencement)
        rows.append(emitted_row)
        if member_emission_captures_out is not None:
            capture = _member_emission_capture(
                evidence,
                emitted_row,
                target_path=target_path,
                canonical_payload=canonical_payload,
                path_state=path_state,
                carried_heading_projection=carried_heading_projection,
                unassigned_sparse_projection=unassigned_sparse_projection,
            )
            if capture is not None:
                member_emission_captures_out.append(capture)
    if source_pathologies_out is not None:
        source_pathologies_out.extend(
            build_timeline_export_authority_unresolved_pathology(
                source_statute=failure.source.statute_id,
                target_path=failure.target_path,
                op_id=failure.op_id,
                reason_code=failure.reason_code,
                source_clause=failure.source.raw_text,
            )
            for failure in failures
        )
    lo_ops_out.extend(rows)
    return frozenset(owned)


def _exact_item_insert_suffix_migration_projection_failure_reason(
    rop: ResolvedOp,
    *,
    evidence: AppliedGroupMemberEvidence,
    receipt: WriteReceipt,
    target_path: tuple[tuple[str, str], ...],
    source: OperationSource,
    amendment_id: str,
) -> str | None:
    """Prove the migration substep of one item-insert suffix transition.

    A suffix insertion is an atomic composite: the new item is inserted at the
    requested label while each displaced item gets a typed ``MigrationEvent``.
    Without those events the exact-descendant lane must keep withholding the
    operation (the negative/legacy frontier); with them, the operation owns both
    the insert and the ordered renumber rows.
    """

    suffix_rule = RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value
    if not rop.is_insert_action or receipt.recovery_rule_ids != (suffix_rule,):
        return "exact_composite_substep_precedence_unowned"
    if not evidence.migration_events:
        return "exact_composite_substep_precedence_unowned"
    if receipt.migration_rule_ids != (suffix_rule,) or not receipt.renumbered_paths:
        return "exact_item_insert_suffix_migration_account_invalid"
    expected_paths = tuple(
        (
            _normalize_receipt_path_for_comparison(tuple(source_path)),
            _normalize_receipt_path_for_comparison(tuple(destination_path)),
        )
        for source_path, destination_path in receipt.renumbered_paths
    )
    if not expected_paths or expected_paths[0][0] != target_path:
        return "exact_item_insert_suffix_migration_target_invalid"
    expected_footprint = tuple(
        dict.fromkeys(
            (
                target_path,
                *(path for migration in expected_paths for path in migration),
            )
        )
    )
    if receipt.declared_footprint() != expected_footprint:
        return "exact_item_insert_suffix_migration_footprint_mismatch"
    events = evidence.migration_events
    if len(events) != len(expected_paths) or len({event.event_id for event in events}) != len(events):
        return "exact_item_insert_suffix_migration_event_account_mismatch"

    for event, (source_path, destination_path) in zip(
        events,
        expected_paths,
        strict=True,
    ):
        witness = event.witness
        witness_proved = (
            isinstance(witness, SourcePathology)
            and witness.detail.get("recovery_kind") == RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER
        ) or witness is RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER or witness == suffix_rule
        if (
            event.kind != "renumber"
            or event.source_statute != amendment_id
            or event.source_statute != source.statute_id
            or not source.effective
            or event.effective != source.effective
            or not witness_proved
            or _normalize_receipt_path_for_comparison(
                tuple(event.from_address.path)
            )
            != source_path
            or _normalize_receipt_path_for_comparison(
                tuple(event.to_address.path)
            )
            != destination_path
        ):
            return "exact_item_insert_suffix_migration_event_account_mismatch"
    return None


def _exact_export_evidence_failure_reason(
    rop: ResolvedOp,
    *,
    target_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Authorize exact projection only from the one landed write's proof."""

    if len(matching_evidence) != 1:
        return "exact_landed_write_evidence_missing_or_ambiguous"
    evidence = matching_evidence[0]
    from lawvm.finland.subsection_context_account import checked_historical_sparse_target

    historical_target = checked_historical_sparse_target(evidence)
    historical_binding = historical_target == target_path
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return f"exact_{boundary_reason}"
    if evidence.disposition != "APPLIED":
        return f"exact_apply_disposition_{evidence.disposition.lower()}"
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if receipt is None or audit is None:
        return "exact_landed_write_receipt_missing"
    suffix_recovery = receipt.recovery_rule_ids == (
        RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER.value,
    )
    suffix_migration_reason = (
        _exact_item_insert_suffix_migration_projection_failure_reason(
            rop,
            evidence=evidence,
            receipt=receipt,
            target_path=target_path,
            source=source,
            amendment_id=amendment_id,
        )
        if suffix_recovery
        else None
    )
    if (
        evidence.migration_events
        and rop.resolved_post_repeal_item_shift_effect is None
        and not suffix_recovery
    ):
        return "exact_landed_write_unowned_migration_events"
    if suffix_migration_reason is not None:
        return suffix_migration_reason
    template = rop.op.lo
    if template is None or template.parse_witness is None:
        return "exact_canonical_operation_parse_witness_missing"
    if receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
        return "exact_landed_write_identity_mismatch"
    if receipt.action != str(rop.resolved_action_type).lower():
        return "exact_landed_write_action_mismatch"
    divergence_reason = _typed_divergence_failure_reason(receipt)
    if divergence_reason is not None:
        return f"exact_{divergence_reason}"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path[1:] if historical_binding else target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return f"exact_{binding_reason}"
    if (
        len(evidence.path_states) != len(receipt.declared_footprint())
        or {state.path for state in evidence.path_states}
        != set(receipt.declared_footprint())
    ):
        return "exact_landed_path_state_account_incomplete"
    state_hash_reason = _landed_state_hash_account_failure_reason(
        receipt,
        evidence,
        allow_exact_target_covering_direct_write=historical_binding,
    )
    if state_hash_reason is not None:
        return f"exact_{state_hash_reason}"
    authorized_audit_rule_ids = frozenset(
        (*receipt.recovery_rule_ids, *receipt.migration_rule_ids)
    )
    if audit.matched_rule_ids == (CONSUMED_CHILD_PARENT_HOST_RULE_ID,):
        authorized_audit_rule_ids = frozenset(
            (*authorized_audit_rule_ids, CONSUMED_CHILD_PARENT_HOST_RULE_ID)
        )
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=authorized_audit_rule_ids,
    )
    if audit_reason is not None:
        return f"exact_{audit_reason}"
    if receipt.fallback_rule_ids:
        return "exact_landed_write_used_fallback"

    recovery_rules = receipt.recovery_rule_ids
    part_container_rebind_prefix = _typed_part_container_rebind_prefix(
        evidence,
        receipt,
    )
    part_container_rebind = part_container_rebind_prefix == target_path
    semantic_recovery_rules = tuple(
        rule_id
        for rule_id in recovery_rules
        if rule_id != FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID
    )
    exact_target_contained_landing = (
        receipt.divergence_kind is DivergenceKind.PREFIX_OF_LANDED
        and receipt.bound_target_path == target_path
        and receipt.landed_primary_path is not None
        and len(receipt.landed_primary_path) > len(target_path)
        and receipt.landed_primary_path[: len(target_path)] == target_path
        and bool(receipt.declared_footprint())
        and all(
            len(path) > len(target_path)
            and path[: len(target_path)] == target_path
            for path in receipt.declared_footprint()
        )
    )
    if recovery_rules:
        root_level_scope_fallback = semantic_recovery_rules == (
            SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
        )
        recovery_kind = (
            coerce_recovery_kind(semantic_recovery_rules[0])
            if len(semantic_recovery_rules) == 1 and not root_level_scope_fallback
            else None
        )
        if not root_level_scope_fallback and semantic_recovery_rules and (
            recovery_kind is None
            or recovery_kind not in _EXACT_DESCENDANT_RECOVERY_KINDS
        ):
            return "exact_recovery_rule_not_exact_projectable"
        if not semantic_recovery_rules and not part_container_rebind:
            return "exact_recovery_rule_not_exact_projectable"
        if recovery_kind is RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER:
            if suffix_migration_reason is not None:
                return suffix_migration_reason
        # A numeric REPLACE recovery is only an execution-footprint proof: it
        # establishes that the local tree changed from an absent paragraph to
        # the authored payload.  When elaboration also carries a typed target
        # version dependency, the source explicitly says that the old wording
        # lives in another enacted version.  An absent live target then leaves
        # the source footing unresolved; projecting the local recovery as a
        # timeline INSERT would silently turn an unqualified cross-version
        # claim into legal authority.  Keep the replay/audit account visible,
        # but withhold the derived row behind the same mutation-boundary
        # refusal used for an unproved landed write.
        if (
            recovery_kind is RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT
            and rop.op.lo is not None
            and rop.op.lo.target_version_dependency is not None
        ):
            return "exact_landed_mutation_boundary_violation"
        if not (
            historical_binding and receipt.bound_target_path == target_path[1:]
            or _timeline_bound_target_matches(
                rop,
                bound_path=receipt.bound_target_path,
                expected_path=target_path,
            )
        ):
            return "exact_recovery_bound_target_mismatch"
        if receipt.landed_primary_path is None or not receipt.declared_footprint():
            return "exact_recovery_landed_footprint_missing"
        if (
            recovery_kind is not RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER
            and any(
                not _paths_equal_or_prefix_consistent(path, target_path)
                for path in (
                    receipt.landed_primary_path,
                    *receipt.declared_footprint(),
                )
            )
        ):
            return "exact_recovery_footprint_outside_target_chain"
        if (
            (receipt.migration_rule_ids or receipt.renumbered_paths)
            and recovery_kind is not RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER
        ):
            return "exact_recovery_migration_unaccounted"
        if (
            audit.receipt_declared_paths != receipt.declared_footprint()
            or audit.undeclared_paths
            or audit.unobserved_declared_paths
        ):
            return "exact_recovery_audit_account_mismatch"
        if audit.audit_status == "qualified":
            expected_audit_rules = set(
                (
                    *recovery_rules,
                    *receipt.migration_rule_ids,
                )
            )
            if set(audit.matched_rule_ids) != expected_audit_rules:
                return "exact_recovery_audit_rule_mismatch"
        exact_target_state = evidence.exact_target_state
        if exact_target_state is None or exact_target_state.path != target_path:
            return "exact_recovery_target_state_missing"
        if root_level_scope_fallback:
            if rop.is_repeal_action:
                if (
                    exact_target_state.before_node is None
                    or (
                        exact_target_state.after_node is not None
                        and exact_target_state.after_node.attrs.get(
                            "lawvm_repeal_placeholder"
                        )
                        != "1"
                    )
                ):
                    return "exact_scope_fallback_repeal_state_invalid"
            else:
                # An item operation carries its authored Swedish payload in
                # the typed subsection carrier, while the receipt proves the
                # paragraph leaf that actually changed.  Comparing those
                # unlike granularities used to reject an otherwise exact
                # live-unique fallback and strand the transition.  Resolve
                # the source-owned leaf through the canonical item resolver;
                # do not recover it from rendered text or a live search.
                fallback_payload = rop.resolved_amend_sub_ir()
                if exact_target_state.path[-1][0] == "paragraph":
                    fallback_payload = _canonical_exact_item_payload(
                        rop,
                        exact_target_state.path,
                    )
                elif exact_target_state.path[-1][0] == "subparagraph":
                    fallback_payload = _canonical_exact_subitem_payload(
                        rop,
                        exact_target_state.path,
                    )
                elif exact_target_state.path[-1][0] == "subsection":
                    fallback_payload = _canonical_exact_subsection_payload(
                        rop,
                        exact_target_state.path,
                    )
                if (
                    fallback_payload is None
                    or exact_target_state.after_node != fallback_payload
                ):
                    return "exact_scope_fallback_payload_not_canonical"
        if (
            not root_level_scope_fallback
            and recovery_kind in _EXACT_ANCESTOR_PROJECTION_RECOVERY_KINDS
            and receipt.landed_primary_path == ()
        ):
            return FI_TIMELINE_ROOT_ANCESTOR_PROJECTION_REFUSAL_RULE_ID
        if (
            not root_level_scope_fallback
            and recovery_kind in _EXACT_ANCESTOR_PROJECTION_RECOVERY_KINDS
            and _exact_ancestor_recovery_projection_state(
                evidence,
                receipt,
                target_path,
            )
            is None
        ):
            return "exact_ancestor_recovery_projection_account_invalid"
        if not root_level_scope_fallback and semantic_recovery_rules:
            if recovery_kind is None:
                raise AssertionError("invariant violated: recovery_kind is not None")
            semantic_reason = (
                sparse_omission_item_merge_projection_failure_reason(
                    rop,
                    evidence,
                    target_path=target_path,
                )
                if recovery_kind
                is RecoveryKind.SUBSECTION_REPLACE_SPARSE_OMISSION_ITEM_MERGE
                else _exact_recovery_semantic_failure_reason(
                    rop,
                    recovery_kind=recovery_kind,
                    target_state=exact_target_state,
                )
            )
            if semantic_reason is not None:
                return semantic_reason
    elif (
        not _timeline_bound_target_matches(
            rop,
            bound_path=receipt.bound_target_path,
            expected_path=target_path,
        )
        or receipt.landed_primary_path != target_path
    ) and not exact_target_contained_landing:
        return "exact_landed_write_target_mismatch"

    shift_effect = rop.resolved_post_repeal_item_shift_effect
    if shift_effect is not None:
        return _post_repeal_item_shift_projection_failure_reason(
            rop,
            evidence=evidence,
            target_path=target_path,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
        )
    if receipt.migration_rule_ids and not recovery_rules:
        return "exact_landed_write_unowned_migration"
    if receipt.renumbered_paths and not recovery_rules:
        return "exact_landed_write_renumber_footprint_mismatch"
    if (
        not recovery_rules
        and not exact_target_contained_landing
        and any(path != target_path for path in receipt.declared_footprint())
    ):
        return "exact_landed_write_footprint_widened"
    if (
        not recovery_rules
        and audit.audit_status == "qualified"
        and set(audit.matched_rule_ids) != set(receipt.migration_rule_ids)
        and set(audit.matched_rule_ids)
        != {CONSUMED_CHILD_PARENT_HOST_RULE_ID}
    ):
        return "exact_landed_write_audit_rule_mismatch"
    return None


def _post_repeal_item_shift_projection_failure_reason(
    rop: ResolvedOp,
    *,
    evidence: AppliedGroupMemberEvidence,
    target_path: tuple[tuple[str, str], ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Prove every member of one repeal-plus-item-renumber transition.

    The parser-owned shift relation, landed receipt, migration-event slice,
    audit, attrs-complete path states, and full-tree snapshots must all agree.
    No one carrier can authorize this composite projection by itself.
    """

    effect = rop.resolved_post_repeal_item_shift_effect
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    template = rop.op.lo
    if effect is None:
        return "exact_item_shift_effect_missing"
    if (
        not rop.is_repeal_action
        or not target_path
        or target_path[-1][0] != "paragraph"
    ):
        return "exact_item_shift_action_or_target_invalid"
    if receipt is None or audit is None:
        return "exact_item_shift_write_proof_missing"
    if template is None or template.parse_witness is None:
        return "exact_item_shift_parse_witness_missing"
    if (
        receipt.op_id != (rop.op_id or "")
        or audit.op_id != receipt.op_id
        or receipt.action != "repeal"
    ):
        return "exact_item_shift_write_identity_mismatch"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=target_path,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return f"exact_item_shift_{binding_reason}"
    if (
        receipt.bound_target_path != target_path
        or receipt.landed_primary_path != target_path
        or receipt.divergence_kind is not DivergenceKind.EXACT_MATCH
        or receipt.created_paths
        or receipt.replaced_paths
        or receipt.removed_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or receipt.consumed_paths != (target_path,)
        or receipt.recovery_rule_ids
        or receipt.fallback_rule_ids
        or receipt.migration_rule_ids
        != (POST_REPEAL_ITEM_SHIFT_RULE_ID,)
        or effect.rule_id != POST_REPEAL_ITEM_SHIFT_RULE_ID
    ):
        return "exact_item_shift_receipt_account_invalid"

    parent_path = target_path[:-1]
    expected_renumbers = tuple(
        (
            parent_path + (("paragraph", source_item),),
            parent_path + (("paragraph", target_item),),
        )
        for source_item, target_item in zip(
            effect.source_items,
            effect.target_items,
            strict=True,
        )
    )
    if (
        not expected_renumbers
        or expected_renumbers[0][1] != target_path
        or receipt.renumbered_paths != expected_renumbers
    ):
        return "exact_item_shift_renumber_account_mismatch"
    expected_footprint = tuple(
        dict.fromkeys(
            (
                target_path,
                *(
                    path
                    for migration in expected_renumbers
                    for path in migration
                ),
            )
        )
    )
    if receipt.declared_footprint() != expected_footprint:
        return "exact_item_shift_footprint_mismatch"

    state_reason = _landed_state_hash_account_failure_reason(
        receipt,
        evidence,
    )
    if state_reason is not None:
        return f"exact_item_shift_{state_reason}"
    full_tree_reason = _full_tree_evidence_account_failure_reason(evidence)
    if full_tree_reason is not None:
        return f"exact_item_shift_{full_tree_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset({POST_REPEAL_ITEM_SHIFT_RULE_ID}),
    )
    if audit_reason is not None:
        return f"exact_item_shift_{audit_reason}"
    if audit.audit_status != "qualified":
        return "exact_item_shift_audit_not_qualified"

    events = evidence.migration_events
    if len(events) != len(expected_renumbers) or len(
        {event.event_id for event in events}
    ) != len(events):
        return "exact_item_shift_migration_event_account_mismatch"
    for event, (source_path, destination_path) in zip(
        events,
        expected_renumbers,
        strict=True,
    ):
        if (
            event.kind != "renumber"
            or event.source_statute != amendment_id
            or event.source_statute != source.statute_id
            or not source.effective
            or event.effective != source.effective
            or event.witness != effect
            or event.from_address.special is not None
            or event.from_address.root is not None
            or event.from_address.ordinals
            or event.to_address.special is not None
            or event.to_address.root is not None
            or event.to_address.ordinals
            or _normalize_receipt_path_for_comparison(
                tuple(event.from_address.path)
            )
            != source_path
            or _normalize_receipt_path_for_comparison(
                tuple(event.to_address.path)
            )
            != destination_path
        ):
            return "exact_item_shift_migration_event_account_mismatch"

        source_state = _unique_path_state(evidence, source_path)
        destination_state = _unique_path_state(
            evidence,
            destination_path,
        )
        if (
            source_state is None
            or source_state.before_node is None
            or source_state.before_node.kind is not IRNodeKind.PARAGRAPH
            or destination_state is None
            or destination_state.after_node
            != _relabel_paragraph_ir(
                source_state.before_node,
                destination_path[-1][1],
            )
        ):
            return "exact_item_shift_landed_member_state_mismatch"

    tail_state = _unique_path_state(
        evidence,
        expected_renumbers[-1][0],
    )
    target_state = _unique_path_state(evidence, target_path)
    if (
        tail_state is None
        or tail_state.after_node is not None
        or target_state is None
        or target_state.before_node is None
        or target_state.after_node is None
        or evidence.exact_target_state != target_state
    ):
        return "exact_item_shift_endpoint_state_mismatch"
    return None


def _exact_intro_export_evidence_failure_reason(
    rop: ResolvedOp,
    *,
    host_path: tuple[tuple[str, str], ...],
    target_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Authorize one intro-only row from a set-exact landed write account."""

    return _exact_intrinsic_text_facet_export_evidence_failure_reason(
        rop,
        host_path=host_path,
        target_path=target_path,
        matching_evidence=matching_evidence,
        source=source,
        amendment_id=amendment_id,
        path_hint=path_hint,
        reason_prefix="exact_intro",
        facet=FacetKind.INTRO,
        node_kind=IRNodeKind.INTRO,
        canonical_payload=_canonical_exact_intro_payload(rop),
    )


def _exact_section_intro_carrier_export_evidence_failure_reason(
    rop: ResolvedOp,
    *,
    host_path: tuple[tuple[str, str], ...],
    target_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Authorize a section intro stored in one exact subsection carrier."""

    prefix = "exact_section_intro_carrier"
    if len(matching_evidence) != 1:
        return f"{prefix}_write_evidence_missing_or_ambiguous"
    evidence = matching_evidence[0]
    receipt = evidence.write_receipt
    direct_landing = (
        len(target_path) == len(host_path) + 2
        and target_path[: len(host_path)] == host_path
        and target_path[-2][0] == "subsection"
        and bool(target_path[-2][1])
        and target_path[-1] == ("intro", "")
    )
    carrier_landing = (
        len(target_path) == len(host_path) + 1
        and target_path[: len(host_path)] == host_path
        and target_path[-1][0] == "subsection"
        and bool(target_path[-1][1])
    )
    if receipt is None or not (carrier_landing or direct_landing):
        return f"{prefix}_landing_account_mismatch"
    exact_host = evidence.exact_target_state
    if (
        exact_host is None
        or exact_host.path != host_path
        or exact_host.before_node is None
        or exact_host.after_node is None
        or exact_host.before_node.kind is not IRNodeKind.SECTION
        or exact_host.after_node.kind is not IRNodeKind.SECTION
    ):
        return f"{prefix}_host_occupancy_mismatch"
    target_state = _unique_path_state(evidence, target_path)
    if target_state is None:
        return f"{prefix}_carrier_occupancy_mismatch"
    if direct_landing:
        # A direct intro write is narrower than the legacy carrier projection.
        # The canonical parser-owned payload and the write receipt prove that
        # only the physical intro node changed, so it can use the ordinary
        # intrinsic-facet account without inventing a subsection replacement.
        direct_reason = _exact_intrinsic_text_facet_export_evidence_failure_reason(
            rop,
            host_path=host_path,
            target_path=target_path,
            matching_evidence=matching_evidence,
            source=source,
            amendment_id=amendment_id,
            path_hint=path_hint,
            reason_prefix="exact_section_intro_direct",
            facet=FacetKind.INTRO,
            node_kind=IRNodeKind.INTRO,
            canonical_payload=_canonical_exact_section_intro_direct_payload(
                rop,
                target_state,
            ),
            allow_exact_target_covering_direct_write=True,
            accepted_before_node_kinds=frozenset(
                {IRNodeKind.INTRO, IRNodeKind.CONTENT}
            ),
        )
        return direct_reason
    canonical_payload = _canonical_exact_section_intro_carrier_payload(
        rop,
        target_state,
    )
    if canonical_payload is None:
        return f"{prefix}_canonical_payload_missing_or_ambiguous"
    return _exact_intrinsic_text_facet_export_evidence_failure_reason(
        rop,
        host_path=host_path,
        target_path=target_path,
        matching_evidence=matching_evidence,
        source=source,
        amendment_id=amendment_id,
        path_hint=path_hint,
        reason_prefix=prefix,
        facet=FacetKind.INTRO,
        node_kind=IRNodeKind.SUBSECTION,
        canonical_payload=canonical_payload,
    )


def _exact_heading_export_evidence_failure_reason(
    rop: ResolvedOp,
    *,
    host_path: tuple[tuple[str, str], ...],
    target_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
) -> str | None:
    """Authorize one heading-only row from a set-exact landed write account."""

    return _exact_intrinsic_text_facet_export_evidence_failure_reason(
        rop,
        host_path=host_path,
        target_path=target_path,
        matching_evidence=matching_evidence,
        source=source,
        amendment_id=amendment_id,
        path_hint=path_hint,
        reason_prefix="exact_heading",
        facet=FacetKind.HEADING,
        node_kind=IRNodeKind.HEADING,
        canonical_payload=_canonical_exact_heading_payload(rop),
    )


def _exact_intrinsic_text_facet_export_evidence_failure_reason(
    rop: ResolvedOp,
    *,
    host_path: tuple[tuple[str, str], ...],
    target_path: tuple[tuple[str, str], ...],
    matching_evidence: tuple[AppliedGroupMemberEvidence, ...],
    source: OperationSource,
    amendment_id: str,
    path_hint: tuple[tuple[str, str], ...] | None,
    reason_prefix: str,
    facet: FacetKind,
    node_kind: IRNodeKind,
    canonical_payload: IRNode | None,
    allow_exact_target_covering_direct_write: bool = False,
    accepted_before_node_kinds: frozenset[IRNodeKind] | None = None,
) -> str | None:
    """Authorize one intrinsic text facet from its exact landed write."""

    if len(matching_evidence) != 1:
        return f"{reason_prefix}_write_evidence_missing_or_ambiguous"
    evidence = matching_evidence[0]
    boundary_reason = _mutation_boundary_failure_reason(evidence)
    if boundary_reason is not None:
        return f"{reason_prefix}_{boundary_reason}"
    if evidence.disposition != "APPLIED":
        return f"{reason_prefix}_apply_disposition_{evidence.disposition.lower()}"
    if evidence.migration_events:
        return f"{reason_prefix}_unowned_migration_events"
    receipt = evidence.write_receipt
    audit = evidence.write_audit
    if receipt is None or audit is None:
        return f"{reason_prefix}_write_proof_missing"
    template = rop.op.lo
    if template is None or template.parse_witness is None:
        return f"{reason_prefix}_canonical_operation_parse_witness_missing"
    if receipt.op_id != (rop.op_id or "") or audit.op_id != receipt.op_id:
        return f"{reason_prefix}_write_identity_mismatch"
    if receipt.action != "replace" or rop.resolved_action_type != "REPLACE":
        return f"{reason_prefix}_action_mismatch"
    binding_reason = _canonical_lo_binding_failure_reason(
        rop,
        expected_target_path=host_path,
        expected_target_special=facet,
        source=source,
        expected_amendment_id=amendment_id,
        path_hint=path_hint,
    )
    if binding_reason is not None:
        return f"{reason_prefix}_{binding_reason}"
    part_container_rebind = receipt.recovery_rule_ids == (
        FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
    )
    if (
        not _timeline_bound_target_matches(
            rop,
            bound_path=receipt.bound_target_path,
            expected_path=host_path,
        )
        or receipt.landed_primary_path != target_path
        or receipt.declared_footprint() != (target_path,)
        or receipt.replaced_paths != (target_path,)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.placeholder_created_paths
        or receipt.placeholder_consumed_paths
        or (receipt.recovery_rule_ids and not part_container_rebind)
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or (
            receipt.divergence_kind is not DivergenceKind.PREFIX_OF_LANDED
            and not (
                part_container_rebind
                and receipt.divergence_kind is DivergenceKind.EXPLAINED_BY_RULE
            )
        )
    ):
        return f"{reason_prefix}_landing_account_mismatch"
    if (
        len(evidence.path_states) != 1
        or evidence.path_states[0].path != target_path
    ):
        return f"{reason_prefix}_path_state_account_incomplete"
    state_hash_reason = _landed_state_hash_account_failure_reason(
        receipt,
        evidence,
        allow_exact_target_covering_direct_write=(
            allow_exact_target_covering_direct_write
        ),
    )
    if state_hash_reason is not None:
        return f"{reason_prefix}_{state_hash_reason}"
    audit_reason = _landed_audit_account_failure_reason(
        receipt,
        audit,
        authorized_rule_ids=frozenset(),
    )
    if audit_reason is not None:
        return f"{reason_prefix}_{audit_reason}"
    if (
        audit.audit_status != "clean"
        or audit.receipt_declared_paths != (target_path,)
        or audit.observed_changed_paths != (target_path,)
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
    ):
        return f"{reason_prefix}_audit_account_mismatch"
    target_state = _exact_target_state(evidence, target_path)
    if (
        target_state is None
        or target_state.before_node is None
        or target_state.after_node is None
        or (
            target_state.before_node.kind is not node_kind
            and (
                accepted_before_node_kinds is None
                or target_state.before_node.kind not in accepted_before_node_kinds
            )
        )
        or target_state.after_node.kind is not node_kind
    ):
        return f"{reason_prefix}_occupancy_mismatch"
    if canonical_payload is None:
        return f"{reason_prefix}_canonical_payload_missing_or_ambiguous"
    if canonical_payload != target_state.after_node:
        return f"{reason_prefix}_payload_not_landed_value"
    expression_payload_projection_proved = _expression_payload_projection_is_proved(
        rop,
        canonical_payload,
        canonical_payload=canonical_payload,
    )
    if _has_unproved_semantic_projection_attrs(
        canonical_payload,
        proved_attrs=(
            frozenset({_EXPRESSION_PAYLOAD_PROJECTION_ATTR})
            if expression_payload_projection_proved
            else frozenset()
        ),
    ):
        return f"{reason_prefix}_semantic_projection_attrs_unproved"
    return None


def _exact_recovery_semantic_failure_reason(
    rop: ResolvedOp,
    *,
    recovery_kind: RecoveryKind,
    target_state: AppliedPathState,
    reject_native_positional_witness: bool = False,
) -> str | None:
    """Require the typed source claim needed by each exact recovery family."""

    exact_payload = (
        _canonical_exact_subsection_payload(rop, target_state.path)
        if recovery_kind
        in {
            RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND,
            RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK,
            RecoveryKind.SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE,
        }
        else None
    )
    proved_attrs = frozenset()
    if exact_payload is not None and exact_payload == target_state.after_node:
        proved_attrs = frozenset({"lawvm_payload_normalization_rule"})
    if _expression_payload_projection_is_proved(rop, target_state.after_node):
        proved_attrs = proved_attrs | frozenset(
            {_EXPRESSION_PAYLOAD_PROJECTION_ATTR}
        )
    # Ordered-list insertion is a typed item-suffix recovery.  The payload
    # normalizer marks an implicitly numbered paragraph so the apply fold can
    # preserve the source's numbering convention while shifting later items.
    # That marker is semantic projection metadata, but the exact recovery
    # payload check below proves this one named marker; it must not become a
    # blanket allowance for arbitrary ``lawvm_*`` attributes.
    if recovery_kind is RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER:
        target_label = (
            target_state.path[-1][1]
            if target_state.path and target_state.path[-1][0] == "paragraph"
            else ""
        )
        source_payload = (
            _find_amend_paragraph(
                target_label,
                rop.resolved_amend_sub_ir(),
                None,
            )
            if target_label
            else None
        )
        if source_payload is not None and target_state.after_node is not None:
            expected_numbered = _relabel_paragraph_ir(
                source_payload,
                target_label,
            )
            expected_implicit = _relabel_paragraph_ir(
                source_payload,
                target_label,
                preserve_implicit_numbering=True,
            )
            if target_state.after_node in (expected_numbered, expected_implicit):
                proved_attrs = proved_attrs | frozenset(
                    {"lawvm_preserve_implicit_paragraph_numbering"}
                )
    if target_state.after_node is not None and (
        _has_unproved_semantic_projection_attrs(
            target_state.after_node,
            proved_attrs=proved_attrs,
        )
        or (
            reject_native_positional_witness
            and _has_unproved_native_positional_witness(
                target_state.after_node
            )
        )
    ):
        return "exact_recovery_semantic_attrs_unproved"
    if recovery_kind is RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT:
        if (
            not rop.is_replace_action
            or target_state.before_node is not None
            or target_state.after_node is None
            or not target_state.path
            or target_state.path[-1][0] != "paragraph"
        ):
            return "exact_numeric_replace_as_insert_transition_invalid"
        target_label = target_state.path[-1][1]
        source_payload = _find_amend_paragraph(
            target_label,
            rop.resolved_amend_sub_ir(),
            None,
        )
        if source_payload is None:
            return "exact_numeric_replace_as_insert_payload_missing"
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
            target_state.after_node != expected_numbered
            and target_state.after_node != expected_implicit
        ):
            return "exact_numeric_replace_as_insert_payload_mismatch"
        return None
    if (
        recovery_kind
        is RecoveryKind.SUBSECTION_INSERT_REPEAL_PLACEHOLDER_REPLACE
    ):
        if (
            not rop.is_insert_action
            or target_state.before_node is None
            or target_state.before_node.attrs.get(
                "lawvm_repeal_placeholder"
            )
            != "1"
            or target_state.after_node is None
            or not target_state.path
            or target_state.path[-1][0] != "subsection"
        ):
            return "exact_repeal_placeholder_reuse_transition_invalid"
        expected = _canonical_exact_subsection_payload(
            rop,
            target_state.path,
        )
        if expected is None:
            return "exact_repeal_placeholder_reuse_payload_missing"
        if expected != target_state.after_node:
            return "exact_repeal_placeholder_reuse_payload_mismatch"
        return None
    if recovery_kind in _EXACT_ANCESTOR_PROJECTION_RECOVERY_KINDS:
        if (
            target_state.after_node is None
            or not target_state.path
            or target_state.path[-1][0] != "subsection"
        ):
            return "exact_ancestor_recovery_target_transition_invalid"
        if (
            recovery_kind is RecoveryKind.SUBSECTION_INSERT_RENUMBER
            and not rop.is_insert_action
        ) or (
            recovery_kind
            in {
                RecoveryKind.SUBSECTION_REPLACE_PREDECESSOR_TAIL_EXTRACT_INSERT,
                RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_SIBLING_PRUNE,
            }
            and not rop.is_replace_action
        ):
            return "exact_ancestor_recovery_action_mismatch"
        expected = _canonical_exact_subsection_payload(
            rop,
            target_state.path,
        )
        if expected is None:
            return "exact_ancestor_recovery_source_payload_missing"
        if expected != target_state.after_node:
            return "exact_ancestor_recovery_target_payload_mismatch"
        return None
    if recovery_kind is RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER:
        if (
            not rop.is_insert_action
            or target_state.before_node is None
            or target_state.after_node is None
            or not target_state.path
            or target_state.path[-1][0] != "paragraph"
        ):
            return "exact_item_insert_suffix_transition_invalid"
        target_label = target_state.path[-1][1]
        source_payload = _find_amend_paragraph(
            target_label,
            rop.resolved_amend_sub_ir(),
            None,
        )
        if source_payload is None:
            return "exact_item_insert_suffix_payload_missing"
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
            target_state.after_node != expected_numbered
            and target_state.after_node != expected_implicit
        ):
            return "exact_item_insert_suffix_payload_mismatch"
        return None
    if (
        recovery_kind
        is RecoveryKind.SUBSECTION_INSERT_EXPIRED_TEMPORARY_SLOT_REPLACE
    ):
        if (
            not rop.is_insert_action
            or target_state.before_node is None
            or target_state.after_node is None
        ):
            return "exact_expired_slot_recovery_transition_invalid"
        expected = rop.resolved_amend_sub_ir()
        if expected is None:
            return "exact_expired_slot_recovery_payload_missing"
        expected = _relabel_subsection_ir(
            expected,
            target_state.path[-1][1],
        )
        if target_state.after_node != expected:
            return "exact_expired_slot_recovery_payload_mismatch"
        return None
    if recovery_kind is RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND:
        if (
            not rop.is_replace_action
            or target_state.before_node is None
            or target_state.after_node is None
        ):
            return "exact_standalone_tail_recovery_proof_missing"
        expected = _canonical_exact_subsection_payload(
            rop,
            target_state.path,
        )
        if expected is None:
            return "exact_standalone_tail_source_payload_missing"
        if expected != target_state.after_node:
            return "exact_standalone_tail_attrs_complete_proof_missing"
        return None
    if (
        recovery_kind
        is RecoveryKind.SUBSECTION_REPLACE_OMISSION_MERGE_FALLBACK
    ):
        if (
            not rop.is_replace_action
            or target_state.before_node is None
            or target_state.after_node is None
        ):
            return "exact_omission_merge_recovery_transition_invalid"
        expected = _canonical_exact_subsection_payload(
            rop,
            target_state.path,
        )
        if expected is None:
            return "exact_omission_merge_source_payload_missing"
        if not _omission_merge_source_payload_matches_landed(
            expected,
            target_state.after_node,
        ):
            return "exact_omission_merge_attrs_complete_proof_missing"
        return None
    if recovery_kind is RecoveryKind.SHARED_TAIL_ITEM_REPLACE_SANITIZE:
        if (
            not rop.is_replace_action
            or target_state.before_node is None
            or target_state.after_node is None
            or not target_state.path
            or target_state.path[-1][0] != "paragraph"
        ):
            return "exact_shared_tail_recovery_transition_invalid"
        target_label = target_state.path[-1][1]
        source_payload = _find_amend_paragraph(
            target_label,
            rop.resolved_amend_sub_ir(),
            None,
        )
        if source_payload is None:
            return "exact_shared_tail_recovery_payload_missing"
        if not any(child.kind is IRNodeKind.OMISSION for child in source_payload.children):
            return "exact_shared_tail_recovery_omission_witness_missing"
        embedded_tail = tuple(
            child
            for child in source_payload.children
            if child.kind
            in {IRNodeKind.SUBPARAGRAPH, IRNodeKind.CONTENT, IRNodeKind.INTRO}
            and not child.label
        )
        if not any(child.kind is IRNodeKind.SUBPARAGRAPH for child in embedded_tail):
            return "exact_shared_tail_recovery_embedded_tail_missing"
        kept_children = tuple(
            child
            for child in source_payload.children
            if child.kind in {IRNodeKind.NUM, IRNodeKind.INTRO, IRNodeKind.CONTENT}
        )
        if not kept_children:
            return "exact_shared_tail_recovery_kept_payload_missing"
        expected = dc_replace(source_payload, children=kept_children)
        if target_state.after_node != expected:
            return "exact_shared_tail_recovery_payload_mismatch"
        return None
    return "exact_recovery_rule_not_exact_projectable"


def _omission_merge_source_payload_matches_landed(
    source_payload: IRNode,
    landed_payload: IRNode,
) -> bool:
    """Prove that an omission-merge recovery removed only owned markers."""

    if source_payload == landed_payload:
        return True
    if not any(
        child.kind is IRNodeKind.OMISSION
        for child in source_payload.children
    ):
        return False
    return (
        dc_replace(
            source_payload,
            children=tuple(
                child
                for child in source_payload.children
                if child.kind is not IRNodeKind.OMISSION
            ),
        )
        == landed_payload
    )


_NON_SEMANTIC_SOURCE_WITNESS_ATTRS = frozenset(
    {
        # XML ingest records the source's inline markup names for payload
        # normalization.  Carrying this already-landed witness into a timeline
        # row does not grant it semantic or replay authority.
        "lawvm_source_inline_tags",
        # The discriminator itself is source-plane metadata and is retained
        # only for paired-expression payloads.
        EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
        # Native and paired source payloads both carry this parser witness;
        # exact descendant rows may carry it as evidence, while the recovery
        # covering lane applies the stricter native-witness check below.
        "lawvm_source_positional_label",
        FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR,
    }
)
_COMPLETE_PAYLOAD_SOURCE_NORMALIZATION_ATTRS = frozenset(
    {
        # These attrs are minted by FI source normalization and carried on
        # normalized descendants.  They remain witnesses, not replay
        # authority; the complete-payload proof below admits them only when
        # the landed payload is otherwise exactly the canonical source value.
        "lawvm_source_normalization_rule",
        "lawvm_source_normalization_original_label",
        "lawvm_source_normalization_merged_label",
        # Formula-continuation folding carries displaced parser-slot labels as
        # source evidence alongside its registered normalization rule. The
        # complete-payload proof admits both together; this key never grants
        # timeline authority by itself.
        "lawvm_formula_continuation_source_labels",
        # Typed payload-normalizer markers are source/evidence metadata.  The
        # marker value is validated by ``_payload_normalization_markers_are_proved``
        # at projection seams before this key is admitted to the semantic
        # attribute allow-list.
        "lawvm_payload_normalization_rule",
    }
)


def _is_unproved_projection_attr(
    node: IRNode,
    key: object,
    *,
    proved_attrs: frozenset[str],
) -> bool:
    """Classify carried ``lawvm_*`` attrs for projection evidence.

    Parser-order labels are source witnesses and are intentionally excluded
    from this semantic-attribute predicate.  Covering recovery applies the
    stricter native-witness predicate separately; exact descendant rows may
    retain the witness as evidence.
    """

    key_text = str(key)
    return (
        key_text.startswith("lawvm_")
        and key_text not in _NON_SEMANTIC_SOURCE_WITNESS_ATTRS
        and key_text not in proved_attrs
    )


def _has_unproved_semantic_projection_attrs(
    node: IRNode,
    *,
    proved_attrs: frozenset[str] = frozenset(),
) -> bool:
    if any(
        _is_unproved_projection_attr(node, key, proved_attrs=proved_attrs)
        or str(key) == "__tail_subsection__"
        for key in node.attrs
    ):
        return True
    if (
        node.kind is IRNodeKind.HCONTAINER
        and node.attrs.get("name") is not None
    ):
        return True
    return any(
        _has_unproved_semantic_projection_attrs(
            child,
            proved_attrs=proved_attrs,
        )
        for child in node.children
    )


def _payload_normalization_markers_are_proved(node: IRNode) -> bool:
    """Validate typed ``ELAB.*`` payload-normalizer witnesses recursively.

    The attribute is evidence emitted by the payload normalizer, not a free
    replay escape hatch.  A projection may whitelist the key only after every
    carried marker is a registered elaboration rule id (or a tuple of such
    ids).  Unknown values remain unresolved and therefore fail closed.
    """

    markers: list[object] = []

    def collect(current: IRNode) -> None:
        marker = current.attrs.get("lawvm_payload_normalization_rule")
        if marker is not None:
            markers.append(marker)
        for child in current.children:
            collect(child)

    collect(node)
    return all(
        (
            isinstance(marker, str)
            and marker.startswith("ELAB.")
        )
        or (
            isinstance(marker, tuple)
            and bool(marker)
            and all(
                isinstance(value, str) and value.startswith("ELAB.")
                for value in marker
            )
        )
        for marker in markers
    )


def _expression_payload_projection_is_proved(
    rop: ResolvedOp,
    landed_payload: IRNode | None,
    *,
    canonical_payload: IRNode | None = None,
) -> bool:
    """Prove the one typed expression-lane marker on a landed payload.

    The paired-expression structure projection is an elaboration-owned
    carrier, not a generic ``lawvm_*`` escape hatch.  Timeline recovery may
    admit its marker only when the exact subsection payload carried by the
    resolved operation is byte-identical to the landed node and every marker
    occurrence names this one registered rule.  This keeps the semantic
    projection proof local to the typed waist while leaving unrelated attrs
    subject to the normal fail-closed predicate.
    """

    if landed_payload is None:
        return False
    if canonical_payload is not None:
        canonical = canonical_payload
    else:
        # Descendant operations carry their canonical projected payload in
        # ``amend_sub_ir``.  A whole-section expression-lane INSERT/REPLACE
        # instead owns the projected section in ``muutos_ir``; there is no
        # subsection carrier to populate.  Keep the fallback constrained to a
        # complete section target so an unrelated text/facet carrier cannot
        # acquire timeline authority merely by carrying the marker.
        canonical = rop.resolved_amend_sub_ir()
        if (
            canonical is None
            and rop.resolved_action_type in {"INSERT", "REPLACE"}
            and rop.muutos_ir is not None
            and rop.muutos_ir.kind is IRNodeKind.SECTION
        ):
            address = rop.resolved_target_address
            if rop.targets_whole_unit("section"):
                canonical = rop.muutos_ir
            elif address is not None and address.special is FacetKind.HEADING:
                headings = tuple(
                    child
                    for child in rop.muutos_ir.children
                    if child.kind is IRNodeKind.HEADING
                )
                if len(headings) == 1:
                    canonical = headings[0]
            elif address is not None and address.special is FacetKind.INTRO:
                canonical = _canonical_exact_section_intro_payload(rop)
    if canonical is None or canonical != landed_payload:
        return False
    seen = False
    pending = [landed_payload]
    while pending:
        node = pending.pop()
        marker = node.attrs.get(_EXPRESSION_PAYLOAD_PROJECTION_ATTR)
        if marker is not None:
            if marker != EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID:
                return False
            seen = True
        pending.extend(node.children)
    return seen


def _has_unproved_native_positional_witness(node: IRNode) -> bool:
    """Reject native parser-order labels for covering timeline snapshots.

    The generic semantic-attribute predicate treats positional labels as
    source witnesses so exact descendant projections and replay apply can
    preserve their evidence.  A covering recovery row is a different seam:
    carrying a native parser coordinate through that row would project a
    lossy source-order guess as if it were the complete legal payload.  The
    paired-expression lane has an explicit discriminator and is therefore
    exempt on the exact node that carries it.
    """

    if (
        "lawvm_source_positional_label" in node.attrs
        and node.attrs.get(EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR)
        is not True
    ):
        return True
    return any(
        _has_unproved_native_positional_witness(child)
        for child in node.children
    )


def _complete_payload_marker_delta_is_proved(
    rop: ResolvedOp,
    landed_payload: IRNode,
) -> bool:
    """Prove a whole-section payload differs only by owned root markers."""

    template = rop.op.lo
    witness = rop.payload_completeness
    canonical_payload = (
        template.payload
        if template is not None
        else None
    )
    if canonical_payload is None:
        canonical_payload = _complete_whole_section_payload(rop)
    if canonical_payload is None:
        canonical_payload = _declared_move_replace_payload(rop)
    if (
        rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or not rop.targets_whole_unit("section")
        or witness is None
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or canonical_payload is None
        or canonical_payload.kind is not IRNodeKind.SECTION
        or landed_payload.kind is not IRNodeKind.SECTION
    ):
        return False

    landed_markers = {
        key: landed_payload.attrs[key]
        for key in _COMPLETE_PAYLOAD_PROJECTION_ATTRS
        if key in landed_payload.attrs
    }
    # Leftover completeness/tail/materialization attrs on the landed node are
    # not a complete-owner proof.  Completeness is named on the typed witness
    # and ``LegalOperation.snapshot_ownership``.  Canonical source may still
    # carry leftover attrs as a strip-only witness.
    if landed_markers:
        return False

    canonical_without_markers = dc_replace(
        canonical_payload,
        attrs={
            key: value
            for key, value in canonical_payload.attrs.items()
            if key not in _COMPLETE_PAYLOAD_PROJECTION_ATTRS
        },
    )
    landed_without_markers = dc_replace(
        landed_payload,
        attrs={
            key: value
            for key, value in landed_payload.attrs.items()
            if key not in _COMPLETE_PAYLOAD_PROJECTION_ATTRS
        },
    )
    if not _semantic_ir_equal(canonical_without_markers, landed_without_markers):
        return False
    pending_nodes = [landed_without_markers]
    has_intro_list_tail_marker = False
    while pending_nodes:
        node = pending_nodes.pop()
        if (
            node.attrs.get("lawvm_source_normalization_rule")
            == INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR
        ):
            has_intro_list_tail_marker = True
            break
        pending_nodes.extend(node.children)
    if (
        has_intro_list_tail_marker
        and not _intro_list_tail_moment_split_attrs_are_proved(
            rop,
            landed_without_markers,
        )
    ):
        return False
    return not _has_unproved_semantic_projection_attrs(
        landed_without_markers,
        proved_attrs=_COMPLETE_PAYLOAD_SOURCE_NORMALIZATION_ATTRS,
    )


def _complete_payload_carried_heading_delta_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: tuple[tuple[str, str], ...],
    landed_payload: IRNode,
) -> FiCarriedHeadingProjection | None:
    """Prove a complete section replace retained one pre-existing heading.

    ``apply_structure_ops`` deliberately carries a live section heading into a
    complete section payload that has no heading facet.  The legal-state node
    therefore contains one child that is absent from the source payload.  This
    is admissible at the timeline waist only when the typed before/after
    snapshots prove that the heading was already present, unchanged, and
    carried inside the exact target transition.  The source payload still
    owns every non-heading child; the helper below compares those children
    through the existing completeness-marker proof rather than rescanning raw
    amendment prose.
    """

    template = rop.op.lo
    witness = rop.payload_completeness
    canonical_payload = template.payload if template is not None else None
    if canonical_payload is None:
        canonical_payload = _complete_whole_section_payload(rop)
    if canonical_payload is None:
        canonical_payload = _declared_move_replace_payload(rop)
    if (
        rop.resolved_action_type != "REPLACE"
        or not rop.targets_whole_unit("section")
        or type(witness) is not PayloadCompletenessWitness
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or canonical_payload is None
        or canonical_payload.kind is not IRNodeKind.SECTION
        or landed_payload.kind is not IRNodeKind.SECTION
        or any(child.kind is IRNodeKind.HEADING for child in canonical_payload.children)
    ):
        return None

    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    if before_tree is None or after_tree is None:
        return None
    if not _proves_exact_full_tree_transition(
        before_tree,
        after_tree,
        target_path=target_path,
        action="REPLACE",
    ):
        return None
    before = _resolve_canonical_receipt_path(before_tree, target_path)
    after = _resolve_canonical_receipt_path(after_tree, target_path)
    if (
        before is None
        or after is None
        or after != landed_payload
        or before.kind is not IRNodeKind.SECTION
        or after.kind is not IRNodeKind.SECTION
    ):
        return None
    before_headings = tuple(
        (index, child)
        for index, child in enumerate(before.children)
        if child.kind is IRNodeKind.HEADING
    )
    after_headings = tuple(
        (index, child)
        for index, child in enumerate(after.children)
        if child.kind is IRNodeKind.HEADING
    )
    if len(before_headings) != 1 or len(after_headings) != 1:
        return None
    if before_headings[0] != after_headings[0]:
        return None
    heading_index = after_headings[0][0]
    num_indices = tuple(
        index
        for index, child in enumerate(after.children)
        if child.kind is IRNodeKind.NUM
    )
    if num_indices and heading_index != num_indices[0] + 1:
        return None
    projected_landed = dc_replace(
        landed_payload,
        children=tuple(
            child
            for index, child in enumerate(landed_payload.children)
            if index != heading_index
        ),
    )
    if not _complete_payload_marker_delta_is_proved(rop, projected_landed):
        return None
    return FiCarriedHeadingProjection(
        payload_completeness=witness,
        canonical_payload=canonical_payload,
        target_path=target_path,
        before_target=before,
        after_target=after,
        heading_position=heading_index,
        heading_before=before_headings[0][1],
        heading_after=after_headings[0][1],
    )


def _unassigned_sparse_preserve_projection_is_proved(
    rop: ResolvedOp,
    evidence: AppliedGroupMemberEvidence,
    *,
    target_path: tuple[tuple[str, str], ...],
    path_state: AppliedPathState,
) -> FiUnassignedSparsePreserveProjection | None:
    """Prove fragmentary subsection REPLACE with preserved sparse siblings."""

    from lawvm.finland.subsection_context_account import (
        SubsectionReplaceContextAccount,
        check_subsection_replace_member_occurrence,
        domain_candidate_for_resolved_op,
    )
    from lawvm.finland._receipt_path_norm import _qualify_canonical_receipt_storage_path

    witness = rop.payload_completeness
    account = evidence.subsection_replace_context_account
    if (
        rop.resolved_action_type != "REPLACE"
        or not rop.targets_whole_unit("subsection")
        or type(witness) is not PayloadCompletenessWitness
        or not domain_candidate_for_resolved_op(rop)
        or type(account) is not SubsectionReplaceContextAccount
        or not account.accounted
        or account.preparation is None
        or account.validation is None
    ):
        return None
    if check_subsection_replace_member_occurrence(evidence):
        return None
    preparation = account.preparation
    validation = account.validation
    if preparation.physical_target_path != target_path:
        return None
    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    if (
        before_tree is None
        or after_tree is None
        or path_state.before_node is None
        or path_state.after_node is None
        or not _proves_exact_full_tree_transition(
            before_tree,
            after_tree,
            target_path=target_path,
            action="REPLACE",
        )
    ):
        return None
    assigned = preparation.assigned_replacement
    if path_state.after_node != assigned:
        return None
    storage_root_prefix = _finland_member_emission_storage_root_prefix(
        before_tree,
        after_tree,
        target_path=target_path,
        before_target=path_state.before_node,
        after_target=path_state.after_node,
    )
    if storage_root_prefix is None:
        return None
    section_path = target_path[:-1]
    if len(section_path) < 2 or section_path[-1][0] != "section":
        return None
    carried_slots = tuple(
        slot
        for slot in preparation.partition.carried_slots
        if slot.role == "carried_live_context"
    )
    leftover_tokens = tuple(rop.slot_assignment.unassigned_payload_slots if rop.slot_assignment else ())
    if leftover_tokens != tuple(slot.slot_token for slot in carried_slots):
        return None
    row_candidates: list[UnassignedSparseCarriedPreserveRow] = []
    for slot in carried_slots:
        if slot.live_canonical_path is None or slot.preparation_revision is None:
            return None
        carried_storage = _qualify_canonical_receipt_storage_path(
            before_tree,
            slot.live_canonical_path,
        )
        if (
            carried_storage is None
            or carried_storage != storage_root_prefix + slot.live_canonical_path
            or slot.live_canonical_path == target_path
        ):
            return None
        before_node = _resolve_canonical_receipt_path(before_tree, slot.live_canonical_path)
        after_node = _resolve_canonical_receipt_path(after_tree, slot.live_canonical_path)
        if before_node is None or after_node is None or before_node != slot.node or after_node != slot.node:
            return None
        row_candidates.append(
            UnassignedSparseCarriedPreserveRow(
                slot_token=slot.slot_token,
                carried_canonical_path=slot.live_canonical_path,
                carried_storage_path=carried_storage,
                enclosing_section_path=section_path,
                before_node_hash=structural_subtree_hash(before_node),
                after_node_hash=structural_subtree_hash(after_node),
                preparation_revision=slot.preparation_revision,
            )
        )
    rows = tuple(
        sorted(row_candidates, key=lambda row: (row.slot_token, row.carried_canonical_path))
    )
    return FiUnassignedSparsePreserveProjection(
        payload_completeness=witness,
        before_target=path_state.before_node,
        after_target=path_state.after_node,
        target_path=target_path,
        assigned_replacement=assigned,
        rows=rows,
        preparation_revision=preparation.preparation_revision,
        validation_revision=validation.validation_revision,
        process_call_token=validation.process_call_token,
    )


def _finland_member_emission_storage_root_prefix(
    before_tree: IRNode,
    after_tree: IRNode,
    *,
    target_path: tuple[tuple[str, str], ...],
    before_target: IRNode,
    after_target: IRNode,
) -> tuple[tuple[str, str], ...] | None:
    """Derive the unique FI storage frame for one subsection target."""

    from lawvm.finland._receipt_path_norm import _qualify_canonical_receipt_storage_path

    before_storage_path = _qualify_canonical_receipt_storage_path(before_tree, target_path)
    after_storage_path = _qualify_canonical_receipt_storage_path(after_tree, target_path)
    if (
        before_storage_path is None
        or after_storage_path is None
        or before_storage_path != after_storage_path
        or len(before_storage_path) < len(target_path)
        or before_storage_path[-len(target_path) :] != target_path
    ):
        return None
    storage_root_prefix = before_storage_path[: -len(target_path)]
    if storage_root_prefix not in ((), (("hcontainer", ""),)):
        return None
    before_node = _resolve_canonical_receipt_path(before_tree, before_storage_path)
    after_node = _resolve_canonical_receipt_path(after_tree, after_storage_path)
    if before_node is not before_target or after_node is not after_target:
        return None
    return storage_root_prefix


def _intro_list_tail_moment_split_attrs_are_proved(
    rop: ResolvedOp,
    canonical_payload: IRNode,
) -> bool:
    """Prove the source-normalizer's intro/list tail split marker.

    The marker is not authority by itself.  Timeline export admits it only on
    the exact parser-owned whole-section payload and only when the marked
    nodes form the structural suffix produced by
    ``_split_intro_list_tail_moment_subsections``: at least two consecutive
    peer momentit after an intro plus numbered-kohta subsection.
    """

    template = rop.op.lo
    source_payload = rop.muutos_ir
    if (
        template is None
        or template.parse_witness is None
        or rop.resolved_action_type not in {"INSERT", "REPLACE"}
        or not rop.targets_whole_unit("section")
        or canonical_payload.kind is not IRNodeKind.SECTION
        or not _semantic_ir_equal(source_payload, canonical_payload)
    ):
        return False

    marked: list[IRNode] = []
    subsections = [
        child
        for child in canonical_payload.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    pending = [canonical_payload]
    while pending:
        node = pending.pop()
        pending.extend(reversed(node.children))
        marker = node.attrs.get("lawvm_source_normalization_rule")
        if marker is None:
            continue
        if (
            marker != INTRO_LIST_TAIL_MOMENT_SPLIT_RULE_ATTR
            or node.kind is not IRNodeKind.SUBSECTION
            or node not in subsections
        ):
            return False
        marked.append(node)
    if len(marked) < 2:
        return False

    first_index = subsections.index(marked[0])
    if first_index == 0 or subsections[first_index:] != marked:
        return False
    labels = [
        int(node.label)
        for node in subsections[first_index - 1 :]
        if node.label is not None and node.label.isdigit()
    ]
    if len(labels) != len(marked) + 1 or labels != list(
        range(labels[0], labels[0] + len(labels))
    ):
        return False

    owner = subsections[first_index - 1]
    paragraphs = [
        child
        for child in owner.children
        if child.kind is IRNodeKind.PARAGRAPH
    ]
    return (
        any(child.kind is IRNodeKind.INTRO for child in owner.children)
        and bool(paragraphs)
        and all(
            paragraph.label == str(index)
            for index, paragraph in enumerate(paragraphs, start=1)
        )
    )


def _source_owned_payload_normalization_is_proved(
    rop: ResolvedOp,
    landed_payload: IRNode,
) -> bool:
    """Prove a landed normalization marker from the canonical payload waist.

    Finland's section-insert chapter-merge recovery may carry a typed payload
    normalization marker (for example, a leading heading moved out of a
    subsection).  The marker is semantic projection metadata, so it may be
    tolerated only when the canonical operation, source payload, and landed
    value are all byte-identical and the parser supplied a witness.  This is a
    narrow evidence check; it does not authorize arbitrary ``lawvm_*`` attrs.
    """

    template = rop.op.lo
    canonical = template.payload if template is not None else None
    if (
        template is None
        or template.parse_witness is None
        or rop.resolved_action_type != "INSERT"
        or not rop.targets_whole_unit("section")
        or canonical is None
        or canonical.kind is not IRNodeKind.SECTION
        or canonical != landed_payload
        or rop.muutos_ir != canonical
    ):
        return False

    markers: list[object] = []

    def collect(node: IRNode) -> None:
        marker = node.attrs.get("lawvm_payload_normalization_rule")
        if marker is not None:
            markers.append(marker)
        for child in node.children:
            collect(child)

    collect(landed_payload)
    if not markers:
        return False
    return all(
        (
            isinstance(marker, str)
            and marker.startswith("ELAB.")
        )
        or (
            isinstance(marker, tuple)
            and bool(marker)
            and all(
                isinstance(value, str) and value.startswith("ELAB.")
                for value in marker
            )
        )
        for marker in markers
    ) and not _has_unproved_semantic_projection_attrs(
        landed_payload,
        proved_attrs=frozenset({"lawvm_payload_normalization_rule"}),
    )


def _source_owned_sparse_subsection_insert_is_proved(
    rop: ResolvedOp,
    landed_payload: IRNode,
) -> bool:
    """Prove the named single-list-tail normalization on one INSERT moment."""

    template = rop.op.lo
    witness = rop.payload_completeness
    source = rop.muutos_ir
    if (
        template is None
        or template.parse_witness is None
        or template.parse_witness.rule_id != "fi.insertion_sub_target"
        or rop.resolved_action_type != "INSERT"
        or not rop.targets_subsection_only()
        or witness is None
        or witness.kind != "sparse_certified"
        or witness.tail_policy != "preserve_unstated_tail"
        or source is None
        or source.kind is not IRNodeKind.SECTION
        or not any(child.kind is IRNodeKind.OMISSION for child in source.children)
        or rop.resolved_amend_sub_ir() != landed_payload
        or landed_payload.kind is not IRNodeKind.SUBSECTION
        or not landed_payload.label
    ):
        return False
    allowed_attrs = {
        "original_sparse_subsection_label",
        "lawvm_payload_normalization_rule",
    }
    if set(landed_payload.attrs) != allowed_attrs:
        return False
    original_label = landed_payload.attrs["original_sparse_subsection_label"]
    if not isinstance(original_label, str) or not original_label.isdigit():
        return False
    marker = landed_payload.attrs["lawvm_payload_normalization_rule"]
    if not (
        isinstance(marker, tuple)
        and marker
        and all(
            isinstance(value, str)
            and value == "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL"
            for value in marker
        )
    ):
        return False
    return not _has_unproved_semantic_projection_attrs(
        landed_payload,
        proved_attrs=frozenset({"lawvm_payload_normalization_rule"}),
    )


def _paths_equal_or_prefix_consistent(
    first: tuple[tuple[str, str], ...],
    second: tuple[tuple[str, str], ...],
) -> bool:
    first = _normalize_receipt_path_for_comparison(first)
    second = _normalize_receipt_path_for_comparison(second)
    return first == second or _paths_consistent_under_prefix(first, second)


def _unique_path_state(
    evidence: AppliedGroupMemberEvidence,
    path: tuple[tuple[str, str], ...],
) -> AppliedPathState | None:
    matches = tuple(state for state in evidence.path_states if state.path == path)
    return matches[0] if len(matches) == 1 else None


def _exact_target_state(
    evidence: AppliedGroupMemberEvidence,
    path: tuple[tuple[str, str], ...],
) -> AppliedPathState | None:
    explicit = evidence.exact_target_state
    if explicit is not None and explicit.path == path:
        return explicit
    return _unique_path_state(evidence, path)


def _exact_ancestor_recovery_projection_state(
    evidence: AppliedGroupMemberEvidence,
    receipt: WriteReceipt,
    target_path: tuple[tuple[str, str], ...],
) -> AppliedPathState | None:
    """Return the one fully accounted ancestor state a recovery actually wrote."""

    if len(receipt.recovery_rule_ids) != 1:
        return None
    recovery_rule_id = receipt.recovery_rule_ids[0]
    # ``recovery_rule_ids`` is the receipt's broader rule namespace, not only
    # the closed ``RecoveryKind`` vocabulary.  The apply-owned part wrapper
    # witness is a typed timeline rule and is handled by the dedicated
    # part-rebind projection path; it must not be coerced as a recovery kind.
    # This dotted, versioned identifier belongs to the timeline projection
    # namespace by design; do not feed it through the closed recovery-kind
    # vocabulary (which would turn a valid typed receipt into an unregistered
    # enum failure). Keep coercion fail-loud for every other unregistered value
    # so a new producer still cannot silently bypass this exact-projection gate.
    if recovery_rule_id == FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID:
        return None
    recovery_kind = coerce_recovery_kind(recovery_rule_id)
    if recovery_kind not in _EXACT_ANCESTOR_PROJECTION_RECOVERY_KINDS:
        return None
    landed_path = receipt.landed_primary_path
    if (
        landed_path is None
        or not landed_path
        or len(landed_path) >= len(target_path)
        or target_path[: len(landed_path)] != landed_path
        or receipt.bound_target_path != target_path
        or receipt.declared_footprint() != (landed_path,)
        or receipt.replaced_paths != (landed_path,)
        or receipt.created_paths
        or receipt.removed_paths
        or receipt.consumed_paths
        or receipt.renumbered_paths
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
    ):
        return None
    state = _unique_path_state(evidence, landed_path)
    if (
        state is None
        or state.before_node is None
        or state.after_node is None
        or state.before_node.kind is not state.after_node.kind
    ):
        return None
    return state


def _receipt_proves_exact_repeal_landing(
    receipt: WriteReceipt,
    state: AppliedPathState,
    target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Validate absence or an apply-only placeholder from the typed receipt."""

    if state.before_node is None:
        return False
    if state.after_node is None:
        return (
            receipt.consumed_paths == (target_path,)
            and not receipt.placeholder_created_paths
        )
    if state.after_node.attrs.get("lawvm_repeal_placeholder") == "1":
        # A scoped repeal can be resolved against an unqualified chapter/section
        # address while the apply helper lands the exact placeholder below one
        # physical ``part`` container. The apply seam owns that one-step rebind
        # through a named recovery marker; accept it here only when the receipt
        # still accounts the exact qualified target and replacement. This is
        # deliberately narrower than the section-specific projection: it proves
        # one descendant placeholder, never a parent or sibling.
        part_rebound_placeholder = (
            receipt.action == "repeal"
            and receipt.bound_target_path is not None
            and len(target_path) == len(receipt.bound_target_path) + 1
            and target_path[0][0] == "part"
            and bool(target_path[0][1])
            and target_path[-1][0]
            in {"subsection", "paragraph", "item", "subitem"}
            and target_path[1:] == receipt.bound_target_path
            and receipt.landed_primary_path == target_path
            and receipt.declared_footprint() == (target_path,)
            and receipt.replaced_paths == (target_path,)
            and not receipt.created_paths
            and not receipt.removed_paths
            and not receipt.consumed_paths
            and not receipt.placeholder_created_paths
            and not receipt.placeholder_consumed_paths
            and not receipt.renumbered_paths
            and receipt.recovery_rule_ids
            == (FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,)
            and not receipt.migration_rule_ids
            and not receipt.fallback_rule_ids
            and receipt.divergence_kind is DivergenceKind.EXPLAINED_BY_RULE
        )
        if part_rebound_placeholder:
            return True
        vts_cross_statute_placeholder = (
            receipt.action == "repeal"
            and receipt.fallback_rule_ids
            == (FI_VTS_CROSS_STATUTE_TARGET_RESOLUTION_RULE_ID,)
            and not receipt.consumed_paths
            and not receipt.created_paths
            and not receipt.removed_paths
            and receipt.replaced_paths in {(), (target_path,)}
            and receipt.placeholder_created_paths == (target_path,)
            and not receipt.placeholder_consumed_paths
            and not receipt.renumbered_paths
            and not receipt.recovery_rule_ids
            and not receipt.migration_rule_ids
        )
        if vts_cross_statute_placeholder:
            return True
        replacement_placeholder = (
            receipt.replaced_paths == (target_path,)
            and not receipt.consumed_paths
            and not receipt.created_paths
            and not receipt.removed_paths
            and not receipt.placeholder_created_paths
            and not receipt.placeholder_consumed_paths
            and not receipt.renumbered_paths
            and not receipt.recovery_rule_ids
            and not receipt.migration_rule_ids
            and not receipt.fallback_rule_ids
        )
        native_repeal_placeholder = (
            not receipt.consumed_paths
            and not receipt.created_paths
            and not receipt.replaced_paths
            and not receipt.removed_paths
            and not receipt.placeholder_consumed_paths
            and not receipt.renumbered_paths
            and not receipt.recovery_rule_ids
            and not receipt.migration_rule_ids
            and not receipt.fallback_rule_ids
            and receipt.placeholder_created_paths == (target_path,)
        )
        return replacement_placeholder or native_repeal_placeholder
    return False
