"""Process-local account of carried live subsections in a sparse REPLACE.

Independently check existing candidate landings. This module retains
preparation/validation frames and proves the accepted conjunction

    Fresh(P, V, H) ∧ D == tree_ops.replace_at(B, p, A)

It never authorizes mutation, changes which replacement lands, or relaxes
strict mode. Emission consumers must recheck Fresh and bind the account to
the exact member occurrence before using its evidence. Retained frames and
identity witnesses are process-local, not a durable schema or portable permit.
"""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, Final, Iterable, cast

from lawvm.core.ir import IRNode
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.mutation_boundary import TreePath, paths_related
from lawvm.core.mutation_events import (
    MutationEvent,
    mutation_event_touched_paths,
)
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core import tree_ops
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
    _qualify_canonical_receipt_storage_path,
    _resolve_canonical_receipt_path,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.payload_normalize import (
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourcePlanSlot,
        FinlandParentSourceProcessTerminal,
    )
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence


SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID: Final = (
    "fi.payload.subsection_replace_carried_context.v1"
)
FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED: Final = (
    "FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED"
)
FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED: Final = (
    "FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED"
)
_SNIPPET_BOUND: Final = 400


class SubsectionReplaceContextResidualCode(StrEnum):
    """Distinguishable residuals for the carried-context account."""

    SOURCE_OCCURRENCE_UNBOUND = "source_occurrence_unbound"
    SOURCE_BODY_NOT_CONSERVED = "source_body_not_conserved"
    CARRIED_SLOT_ORIGIN_UNRESOLVED = "carried_slot_origin_unresolved"
    SLOT_POPULATION_MISMATCH = "slot_population_mismatch"
    PREPARATION_FRAME_STALE = "preparation_frame_stale"
    PREPARATION_OCCURRENCE_MISMATCH = "preparation_occurrence_mismatch"
    PREPARATION_TRANSPORT_INCOMPLETE = "preparation_transport_incomplete"
    PREPARATION_DEPENDENCY_TOUCHED = "preparation_dependency_touched"
    PREPARATION_DEPENDENCY_UNACCOUNTED = "preparation_dependency_unaccounted"
    VALIDATION_FRAME_MISMATCH = "validation_frame_mismatch"
    TARGET_STORAGE_PATH_UNRESOLVED = "target_storage_path_unresolved"
    LANDED_TRANSITION_MISMATCH = "landed_transition_mismatch"
    DOMAIN_OUTSIDE_INITIAL = "domain_outside_initial"
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"
    PREFIX_RETENTION_UNAVAILABLE = "prefix_retention_unavailable"


class PrefixMigrationEvidenceStatus(StrEnum):
    """Whether prefix migration_events were owner-retained vs silently defaulted."""

    CHECKED_EMPTY = "checked_empty"
    RETAINED_NONEMPTY = "retained_nonempty"
    UNAVAILABLE = "unavailable"


# Closed action vocabulary for prefix subject ↔ receipt ↔ event pairing.
# Unknown strings are residuals, not lowercased into an implicit action.
_PREFIX_OWNED_MEMBER_ACTIONS: frozenset[str] = frozenset(
    {"replace", "repeal", "insert", "move", "renumber"}
)


@dataclass(frozen=True, slots=True)
class SubsectionReplaceContextResidual:
    """Blocking residual for a failed preparation or transition check."""

    code: SubsectionReplaceContextResidualCode
    message: str
    member_ref: str = ""
    source_ref: str = ""
    offending_unit: str = ""
    expected: str = ""
    observed: str = ""
    missing_evidence: str = ""
    source_snippet: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not SubsectionReplaceContextResidualCode:
            raise TypeError("residual code must use the exact enum")
        for name in (
            "message",
            "member_ref",
            "source_ref",
            "offending_unit",
            "expected",
            "observed",
            "missing_evidence",
            "source_snippet",
        ):
            value = getattr(self, name)
            if type(value) is not str:
                raise TypeError(f"{name} must be exact str")
        if len(self.source_snippet) > _SNIPPET_BOUND:
            object.__setattr__(
                self, "source_snippet", self.source_snippet[:_SNIPPET_BOUND]
            )


@dataclass(frozen=True, slots=True)
class SubsectionReplaceSlotOrigin:
    """One expanded-payload subsection slot with checked origin."""

    slot_token: str
    slot_index: int
    slot_label: str
    role: str  # "replacement" | "carried_live_context"
    node: IRNode
    live_canonical_path: TreePath | None = None
    preparation_revision: int | None = None

    def __post_init__(self) -> None:
        if self.role not in {"replacement", "carried_live_context"}:
            raise ValueError("slot origin role is not registered")
        if type(self.slot_token) is not str or type(self.slot_index) is not int:
            raise TypeError("slot token/index must be exact types")
        if type(self.node) is not IRNode:
            raise TypeError("slot node must be exact IRNode")
        if self.role == "carried_live_context":
            if self.live_canonical_path is None:
                raise ValueError("carried slot requires a live canonical path")
            if self.preparation_revision is None:
                raise ValueError("carried slot requires preparation revision")


@dataclass(frozen=True, slots=True)
class SubsectionReplaceShellDisposition:
    """Checked disposition for one section/input/output shell child."""

    kind: str
    label: str
    disposition: str  # "replacement_shell" | "carried_shell" | "omission_accounted"
    node: IRNode | None = None


@dataclass(frozen=True, slots=True)
class SubsectionReplacePreparationPartition:
    """Checked source/live partition of an expanded section payload."""

    replacement_slot: SubsectionReplaceSlotOrigin
    carried_slots: tuple[SubsectionReplaceSlotOrigin, ...]
    input_shell_dispositions: tuple[SubsectionReplaceShellDisposition, ...]
    output_shell_dispositions: tuple[SubsectionReplaceShellDisposition, ...]
    omission_shape: str  # "section_leading" | "section_trailing" | "terminal_inner"
    source_body_before_expansion: IRNode
    expanded_payload: IRNode
    live_section: IRNode
    assigned_replacement: IRNode
    target_canonical_path: TreePath
    residuals: tuple[SubsectionReplaceContextResidual, ...] = ()

    @property
    def resolved(self) -> bool:
        return not self.residuals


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
        from lawvm.finland.promotion_apply_occurrence import FiMutationBoundaryDisposition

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

        section_label = tree_ops.normalized_label_key(cited_section_path[-1][1])
        matches = tuple(
            (receipt, path)
            for receipt in insertion.write_receipts
            if receipt.action == "insert"
            for path in receipt.created_paths
            if path and path[-1][0] == "section"
            and tree_ops.normalized_label_key(path[-1][1]) == section_label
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
            or receipt.declared_footprint() != (path,)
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
                for effect in row.declared_footprint()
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


@dataclass(frozen=True, slots=True)
class SubsectionReplacePreparationFrame:
    """Immutable original preparation frame P (never restamped)."""

    compile_tree: IRNode
    preparation_revision: int
    source_work_id: str
    op_id: str
    target_chapter: str
    target_section: str
    target_subsection: str
    target_canonical_path: TreePath
    source_body_before_expansion: IRNode
    live_section: IRNode
    expanded_payload: IRNode
    slot_assignment: SubsectionSlotAssignmentResult
    assigned_replacement: IRNode
    partition: SubsectionReplacePreparationPartition
    lookup_snapshot_rev: int
    normalization_witness_ids: tuple[str, ...] = ()
    payload_completeness: PayloadCompletenessWitness | None = None
    captured_operation_source: OperationSource | None = None
    process_call_token: object | None = field(default=None, compare=False, repr=False)
    historical_replay_prefix: SparseReplacementReplayPrefix | None = field(
        default=None, repr=False,
    )
    historical_cited_work_id: str | None = None
    slot_assignment_occurrence: object | None = field(
        default=None, compare=False, repr=False
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.compile_tree) is not IRNode:
            raise TypeError("compile_tree must be exact IRNode")
        if type(self.preparation_revision) is not int or self.preparation_revision < 0:
            raise TypeError("preparation_revision must be a non-negative int")
        if self.lookup_snapshot_rev != self.preparation_revision:
            raise ValueError(
                "preparation frame requires lookups.snapshot_rev == preparation_revision"
            )
        if type(self.slot_assignment) is not SubsectionSlotAssignmentResult:
            raise TypeError("slot_assignment must be exact SubsectionSlotAssignmentResult")
        if self.slot_assignment_occurrence is None:
            object.__setattr__(self, "slot_assignment_occurrence", self.slot_assignment)
        # Retain a detached assignment copy so caller alias mutation cannot rewrite P.
        object.__setattr__(
            self, "slot_assignment", _retain_or_detach_slot_assignment(self.slot_assignment)
        )
        if type(self.assigned_replacement) is not IRNode:
            raise TypeError("assigned_replacement must be exact IRNode")
        if self.captured_operation_source is not None and type(
            self.captured_operation_source
        ) is not OperationSource:
            raise TypeError("captured_operation_source must be exact OperationSource")
    @property
    def physical_target_path(self) -> TreePath:
        return self.partition.target_canonical_path


@dataclass(frozen=True, slots=True)
class SubsectionReplacePreparationFailure:
    """Typed preparation rejection retained for member-account residual transport.

    Distinct from outside-domain absence: the domain was attempted and the
    checker emitted residuals. Non-granting; never authorizes replay.
    """

    op_id: str
    source_work_id: str
    target_canonical_path: TreePath
    residuals: tuple[SubsectionReplaceContextResidual, ...]
    preparation_revision: int
    compile_tree: IRNode
    process_call_token: object | None = field(default=None, compare=False, repr=False)
    slot_assignment_occurrence: object | None = field(
        default=None, compare=False, repr=False
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.residuals:
            raise ValueError("preparation failure requires at least one residual")
        if type(self.compile_tree) is not IRNode:
            raise TypeError("compile_tree must be exact IRNode")


@dataclass(frozen=True, slots=True)
class SubsectionReplacePrefixMemberSlice:
    """One ordinary APPLIED prefix member with paired effect evidence."""

    op_id: str
    disposition: str
    process_before_revision: int
    process_after_revision: int
    full_tree_before: IRNode
    full_tree_after: IRNode
    write_receipt: WriteReceipt
    write_audit: ObservedWriteAudit
    member_action: str = "replace"
    member_source_work_id: str = ""
    migration_events: tuple[MigrationEvent, ...] = ()
    migration_evidence_status: PrefixMigrationEvidenceStatus = (
        PrefixMigrationEvidenceStatus.CHECKED_EMPTY
    )
    mutation_events: tuple[MutationEvent, ...] = ()
    mutation_evidence_status: PrefixMigrationEvidenceStatus = (
        PrefixMigrationEvidenceStatus.CHECKED_EMPTY
    )

    def __post_init__(self) -> None:
        if type(self.migration_evidence_status) is not PrefixMigrationEvidenceStatus:
            raise TypeError("migration_evidence_status must use the exact enum")
        if self.migration_evidence_status is PrefixMigrationEvidenceStatus.CHECKED_EMPTY:
            if self.migration_events:
                raise ValueError("checked-empty migration status requires empty events")
        if self.migration_evidence_status is PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY:
            if not self.migration_events:
                raise ValueError("retained-nonempty migration status requires events")
        if type(self.mutation_evidence_status) is not PrefixMigrationEvidenceStatus:
            raise TypeError("mutation_evidence_status must use the exact enum")
        if self.mutation_evidence_status is PrefixMigrationEvidenceStatus.CHECKED_EMPTY:
            if self.mutation_events:
                raise ValueError("checked-empty mutation status requires empty events")
        if self.mutation_evidence_status is PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY:
            if not self.mutation_events:
                raise ValueError("retained-nonempty mutation status requires events")
        if self.mutation_evidence_status is PrefixMigrationEvidenceStatus.UNAVAILABLE:
            if self.mutation_events:
                raise ValueError("unavailable mutation status requires empty events")
        if self.disposition != "APPLIED":
            raise ValueError("prefix member must be ordinary APPLIED")
        if self.process_after_revision != self.process_before_revision + 1:
            raise ValueError("prefix member must advance exactly one revision")
        if type(self.full_tree_before) is not IRNode or type(self.full_tree_after) is not IRNode:
            raise TypeError("prefix trees must be exact IRNode")
        if type(self.member_action) is not str or not self.member_action:
            raise ValueError("prefix member_action must be a non-empty str")
        if type(self.member_source_work_id) is not str or not self.member_source_work_id:
            raise ValueError("prefix member_source_work_id must be a non-empty str")
        if type(self.write_receipt) is not WriteReceipt:
            raise TypeError("prefix write_receipt must be exact WriteReceipt")
        if type(self.write_audit) is not ObservedWriteAudit:
            raise TypeError("prefix write_audit must be exact ObservedWriteAudit")


@dataclass(frozen=True, slots=True)
class SubsectionReplaceValidationFrame:
    """Separately captured validation frame V at the member boundary."""

    before_tree: IRNode
    validation_revision: int
    slot_assignment: SubsectionSlotAssignmentResult
    target_canonical_path: TreePath
    captured_op_id: str
    captured_source_work_id: str
    captured_operation_source: OperationSource | None = None
    process_call_token: object | None = field(default=None, compare=False, repr=False)
    historical_replay_prefix: SparseReplacementReplayPrefix | None = field(
        default=None, repr=False,
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.before_tree) is not IRNode:
            raise TypeError("before_tree must be exact IRNode")
        if type(self.validation_revision) is not int or self.validation_revision < 0:
            raise TypeError("validation_revision must be a non-negative int")
        if type(self.slot_assignment) is not SubsectionSlotAssignmentResult:
            raise TypeError("slot_assignment must be exact")
        if type(self.captured_op_id) is not str:
            raise TypeError("captured_op_id must be str")
        if type(self.captured_source_work_id) is not str:
            raise TypeError("captured_source_work_id must be str")
        if self.captured_operation_source is not None and type(
            self.captured_operation_source
        ) is not OperationSource:
            raise TypeError("captured_operation_source must be exact OperationSource")
        # Detach assignment and freeze occurrence coordinates at capture time.
        object.__setattr__(
            self, "slot_assignment", _retain_or_detach_slot_assignment(self.slot_assignment)
        )


@dataclass(frozen=True, slots=True)
class SubsectionReplaceCompileEvidenceBundle:
    """Process-owned compile evidence for one main-fold compile call."""

    compile_tree: IRNode
    compile_revision: int
    process_call_token: object
    preparations: tuple[SubsectionReplacePreparationFrame, ...] = ()
    failures: tuple[SubsectionReplacePreparationFailure, ...] = ()
    is_main_compile: bool = True

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.compile_tree) is not IRNode:
            raise TypeError("compile_tree must be exact IRNode")
        if type(self.compile_revision) is not int or self.compile_revision < 0:
            raise TypeError("compile_revision must be non-negative int")
        if not self.is_main_compile:
            raise ValueError("observer/alternate compile cannot supply this bundle")
        for prep in self.preparations:
            if prep.compile_tree is not self.compile_tree and prep.compile_tree != self.compile_tree:
                raise ValueError("preparation compile tree must join the bundle anchor")
            if prep.preparation_revision != self.compile_revision:
                raise ValueError("preparation revision must equal compile revision")
            if prep.process_call_token is not self.process_call_token:
                raise ValueError("preparation process-call token must join the bundle")

    def preparation_for_resolved_op(
        self, rop: ResolvedOp
    ) -> SubsectionReplacePreparationFrame | None:
        """Join a retained preparation to an incoming source_rop by occurrence.

        Requires exact ``slot_assignment`` object identity plus ``op_id``.
        Equal-valued assignment/path copies are not a substitute for the
        owned occurrence (design: no cache-value / foreign-process join).
        """
        if type(rop) is not ResolvedOp:
            raise TypeError("rop must be exact ResolvedOp")
        # Occurrence join: op_id + target path + assignment *content* equality
        # against a detached snapshot. Workspace identity alone is insufficient
        # (and unsafe: the preparation no longer shares the live map object).
        path = _canonical_target_path(rop)
        if path is None or rop.slot_assignment is None:
            return None
        matches = [
            prep
            for prep in self.preparations
            if prep.op_id == (rop.op_id or "")
            and prep.target_canonical_path == path
            and prep.slot_assignment_occurrence is rop.slot_assignment
        ]
        if len(matches) == 1:
            return matches[0]
        return None

    def failure_for_resolved_op(
        self, rop: ResolvedOp
    ) -> SubsectionReplacePreparationFailure | None:
        """Join a retained preparation failure to an incoming source_rop."""
        if type(rop) is not ResolvedOp:
            raise TypeError("rop must be exact ResolvedOp")
        path = _canonical_target_path(rop)
        if path is None:
            return None
        matches = [
            failure
            for failure in self.failures
            if failure.op_id == (rop.op_id or "")
            and failure.target_canonical_path == path
            and (
                failure.slot_assignment_occurrence is None
                or failure.slot_assignment_occurrence is rop.slot_assignment
            )
        ]
        if len(matches) == 1:
            return matches[0]
        return None


@dataclass(frozen=True, slots=True)
class SubsectionReplaceContextAccount:
    """Checked pairing of preparation, validation, prefix, and transition."""

    rule_id: str
    outcome: str  # "accounted" | "unresolved"
    preparation: SubsectionReplacePreparationFrame | None
    validation: SubsectionReplaceValidationFrame | None
    prefix: tuple[SubsectionReplacePrefixMemberSlice, ...]
    after_tree: IRNode | None
    after_revision: int | None
    storage_path: TreePath | None
    residuals: tuple[SubsectionReplaceContextResidual, ...] = ()
    finding_kind: str = FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED
    # Identity witness only; semantic checks use the retained frames and the
    # receiving member's live source. This reference is never serialized.
    source_rop_occurrence: ResolvedOp | None = field(default=None, compare=False, repr=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.rule_id != SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID:
            raise ValueError("account rule_id is not registered")
        if self.outcome not in {"accounted", "unresolved"}:
            raise ValueError("account outcome is not registered")
        if self.outcome == "accounted":
            if self.residuals:
                raise ValueError("accounted outcome cannot carry residuals")
            if (
                self.preparation is None
                or self.validation is None
                or self.after_tree is None
                or self.after_revision is None
                or self.storage_path is None
            ):
                raise ValueError("accounted outcome requires complete frames")
            if self.finding_kind != FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED:
                raise ValueError("accounted finding kind mismatch")
        else:
            if not self.residuals:
                raise ValueError("unresolved outcome requires residuals")
            if self.finding_kind != FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED:
                raise ValueError("unresolved finding kind mismatch")

    @property
    def accounted(self) -> bool:
        return self.outcome == "accounted"


def _snippet(text: str) -> str:
    return text[:_SNIPPET_BOUND] if type(text) is str else ""


def _detached_ir(node: IRNode) -> IRNode:
    """Retain an independent IR snapshot; shared live-tree aliases are not evidence."""
    if type(node) is not IRNode:
        raise TypeError("detached_ir requires exact IRNode")
    copy = deepcopy(node)
    if type(copy) is not IRNode:
        raise TypeError("detached_ir deepcopy must yield IRNode")
    return copy


def source_snippet_from_node(node: IRNode | None, *, limit: int = 360) -> str | None:
    """Prefer CONTENT/INTRO text over empty section-container .text."""
    if node is None:
        return None
    if node.text:
        return node.text[:limit]
    for child in node.children:
        if child.kind in {IRNodeKind.CONTENT, IRNodeKind.INTRO} and child.text:
            return child.text[:limit]
        nested = source_snippet_from_node(child, limit=limit)
        if nested:
            return nested
    return None



def _residual(
    code: SubsectionReplaceContextResidualCode,
    message: str,
    *,
    member_ref: str = "",
    source_ref: str = "",
    offending_unit: str = "",
    expected: str = "",
    observed: str = "",
    missing_evidence: str = "",
    source_snippet: str = "",
) -> SubsectionReplaceContextResidual:
    return SubsectionReplaceContextResidual(
        code=code,
        message=message,
        member_ref=member_ref,
        source_ref=source_ref,
        offending_unit=offending_unit,
        expected=expected,
        observed=observed,
        missing_evidence=missing_evidence,
        source_snippet=_snippet(source_snippet),
    )


def _slot_token(index: int, label: str | None) -> str:
    if label:
        return f"{index + 1}:{label}"
    return f"{index + 1}:(unlabeled)"


def _section_subsections(section: IRNode) -> tuple[IRNode, ...]:
    return tuple(
        child for child in section.children if child.kind is IRNodeKind.SUBSECTION
    )


def _is_omission(node: IRNode) -> bool:
    return node.kind is IRNodeKind.OMISSION


def _body_children(node: IRNode) -> tuple[IRNode, ...]:
    return tuple(
        child
        for child in node.children
        if child.kind
        not in {
            IRNodeKind.NUM,
            IRNodeKind.HEADING,
            IRNodeKind.OMISSION,
        }
    )


def _subsection_shell_hidden_semantic_body(subsection: IRNode) -> str | None:
    """Reject subsection-level NUM/HEADING shells that carry nested semantic body."""
    if subsection.kind is not IRNodeKind.SUBSECTION:
        return None
    for child in subsection.children:
        if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING} and child.children:
            return "num_has_nested_body"
    return None


def _mutation_event_resolved_target_accounted(
    event: MutationEvent,
    *,
    resolved_target: TreePath,
) -> bool:
    for footprint_path in mutation_event_touched_paths(event):
        if paths_related(resolved_target, footprint_path):
            return True
    return False


def _prefix_member_action_from_evidence(
    *,
    rop: object | None,
    mutations: tuple[MutationEvent, ...],
) -> str | SubsectionReplaceContextResidual:
    """Retain the member action subject for prefix effect pairing.

    Ground ``member_action`` on the retained rop subject. Mutation-event
    actions must join that subject; deriving the subject from the events
    alone is a self-echo (hostile events would mint their own expected
    action).
    """
    op_id = getattr(rop, "op_id", "") if rop is not None else ""
    op_type = None
    if rop is not None:
        op_type = getattr(rop, "op_type", None)
        if op_type is None:
            op_type = getattr(rop, "resolved_action_type", None)
        if op_type is None:
            op_type = getattr(rop, "resolved_op_type", None)
    if op_type is None:
        return _residual(
            SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
            "prefix member action subject unavailable on retained rop",
            member_ref=str(op_id),
            missing_evidence="member_action",
        )
    name = getattr(op_type, "name", None) or getattr(op_type, "value", None) or str(op_type)
    member_action = str(name).lower()
    if member_action not in _PREFIX_OWNED_MEMBER_ACTIONS:
        return _residual(
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
            "prefix member action is outside the owned action vocabulary",
            member_ref=str(op_id),
            observed=member_action,
            missing_evidence="member_action",
        )
    if not mutations:
        return member_action
    actions = {str(event.action or "") for event in mutations}
    if len(actions) != 1 or not next(iter(actions)):
        return _residual(
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
            "prefix mutation events do not share one member action subject",
            member_ref=str(op_id),
            observed=str(sorted(actions)),
        )
    event_action = next(iter(actions))
    if event_action != member_action:
        return _residual(
            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
            "prefix mutation event action does not pair with the retained member subject",
            member_ref=str(op_id),
            expected=member_action,
            observed=event_action,
        )
    return member_action


def _finite_body_domain_ok(subsection: IRNode) -> tuple[bool, str]:
    """Finite initial body: one CONTENT, or INTRO + labelled PARAGRAPHs."""
    if subsection.kind is not IRNodeKind.SUBSECTION:
        return False, "not_subsection"
    if subsection.text:
        return False, "nonempty_subsection_text"
    body = _body_children(subsection)
    if not body:
        return False, "empty_body"
    if len(body) == 1 and body[0].kind is IRNodeKind.CONTENT:
        if body[0].children:
            return False, "content_has_children"
        return True, "single_content"
    if body[0].kind is not IRNodeKind.INTRO:
        return False, "expected_intro_or_content"
    # Finite domain: INTRO owns its text leaf; nested INTRO children are outside.
    if body[0].children:
        return False, "intro_has_children"
    paragraphs = body[1:]
    if not paragraphs:
        return False, "intro_without_paragraphs"
    seen: set[str] = set()
    for para in paragraphs:
        if para.kind is not IRNodeKind.PARAGRAPH:
            return False, "non_paragraph_body_child"
        if not para.label or para.label in seen:
            return False, "duplicate_or_missing_paragraph_label"
        if para.text:
            return False, "nonempty_paragraph_text"
        seen.add(para.label)
        para_kids = para.children
        num_kids = [c for c in para_kids if c.kind is IRNodeKind.NUM]
        content_kids = [c for c in para_kids if c.kind is IRNodeKind.CONTENT]
        other = [
            c
            for c in para_kids
            if c.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
        ]
        if len(num_kids) != 1 or len(content_kids) != 1 or other:
            return False, "paragraph_roster_shape"
        # Finite grammar: NUM is a leaf; nested body under NUM is outside domain.
        if num_kids[0].children:
            return False, "num_has_nested_body"
        if content_kids[0].children:
            return False, "nested_paragraph_content"
    return True, "intro_paragraphs"


def _strip_terminal_omission(subsection: IRNode) -> tuple[IRNode, bool]:
    """Strip one terminal omission annotation from a subsection body."""
    kids = list(subsection.children)
    if kids and _is_omission(kids[-1]):
        return replace(subsection, children=tuple(kids[:-1])), True
    return subsection, False


def _account_source_input_children(
    source_section: IRNode,
) -> tuple[
    tuple[SubsectionReplaceShellDisposition, ...],
    IRNode | None,
    str | None,
    SubsectionReplaceContextResidual | None,
]:
    """Account every input source child of the pre-expansion section payload."""
    dispositions: list[SubsectionReplaceShellDisposition] = []
    replacement: IRNode | None = None
    omission_shape: str | None = None
    subsections = [c for c in source_section.children if c.kind is IRNodeKind.SUBSECTION]
    omissions = [c for c in source_section.children if _is_omission(c)]
    for child in source_section.children:
        if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}:
            dispositions.append(
                SubsectionReplaceShellDisposition(
                    kind=child.kind.value,
                    label=child.label or "",
                    disposition="replacement_shell",
                    node=child,
                )
            )
            continue
        if _is_omission(child):
            dispositions.append(
                SubsectionReplaceShellDisposition(
                    kind=child.kind.value,
                    label=child.label or "",
                    disposition="omission_accounted",
                    node=child,
                )
            )
            continue
        if child.kind is IRNodeKind.SUBSECTION:
            if replacement is not None:
                return (
                    (),
                    None,
                    None,
                    _residual(
                        SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                        "initial domain admits exactly one source subsection",
                        offending_unit=child.label or "",
                        source_snippet=child.text,
                    ),
                )
            replacement = child
            dispositions.append(
                SubsectionReplaceShellDisposition(
                    kind=child.kind.value,
                    label=child.label or "",
                    disposition="replacement_shell",
                    node=child,
                )
            )
            continue
        return (
            (),
            None,
            None,
            _residual(
                SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                "unknown source child remains unaccounted",
                offending_unit=f"{child.kind.value}:{child.label or ''}",
                source_snippet=child.text,
                missing_evidence="explicit child disposition",
            ),
        )
    if replacement is None:
        return (
            (),
            None,
            None,
            _residual(
                SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND,
                "source section supplies no replacement subsection",
                missing_evidence="uniquely bound source subsection",
            ),
        )
    # Section-level omission shape.
    if omissions:
        if len(omissions) != 1:
            return (
                (),
                None,
                None,
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "multiple section-level omissions are outside the initial domain",
                ),
            )
        kids = list(source_section.children)
        first_sub_i = next(
            i for i, c in enumerate(kids) if c.kind is IRNodeKind.SUBSECTION
        )
        last_sub_i = next(
            i for i in range(len(kids) - 1, -1, -1) if kids[i].kind is IRNodeKind.SUBSECTION
        )
        om_i = next(i for i, c in enumerate(kids) if _is_omission(c))
        if om_i < first_sub_i:
            omission_shape = "section_leading"
        elif om_i > last_sub_i:
            omission_shape = "section_trailing"
        else:
            return (
                (),
                None,
                None,
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "intervening section-level omission is outside the initial domain",
                ),
            )
    else:
        # Terminal inner omission inside the replacement subsection.
        stripped, had = _strip_terminal_omission(replacement)
        if not had:
            return (
                (),
                None,
                None,
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "source body has no accounted omission shape",
                ),
            )
        # No body after the omission; omission must be terminal.
        if any(_is_omission(c) for c in stripped.children):
            return (
                (),
                None,
                None,
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "nested or non-terminal inner omission is outside the initial domain",
                ),
            )
        replacement = stripped
        omission_shape = "terminal_inner"
        dispositions.append(
            SubsectionReplaceShellDisposition(
                kind=IRNodeKind.OMISSION.value,
                label="",
                disposition="omission_accounted",
                node=None,
            )
        )
    # Section-level omission does not authorize an inner omission hole in the
    # replacement subsection; that remains outside the initial domain.
    if replacement is not None and any(_is_omission(c) for c in replacement.children):
        return (
            (),
            None,
            None,
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "nested or non-terminal inner omission is outside the initial domain",
            ),
        )
    if len(subsections) != 1:
        return (
            (),
            None,
            None,
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "initial domain requires exactly one source subsection body",
            ),
        )
    return tuple(dispositions), replacement, omission_shape, None


def _subsection_body_facets_match(source_body: IRNode, live_target: IRNode) -> bool:
    """Recursive finite-domain body roster match (kinds/labels/NUM spine).

    Replacement INTRO/CONTENT text may differ from live under REPLACE; the
    empty-remainder obligation is that every live typed facet identity is
    supplied by the source roster, not that the new wording equals the old.
    """
    ok_s, _ = _finite_body_domain_ok(source_body)
    ok_l, _ = _finite_body_domain_ok(live_target)
    if not ok_s or not ok_l:
        return False
    src_body = _body_children(source_body)
    live_body = _body_children(live_target)
    if len(src_body) != len(live_body):
        return False
    for s_child, l_child in zip(src_body, live_body, strict=True):
        if s_child.kind != l_child.kind or (s_child.label or "") != (l_child.label or ""):
            return False
        if s_child.kind is IRNodeKind.CONTENT:
            continue
        if s_child.kind is IRNodeKind.INTRO:
            continue
        if s_child.kind is IRNodeKind.PARAGRAPH:
            s_nums = [c for c in s_child.children if c.kind is IRNodeKind.NUM]
            l_nums = [c for c in l_child.children if c.kind is IRNodeKind.NUM]
            s_content = [c for c in s_child.children if c.kind is IRNodeKind.CONTENT]
            l_content = [c for c in l_child.children if c.kind is IRNodeKind.CONTENT]
            if len(s_nums) != 1 or len(l_nums) != 1:
                return False
            if len(s_content) != 1 or len(l_content) != 1:
                return False
            if (s_nums[0].text or "") != (l_nums[0].text or ""):
                return False
            continue
        return False
    return True


def _empty_inner_remainder(
    source_body: IRNode, live_target: IRNode
) -> SubsectionReplaceContextResidual | None:
    """Terminal-inner omission: every live body facet identity is source-supplied."""
    ok_s, shape_s = _finite_body_domain_ok(source_body)
    ok_l, shape_l = _finite_body_domain_ok(live_target)
    if not ok_s:
        return _residual(
            SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
            f"source body outside finite domain: {shape_s}",
            source_snippet=source_snippet_from_node(source_body) or "",
        )
    if not ok_l:
        return _residual(
            SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
            f"live target body outside finite domain: {shape_l}",
        )
    for label, body in (("source", source_body), ("live", live_target)):
        shell_issue = _subsection_shell_hidden_semantic_body(body)
        if shell_issue is not None:
            return _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                f"{label} target body outside finite domain: {shell_issue}",
                source_snippet=source_snippet_from_node(source_body) or "",
            )
    if not _subsection_body_facets_match(source_body, live_target):
        return _residual(
            SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
            "terminal-inner omission requires identical typed body facets including content",
            missing_evidence="empty target remainder",
            source_snippet=source_snippet_from_node(source_body) or "",
        )
    return None


def _section_attr_items(section: IRNode) -> tuple[tuple[str, str], ...]:
    """Stable attr view for shell accounting (never erase attrs)."""
    raw = section.attrs
    if not raw:
        return ()
    items: list[tuple[str, str]] = []
    for key, value in raw.items():
        if type(key) is not str:
            raise TypeError(
                f"section attr keys must be str; got {type(key).__name__}"
            )
        # Preserve exact scalar forms via deterministic repr for non-str values.
        rendered = value if type(value) is str else repr(value)
        items.append((key, rendered))
    return tuple(sorted(items))


def _public_section_attr_items(section: IRNode) -> tuple[tuple[str, str], ...]:
    """Identity/shell attrs excluding internal ``lawvm_*`` projection markers."""
    return tuple(
        (key, value)
        for key, value in _section_attr_items(section)
        if not key.startswith("lawvm_")
    )


def _account_section_containers(
    *labeled_sections: tuple[str, IRNode],
) -> SubsectionReplaceContextResidual | None:
    """Account source/expanded section shells without restamping the live one.

    Nonempty attrs are allowed. Internal ``lawvm_*`` projection markers on the
    source body are not required on the expanded payload. When the expanded
    payload carries public attrs, they must be conserved from the source shell
    (forged or newly invented identity is residual). An expanded payload with
    no public attrs leaves live identity on the live section. The live shell is
    a separate target-container subject: its public identity is checked by the
    qualified occurrence join and the exact landed ``replace_at`` transition,
    not by accidental source/expanded/live attr equality. Never erase attrs.
    """
    by_label: dict[str, IRNode] = {}
    for label, section in labeled_sections:
        by_label[label] = section
        if section.text:
            return _residual(
                SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                f"{label} section container text must be empty in the finite domain",
                offending_unit=label,
                source_snippet=section.text[:_SNIPPET_BOUND],
            )
        try:
            _section_attr_items(section)
        except TypeError as exc:
            return _residual(
                SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                f"{label} section container attrs are not accountable: {exc}",
                offending_unit=label,
                observed=repr(dict(section.attrs))[:_SNIPPET_BOUND],
            )
    source = by_label.get("source")
    expanded = by_label.get("expanded")
    if source is not None and expanded is not None:
        source_pub = _public_section_attr_items(source)
        expanded_pub = _public_section_attr_items(expanded)
        if source_pub != expanded_pub:
            return _residual(
                SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                "expanded section public attrs are not conserved from source shell",
                offending_unit="expanded",
                expected=repr(dict(source_pub)),
                observed=repr(dict(expanded_pub)),
            )
    return None


def _verify_sparse_bindings_for_replacement_slot(
    slot_assignment: SubsectionSlotAssignmentResult,
    *,
    op_id: str,
    replacement_slot_index: int,
) -> SubsectionReplaceContextResidual | None:
    """Sparse bindings for this op must select only the replacement payload slot.

    ``SparsePayloadSlotBinding.payload_slot_index`` is 1-based (owner:
    ``payload_normalize``); ``replacement_slot_index`` is 0-based enumerate.
    """
    expected_binding_index = replacement_slot_index + 1
    for binding in slot_assignment.sparse_slot_bindings:
        if binding.op_id and binding.op_id != op_id:
            continue
        if binding.payload_slot_index != expected_binding_index:
            return _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "sparse slot binding does not select the replacement payload index",
                member_ref=op_id,
                expected=str(expected_binding_index),
                observed=str(binding.payload_slot_index),
            )
    return None


def _source_subsection_binds_target(
    source_sub: IRNode,
    *,
    target_subsection: str,
) -> SubsectionReplaceContextResidual | None:
    """Source label or positional witness must bind the resolved target."""
    label = source_sub.label or ""
    if label == target_subsection:
        return None
    positional = (source_sub.attrs or {}).get("lawvm_source_positional_label")
    if positional is not None and str(positional) == target_subsection:
        return None
    return _residual(
        SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND,
        "source subsection label does not bind to the resolved target subsection",
        expected=target_subsection,
        observed=label,
        source_snippet=source_snippet_from_node(source_sub) or "",
    )


def _verify_member_slot_resolution_lanes_agree(
    slot_assignment: SubsectionSlotAssignmentResult,
    *,
    op_id: str,
    op: AmendmentOp | None = None,
) -> SubsectionReplaceContextResidual | None:
    """Identity-keyed and stable-op-id lanes must agree for the incoming member."""
    smap = slot_assignment.subsec_map
    stable_node = smap.for_stable_op_id(op_id)
    if op is not None:
        identity_node = smap.for_op(op)
        if identity_node is not None and stable_node is not None:
            if identity_node != stable_node:
                return _residual(
                    SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                    "assignment identity and stable resolution lanes diverge for member",
                    member_ref=op_id,
                    expected="matching identity and stable bindings",
                    observed="divergent IRNode values",
                )
    stable_keys = getattr(smap, "_stable_id_by_identity_key", {})
    by_op = getattr(smap, "_by_op_id", {})
    for identity_key, bound_stable_id in stable_keys.items():
        if bound_stable_id != op_id:
            continue
        identity_node = by_op.get(identity_key)
        if identity_node is None or stable_node is None:
            continue
        if identity_node != stable_node:
            return _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "assignment identity and stable resolution lanes diverge for member",
                member_ref=op_id,
                expected="matching identity and stable bindings",
                observed="divergent IRNode values",
            )
    # Complete population: every identity-keyed entry must be owned by this
    # member. Stable-only map equality cannot hide foreign identity-only
    # bindings (``__eq__`` ignores ``_by_op_id`` when stable bindings exist).
    member_identity_key = id(op) if op is not None else None
    for identity_key, identity_node in by_op.items():
        bound_stable_id = stable_keys.get(identity_key)
        if bound_stable_id == op_id:
            continue
        if member_identity_key is not None and identity_key == member_identity_key:
            continue
        observed = (
            bound_stable_id
            if bound_stable_id is not None
            else _slot_token(-1, identity_node.label or "")
        )
        return _residual(
            SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
            "assignment identity map binds a body outside the one-op inventory",
            member_ref=op_id,
            expected="member-owned identity bindings only",
            observed=observed,
        )
    return None


def _verify_stable_assignment_against_carried(
    slot_assignment: SubsectionSlotAssignmentResult,
    *,
    op_id: str,
    assigned: IRNode,
    carried_nodes: tuple[IRNode, ...],
    group_op_count: int = 1,
) -> SubsectionReplaceContextResidual | None:
    """Account stable-map population relative to this member's carried slots.

    Group mates may bind other replacement bodies in the same map when
    ``group_op_count`` is greater than one. For the one-operation domain, every
    stable binding must map only to this member's assigned replacement or a
    carried live-context sibling accounted in the partition.
    """
    bindings = slot_assignment.subsec_map.stable_op_id_bindings()
    if not any(bound_id == op_id for bound_id, _ in bindings):
        return _residual(
            SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
            "assignment stable map contains contradictory op_id binding",
            member_ref=op_id,
            expected=op_id,
            observed="missing",
        )
    assigned_stripped, _ = _strip_terminal_omission(assigned)
    carried_ids = {id(node) for node in carried_nodes}
    for bound_id, node in bindings:
        if bound_id == op_id:
            if node != assigned and node != assigned_stripped:
                return _residual(
                    SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                    "assignment stable map contains contradictory op_id binding",
                    member_ref=op_id,
                    expected="assigned replacement",
                    observed=_slot_token(-1, node.label or ""),
                )
            continue
        if node == assigned or node == assigned_stripped:
            return _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "assignment stable map contains contradictory op_id binding",
                member_ref=op_id,
                expected=op_id,
                observed=bound_id,
            )
        if id(node) in carried_ids or any(node == carried for carried in carried_nodes):
            return _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "assignment stable map contains contradictory op_id binding",
                member_ref=op_id,
                expected="carried live context unbound",
                observed=bound_id,
            )
        # One-op domain: any other stable binding is outside accounted inventory.
        # (Do not put IRNode in a set — attrs carry unhashable FrozenDict.)
        if group_op_count == 1:
            return _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "assignment stable map binds a body outside the one-op inventory",
                member_ref=op_id,
                expected="assigned or carried population only",
                observed=bound_id,
            )
    return None


def _canonical_target_path(rop: ResolvedOp) -> TreePath | None:
    address = rop.resolved_target_address
    if address is None or not address.path:
        return None
    return tuple((str(kind), str(label)) for kind, label in address.path)


def _section_path_from_target(target: TreePath) -> TreePath:
    if len(target) < 2:
        raise ValueError("subsection target path too short for section")
    return target[:-1]


def _unique_live_sibling(
    live_section: IRNode,
    *,
    label: str,
    exclude_label: str,
) -> IRNode | None:
    matches = [
        child
        for child in _section_subsections(live_section)
        if (child.label or "") == label and (child.label or "") != exclude_label
    ]
    if exclude_label and label == exclude_label:
        return None
    if len(matches) != 1:
        return None
    return matches[0]


def check_subsection_replace_context_preparation(
    *,
    source_body_before_expansion: IRNode,
    live_section: IRNode,
    expanded_payload: IRNode,
    slot_assignment: SubsectionSlotAssignmentResult,
    op_id: str,
    target_canonical_path: TreePath,
    compile_tree: IRNode,
    preparation_revision: int,
    lookup_snapshot_rev: int,
    source_work_id: str,
    target_chapter: str,
    target_section: str,
    target_subsection: str,
    payload_completeness: PayloadCompletenessWitness | None = None,
    normalization_witness_ids: tuple[str, ...] = (),
    process_call_token: object | None = None,
    captured_operation_source: OperationSource | None = None,
    historical_replay_prefix: SparseReplacementReplayPrefix | None = None,
    historical_cited_work_id: str | None = None,
    group_op_count: int = 1,
    action_is_replace: bool = True,
) -> SubsectionReplacePreparationFrame | tuple[SubsectionReplaceContextResidual, ...]:
    """Preparation checker: partition expanded payload by source vs live origin.

    Does not call the candidate merger to obtain an expected answer.
    """
    residuals: list[SubsectionReplaceContextResidual] = []
    if not action_is_replace or group_op_count != 1:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "initial domain admits exactly one whole-subsection REPLACE",
            ),
        )
    if lookup_snapshot_rev != preparation_revision:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
                "lookups.snapshot_rev must equal preparation revision",
                expected=str(preparation_revision),
                observed=str(lookup_snapshot_rev),
            ),
        )
    if type(source_body_before_expansion) is not IRNode:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND,
                "source body before expansion is unbound",
            ),
        )
    if source_body_before_expansion.kind is not IRNodeKind.SECTION:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "source body must be a section payload",
            ),
        )
    if live_section.kind is not IRNodeKind.SECTION:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                "live preparation section is missing",
            ),
        )
    container_err = _account_section_containers(
        ("source", source_body_before_expansion),
        ("expanded", expanded_payload),
        ("live", live_section),
    )
    if container_err is not None:
        return (container_err,)
    # Independently resolve L in compile tree scope.
    authored_target = target_canonical_path
    section_path = _section_path_from_target(authored_target)
    if historical_replay_prefix is not None and historical_cited_work_id is not None:
        historical_path = historical_replay_prefix.inserted_section_path(
            source_work_id=source_work_id,
            cited_work_id=historical_cited_work_id,
            cited_section_path=section_path,
            live_tree=historical_replay_prefix.input_tree,
        )
        if historical_path is None:
            return (_residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "cited insertion does not bind a surviving section occurrence",
                offending_unit=str(section_path),
            ),)
        section_path = historical_path
        target_canonical_path = (*historical_path, authored_target[-1])
    storage_section = _qualify_canonical_receipt_storage_path(compile_tree, section_path)
    if storage_section is None:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "live section path is absent or ambiguous in the compile tree",
                offending_unit=str(section_path),
            ),
        )
    resolved_live = tree_ops.resolve(compile_tree, storage_section)
    if resolved_live != live_section:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "retained live section does not join the compile-tree occurrence",
            ),
        )

    input_disps, source_sub, omission_shape, input_err = _account_source_input_children(
        source_body_before_expansion
    )
    if input_err is not None or source_sub is None or omission_shape is None:
        return (input_err,) if input_err is not None else (
            _residual(
                SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND,
                "source subsection unbound",
            ),
        )

    ok_body, body_shape = _finite_body_domain_ok(source_sub)
    if not ok_body:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                f"source replacement body outside finite domain: {body_shape}",
                source_snippet=source_sub.text,
            ),
        )
    label_err = _source_subsection_binds_target(
        source_sub, target_subsection=target_subsection
    )
    if label_err is not None:
        return (label_err,)

    assigned = slot_assignment.for_stable_op_id(op_id)
    if assigned is None:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SOURCE_OCCURRENCE_UNBOUND,
                "assignment has no replacement slot for this op_id",
                member_ref=op_id,
            ),
        )
    if assigned != source_sub:
        # Allow only the explicit terminal-omission strip already applied.
        if omission_shape != "terminal_inner" or assigned != source_sub:
            # Re-check equality after stripping omission from assigned if present.
            assigned_stripped, _ = _strip_terminal_omission(assigned)
            if assigned_stripped != source_sub and assigned != source_sub:
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                        "assigned replacement is not the source-derived subsection",
                        member_ref=op_id,
                        source_snippet=source_sub.text,
                        expected="source subsection after named transformations",
                        observed="assigned slot",
                    ),
                )
            assigned = assigned_stripped if assigned_stripped == source_sub else assigned

    if omission_shape == "terminal_inner":
        live_target_path = _qualify_canonical_receipt_storage_path(
            compile_tree, target_canonical_path
        )
        if live_target_path is None:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                    "live target path unresolved for empty-remainder check",
                ),
            )
        live_target = tree_ops.resolve(compile_tree, live_target_path)
        if live_target is None:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                    "live target subsection unresolved for empty-remainder check",
                ),
            )
        remainder_err = _empty_inner_remainder(source_sub, live_target)
        if remainder_err is not None:
            return (remainder_err,)

    if expanded_payload.kind is not IRNodeKind.SECTION:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "expanded payload is not a section",
            ),
        )

    expanded_subs = _section_subsections(expanded_payload)
    if not expanded_subs:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "expanded payload has no subsection slots",
            ),
        )

    # Partition: exactly one replacement slot (= assigned), rest carried live.
    replacement_indices = [
        i for i, node in enumerate(expanded_subs) if node == assigned
    ]
    if len(replacement_indices) != 1:
        # Also accept assigned with terminal omission still attached.
        replacement_indices = [
            i
            for i, node in enumerate(expanded_subs)
            if _strip_terminal_omission(node)[0] == assigned or node == assigned
        ]
    if len(replacement_indices) != 1:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "expanded payload must contain exactly one replacement slot",
                expected="1",
                observed=str(len(replacement_indices)),
            ),
        )
    rep_i = replacement_indices[0]
    binding_err = _verify_sparse_bindings_for_replacement_slot(
        slot_assignment,
        op_id=op_id,
        replacement_slot_index=rep_i,
    )
    if binding_err is not None:
        return (binding_err,)
    replacement_origin = SubsectionReplaceSlotOrigin(
        slot_token=_slot_token(rep_i, expanded_subs[rep_i].label),
        slot_index=rep_i,
        slot_label=expanded_subs[rep_i].label or "",
        role="replacement",
        node=expanded_subs[rep_i],
    )

    live_subs = _section_subsections(live_section)
    target_label = target_subsection
    complementary_live = tuple(
        child for child in live_subs if (child.label or "") != target_label
    )
    carried: list[SubsectionReplaceSlotOrigin] = []
    for i, node in enumerate(expanded_subs):
        if i == rep_i:
            continue
        label = node.label or ""
        live_match = [
            live
            for live in complementary_live
            if live == node and (live.label or "") == label
        ]
        if len(live_match) != 1:
            residuals.append(
                _residual(
                    SubsectionReplaceContextResidualCode.CARRIED_SLOT_ORIGIN_UNRESOLVED,
                    "carried slot does not uniquely equal a complementary live sibling",
                    offending_unit=_slot_token(i, label),
                    source_snippet=node.text,
                )
            )
            continue
        live_path: TreePath = (*section_path, ("subsection", label))
        carried.append(
            SubsectionReplaceSlotOrigin(
                slot_token=_slot_token(i, label),
                slot_index=i,
                slot_label=label,
                role="carried_live_context",
                node=node,
                live_canonical_path=live_path,
                preparation_revision=preparation_revision,
            )
        )
    if residuals:
        return tuple(residuals)

    carried_nodes = tuple(slot.node for slot in carried)
    if carried_nodes != complementary_live:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "carried population must equal the entire complementary live subsection population in order",
                expected=str(tuple(c.label or "" for c in complementary_live)),
                observed=str(tuple(c.slot_label for c in carried)),
            ),
        )
    lane_err = _verify_member_slot_resolution_lanes_agree(
        slot_assignment,
        op_id=op_id,
    )
    if lane_err is not None:
        return (lane_err,)
    population_err = _verify_stable_assignment_against_carried(
        slot_assignment,
        op_id=op_id,
        assigned=assigned,
        carried_nodes=carried_nodes,
        group_op_count=group_op_count,
    )
    if population_err is not None:
        return (population_err,)

    leftover_tokens = tuple(slot_assignment.unassigned_payload_slots)
    expected_tokens = tuple(slot.slot_token for slot in carried)
    if leftover_tokens != expected_tokens:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "leftover tokens must bijectively match the carried population",
                expected=str(expected_tokens),
                observed=str(leftover_tokens),
            ),
        )
    used_subs = tuple(slot_assignment.used_subs)
    if used_subs != (rep_i,):
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "used_subs must select exactly the replacement slot index",
                expected=str((rep_i,)),
                observed=str(used_subs),
            ),
        )
    used_node = expanded_subs[used_subs[0]]
    used_stripped, _ = _strip_terminal_omission(used_node)
    if used_node != assigned and used_stripped != assigned:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.SLOT_POPULATION_MISMATCH,
                "used_subs slot is not the assigned replacement body",
                member_ref=op_id,
                expected="assigned replacement",
                observed=_slot_token(used_subs[0], used_node.label),
            ),
        )
    if not leftover_tokens:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "initial domain requires nonempty carried leftovers",
            ),
        )

    # Output shell dispositions: every expanded child accounted.
    source_shell_nodes = tuple(
        c
        for c in source_body_before_expansion.children
        if c.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}
    )
    live_shell_nodes = tuple(
        c
        for c in live_section.children
        if c.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}
    )
    output_disps: list[SubsectionReplaceShellDisposition] = []
    for child in expanded_payload.children:
        if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}:
            if child in source_shell_nodes:
                shell_disp = "replacement_shell"
            elif child in live_shell_nodes:
                shell_disp = "carried_shell"
            elif any(child == node for node in (*source_shell_nodes, *live_shell_nodes)):
                shell_disp = (
                    "replacement_shell"
                    if any(child == node for node in source_shell_nodes)
                    else "carried_shell"
                )
            else:
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                        "output NUM/HEADING shell has no source or live shell origin",
                        offending_unit=f"{child.kind.value}:{child.label or ''}",
                        source_snippet=source_snippet_from_node(child) or "",
                    ),
                )
            output_disps.append(
                SubsectionReplaceShellDisposition(
                    kind=child.kind.value,
                    label=child.label or "",
                    disposition=shell_disp,
                    node=child,
                )
            )
        elif child.kind is IRNodeKind.SUBSECTION:
            role = (
                "replacement_shell"
                if child is expanded_subs[rep_i] or child == expanded_subs[rep_i]
                else "carried_shell"
            )
            output_disps.append(
                SubsectionReplaceShellDisposition(
                    kind=child.kind.value,
                    label=child.label or "",
                    disposition=role,
                    node=child,
                )
            )
        elif _is_omission(child):
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                    "expanded payload still carries an unaccounted omission child",
                ),
            )
        else:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.SOURCE_BODY_NOT_CONSERVED,
                    "expanded payload has an unaccounted child",
                    offending_unit=f"{child.kind.value}:{child.label or ''}",
                ),
            )

    detached_compile = _detached_ir(compile_tree)
    detached_live = _detached_ir(live_section)
    detached_source_body = _detached_ir(source_body_before_expansion)
    detached_expanded = _detached_ir(expanded_payload)
    detached_assigned = _detached_ir(assigned)
    replacement_origin = replace(
        replacement_origin,
        node=_detached_ir(replacement_origin.node),
    )
    carried = [
        replace(slot, node=_detached_ir(slot.node)) for slot in carried
    ]
    partition = SubsectionReplacePreparationPartition(
        replacement_slot=replacement_origin,
        carried_slots=tuple(carried),
        input_shell_dispositions=input_disps,
        output_shell_dispositions=tuple(output_disps),
        omission_shape=omission_shape,
        source_body_before_expansion=detached_source_body,
        expanded_payload=detached_expanded,
        live_section=detached_live,
        assigned_replacement=detached_assigned,
        target_canonical_path=target_canonical_path,
    )
    return SubsectionReplacePreparationFrame(
        compile_tree=detached_compile,
        preparation_revision=preparation_revision,
        source_work_id=source_work_id,
        op_id=op_id,
        target_chapter=target_chapter,
        target_section=target_section,
        target_subsection=target_subsection,
        target_canonical_path=authored_target,
        historical_replay_prefix=historical_replay_prefix,
        historical_cited_work_id=historical_cited_work_id,
        source_body_before_expansion=detached_source_body,
        live_section=detached_live,
        expanded_payload=detached_expanded,
        slot_assignment=slot_assignment,
        assigned_replacement=detached_assigned,
        partition=partition,
        lookup_snapshot_rev=lookup_snapshot_rev,
        normalization_witness_ids=normalization_witness_ids,
        payload_completeness=payload_completeness,
        captured_operation_source=captured_operation_source,
        process_call_token=process_call_token,
    )


def _ancestor_selector_spine(root: IRNode, path: TreePath) -> tuple[IRNode, ...]:
    spine: list[IRNode] = []
    for n in range(len(path)):
        if n == 0:
            node = root
        else:
            resolved = tree_ops.resolve(root, path[:n])
            if resolved is None:
                raise ValueError("ancestor path prefix is unresolved")
            node = resolved
        spine.append(replace(node, children=()))
    return tuple(spine)


def _receipt_paths_related(left: TreePath, right: TreePath) -> bool:
    """Compare effect paths after wrapper-strip and shared label normalization.

    Endpoint resolution uses ``normalized_label_key``; overlap must use the
    same label key or alias spellings (e.g. trailing space) evade no-touch.
    """

    def _canon(path: TreePath) -> TreePath:
        stripped = _normalize_receipt_path_for_comparison(path)
        return tuple(
            (kind, tree_ops.normalized_label_key(label)) for kind, label in stripped
        )

    return paths_related(_canon(left), _canon(right))


def _effects_touch_section(
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    section_path: TreePath,
) -> bool:
    paths: list[TreePath | None] = [
        *audit.observed_changed_paths,
        *receipt.declared_footprint(),
        receipt.bound_target_path,
        receipt.landed_primary_path,
    ]
    for path in paths:
        if path is None:
            return True
        if _receipt_paths_related(path, section_path):
            return True
    return False


def _mutation_events_touch_section(
    *,
    mutation_events: tuple[MutationEvent, ...],
    section_path: TreePath,
) -> bool:
    for event in mutation_events:
        touched_paths = mutation_event_touched_paths(event)
        for path in touched_paths:
            if _receipt_paths_related(path, section_path):
                return True
        # replaced_coordinates are additive evidence not yet in
        # mutation_event_touched_paths; still protect the dependency section.
        for coordinate in event.replaced_coordinates:
            if _receipt_paths_related(coordinate.path, section_path):
                return True
        if event.parent_path is not None and _receipt_paths_related(
            event.parent_path, section_path
        ):
            # The immediate parent locates the explicitly touched child.
            # It is not a second effect on every sibling under that parent.
            # Keep ambiguous parent-only evidence blocking. The prefix
            # checker independently verifies the observed write and endpoints.
            target = event.resolved_target_path
            if not (
                target is not None
                and target in touched_paths
                and event.parent_path == target[:-1]
            ):
                return True
        # Do not drop empty allowance paths: ``()`` is the body root and
        # overlaps every protected section under receipt comparison.
        for allowance in event.declared_allowances:
            for allowance_path in allowance.paths:
                if _receipt_paths_related(allowance_path, section_path):
                    return True
    return False


def _prefix_from_member_evidence(
    members: tuple[object, ...],
) -> tuple[SubsectionReplacePrefixMemberSlice, ...] | SubsectionReplaceContextResidual:
    """Build immutable prefix slices from owner-retained AppliedGroupMemberEvidence."""
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence

    slices: list[SubsectionReplacePrefixMemberSlice] = []
    for member in members:
        disposition = getattr(member, "disposition", None)
        receipt = getattr(member, "write_receipt", None)
        audit = getattr(member, "write_audit", None)
        before_rev = getattr(member, "process_before_revision", None)
        after_rev = getattr(member, "process_after_revision", None)
        before_tree = getattr(member, "full_tree_before", None)
        after_tree = getattr(member, "full_tree_after", None)
        if type(member) is AppliedGroupMemberEvidence:
            migrations = tuple(member.migration_events)
            migration_status = (
                PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY
                if migrations
                else PrefixMigrationEvidenceStatus.CHECKED_EMPTY
            )
            if member.mutation_events is None:
                rop = member.source_rop or member.rop
                return _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix member mutation_events sink was absent; empty tuple is not checked absence",
                    member_ref=str(rop.op_id or ""),
                    missing_evidence="mutation_events",
                )
            mutations = tuple(member.mutation_events)
            mutation_status = (
                PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY
                if mutations
                else PrefixMigrationEvidenceStatus.CHECKED_EMPTY
            )
        elif not hasattr(member, "migration_events"):
            rop = getattr(member, "source_rop", None) or getattr(member, "rop", None)
            op_id = getattr(rop, "op_id", "") if rop is not None else ""
            return _residual(
                SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                "prefix member did not retain migration_events; empty tuple is not checked absence",
                member_ref=str(op_id),
                missing_evidence="migration_events",
            )
        else:
            raw_migrations = member.migration_events
            if raw_migrations is None:
                rop = getattr(member, "source_rop", None) or getattr(member, "rop", None)
                op_id = getattr(rop, "op_id", "") if rop is not None else ""
                return _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix member migration_events is unavailable",
                    member_ref=str(op_id),
                    missing_evidence="migration_events",
                )
            migrations = tuple(
                cast(Iterable[MigrationEvent], raw_migrations)
            )
            migration_status = (
                PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY
                if migrations
                else PrefixMigrationEvidenceStatus.CHECKED_EMPTY
            )
            if not hasattr(member, "mutation_events"):
                rop = getattr(member, "source_rop", None) or getattr(member, "rop", None)
                op_id = getattr(rop, "op_id", "") if rop is not None else ""
                return _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix member did not retain mutation_events; empty tuple is not checked absence",
                    member_ref=str(op_id),
                    missing_evidence="mutation_events",
                )
            raw_mutations = member.mutation_events
            if raw_mutations is None:
                rop = getattr(member, "source_rop", None) or getattr(member, "rop", None)
                op_id = getattr(rop, "op_id", "") if rop is not None else ""
                return _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix member mutation_events is unavailable",
                    member_ref=str(op_id),
                    missing_evidence="mutation_events",
                )
            mutations = tuple(cast(Iterable[MutationEvent], raw_mutations))
            mutation_status = (
                PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY
                if mutations
                else PrefixMigrationEvidenceStatus.CHECKED_EMPTY
            )
        rop = getattr(member, "source_rop", None) or getattr(member, "rop", None)
        op_id = getattr(rop, "op_id", "") if rop is not None else ""
        if disposition != "APPLIED":
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                "prefix member is not an ordinary APPLIED unit transition",
                member_ref=str(op_id),
                observed=str(disposition),
            )
        if (
            receipt is None
            or audit is None
            or before_rev is None
            or after_rev is None
            or before_tree is None
            or after_tree is None
        ):
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                "prefix member is missing paired tree/receipt/audit/revision evidence",
                member_ref=str(op_id),
                missing_evidence="complete APPLIED unit evidence",
            )
        if migration_status is PrefixMigrationEvidenceStatus.RETAINED_NONEMPTY:
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                "initial transport arm rejects prefix migration events",
                member_ref=str(op_id),
            )
        member_action = _prefix_member_action_from_evidence(
            rop=rop, mutations=mutations
        )
        if isinstance(member_action, SubsectionReplaceContextResidual):
            return member_action
        member_source = ""
        if rop is not None:
            member_source = str(getattr(rop, "resolved_source_statute", None) or "")
            if not member_source:
                member_source = str(getattr(rop, "source_statute", None) or "")
        if not member_source:
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                "prefix member source work unavailable on retained rop",
                member_ref=str(op_id),
                missing_evidence="member_source_work_id",
            )
        try:
            slices.append(
                SubsectionReplacePrefixMemberSlice(
                    op_id=str(op_id or ""),
                    disposition=disposition,
                    process_before_revision=before_rev,
                    process_after_revision=after_rev,
                    full_tree_before=before_tree,
                    full_tree_after=after_tree,
                    write_receipt=receipt,
                    write_audit=audit,
                    member_action=member_action,
                    member_source_work_id=member_source,
                    migration_events=migrations,
                    migration_evidence_status=migration_status,
                    mutation_events=mutations,
                    mutation_evidence_status=mutation_status,
                )
            )
        except (TypeError, ValueError) as exc:
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                f"prefix member evidence rejected: {exc}",
                member_ref=str(op_id),
            )
    return tuple(slices)


def _receipt_subtree_hash_at_path(
    root: IRNode,
    storage_path: TreePath,
) -> str | None:
    node = _resolve_canonical_receipt_path(root, storage_path)
    if node is None:
        return None
    return structural_subtree_hash(node)


def _mutation_event_path_resolves(root: IRNode, path: TreePath) -> bool:
    """Mutation-event paths are receipt-canonical; resolve across FI body wrapper."""
    canonical = _normalize_receipt_path_for_comparison(path)
    if _resolve_canonical_receipt_path(root, canonical) is not None:
        return True
    storage = _qualify_canonical_receipt_storage_path(root, canonical)
    if storage is None:
        return False
    return tree_ops.resolve(root, storage) is not None


def _receipt_path_matches_storage(
    receipt_path: TreePath | None, storage_path: TreePath
) -> bool:
    """Compare receipt and storage paths under FI wrapper/kind canonical form."""
    if receipt_path is None:
        return False
    return _normalize_receipt_path_for_comparison(
        receipt_path
    ) == _normalize_receipt_path_for_comparison(storage_path)


def _transition_receipt_hashes_residual(
    *,
    before: IRNode,
    after: IRNode,
    storage_before: TreePath,
    storage_after: TreePath,
    receipt: WriteReceipt,
) -> SubsectionReplaceContextResidual | None:
    """Pair receipt pre/post hashes with structural hashes at the target path."""
    # Receipts key hashes by wrapper-stripped canonical address strings.
    key = receipt_address_string(
        _normalize_receipt_path_for_comparison(storage_before)
    )
    expected_pre = _receipt_subtree_hash_at_path(before, storage_before)
    expected_post = _receipt_subtree_hash_at_path(after, storage_after)
    if expected_pre is None or expected_post is None:
        return _residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "cannot recompute structural subtree hash at target storage path",
        )
    pre_hashes = receipt.pre_hashes
    post_hashes = receipt.post_hashes
    if key not in pre_hashes or key not in post_hashes:
        return _residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "receipt is missing pre/post hash entry for the target storage path",
            missing_evidence=f"pre_hashes/post_hashes[{key}]",
        )
    if pre_hashes[key] != expected_pre:
        return _residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "receipt pre_hash does not match the before tree at the target path",
            expected=expected_pre,
            observed=pre_hashes[key],
        )
    if post_hashes[key] != expected_post:
        return _residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "receipt post_hash does not match the after tree at the target path",
            expected=expected_post,
            observed=post_hashes[key],
        )
    return None


def _payload_lane_joins_assigned(
    payload: IRNode | None,
    assigned: IRNode,
) -> bool:
    """True when a retained lowered lane joins the assigned replacement."""
    if payload is None:
        return True
    live_stripped, _ = (
        _strip_terminal_omission(payload)
        if payload.kind is IRNodeKind.SUBSECTION
        else (payload, False)
    )
    return payload == assigned or live_stripped == assigned


def _muutos_lane_joins_retained(
    muutos: IRNode,
    *,
    assigned: IRNode,
    expanded_payload: IRNode | None,
) -> bool:
    """Muutos may be the assigned subsection or the retained expanded section.

    Honest FI members keep section-shaped ``muutos_ir`` equal to the preparation
    expanded payload while ``amend_sub_ir`` carries the assigned subsection.
    A foreign subsection-shaped ``muutos_ir`` must still fail.
    """
    if _payload_lane_joins_assigned(muutos, assigned):
        return True
    return expanded_payload is not None and muutos == expanded_payload


def _live_payload_lanes_join_assigned(
    source_rop: ResolvedOp,
    assigned: IRNode,
    *,
    expanded_payload: IRNode | None = None,
) -> tuple[SubsectionReplaceContextResidual, ...]:
    """Join each non-None lowered lane without ``amend or muutos`` selection.

    ``amend_sub_ir`` must join the assigned subsection when present. ``muutos_ir``
    may join that subsection or the retained expanded section payload.
    """
    residuals: list[SubsectionReplaceContextResidual] = []
    amend = source_rop.amend_sub_ir
    muutos = source_rop.muutos_ir
    if amend is None and muutos is None:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "live source operation lacks the retained lowered replacement payload",
                member_ref=source_rop.op_id or "",
            )
        )
        return tuple(residuals)
    if amend is not None and not _payload_lane_joins_assigned(amend, assigned):
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "live source operation amend_sub_ir does not join the retained assigned replacement",
                member_ref=source_rop.op_id or "",
                expected="assigned replacement",
                observed="foreign or divergent payload",
                source_snippet=source_snippet_from_node(amend) or "",
            )
        )
    if muutos is not None and not _muutos_lane_joins_retained(
        muutos, assigned=assigned, expanded_payload=expanded_payload
    ):
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "live source operation muutos_ir does not join the retained assigned replacement or expanded payload",
                member_ref=source_rop.op_id or "",
                expected="assigned replacement or expanded payload",
                observed="foreign or divergent payload",
                source_snippet=source_snippet_from_node(muutos) or "",
            )
        )
    return tuple(residuals)


def _validation_live_occurrence_residual(
    validation: SubsectionReplaceValidationFrame,
    source_rop: ResolvedOp,
    preparation: SubsectionReplacePreparationFrame | None = None,
) -> SubsectionReplaceContextResidual | None:
    """Reject validation when the live source_rop diverged after capture."""
    if type(source_rop) is not ResolvedOp:
        raise TypeError("source_rop must be exact ResolvedOp")
    rop = source_rop
    if (rop.op_id or "") != validation.captured_op_id:
        return _residual(
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            "live source_rop op_id diverged from the validation capture",
            expected=validation.captured_op_id,
            observed=rop.op_id or "",
        )
    if (rop.resolved_source_statute or "") != validation.captured_source_work_id:
        return _residual(
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            "live source_rop source statute diverged from the validation capture",
            expected=validation.captured_source_work_id,
            observed=rop.resolved_source_statute or "",
        )
    live_source = rop.resolved_op_source
    retained = (
        preparation.captured_operation_source
        if preparation is not None
        else None
    )
    if retained is not None:
        if validation.captured_operation_source != retained:
            return _residual(
                SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
                "validation capture operation source does not join preparation-retained provenance",
                expected=str(retained),
                observed=str(validation.captured_operation_source),
            )
        if live_source != retained:
            return _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "live source_rop operation source does not join preparation-retained provenance",
                expected=str(retained),
                observed=str(live_source),
            )
    elif live_source is not None or validation.captured_operation_source is not None:
        # Do not ground custody on validation's helper-entry self-echo when
        # preparation retained no compile/lowered OperationSource.
        return _residual(
            SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
            "live source_rop operation source has no preparation-retained provenance",
            expected="preparation-retained OperationSource",
            observed=str(live_source),
        )
    if rop.slot_assignment is None:
        return _residual(
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            "live source_rop lost slot_assignment after validation capture",
        )
    lane_err = _verify_member_slot_resolution_lanes_agree(
        rop.slot_assignment,
        op_id=rop.op_id or validation.captured_op_id,
        op=rop.op,
    )
    if lane_err is not None:
        return lane_err
    if _detach_slot_assignment(rop.slot_assignment) != validation.slot_assignment:
        return _residual(
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            "live slot_assignment mutated after validation capture",
        )
    live_target = _canonical_target_path(rop)
    if live_target != validation.target_canonical_path:
        return _residual(
            SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
            "live source_rop target path diverged from the validation capture",
            expected=str(validation.target_canonical_path),
            observed=str(live_target),
        )
    return None


def check_subsection_replace_member_occurrence(
    member: "AppliedGroupMemberEvidence",  # pep649-forward-ref: runtime-name
) -> tuple[SubsectionReplaceContextResidual, ...]:
    """Bind retained Fresh/transition evidence to the actual emission member.

    The account's outcome is evidence, not portable admission. Recheck Fresh
    against the live source occurrence and join the executor-owned process seal
    and exact transition endpoints before consuming its carried partition.
    """
    account = member.subsection_replace_context_account
    if account is None or account.preparation is None or account.validation is None:
        return (_residual(
            SubsectionReplaceContextResidualCode.EVIDENCE_UNAVAILABLE,
            "member lacks preparation/validation context evidence",
        ),)
    if not account.accounted:
        return account.residuals or (_residual(
            SubsectionReplaceContextResidualCode.EVIDENCE_UNAVAILABLE,
            "member context account is unresolved",
        ),)
    preparation = account.preparation
    validation = account.validation
    if (
        validation.before_tree is not member.full_tree_before
        or account.after_tree is not member.full_tree_after
    ):
        return (_residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "context account endpoint references do not join this member",
        ),)
    if (
        validation.validation_revision != member.process_before_revision
        or account.after_revision != member.process_after_revision
        or account.after_revision != validation.validation_revision + 1
    ):
        return (_residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "context account revisions do not join this member",
        ),)
    token = member.subsection_replace_process_call_token
    if (
        token is None
        or preparation.process_call_token is not token
        or validation.process_call_token is not token
    ):
        return (_residual(
            SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
            "context account process seal does not join this member",
        ),)
    source = member.source_rop
    if source is None or account.source_rop_occurrence is not source:
        return (_residual(
            SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
            "context preparation source occurrence does not join this member",
        ),)
    exact = member.exact_target_state
    if exact is None or preparation.physical_target_path != exact.path:
        return (_residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "context preparation target does not join this member",
        ),)
    if preparation.historical_replay_prefix is not None and (
        account.after_tree is None
        or exact.before_node is None
        or exact.after_node != preparation.assigned_replacement
        or exact.before_node is not _resolve_canonical_receipt_path(
            validation.before_tree, exact.path
        )
        or exact.after_node is not _resolve_canonical_receipt_path(
            account.after_tree, exact.path
        )
    ):
        return (_residual(
            SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
            "historical target endpoints do not join the member's physical write",
        ),)
    return check_fresh_preparation_transport(
        preparation, validation, account.prefix, source_rop=source
    )


def checked_historical_sparse_target(
    member: "AppliedGroupMemberEvidence",
) -> TreePath | None:
    """Return the historical physical target at the checked member boundary."""
    account = member.subsection_replace_context_account
    if (
        account is None
        or account.preparation is None
        or account.preparation.historical_replay_prefix is None
        or check_subsection_replace_member_occurrence(member)
    ):
        return None
    return account.preparation.physical_target_path


def check_fresh_preparation_transport(
    preparation: SubsectionReplacePreparationFrame,
    validation: SubsectionReplaceValidationFrame,
    prefix: tuple[SubsectionReplacePrefixMemberSlice, ...],
    *,
    source_rop: ResolvedOp,
) -> tuple[SubsectionReplaceContextResidual, ...]:
    """Fresh(P, V, H): owned occurrence, complete prefix, no touch, current recheck."""
    from lawvm.finland.apply_resolved_op import _proves_exact_full_tree_transition

    residuals: list[SubsectionReplaceContextResidual] = []

    live_validation = _validation_live_occurrence_residual(
        validation, source_rop, preparation
    )
    if live_validation is not None:
        return (live_validation,)

    # 1. Owned occurrence
    if (
        preparation.process_call_token is not None
        and validation.process_call_token is not None
        and preparation.process_call_token is not validation.process_call_token
    ):
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "preparation and validation belong to different process calls",
            )
        )
    if preparation.op_id != validation.captured_op_id:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "preparation op_id does not join the validation capture",
                expected=preparation.op_id,
                observed=validation.captured_op_id,
            )
        )
    if preparation.source_work_id != validation.captured_source_work_id:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "preparation source work does not join the validation capture",
                expected=preparation.source_work_id,
                observed=validation.captured_source_work_id,
            )
        )
    if preparation.slot_assignment != validation.slot_assignment:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "preparation assignment does not join the validation capture",
            )
        )
    if preparation.target_canonical_path != validation.target_canonical_path:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "preparation target path does not join validation",
            )
        )
    occurrence = preparation.slot_assignment_occurrence
    if type(occurrence) is SubsectionSlotAssignmentResult:
        if _detach_slot_assignment(occurrence) != preparation.slot_assignment:
            residuals.append(
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                    "compile-time assignment workspace mutated after preparation capture",
                )
            )
    # Retained lowered member / payload: join amend to assigned; muutos may be
    # the assigned subsection or the retained expanded section.
    assigned = preparation.assigned_replacement
    residuals.extend(
        _live_payload_lanes_join_assigned(
            source_rop,
            assigned,
            expanded_payload=preparation.expanded_payload,
        )
    )
    # Normalization witness IDs require a typed owner; production capture supplies none.
    if preparation.normalization_witness_ids:
        residuals.append(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                "normalization witness ids are not retained by a typed owner",
                observed=str(preparation.normalization_witness_ids),
            )
        )
    if residuals:
        return tuple(residuals)

    # 2. Complete anchored prefix
    r_p = preparation.preparation_revision
    r_v = validation.validation_revision
    if r_v < r_p:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                "validation revision precedes preparation revision",
                expected=f">={r_p}",
                observed=str(r_v),
            ),
        )
    if len(prefix) != r_v - r_p:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                "prefix length must equal validation_revision - preparation_revision",
                expected=str(r_v - r_p),
                observed=str(len(prefix)),
            ),
        )
    if not prefix:
        if preparation.compile_tree != validation.before_tree or r_p != r_v:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "empty prefix requires identical owned compile/apply frame",
                ),
            )
    else:
        first = prefix[0]
        if first.full_tree_before != preparation.compile_tree or first.process_before_revision != r_p:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "first prefix member must anchor at the compile frame",
                ),
            )
        cursor_tree = first.full_tree_before
        cursor_rev = first.process_before_revision
        for step in prefix:
            if (
                step.full_tree_before != cursor_tree
                or step.process_before_revision != cursor_rev
                or step.process_after_revision != cursor_rev + 1
            ):
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                        "prefix unit-step chain is broken",
                        member_ref=step.op_id,
                    ),
                )
            cursor_tree = step.full_tree_after
            cursor_rev = step.process_after_revision
        if cursor_tree != validation.before_tree or cursor_rev != r_v:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "prefix does not join the validation before frame",
                ),
            )

    historical = preparation.historical_replay_prefix
    if preparation.physical_target_path != preparation.target_canonical_path:
        cited_id = source_rop.target_version_statute_id
        historical_path = (
            historical.inserted_section_path(
                source_work_id=validation.captured_source_work_id,
                cited_work_id=cited_id,
                cited_section_path=_section_path_from_target(validation.target_canonical_path),
                live_tree=validation.before_tree,
            )
            if historical is not None
            and historical is validation.historical_replay_prefix
            and cited_id is not None and cited_id == preparation.historical_cited_work_id
            else None
        )
        if historical_path is None or (
            *historical_path, validation.target_canonical_path[-1]
        ) != preparation.physical_target_path:
            return (_residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "validation before tree does not retain the cited insertion occurrence",
                offending_unit=str(preparation.target_canonical_path),
            ),)
    # 3. No relevant intervening touch
    physical_target = preparation.physical_target_path
    section_path = _section_path_from_target(physical_target)
    anchor_storage = _qualify_canonical_receipt_storage_path(
        preparation.compile_tree, section_path
    )
    target_storage = _qualify_canonical_receipt_storage_path(
        preparation.compile_tree, physical_target
    )
    if anchor_storage is None or target_storage is None:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "protected section/target paths unresolved at preparation anchor",
            ),
        )
    anchor_spine = _ancestor_selector_spine(preparation.compile_tree, anchor_storage)
    endpoints: list[IRNode] = [preparation.compile_tree]
    for step in prefix:
        endpoints.append(step.full_tree_after)
    endpoints.append(validation.before_tree)
    # Deduplicate consecutive identical roots while still checking each step.
    check_roots = [preparation.compile_tree]
    for step in prefix:
        check_roots.append(step.full_tree_before)
        check_roots.append(step.full_tree_after)
    check_roots.append(validation.before_tree)

    for root in check_roots:
        sp = _qualify_canonical_receipt_storage_path(root, section_path)
        tp = _qualify_canonical_receipt_storage_path(root, physical_target)
        if sp is None or tp is None:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                    "protected storage paths absent on a transport prefix root",
                ),
            )
        if sp != anchor_storage or tp != target_storage:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                    "protected storage paths changed across the transport prefix",
                ),
            )
        if tree_ops.resolve(root, sp) != preparation.live_section:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                    "protected section IR changed across the transport prefix",
                ),
            )
        if _ancestor_selector_spine(root, sp) != anchor_spine:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                    "ancestor selector spine changed across the transport prefix",
                ),
            )

    for step in prefix:
        if (step.write_receipt.op_id or "") != step.op_id:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "prefix member op_id does not pair with retained write receipt",
                    member_ref=step.op_id,
                    expected=step.write_receipt.op_id or "",
                    observed=step.op_id,
                ),
            )
        if (step.write_audit.op_id or "") != step.op_id:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "prefix member op_id does not pair with retained write receipt",
                    member_ref=step.op_id,
                    expected=step.write_audit.op_id or "",
                    observed=step.op_id,
                ),
            )
        if step.migration_evidence_status is PrefixMigrationEvidenceStatus.UNAVAILABLE:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix migration evidence was not owner-retained",
                    member_ref=step.op_id,
                    missing_evidence="migration_evidence_status",
                ),
            )
        if step.mutation_evidence_status is PrefixMigrationEvidenceStatus.UNAVAILABLE:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                    "prefix mutation evidence was not owner-retained",
                    member_ref=step.op_id,
                    missing_evidence="mutation_evidence_status",
                ),
            )
        # Ground member_action / member_source on retained receipt + preparation
        # even when mutation_events is CHECKED_EMPTY (event loop would skip).
        receipt_action = str(step.write_receipt.action or "").lower()
        if (
            step.member_action not in _PREFIX_OWNED_MEMBER_ACTIONS
            or receipt_action not in _PREFIX_OWNED_MEMBER_ACTIONS
        ):
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                    "prefix member_action or receipt action is outside the owned action vocabulary",
                    member_ref=step.op_id,
                    expected=str(sorted(_PREFIX_OWNED_MEMBER_ACTIONS)),
                    observed=f"{step.member_action!r}/{receipt_action!r}",
                    missing_evidence="member_action",
                ),
            )
        if step.member_action != receipt_action:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                    "prefix member_action does not pair with the retained write receipt action",
                    member_ref=step.op_id,
                    expected=receipt_action,
                    observed=step.member_action,
                    missing_evidence="member_action",
                ),
            )
        if step.member_source_work_id != (preparation.source_work_id or ""):
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                    "prefix member source work does not pair with preparation source work",
                    member_ref=step.op_id,
                    expected=preparation.source_work_id,
                    observed=step.member_source_work_id,
                    missing_evidence="member_source_work_id",
                ),
            )
        for event in step.mutation_events:
            if (event.op_id or "") != step.op_id:
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                        "prefix mutation event op_id does not pair with the retained member slice",
                        member_ref=step.op_id,
                        expected=step.op_id,
                        observed=event.op_id or "",
                    ),
                )
            if event.outcome != "applied":
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event outcome is not an applied member effect",
                        member_ref=step.op_id,
                        observed=event.outcome,
                    ),
                )
            if (event.source_statute or "") != step.member_source_work_id:
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event source statute does not pair with the retained member source",
                        member_ref=step.op_id,
                        expected=step.member_source_work_id,
                        observed=event.source_statute or "",
                    ),
                )
            for replaced in event.replaced_paths:
                if not _mutation_event_path_resolves(step.full_tree_after, replaced):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event replaced path is unresolved in the member after tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.replaced_paths",
                            observed=str(replaced),
                        ),
                    )
            for created in event.created_paths:
                if not _mutation_event_path_resolves(step.full_tree_after, created):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event created path is unresolved in the member after tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.created_paths",
                            observed=str(created),
                        ),
                    )
            for removed in event.removed_paths:
                if not _mutation_event_path_resolves(step.full_tree_before, removed):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event removed path is unresolved in the member before tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.removed_paths",
                            observed=str(removed),
                        ),
                    )
            for consumed in event.consumed_paths:
                if not _mutation_event_path_resolves(step.full_tree_before, consumed):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event consumed path is unresolved in the member before tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.consumed_paths",
                            observed=str(consumed),
                        ),
                    )
            for placeholder_created in event.placeholder_created_paths:
                if not _mutation_event_path_resolves(
                    step.full_tree_after, placeholder_created
                ):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event placeholder-created path is unresolved in the member after tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.placeholder_created_paths",
                            observed=str(placeholder_created),
                        ),
                    )
            for placeholder_consumed in event.placeholder_consumed_paths:
                if not _mutation_event_path_resolves(
                    step.full_tree_before, placeholder_consumed
                ):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event placeholder-consumed path is unresolved in the member before tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.placeholder_consumed_paths",
                            observed=str(placeholder_consumed),
                        ),
                    )
            if event.renumbered_paths and (
                step.migration_evidence_status
                is PrefixMigrationEvidenceStatus.CHECKED_EMPTY
                or not step.migration_events
            ):
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event renumbered_paths require retained migration evidence",
                        member_ref=step.op_id,
                        missing_evidence="mutation_event.renumbered_paths.migration",
                        observed=str(event.renumbered_paths),
                    ),
                )
            for old_path, new_path in event.renumbered_paths:
                if not _mutation_event_path_resolves(step.full_tree_before, old_path):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event renumbered old path is unresolved in the member before tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.renumbered_paths",
                            observed=str(old_path),
                        ),
                    )
                if not _mutation_event_path_resolves(step.full_tree_after, new_path):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event renumbered new path is unresolved in the member after tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.renumbered_paths",
                            observed=str(new_path),
                        ),
                    )
            for coordinate in event.replaced_coordinates:
                if coordinate.root is not None and coordinate.root != "":
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event replaced coordinate root is unsupported on the initial transport arm",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.replaced_coordinates.root",
                            observed=str(coordinate.root),
                        ),
                    )
                if coordinate.ordinals:
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event replaced coordinate ordinals are unsupported on the initial transport arm",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.replaced_coordinates.ordinals",
                            observed=str(coordinate.ordinals),
                        ),
                    )
                if not _mutation_event_path_resolves(
                    step.full_tree_after, coordinate.path
                ):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event replaced coordinate is unresolved in the member after tree",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.replaced_coordinates",
                            observed=str(coordinate.path),
                        ),
                    )
            if event.parent_path is not None and not _mutation_event_path_resolves(
                step.full_tree_before, event.parent_path
            ):
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event parent_path is unresolved in the member before tree",
                        member_ref=step.op_id,
                        missing_evidence="mutation_event.parent_path",
                        observed=str(event.parent_path),
                    ),
                )
            for allowance in event.declared_allowances:
                if not allowance.paths:
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event declared allowance has no paths",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.declared_allowances",
                            observed=allowance.kind,
                        ),
                    )
                for allowance_path in allowance.paths:
                    if not (
                        _mutation_event_path_resolves(
                            step.full_tree_before, allowance_path
                        )
                        or _mutation_event_path_resolves(
                            step.full_tree_after, allowance_path
                        )
                    ):
                        return (
                            _residual(
                                SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                                "prefix mutation event declared allowance path is unresolved in the member trees",
                                member_ref=step.op_id,
                                missing_evidence="mutation_event.declared_allowances",
                                observed=str(allowance_path),
                            ),
                        )
            if event.resolved_target_ordinals or event.resolved_destination_ordinals:
                if (
                    event.resolved_destination_ordinals
                    and not event.resolved_target_ordinals
                ):
                    ordinal_missing = (
                        "mutation_event.resolved_destination_ordinals"
                    )
                else:
                    ordinal_missing = "mutation_event.resolved_target_ordinals"
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event address ordinals are unsupported on the initial transport arm",
                        member_ref=step.op_id,
                        missing_evidence=ordinal_missing,
                        observed=str(
                            (
                                event.resolved_target_ordinals,
                                event.resolved_destination_ordinals,
                            )
                        ),
                    ),
                )
            if (event.action or "") != step.member_action:
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix mutation event action does not pair with the retained member subject",
                        member_ref=step.op_id,
                        expected=step.member_action,
                        observed=event.action or "",
                    ),
                )
            resolved_target = event.resolved_target_path
            if resolved_target is not None:
                if not _mutation_event_path_resolves(
                    step.full_tree_after, resolved_target
                ):
                    # An exact repeal target belongs to the before tree. Both
                    # retained effects must name it and the full transition
                    # must independently prove its removal.
                    canonical = _normalize_receipt_path_for_comparison(resolved_target)
                    receipt = step.write_receipt
                    if (
                        receipt_action != "repeal"
                        or not any(
                            _receipt_path_matches_storage(path, canonical)
                            for path in (*event.removed_paths, *event.consumed_paths)
                        )
                        or not any(
                            _receipt_path_matches_storage(path, canonical)
                            for path in (*receipt.removed_paths, *receipt.consumed_paths)
                        )
                        or not _proves_exact_full_tree_transition(
                            step.full_tree_before,
                            step.full_tree_after,
                            target_path=canonical,
                            action="REPEAL",
                        )
                    ):
                        return (
                            _residual(
                                SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                                "prefix mutation event target does not resolve after the write or prove exact removal",
                                member_ref=step.op_id,
                                missing_evidence="mutation_event.resolved_target_path",
                                observed=str(resolved_target),
                            ),
                        )
                if _receipt_paths_related(resolved_target, section_path):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                            "prefix mutation event resolved target touches the protected section",
                            member_ref=step.op_id,
                            observed=str(resolved_target),
                        ),
                    )
                if not _mutation_event_resolved_target_accounted(
                    event, resolved_target=resolved_target
                ):
                    return (
                        _residual(
                            SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                            "prefix mutation event resolved target does not join the declared member footprint",
                            member_ref=step.op_id,
                            missing_evidence="mutation_event.resolved_target_path",
                            observed=str(resolved_target),
                        ),
                    )
        for created in step.write_receipt.created_paths:
            if not _mutation_event_path_resolves(step.full_tree_after, created):
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix write receipt created path is unresolved in the member after tree",
                        member_ref=step.op_id,
                        missing_evidence="write_receipt.created_paths",
                        observed=str(created),
                    ),
                )
        for removed in step.write_receipt.removed_paths:
            if not _mutation_event_path_resolves(step.full_tree_before, removed):
                return (
                    _residual(
                        SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                        "prefix write receipt removed path is unresolved in the member before tree",
                        member_ref=step.op_id,
                        missing_evidence="write_receipt.removed_paths",
                        observed=str(removed),
                    ),
                )
        # Recompute audit independently; require equality with retained audit.
        wrapper = anchor_storage[: max(0, len(anchor_storage) - len(section_path))]
        rebuilt = build_observed_write_audit(
            step.full_tree_before,
            step.full_tree_after,
            step.write_receipt,
            strip_root_prefix=wrapper,
        )
        receipt = step.write_receipt
        inserted = receipt.landed_primary_path
        if (
            rebuilt.audit_status == "violation"
            and receipt.action == "insert"
            and inserted
            and inserted[-1][0] in {"subsection", "paragraph"}
            and receipt.bound_target_path == inserted
            and receipt.created_paths == (inserted,)
            and not (
                receipt.replaced_paths
                or receipt.removed_paths
                or receipt.consumed_paths
                or receipt.renumbered_paths
                or receipt.placeholder_created_paths
                or receipt.placeholder_consumed_paths
            )
            and rebuilt.observed_changed_paths
            and all(
                path == inserted[: len(path)] or inserted == path[: len(inserted)]
                for path in rebuilt.observed_changed_paths
            )
        ):
            # The raw diff may name the changed child sequence or new subtree.
            # Reproduce the apply-time exact footprint from the trees before
            # comparing with the retained audit.
            if _proves_exact_full_tree_transition(
                step.full_tree_before,
                step.full_tree_after,
                target_path=inserted,
                action="INSERT",
            ):
                rebuilt = build_observed_write_audit(
                    step.full_tree_before,
                    step.full_tree_after,
                    receipt,
                    observed_paths=(inserted,),
                )
        if rebuilt != step.write_audit:
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "recomputed prefix audit does not equal retained audit",
                    member_ref=step.op_id,
                ),
            )
        if step.write_audit.audit_status == "violation" or rebuilt.audit_status == "violation":
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_TRANSPORT_INCOMPLETE,
                    "prefix write audit is a violation",
                    member_ref=step.op_id,
                    observed=step.write_audit.audit_status,
                ),
            )
        if _effects_touch_section(
            receipt=step.write_receipt,
            audit=step.write_audit,
            section_path=section_path,
        ):
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                    "declared or observed effect touches the protected section",
                    member_ref=step.op_id,
                ),
            )
        if _mutation_events_touch_section(
            mutation_events=step.mutation_events,
            section_path=section_path,
        ):
            return (
                _residual(
                    SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_TOUCHED,
                    "prefix mutation events touch the protected section",
                    member_ref=step.op_id,
                ),
            )

    # 4. Fresh current-state recheck against V.B
    current_section_storage = _qualify_canonical_receipt_storage_path(
        validation.before_tree, section_path
    )
    if current_section_storage is None:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "protected section unresolved in the validation before tree",
            ),
        )
    current_live = tree_ops.resolve(validation.before_tree, current_section_storage)
    if current_live is None:
        return (
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "protected section IR unresolved in the validation before tree",
            ),
        )
    current = check_subsection_replace_context_preparation(
        source_body_before_expansion=preparation.source_body_before_expansion,
        live_section=current_live,
        expanded_payload=preparation.expanded_payload,
        slot_assignment=preparation.slot_assignment,
        op_id=preparation.op_id,
        target_canonical_path=preparation.target_canonical_path,
        compile_tree=validation.before_tree,
        preparation_revision=validation.validation_revision,
        lookup_snapshot_rev=validation.validation_revision,
        source_work_id=preparation.source_work_id,
        target_chapter=preparation.target_chapter,
        target_section=preparation.target_section,
        target_subsection=preparation.target_subsection,
        payload_completeness=preparation.payload_completeness,
        normalization_witness_ids=preparation.normalization_witness_ids,
        process_call_token=preparation.process_call_token,
        historical_replay_prefix=preparation.historical_replay_prefix,
        historical_cited_work_id=preparation.historical_cited_work_id,
        group_op_count=1,
        action_is_replace=True,
    )
    if isinstance(current, tuple):
        return tuple(
            replace(
                residual,
                code=(
                    SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE
                    if residual.code
                    == SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE
                    else residual.code
                ),
                message=f"current-state recheck failed: {residual.message}",
            )
            for residual in current
        )
    # Fresh reconstructed carried origins name V's revision. The complete
    # no-touch prefix above proves their transport from P; compare them in P's
    # revision frame without restamping the retained preparation. Dataclass
    # equality joins every token's node, path, index, label, role and revision.
    reconstructed_carried = tuple(
        replace(slot, preparation_revision=preparation.preparation_revision)
        for slot in current.partition.carried_slots
    )
    if (
        current.partition.replacement_slot
        != preparation.partition.replacement_slot
        or reconstructed_carried != preparation.partition.carried_slots
        or current.assigned_replacement != preparation.assigned_replacement
    ):
        return (
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
                "current-state recheck changed the source/live partition origin bindings",
            ),
        )
    return ()


def check_subsection_replace_context_transition(
    *,
    preparation: SubsectionReplacePreparationFrame | None,
    validation: SubsectionReplaceValidationFrame | None,
    source_rop: ResolvedOp | None = None,
    prefix_members: tuple[object, ...] | None,
    after_tree: IRNode | None,
    after_revision: int | None,
    write_receipt: WriteReceipt | None,
    write_audit: ObservedWriteAudit | None,
    boundary_clear: bool,
    migration_events: tuple[MigrationEvent, ...] = (),
) -> SubsectionReplaceContextAccount:
    """Applied-transition checker beside the apply owner.

    Requires Fresh(P,V,H) and D == replace_at(B, p, A). Never grants authority.
    """
    rule_id = SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID

    def _unresolved(
        *residuals: SubsectionReplaceContextResidual,
        prep: SubsectionReplacePreparationFrame | None = preparation,
        val: SubsectionReplaceValidationFrame | None = validation,
        prefix: tuple[SubsectionReplacePrefixMemberSlice, ...] = (),
    ) -> SubsectionReplaceContextAccount:
        return SubsectionReplaceContextAccount(
            rule_id=rule_id,
            outcome="unresolved",
            preparation=prep,
            validation=val,
            prefix=prefix,
            after_tree=after_tree,
            after_revision=after_revision,
            storage_path=None,
            residuals=residuals,
            finding_kind=FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED,
        )

    if preparation is None:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.EVIDENCE_UNAVAILABLE,
                "no retained preparation frame for this member",
                missing_evidence="SubsectionReplacePreparationFrame",
            )
        )
    if validation is None:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
                "validation frame was not captured at the member boundary",
            )
        )
    if source_rop is None:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.VALIDATION_FRAME_MISMATCH,
                "live source_rop is required to join the validation capture",
            )
        )
    live_validation = _validation_live_occurrence_residual(
        validation, source_rop, preparation
    )
    if live_validation is not None:
        return _unresolved(live_validation)
    if prefix_members is None:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.PREFIX_RETENTION_UNAVAILABLE,
                "owner-retained complete prefix is unavailable; None is not an empty valid prefix",
                missing_evidence="composition_member_evidence",
            )
        )

    prefix_result = _prefix_from_member_evidence(prefix_members)
    if isinstance(prefix_result, SubsectionReplaceContextResidual):
        return _unresolved(prefix_result)
    prefix = prefix_result

    fresh_residuals = check_fresh_preparation_transport(
        preparation, validation, prefix, source_rop=source_rop
    )
    if fresh_residuals:
        return _unresolved(*fresh_residuals, prefix=prefix)

    rop = source_rop
    if rop.op.op_type is not OpType.REPLACE and rop.resolved_action_type is not OpType.REPLACE:
        # Prefer typed intent / op_type when available.
        op_type = rop.op.op_type
        if op_type is not OpType.REPLACE:
            return _unresolved(
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "transition account requires REPLACE",
                ),
                prefix=prefix,
            )
    if not rop.targets_subsection_only():
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                "transition account requires whole-subsection target",
            ),
            prefix=prefix,
        )
    witness = rop.payload_completeness
    assignment = rop.slot_assignment
    if (
        witness is None
        or assignment is None
        or not assignment.unassigned_payload_slots
        or witness.kind != "fragmentary"
        or witness.tail_policy != "preserve_unstated_tail"
        or "unassigned_sparse_payload_slots" not in tuple(witness.reasons or ())
    ):
        # Still allow when reasons carry the sparse witness under detail.
        reasons = tuple(witness.reasons) if witness is not None else ()
        detail = dict(witness.detail) if witness is not None else {}
        sparse_ok = (
            "unassigned_sparse_payload_slots" in reasons
            or detail.get("unassigned_sparse_payload_slots")
            or detail.get("reason") == "unassigned_sparse_payload_slots"
        )
        witness_kind = witness.kind if witness is not None else None
        witness_tail_policy = (
            witness.tail_policy if witness is not None else None
        )
        if (
            witness is None
            or assignment is None
            or not assignment.unassigned_payload_slots
            or witness_kind != "fragmentary"
            or witness_tail_policy != "preserve_unstated_tail"
            or not sparse_ok
        ):
            return _unresolved(
                _residual(
                    SubsectionReplaceContextResidualCode.DOMAIN_OUTSIDE_INITIAL,
                    "transition requires fragmentary/preserve_unstated_tail/unassigned_sparse witness with leftovers",
                ),
                prefix=prefix,
            )
    if tuple(assignment.unassigned_payload_slots) != tuple(
        preparation.slot_assignment.unassigned_payload_slots
    ):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "incoming assignment leftovers do not match preparation",
            ),
            prefix=prefix,
        )

    if (
        after_tree is None
        or after_revision is None
        or write_receipt is None
        or write_audit is None
        or not boundary_clear
        or migration_events
    ):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "transition requires CLEAR boundary, full trees, paired receipt/audit, and no migration",
                missing_evidence="landed write evidence",
            ),
            prefix=prefix,
        )
    if after_revision != validation.validation_revision + 1:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "after_revision must be the immediate successor of the validation before revision",
                expected=str(validation.validation_revision + 1),
                observed=str(after_revision),
            ),
            prefix=prefix,
        )
    if write_audit.op_id != (validation.captured_op_id or preparation.op_id):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "write audit op_id does not match this occurrence",
                expected=validation.captured_op_id or preparation.op_id,
                observed=write_audit.op_id,
            ),
            prefix=prefix,
        )
    if write_audit.audit_status == "violation":
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "current write audit is a violation",
                observed=write_audit.audit_status,
            ),
            prefix=prefix,
        )

    if write_receipt.op_id != (rop.op_id or ""):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "receipt op_id does not match this occurrence",
                expected=rop.op_id or "",
                observed=write_receipt.op_id,
            ),
            prefix=prefix,
        )
    if write_receipt.action != "replace":
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "receipt action must be replace for this sparse subsection REPLACE",
                expected="replace",
                observed=str(write_receipt.action),
            ),
            prefix=prefix,
        )
    if not write_receipt.divergence_explained():
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "receipt carries unexplained bound/landed divergence",
                observed=str(write_receipt.divergence_kind),
            ),
            prefix=prefix,
        )

    before = validation.before_tree
    target_path = preparation.physical_target_path
    storage_before = _qualify_canonical_receipt_storage_path(before, target_path)
    storage_after = _qualify_canonical_receipt_storage_path(after_tree, target_path)
    if storage_before is None or storage_after is None or storage_before != storage_after:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "target storage path absent, ambiguous, or diverged across the write",
            ),
            prefix=prefix,
        )
    effect_before = storage_before
    effect_after = storage_after
    content_path = (*target_path, ("content", ""))
    if (
        write_receipt.recovery_rule_ids
        == (RecoveryKind.SUBSECTION_REPLACE_STANDALONE_TAIL_APPEND.value,)
        and _receipt_path_matches_storage(write_receipt.landed_primary_path, content_path)
    ):
        # The physical child write and legal subsection replacement have
        # different endpoints. Recheck the receipt at the child and retain
        # the full assigned-subsection proof below.
        effect_before = _qualify_canonical_receipt_storage_path(before, content_path)
        effect_after = _qualify_canonical_receipt_storage_path(after_tree, content_path)
        if effect_before is None or effect_after is None or effect_before != effect_after:
            return _unresolved(
                _residual(
                    SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                    "receipt content path absent, ambiguous, or changed across the write",
                ),
                prefix=prefix,
            )
    if not (
        (
            _receipt_path_matches_storage(write_receipt.bound_target_path, storage_before)
            or (
                preparation.historical_replay_prefix is not None
                and write_receipt.bound_target_path == preparation.target_canonical_path
            )
        )
        and _receipt_path_matches_storage(
            write_receipt.landed_primary_path, effect_after
        )
    ):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "receipt bound and landed paths must match their qualified storage endpoints",
                expected=str((
                    _normalize_receipt_path_for_comparison(storage_before),
                    _normalize_receipt_path_for_comparison(effect_after),
                )),
                observed=str((
                    _normalize_receipt_path_for_comparison(write_receipt.bound_target_path or ()),
                    _normalize_receipt_path_for_comparison(write_receipt.landed_primary_path or ()),
                )),
            ),
            prefix=prefix,
        )
    if write_receipt.created_paths or write_receipt.removed_paths:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "subsection REPLACE account admits no created/removed sibling paths",
            ),
            prefix=prefix,
        )
    replaced_canonical = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in write_receipt.replaced_paths
    )
    if replaced_canonical != (
        _normalize_receipt_path_for_comparison(effect_before),
    ):
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "receipt replaced_paths must be exactly the target storage path",
                expected=str(
                    _normalize_receipt_path_for_comparison(effect_before)
                ),
                observed=str(replaced_canonical),
            ),
            prefix=prefix,
        )
    hash_residual = _transition_receipt_hashes_residual(
        before=before,
        after=after_tree,
        storage_before=effect_before,
        storage_after=effect_after,
        receipt=write_receipt,
    )
    if hash_residual is not None:
        return _unresolved(hash_residual, prefix=prefix)
    section_path = _section_path_from_target(target_path)
    section_storage = _qualify_canonical_receipt_storage_path(before, section_path)
    if section_storage is None:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                "protected section storage unresolved for audit recompute",
            ),
            prefix=prefix,
        )
    wrapper = section_storage[: max(0, len(section_storage) - len(section_path))]
    rebuilt_audit = build_observed_write_audit(
        before,
        after_tree,
        write_receipt,
        strip_root_prefix=wrapper,
    )
    if rebuilt_audit != write_audit:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "recomputed write audit does not equal retained audit",
            ),
            prefix=prefix,
        )
    assigned = preparation.assigned_replacement
    after_target = tree_ops.resolve(after_tree, storage_after)
    if after_target != assigned:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "landed target is not the assigned replacement",
            ),
            prefix=prefix,
        )
    expected_after = tree_ops.replace_at(before, storage_before, assigned)
    if after_tree != expected_after:
        return _unresolved(
            _residual(
                SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                "full-tree transition is not exact replace_at(B, p, A)",
            ),
            prefix=prefix,
        )

    # Carried slots preserved outside the target.
    for slot in preparation.partition.carried_slots:
        if slot.live_canonical_path is None:
            raise AssertionError("invariant violated: slot.live_canonical_path is not None")
        for root, label in (
            (preparation.live_section, "L"),
            (before, "B"),
            (after_tree, "D"),
        ):
            if root is preparation.live_section:
                # Compare against live section child directly.
                if slot.node not in _section_subsections(preparation.live_section):
                    return _unresolved(
                        _residual(
                            SubsectionReplaceContextResidualCode.CARRIED_SLOT_ORIGIN_UNRESOLVED,
                            "carried slot missing from preparation live section",
                            offending_unit=slot.slot_token,
                        ),
                        prefix=prefix,
                    )
                continue
            storage = _qualify_canonical_receipt_storage_path(
                root, slot.live_canonical_path
            )
            if storage is None:
                return _unresolved(
                    _residual(
                        SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED,
                        f"carried path unresolved in {label}",
                        offending_unit=slot.slot_token,
                    ),
                    prefix=prefix,
                )
            if tree_ops.resolve(root, storage) != slot.node:
                return _unresolved(
                    _residual(
                        SubsectionReplaceContextResidualCode.LANDED_TRANSITION_MISMATCH,
                        f"carried slot not preserved in {label}",
                        offending_unit=slot.slot_token,
                    ),
                    prefix=prefix,
                )

    return SubsectionReplaceContextAccount(
        rule_id=rule_id,
        outcome="accounted",
        source_rop_occurrence=source_rop,
        preparation=_snapshot_preparation_for_account(preparation),
        validation=_snapshot_validation_for_account(validation),
        prefix=prefix,
        after_tree=after_tree,
        after_revision=after_revision,
        storage_path=storage_before,
        residuals=(),
        finding_kind=FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED,
    )


def _seal_subsection_slot_map(source_map: SubsectionSlotMap) -> SubsectionSlotMap:
    """Deep-copy bound nodes and refuse later map mutation on accounted evidence."""
    sealed = SubsectionSlotMap(
        by_op_id={key: _detached_ir(node) for key, node in source_map._by_op_id.items()},
        by_stable_op_id={
            op_id: _detached_ir(node)
            for op_id, node in source_map._by_stable_op_id.items()
        },
        stable_id_by_identity_key=dict(source_map._stable_id_by_identity_key),
    )
    object.__setattr__(sealed, "_subsection_accounting_sealed", True)
    return sealed


def _immutable_account_slot_assignment(
    assignment: SubsectionSlotAssignmentResult,
) -> SubsectionSlotAssignmentResult:
    detached = _detach_slot_assignment(assignment)
    return replace(
        detached,
        subsec_map=_seal_subsection_slot_map(detached.subsec_map),
    )


def _snapshot_validation_for_account(
    validation: SubsectionReplaceValidationFrame,
) -> SubsectionReplaceValidationFrame:
    return replace(
        validation,
        slot_assignment=_immutable_account_slot_assignment(validation.slot_assignment),
    )


def _snapshot_preparation_for_account(
    preparation: SubsectionReplacePreparationFrame,
) -> SubsectionReplacePreparationFrame:
    sealed_assignment = _immutable_account_slot_assignment(preparation.slot_assignment)
    return replace(
        preparation,
        slot_assignment=sealed_assignment,
        slot_assignment_occurrence=sealed_assignment,
    )


def _retain_or_detach_slot_assignment(
    assignment: SubsectionSlotAssignmentResult,
) -> SubsectionSlotAssignmentResult:
    """Detach caller aliases unless the map is already sealed for accounting."""
    if getattr(assignment.subsec_map, "_subsection_accounting_sealed", False):
        return assignment
    return _detach_slot_assignment(assignment)


def _detach_slot_assignment(
    assignment: SubsectionSlotAssignmentResult,
) -> SubsectionSlotAssignmentResult:
    """Copy assignment into a new map so caller alias mutation cannot rewrite P/V."""
    source_map = assignment.subsec_map
    stable = dict(getattr(source_map, "_by_stable_op_id", {}))
    by_op = dict(getattr(source_map, "_by_op_id", {}))
    stable_keys = dict(getattr(source_map, "_stable_id_by_identity_key", {}))
    return SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(
            by_op_id=by_op,
            by_stable_op_id=stable,
            stable_id_by_identity_key=stable_keys,
        ),
        sparse_slot_bindings=tuple(assignment.sparse_slot_bindings),
        used_subs=tuple(assignment.used_subs),
        unassigned_payload_slots=tuple(assignment.unassigned_payload_slots),
        binding_certificates=tuple(assignment.binding_certificates),
        binding_observations=tuple(assignment.binding_observations),
        binding_admissibility_by_op_id=tuple(assignment.binding_admissibility_by_op_id),
        fallback_order_mismatches=tuple(assignment.fallback_order_mismatches),
    )


def account_from_preparation_failure(
    failure: SubsectionReplacePreparationFailure,
) -> SubsectionReplaceContextAccount:
    """Surface retained preparation residuals on the member account."""
    return SubsectionReplaceContextAccount(
        rule_id=SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID,
        outcome="unresolved",
        preparation=None,
        validation=None,
        prefix=(),
        after_tree=None,
        after_revision=None,
        storage_path=None,
        residuals=failure.residuals,
        finding_kind=FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED,
    )


def sealed_compile_mismatch_account() -> SubsectionReplaceContextAccount:
    """Unresolved account when the compile bundle does not join sealed process anchors."""
    return SubsectionReplaceContextAccount(
        rule_id=SUBSECTION_REPLACE_CARRIED_CONTEXT_RULE_ID,
        outcome="unresolved",
        preparation=None,
        validation=None,
        prefix=(),
        after_tree=None,
        after_revision=None,
        storage_path=None,
        residuals=(
            _residual(
                SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
                "compile evidence bundle does not join the sealed process compile call",
            ),
        ),
        finding_kind=FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED,
    )



def account_finding(account: SubsectionReplaceContextAccount) -> Finding:
    """Non-granting observation for the account outcome.

    An unresolved account blocks *this proof*, never the enclosing apply
    fold: the observation must not introduce a new execution veto.
    """
    detail: dict[str, object] = {
        "rule_id": account.rule_id,
        "outcome": account.outcome,
        "family": "ontology_normalization",
        "authorizes_mutation": False,
        "replay_authorized": False,
        "proof_blocked": account.outcome == "unresolved",
    }
    if account.preparation is not None:
        detail["preparation_revision"] = account.preparation.preparation_revision
        detail["op_id"] = account.preparation.op_id
        detail["target_path"] = list(account.preparation.target_canonical_path)
    if account.validation is not None:
        detail["validation_revision"] = account.validation.validation_revision
    if account.residuals:
        detail["residuals"] = [
            {
                "code": residual.code.value,
                "message": residual.message,
                "member_ref": residual.member_ref,
                "source_ref": residual.source_ref,
                "offending_unit": residual.offending_unit,
                "expected": residual.expected,
                "observed": residual.observed,
                "missing_evidence": residual.missing_evidence,
                "source_snippet": residual.source_snippet,
            }
            for residual in account.residuals
        ]
    return Finding(
        kind=account.finding_kind,
        role="observation",
        stage="apply_resolved_op",
        detail=detail,
        source_statute=(
            account.preparation.source_work_id if account.preparation is not None else ""
        ),
        blocking=False,
    )


def domain_candidate_for_resolved_op(rop: ResolvedOp) -> bool:
    """Whether this resolved op is inside the initial sparse-replace domain gate."""
    if type(rop) is not ResolvedOp:
        return False
    if not rop.targets_subsection_only():
        return False
    assignment = rop.slot_assignment
    witness = rop.payload_completeness
    if assignment is None or witness is None:
        return False
    if not assignment.unassigned_payload_slots:
        return False
    if witness.kind != "fragmentary" or witness.tail_policy != "preserve_unstated_tail":
        return False
    reasons = tuple(witness.reasons or ())
    detail = dict(witness.detail or {})
    return (
        "unassigned_sparse_payload_slots" in reasons
        or bool(detail.get("unassigned_sparse_payload_slots"))
        or detail.get("reason") == "unassigned_sparse_payload_slots"
    )


def build_validation_frame(
    *,
    before_tree: IRNode,
    validation_revision: int,
    source_rop: ResolvedOp,
    process_call_token: object | None,
    historical_replay_prefix: SparseReplacementReplayPrefix | None = None,
) -> SubsectionReplaceValidationFrame | None:
    """Capture V beside the apply fold's before-state snapshot."""
    if source_rop.slot_assignment is None:
        return None
    path = _canonical_target_path(source_rop)
    if path is None:
        return None
    return SubsectionReplaceValidationFrame(
        before_tree=before_tree,
        validation_revision=validation_revision,
        slot_assignment=source_rop.slot_assignment,
        target_canonical_path=path,
        captured_op_id=source_rop.op_id or "",
        captured_source_work_id=source_rop.resolved_source_statute or "",
        captured_operation_source=source_rop.resolved_op_source,
        process_call_token=process_call_token,
        historical_replay_prefix=historical_replay_prefix,
    )
